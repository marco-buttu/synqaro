"""Independent API and outcome checks for the backend's setting operations."""

import asyncio
from uuid import uuid4

import httpx
import pytest

from synqaro_protocol.client import LocalFailure
from synqaro_dummy.devices.backend.api import create_app
from synqaro_dummy.devices.backend.state import BackendState
from .test_backend_read_side import store_for, settings, entry
from test_backend_data_server import RunningBackend


def test_setting_operations_against_real_simulator(tmp_path):
    async def exercise():
        async with RunningBackend() as hardware:
            store = store_for(tmp_path)
            with store.locked():
                store.initialize(settings())
                device = BackendState(store, entry(hardware.control.port, hardware.model.config))
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                                 base_url="http://test") as http:
                        for name, value in (("bandwidth", 800), ("channels", 256), ("integration_time", 100)):
                            oid = str(uuid4())
                            response = await http.put(f"/{name}", json={"operation_id": oid, "value": value})
                            assert response.status_code == 200, response.text
                            operation = response.json()
                            assert operation["operation_id"] == oid and operation["name"] == f"set_{name}"
                            assert operation["parameters"] == {"value": value}
                            assert operation["status"] == "succeeded" and operation["cessation_verified"]
                            assert operation["result"]["value"] == value
                            assert operation["result"]["quality"] == "valid"
                            assert operation["result"]["acquired_at"] is None
                            assert operation["boot_id"] == hardware.model.boot_id
                            count = len(device.client.evidence)
                            assert (await http.get(f"/operations/{oid}")).json() == operation
                            assert len(device.client.evidence) == count
                            duplicate = await http.put(f"/{name}", json={"operation_id": oid, "value": value})
                            assert duplicate.status_code == 409
                            assert duplicate.json()["error"]["code"] == "DUPLICATE_OPERATION_ID"
                            cancel = await http.post(f"/operations/{oid}/cancel")
                            assert cancel.status_code == 409
                            assert len(device.client.evidence) == count
                        assert (await http.get("/spectral_resolution?fresh=true")).json()["value"] == 800 / 256
                        assert (await http.get(f"/operations/{uuid4()}")).status_code == 404
                        # The simulator itself is the authoritative read-back oracle.
                        for name, value in (("bandwidth", 800), ("channels", 256), ("integration_time", 100)):
                            response = await hardware.command("get", f"name={name}")
                            assert int(response.fields["value"].text) == value
                finally:
                    await device.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("name,value", [("bandwidth", 550), ("bandwidth", 99), ("bandwidth", 500.0),
    ("channels", 129), ("channels", 128.0), ("channels", True), ("integration_time", 100.5),
    ("integration_time", False), ("integration_time", "100"), ("integration_time", 10001)])
def test_invalid_input_does_not_open_control_or_register(tmp_path, name, value):
    async def exercise():
        async with RunningBackend() as hardware:
            store = store_for(tmp_path)
            with store.locked():
                store.initialize(settings())
                device = BackendState(store, entry(hardware.control.port, hardware.model.config))
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                                 base_url="http://test") as http:
                        oid = str(uuid4())
                        response = await http.put(f"/{name}", json={"operation_id": oid, "value": value})
                        assert response.status_code == 422, response.text
                        assert device.client is None and not device.operations.records
                        assert (await http.get(f"/operations/{oid}")).status_code == 404
                        raw = '{"operation_id":"' + oid + '","value":500,"value":600}'
                        response = await http.put("/bandwidth", content=raw, headers={"Content-Type": "application/json"})
                        assert response.status_code == 422 and device.client is None
                finally:
                    await device.close()
    asyncio.run(exercise())


def test_running_acquisition_rejects_setting_without_record(tmp_path):
    async def exercise():
        async with RunningBackend() as hardware:
            await hardware.acquisition()
            store = store_for(tmp_path)
            with store.locked():
                store.initialize(settings())
                device = BackendState(store, entry(hardware.control.port, hardware.model.config))
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                                 base_url="http://test") as http:
                        oid = str(uuid4())
                        response = await http.put("/bandwidth", json={"operation_id": oid, "value": 800})
                        assert response.status_code == 409 and response.json()["error"]["code"] == "BUSY"
                        assert not device.operations.records
                        assert (await http.get("/bandwidth?fresh=true")).json()["value"] == 500
                finally:
                    await device.close()
    asyncio.run(exercise())


