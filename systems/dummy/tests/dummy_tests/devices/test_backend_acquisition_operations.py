"""Exercise asynchronous Device commands against the approved backend simulator.

Control requests use the public HTTP API. Virtual hardware time is advanced by
these tests, not by the Device's operation monitor. The simulator provides an
independent outcome and SQDP oracle. No default user inventory is accessed.
"""

import asyncio
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

import httpx
import pytest

from synqaro_protocol.client import LocalFailure
from synqaro_dummy.devices.backend.api import create_app
from synqaro_dummy.devices.backend.state import BackendState
from .test_backend_read_side import store_for, settings, entry
from test_backend_data_server import RunningBackend, receive


@asynccontextmanager
async def running_device(tmp_path, hardware):
    store = store_for(tmp_path)
    with store.locked():
        if not store.path.exists():
            store.initialize(settings())
        else:
            store.load()
        device = BackendState(store, entry(hardware.control.port, hardware.model.config))
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                         base_url="http://test") as http:
                yield device, http
        finally:
            await device.close()


async def admit(device, http, name, **fields):
    oid = str(uuid4())
    response = await http.post(f"/{name}", json={"operation_id": oid, **fields})
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "accepted"
    assert response.json()["operation_id"] == oid
    record = device.operations.records[UUID(oid)]
    await asyncio.wait_for(asyncio.shield(record.task), 10)
    return oid


async def operation(http, oid):
    response = await http.get(f"/operations/{oid}")
    assert response.status_code == 200, response.text
    return response.json()


async def configure(hardware):
    # Direct test-only configuration before Device ownership begins.
    assert (await hardware.command("set", "name=channels, value=128")).verb == "ok"
    assert (await hardware.command("set", "name=integration_time, value=100, unit=ms")).verb == "ok"


def test_single_acquisition_and_verified_terminal_result(tmp_path):
    async def exercise():
        async with RunningBackend() as hardware:
            await configure(hardware)
            async with running_device(tmp_path, hardware) as (device, http):
                oid = await admit(device, http, "acquire_single")
                op = await operation(http, oid)
                assert op["status"] == "running" and op["cancellable"]
                aid = op["acquisition"]["acquisition_id"]
                assert aid != oid and op["boot_id"] == hardware.model.boot_id
                assert op["acquisition"]["spectra_completed"] is None
                assert op["acquisition"]["progress"] == 0
                assert not hardware.model.spectra
                duplicate = await http.post("/acquire_continuous", json={"operation_id": oid})
                assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "DUPLICATE_OPERATION_ID"
                blocked = await http.put("/bandwidth", json={"operation_id": str(uuid4()), "value": 600})
                assert blocked.status_code == 409
                assert (await http.post("/reboot", json={"operation_id": str(uuid4())})).status_code == 409
                await hardware.clock.advance(.05)
                await device.operations.poll()
                progress = (await operation(http, oid))["acquisition"]["progress"]
                assert 49 <= progress <= 50
                await hardware.clock.advance(.06)
                await device.operations.poll()
                op = await operation(http, oid)
                assert op["status"] == "succeeded" and op["cessation_verified"]
                assert op["result"]["acquisition_id"] == aid and op["result"]["progress"] == 100
                assert len(hardware.model.spectra) == 1
                assert hardware.model.spectra[0].acquisition_id == aid
                assert (await http.post(f"/operations/{oid}/cancel")).status_code == 409
                assert device.operations.active is None
    asyncio.run(exercise())


def test_continuous_cancel_is_sent_once_and_counters_are_not_percentage(tmp_path, monkeypatch):
    async def exercise():
        async with RunningBackend() as hardware:
            await configure(hardware)
            async with running_device(tmp_path, hardware) as (device, http):
                original = device._request
                sent = []
                async def count(client, verb, fields=None):
                    if verb == "cancel":
                        sent.append(fields.copy())
                    return await original(client, verb, fields)
                monkeypatch.setattr(device, "_request", count)
                oid = await admit(device, http, "acquire_continuous")
                aid = (await operation(http, oid))["acquisition"]["acquisition_id"]
                await hardware.produce(3)
                await device.operations.poll()
                op = await operation(http, oid)
                assert op["status"] == "running"
                assert op["acquisition"]["progress"] is None
                assert op["acquisition"]["spectra_completed"] == 3
                tracked = await http.post("/stop_acquisition", json={"operation_id": str(uuid4()),
                    "boot_id": hardware.model.boot_id, "acquisition_id": aid})
                assert tracked.status_code == 409 and not sent
                hardware.model.faults.activate("stop_unconfirmed")
                assert (await http.post(f"/operations/{oid}/cancel")).status_code == 202
                assert (await http.post(f"/operations/{oid}/cancel")).status_code == 202
                assert len(sent) == 1
                await hardware.clock.advance(.02)
                await device.operations.poll()
                assert (await operation(http, oid))["status"] == "cancelling"
                hardware.model.faults.clear("stop_unconfirmed")
                await hardware.clock.advance(.02)
                await device.operations.poll()
                op = await operation(http, oid)
                assert op["status"] == "cancelled" and op["cessation_verified"]
                assert op["result"]["spectra_completed"] == 3 and len(hardware.model.spectra) == 3
                assert (await http.post(f"/operations/{oid}/cancel")).status_code == 200
                assert len(sent) == 1
    asyncio.run(exercise())


def test_restart_leaves_acquisition_and_sqdp_active_until_explicit_stop(tmp_path):
    async def exercise():
        async with RunningBackend() as hardware:
            await configure(hardware)
            async with running_device(tmp_path, hardware) as (device, http):
                oid = await admit(device, http, "acquire_continuous")
                aid = (await operation(http, oid))["acquisition"]["acquisition_id"]
                boot = hardware.model.boot_id
                reader, _, handshake = await hardware.subscribe({"mode": "live"})
                assert handshake[0] == 2 and handshake[1]["boot_id"] == boot
                await hardware.produce(1)
                assert (await receive(reader))[0] == 3
            async with running_device(tmp_path, hardware) as (device, http):
                assert (await http.get(f"/operations/{oid}")).status_code == 404
                assert (await http.get("/acquisition_id?fresh=true")).json()["value"] == aid
                await hardware.produce(1)
                assert (await receive(reader))[0] == 3
                for wrong_boot, wrong_id in (("f" * 32, aid), (boot, str(uuid4()))):
                    response = await http.post("/stop_acquisition", json={"operation_id": str(uuid4()),
                        "boot_id": wrong_boot, "acquisition_id": wrong_id})
                    assert response.status_code == 409 and not device.operations.records
                stop = await admit(device, http, "stop_acquisition", boot_id=boot, acquisition_id=aid)
                assert stop != oid and stop != aid
                assert (await http.post(f"/operations/{stop}/cancel")).status_code == 409
                await hardware.clock.advance(.02)
                await device.operations.poll()
                op = await operation(http, stop)
                assert op["status"] == "succeeded" and op["cessation_verified"]
                assert op["result"]["state"] == "cancelled" and op["result"]["acquisition_id"] == aid
                assert device.operations.active is None
                assert (await http.get("/acquisition_id?fresh=true")).json()["reason"] == "NO_ACTIVE_ACQUISITION"
    asyncio.run(exercise())


def test_lost_start_reply_never_adopts_a_new_attempt_or_replays(tmp_path, monkeypatch):
    async def exercise():
        async with RunningBackend() as hardware:
            await configure(hardware)
            async with running_device(tmp_path, hardware) as (device, http):
                original = device._request
                writes = []
                async def lose(client, verb, fields=None):
                    response, receipt = await original(client, verb, fields)
                    if verb == "run":
                        writes.append(fields.copy())
                        raise LocalFailure("RESPONSE_TIMEOUT", response.request_id, uncertain=True)
                    return response, receipt
                monkeypatch.setattr(device, "_request", lose)
                oid = await admit(device, http, "acquire_single")
                op = await operation(http, oid)
                assert op["status"] == "unknown" and not op["cessation_verified"] and op["acquisition"] is None
                assert (await http.post(f"/operations/{oid}/cancel")).status_code == 409
                await hardware.clock.advance(.11)
                await device.operations.poll()
                op = await operation(http, oid)
                assert op["status"] == "unknown" and op["cessation_verified"]
                assert op["result"] is None and op["uncertainty"]["code"] == "RESPONSE_TIMEOUT"
                assert len(writes) == 1 and len(hardware.model.spectra) == 1
    asyncio.run(exercise())