def test_lost_setting_reply_never_becomes_success_or_replays(tmp_path, monkeypatch):
    async def exercise():
        async with RunningBackend() as hardware:
            store = store_for(tmp_path)
            with store.locked():
                store.initialize(settings())
                device = BackendState(store, entry(hardware.control.port, hardware.model.config))
                request = device._request
                writes = []
                async def lose_reply(client, verb, fields=None):
                    response, receipt = await request(client, verb, fields)
                    if verb == "set":
                        writes.append(fields.copy())
                        raise LocalFailure("RESPONSE_TIMEOUT", response.request_id, uncertain=True)
                    return response, receipt
                monkeypatch.setattr(device, "_request", lose_reply)
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                                 base_url="http://test") as http:
                        oid = str(uuid4())
                        response = await http.put("/bandwidth", json={"operation_id": oid, "value": 800})
                        assert response.status_code == 502, response.text
                        operation = response.json()
                        assert operation["status"] == "unknown" and not operation["cessation_verified"]
                        assert operation["error"]["code"] == "RESPONSE_TIMEOUT"
                        snapshot = (await http.get("/state")).json()
                        assert snapshot["settings"]["bandwidth"]["value"] is None
                        blocked = await http.put("/channels", json={"operation_id": str(uuid4()), "value": 256})
                        assert blocked.status_code == 409
                        await device.operations.poll()
                        operation = (await http.get(f"/operations/{oid}")).json()
                        assert operation["status"] == "unknown" and operation["cessation_verified"]
                        assert operation["result"] is None and len(writes) == 1
                        assert (await http.get("/bandwidth")).json()["value"] == 800
                        # The observed match does not identify the lost reply's outcome.
                        duplicate = await http.put("/bandwidth", json={"operation_id": oid, "value": 800})
                        assert duplicate.status_code == 409 and len(writes) == 1
                finally:
                    await device.close()
    asyncio.run(exercise())


def test_hardware_failure_is_retained_and_setting_unchanged(tmp_path):
    async def exercise():
        async with RunningBackend() as hardware:
            store = store_for(tmp_path)
            with store.locked():
                store.initialize(settings())
                device = BackendState(store, entry(hardware.control.port, hardware.model.config))
                hardware.model.faults.activate("configuration_failure")
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                                 base_url="http://test") as http:
                        oid = str(uuid4())
                        response = await http.put("/bandwidth", json={"operation_id": oid, "value": 800})
                        assert response.status_code == 502, response.text
                        record = response.json()
                        assert record["status"] == "failed" and record["cessation_verified"]
                        assert record["error"]["code"] == "CONFIGURATION_FAILED"
                        assert (await http.get(f"/operations/{oid}")).json() == record
                        assert (await http.get("/bandwidth?fresh=true")).json()["value"] == 500
                        hardware.model.faults.clear("configuration_failure")
                        response = await http.put("/bandwidth", json={"operation_id": str(uuid4()), "value": 800})
                        assert response.status_code == 200, response.text
                finally:
                    await device.close()
    asyncio.run(exercise())


def test_concurrent_and_duplicate_writes_are_not_queued(tmp_path, monkeypatch):
    async def exercise():
        async with RunningBackend() as hardware:
            store = store_for(tmp_path)
            with store.locked():
                store.initialize(settings())
                device = BackendState(store, entry(hardware.control.port, hardware.model.config))
                request = device._request
                entered, release = asyncio.Event(), asyncio.Event()
                writes = []
                async def hold_write(client, verb, fields=None):
                    if verb == "set":
                        writes.append(fields.copy())
                        entered.set()
                        await release.wait()
                    return await request(client, verb, fields)
                monkeypatch.setattr(device, "_request", hold_write)
                task = None
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                                 base_url="http://test") as http:
                        oid = str(uuid4())
                        task = asyncio.create_task(http.put("/bandwidth", json={"operation_id": oid, "value": 800}))
                        await asyncio.wait_for(entered.wait(), 5)
                        assert (await http.get(f"/operations/{oid}")).json()["status"] == "running"
                        duplicate = await http.put("/channels", json={"operation_id": oid, "value": 256})
                        assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "DUPLICATE_OPERATION_ID"
                        other = await http.put("/channels", json={"operation_id": str(uuid4()), "value": 256})
                        assert other.status_code == 409 and other.json()["error"]["code"] == "BUSY"
                        assert len(writes) == 1
                        release.set()
                        assert (await asyncio.wait_for(task, 5)).status_code == 200
                        assert len(writes) == 1
                finally:
                    release.set()
                    if task is not None:
                        await asyncio.gather(task, return_exceptions=True)
                    await device.close()
    asyncio.run(exercise())


def test_retention_limits_only_terminated_records(tmp_path):
    async def exercise():
        async with RunningBackend() as hardware:
            from synqaro_dummy.devices.backend.config import ConfigurationPatch
            store = store_for(tmp_path)
            with store.locked():
                store.initialize(settings())
                store.patch(ConfigurationPatch(configuration_revision=1, operation_retention_count=1))
                device = BackendState(store, entry(hardware.control.port, hardware.model.config))
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                                 base_url="http://test") as http:
                        first, second = str(uuid4()), str(uuid4())
                        assert (await http.put("/bandwidth", json={"operation_id": first, "value": 800})).status_code == 200
                        assert (await http.put("/channels", json={"operation_id": second, "value": 256})).status_code == 200
                        assert (await http.get(f"/operations/{first}")).status_code == 404
                        assert (await http.get(f"/operations/{second}")).json()["status"] == "succeeded"
                finally:
                    await device.close()
    asyncio.run(exercise())