def test_lost_cancel_reply_recovers_only_the_known_acquisition(tmp_path, monkeypatch):
    async def exercise():
        async with RunningBackend() as hardware:
            await configure(hardware)
            async with running_device(tmp_path, hardware) as (device, http):
                oid = await admit(device, http, "acquire_continuous")
                aid = (await operation(http, oid))["acquisition"]["acquisition_id"]
                original = device._request
                writes = []
                async def lose(client, verb, fields=None):
                    response, receipt = await original(client, verb, fields)
                    if verb == "cancel":
                        writes.append(fields.copy())
                        raise LocalFailure("RESPONSE_TIMEOUT", response.request_id, uncertain=True)
                    return response, receipt
                monkeypatch.setattr(device, "_request", lose)
                response = await http.post(f"/operations/{oid}/cancel")
                assert response.status_code == 503
                assert (await operation(http, oid))["status"] == "unknown"
                assert (await http.post(f"/operations/{oid}/cancel")).status_code == 503
                await hardware.clock.advance(.02)
                await device.operations.poll()
                op = await operation(http, oid)
                assert op["status"] == "cancelled" and op["result"]["acquisition_id"] == aid
                assert op["uncertainty"]["code"] == "RESPONSE_TIMEOUT" and len(writes) == 1
    asyncio.run(exercise())


async def wait_for_reboot(device, hardware, old_boot):
    async with asyncio.timeout(15):
        while hardware.model.boot_id == old_boot or device.operations.active is not None:
            await asyncio.sleep(.05)
            await device.operations.poll()


def test_stop_timeout_blocks_work_and_explicit_reboot_reconciles_boot(tmp_path):
    async def exercise():
        async with RunningBackend() as hardware:
            await configure(hardware)
            async with running_device(tmp_path, hardware) as (device, http):
                old_boot, session = hardware.model.boot_id, device.session_id
                oid = await admit(device, http, "acquire_continuous")
                hardware.model.faults.activate("stop_unconfirmed")
                assert (await http.post(f"/operations/{oid}/cancel")).status_code == 202
                await hardware.clock.advance(5.01)
                await device.operations.poll()
                op = await operation(http, oid)
                assert op["status"] == "cancelling" and op["stop_timeout"] and not op["cessation_verified"]
                assert (await http.put("/channels", json={"operation_id": str(uuid4()), "value": 256})).status_code == 409
                reboot = await admit(device, http, "reboot")
                await wait_for_reboot(device, hardware, old_boot)
                result = await operation(http, reboot)
                # An accepted reply followed by a validated new boot is success;
                # a delivery race can legitimately leave the outcome unknown.
                assert result["status"] in ("succeeded", "unknown") and result["cessation_verified"]
                if result["status"] == "succeeded":
                    assert result["result"] == {"previous_boot_id": old_boot, "boot_id": hardware.model.boot_id}
                prior = await operation(http, oid)
                assert prior["status"] == "unknown" and prior["cessation_verified"] and prior["stop_timeout"]
                assert device.session_id == session
                assert (await http.get("/integration_time?fresh=true")).json()["value"] == 1000
                assert not hardware.model.spectra
    asyncio.run(exercise())


@pytest.mark.parametrize("path,body", [("acquire_single", {}), ("acquire_continuous", {"extra": 1}),
    ("stop_acquisition", {"boot_id": "bad", "acquisition_id": "bad"}), ("reboot", {"extra": True})])
def test_invalid_async_request_has_no_effect(tmp_path, path, body):
    async def exercise():
        async with RunningBackend() as hardware:
            async with running_device(tmp_path, hardware) as (device, http):
                if path != "acquire_single":
                    body["operation_id"] = str(uuid4())
                response = await http.post(f"/{path}", json=body)
                assert response.status_code == 422
                assert device.client is None and not device.operations.records
    asyncio.run(exercise())


@pytest.mark.parametrize("tracked", [True, False])
def test_natural_completion_races_with_stop_without_fabricated_cancellation(tmp_path, monkeypatch, tracked):
    async def exercise():
        async with RunningBackend() as hardware:
            await configure(hardware)
            if not tracked:
                assert (await hardware.command("run", "name=acquire_single")).verb == "accepted"
                await hardware.clock.advance(0)
            async with running_device(tmp_path, hardware) as (device, http):
                if tracked:
                    oid = await admit(device, http, "acquire_single")
                    aid = (await operation(http, oid))["acquisition"]["acquisition_id"]
                else:
                    aid = (await http.get("/acquisition_id?fresh=true")).json()["value"]
                original = device._request
                sent = []
                async def complete_before_cancel(client, verb, fields=None):
                    if verb == "cancel":
                        sent.append(fields.copy())
                        await hardware.clock.advance(.11)
                    return await original(client, verb, fields)
                monkeypatch.setattr(device, "_request", complete_before_cancel)
                if tracked:
                    assert (await http.post(f"/operations/{oid}/cancel")).status_code == 409
                else:
                    oid = await admit(device, http, "stop_acquisition", boot_id=hardware.model.boot_id, acquisition_id=aid)
                await device.operations.poll()
                op = await operation(http, oid)
                assert op["status"] == "succeeded" and op["cessation_verified"]
                assert op["result"]["state"] == "succeeded" and op["result"]["acquisition_id"] == aid
                assert len(sent) == 1 and len(hardware.model.spectra) == 1
    asyncio.run(exercise())


def test_lost_reboot_reply_does_not_establish_reboot_success(tmp_path, monkeypatch):
    async def exercise():
        async with RunningBackend() as hardware:
            async with running_device(tmp_path, hardware) as (device, http):
                old_boot = hardware.model.boot_id
                original = device._request
                sent = []
                async def lose(client, verb, fields=None):
                    if verb == "reboot":
                        sent.append(verb)
                    response, receipt = await original(client, verb, fields)
                    if verb == "reboot":
                        raise LocalFailure("RESPONSE_TIMEOUT", response.request_id, uncertain=True)
                    return response, receipt
                monkeypatch.setattr(device, "_request", lose)
                oid = await admit(device, http, "reboot")
                await wait_for_reboot(device, hardware, old_boot)
                result = await operation(http, oid)
                assert result["status"] == "unknown" and result["cessation_verified"]
                assert result["result"] is None and len(sent) == 1
                assert hardware.model.boot_id != old_boot
    asyncio.run(exercise())


def test_late_verified_stop_retains_failure_and_stop_timeout(tmp_path):
    async def exercise():
        async with RunningBackend() as hardware:
            await configure(hardware)
            async with running_device(tmp_path, hardware) as (device, http):
                oid = await admit(device, http, "acquire_continuous")
                hardware.model.faults.activate("stop_unconfirmed")
                assert (await http.post(f"/operations/{oid}/cancel")).status_code == 202
                hardware.model.faults.activate("acquisition_failure")
                await hardware.clock.advance(.02)
                await hardware.clock.advance(5.01)
                await device.operations.poll()
                pending = await operation(http, oid)
                assert pending["status"] == "cancelling" and pending["stop_timeout"]
                assert not pending["cessation_verified"] and pending["error"]["code"] == "STOP_TIMEOUT"
                hardware.model.faults.clear("stop_unconfirmed")
                await hardware.clock.advance(.02)
                await device.operations.poll()
                finished = await operation(http, oid)
                assert finished["status"] == "failed" and finished["cessation_verified"]
                assert finished["stop_timeout"] and finished["error"]["code"] == "ACQUISITION_FAILED"
                assert finished["result"]["error_code"] == "ACQUISITION_FAILED"
    asyncio.run(exercise())
