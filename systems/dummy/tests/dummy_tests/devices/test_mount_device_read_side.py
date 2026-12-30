"""Independent coherent observation, time, fault and scheduling checks."""

import asyncio

import pytest

from synqaro_protocol.codec import NumericToken, Response
from dataclasses import replace
from synqaro_dummy.devices.mount.observations import Observation, PositionValue, Sample
from synqaro_dummy.hardware.fictitious_mount.client import MountClient
from test_mount_client import Peer
from test_mount_simulator import ManualClock

from .mount_test_support import NAME, TARGET, entry, mount_hardware, position_requests, running_device, settings
from .publication_test_support import until


def test_position_cache_boundaries_and_clock_provenance():
    timing = settings().position
    sample = Sample(Observation[PositionValue])
    acquired_at = "2026-12-21T02:00:00.123456789Z"
    received_at = "2026-12-21T02:00:00.125Z"
    sample.set(PositionValue(azimuth=-12.345, elevation=67.891), 0, received_at,
               acquired_at=acquired_at)
    assert sample.reusable(.049, timing)
    assert not sample.reusable(.050, timing)
    assert sample.current(.249, timing).quality == "valid"
    stale = sample.current(.250, timing)
    assert stale.quality == "stale"
    assert stale.value.model_dump() == {"azimuth": -12.345, "elevation": 67.891}
    assert (stale.acquired_at, stale.received_at) == (acquired_at, received_at)
    sample.invalidate("POSITION_READ_FAILED", code="POSITION_READ_FAILED", unavailable=True)
    assert sample.current(0, timing).value is None
    assert sample.current(0, timing).quality == "unavailable"
    assert not sample.reusable(0, timing)


def test_mount_schema_and_passive_reads(tmp_path):
    async def exercise():
        async with mount_hardware() as (model, server), running_device(
                tmp_path, entry(server.port, model.config),
        ) as (device, http, broker):
            assert (await http.get("/state")).json()["position"]["value"] is None
            assert device.client is None
            await device.acquire_group("status")
            first = (await http.get("/position?fresh=true")).json()
            assert first["value"] == {"azimuth": 0, "elevation": 45}
            assert first["quality"] == "valid"
            assert first["acquired_at"] is not None and first["received_at"] is not None
            count = position_requests(device)
            status_requests = sum(e.kind == "tx" and e.verb == "status" for e in device.client.evidence)
            assert (await http.get("/position")).json() == first
            assert position_requests(device) == count
            assert (await http.get("/position?fresh=true")).json()["quality"] == "valid"
            assert position_requests(device) == count + 1
            assert sum(e.kind == "tx" and e.verb == "status" for e in device.client.evidence) == status_requests
            latest = (await http.get("/state")).json()
            assert latest["status"]["tracking"] == "none"
            assert latest["status"]["general"]["value"]["boot_id"] == model.boot_id
            assert latest["status"]["move"]["value"]["state"] == "never_started"
            description = (await http.get("/description")).json()
            assert (description["name"], description["category"], description["hardware_model"]) == (
                NAME, "mount", "fictitious_mount")
            assert (await http.get("/health")).json()["device"]["ready"] is True
            schema = (await http.get("/openapi.json")).json()
            position = schema["components"]["schemas"]["PositionValue"]["properties"]
            for field, low, high in (("azimuth", -180, 180), ("elevation", 0, 90)):
                assert position[field]["type"] == "number"
                assert position[field]["minimum"] == low and position[field]["maximum"] == high
                assert position[field]["x-unit"] == "deg"
            assert "/move" in schema["paths"]
            assert "/stop_move" in schema["paths"]
            assert "/reboot" in schema["paths"]
            count = len(device.client.evidence)
            device.publisher.start()
            subject = f"state.mount.{NAME}.position"
            await until(lambda: broker.connections and len(broker.connections[0].on(subject)) >= 2)
            for route in ("/description", "/health", "/state", "/configuration", "/openapi.json"):
                assert (await http.get(route)).status_code == 200
            messages = broker.connections[0].on(subject)
            assert [message["sequence"] for message in messages] == list(range(1, len(messages) + 1))
            for message in messages:
                assert message["data"]["value"] == latest["position"]["value"]
                assert message["data"]["acquired_at"] == latest["position"]["acquired_at"]
                assert message["data"]["received_at"] == latest["position"]["received_at"]
                assert message["configuration_revision"] == 1
                assert message["session_id"] == description["session_id"]
            assert len(device.client.evidence) == count
    asyncio.run(exercise())


def test_position_wire_timestamp_precision_and_missing_utc(tmp_path):
    async def exercise():
        peer = Peer()
        await peer.start()
        try:
            async with running_device(tmp_path, entry(peer.port)) as (device, http, _):
                result = (await http.get("/position?fresh=true")).json()
                assert result["value"] == {"azimuth": -12.345, "elevation": 67.891}
                assert result["acquired_at"] == "2026-12-21T02:00:00.123456789Z"
                assert result["received_at"] != result["acquired_at"]
                peer.mode = "bad_position"
                bad = (await http.get("/position?fresh=true")).json()
                assert bad["quality"] == "invalid" and bad["value"] is None
                assert (await http.get("/state")).json()["position"] == bad
        finally:
            await peer.close()
    asyncio.run(exercise())


def test_read_fault_invalidates_pair_but_not_motion(tmp_path):
    async def exercise():
        async with mount_hardware() as (model, server), running_device(
                tmp_path, entry(server.port, model.config),
        ) as (device, http, _):
            before = (await http.get("/position?fresh=true")).json()
            # Test-only stimulus: the passive Device has no public motion route yet.
            direct = await MountClient.connect("127.0.0.1", server.port, expected_hardware_id=TARGET)
            try:
                assert (await direct.request("run", {"name": "move", "azimuth": NumericToken("180"),
                        "elevation": NumericToken("90"), "unit": "deg"})).verb == "accepted"
                await device.acquire_group("status")
                status = (await http.get("/state")).json()["status"]
                assert status["general"]["value"]["activity"] == "moving"
                assert status["tracking"] == "untracked"
                assert status["operation_id"] is None
                model.faults.activate("clock_untrusted")
                await device.acquire_group("status")
                # A clock-trust change does not rewrite a previously trustworthy time.
                assert (await http.get("/state")).json()["position"]["acquired_at"] == before["acquired_at"]
                observed = (await http.get("/position?fresh=true")).json()
                assert observed["quality"] == "valid" and observed["acquired_at"] is None
                assert observed["received_at"] is not None
                azimuth = observed["value"]["azimuth"]
                assert 0 < azimuth < 180
                assert observed["value"]["elevation"] == pytest.approx(min(90, 45 + azimuth), abs=.001)
                model.faults.activate("position_read_failure")
                await device.acquire_group("status")
                state = (await http.get("/state")).json()
                bad = state["position"]
                assert bad["quality"] == "unavailable" and bad["value"] is None
                assert bad["code"] == "POSITION_READ_FAILED"
                assert state["status"]["general"]["value"]["activity"] == "moving"
                assert (await http.get("/position?fresh=true")).json()["value"] is None
                model.faults.clear("position_read_failure")
                model.faults.activate("movement_failure")
                await device.acquire_group("status")
                state = (await http.get("/state")).json()
                assert state["status"]["move"]["value"]["state"] == "failed"
                assert (await http.get("/position?fresh=true")).json()["quality"] == "valid"
            finally:
                await direct.close()
    asyncio.run(exercise())


def test_wrong_identity_never_provides_position(tmp_path):
    async def exercise():
        peer = Peer("wrong_identity")
        await peer.start()
        try:
            async with running_device(tmp_path, entry(peer.port)) as (device, http, _):
                observed = (await http.get("/position?fresh=true")).json()
                assert observed["value"] is None and observed["quality"] != "valid"
                assert observed["reason"] == "INCOMPATIBLE_DESCRIPTOR"
                for _ in range(3):
                    retry = (await http.get("/position?fresh=true")).json()
                    assert retry["value"] is None and retry["reason"] == "INCOMPATIBLE_DESCRIPTOR"
                assert peer.connections == 1
                assert not (await http.get("/health")).json()["device"]["ready"]
                assert not any(verb == "get" and fields.get("name") == "position"
                               for _, verb, fields in peer.requests)
        finally:
            await peer.close()
    asyncio.run(exercise())


def test_obsolete_inflight_position_cannot_restore_invalidated_value(tmp_path, monkeypatch):
    async def exercise():
        async with mount_hardware() as (model, server), running_device(
                tmp_path, entry(server.port, model.config),
        ) as (device, http, _):
            assert (await http.get("/position?fresh=true")).json()["quality"] == "valid"
            original = device.client.request
            received, release = asyncio.Event(), asyncio.Event()

            async def hold_after_receipt(verb, fields=None):
                response = await original(verb, fields)
                if verb == "get" and fields == {"name": "position"}:
                    received.set()
                    await release.wait()
                return response

            monkeypatch.setattr(device.client, "request", hold_after_receipt)
            pending = asyncio.create_task(http.get("/position?fresh=true"))
            try:
                await asyncio.wait_for(received.wait(), 2)
                await server.close()
                await until(lambda: not device.health().hardware.connected)
                assert (await http.get("/state")).json()["position"]["value"] is None
            finally:
                release.set()
                result = await asyncio.wait_for(pending, 2)
            assert result.json()["value"] is None and result.json()["quality"] != "valid"
            assert (await http.get("/state")).json()["position"]["value"] is None
    asyncio.run(exercise())


def test_periodic_acquisition_skips_elapsed_slots(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with running_device(tmp_path, entry(9004), clock=clock) as (device, _, _):
            started = []
            release = asyncio.Event()

            async def controlled_acquisition(group):
                assert group == "position"
                started.append(clock.monotonic())
                if len(started) == 1:
                    await release.wait()

            monkeypatch.setattr(device, "acquire_group", controlled_acquisition)
            task = asyncio.create_task(device._periodic("position"))
            try:
                await until(lambda: len(started) == 1)
                await clock.advance(.21)
                release.set()
                await asyncio.sleep(0)
                await clock.advance(.01)
                assert started == [0.0]
                await clock.advance(.031)
                await until(lambda: len(started) == 2)
                assert .25 <= started[1] < .26
                await asyncio.sleep(0)
                assert len(started) == 2
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    asyncio.run(exercise())


@pytest.mark.parametrize("fields", [
    {"value": [NumericToken("0")], "unit": "deg"},
    {"value": [NumericToken("0"), NumericToken("45")], "unit": "rad"},
    {"value": [NumericToken("-180.001"), NumericToken("45")], "unit": "deg"},
])
def test_malformed_pair_invalidates_previous_observation(tmp_path, monkeypatch, fields):
    async def exercise():
        async with mount_hardware() as (model, server), running_device(
                tmp_path, entry(server.port, model.config),
        ) as (device, http, _):
            assert (await http.get("/position?fresh=true")).json()["quality"] == "valid"
            handle = model.handle

            async def transaction(request, *, session_id):
                reply = await handle(request, session_id=session_id)
                if request.verb == "get" and request.fields.get("name") == "position":
                    return replace(reply, response=Response("ok", request.request_id, fields))
                return reply

            monkeypatch.setattr(model, "handle", transaction)
            observed = (await http.get("/position?fresh=true")).json()
            assert observed["quality"] == "invalid" and observed["value"] is None
            assert observed["code"] == "UNUSABLE_POSITION"
            assert (await http.get("/state")).json()["position"] == observed
    asyncio.run(exercise())


def test_delayed_processing_does_not_make_old_sample_fresh(tmp_path, monkeypatch):
    async def exercise():
        async with mount_hardware() as (model, server), running_device(
                tmp_path, entry(server.port, model.config),
        ) as (device, http, _):
            assert (await http.get("/position?fresh=true")).json()["quality"] == "valid"
            original = device.client.request

            async def hold_after_receipt(verb, fields=None):
                response = await original(verb, fields)
                if verb == "get" and fields == {"name": "position"}:
                    await asyncio.sleep(.28)
                return response

            monkeypatch.setattr(device.client, "request", hold_after_receipt)
            observed = (await http.get("/position?fresh=true")).json()
            assert observed["quality"] == "stale"
            assert observed["value"] == {"azimuth": 0, "elevation": 45}
            receipts = [e.received_at.replace("+00:00", "Z") for e in device.client.evidence
                        if e.kind == "rx" and e.verb == "get" and e.target == "position"]
            assert observed["received_at"] == receipts[-1]
    asyncio.run(exercise())


def test_firmware_restart_invalidates_old_observations_and_reacquires(tmp_path):
    async def exercise():
        async with mount_hardware() as (model, server), running_device(
                tmp_path, entry(server.port, model.config),
        ) as (device, http, _):
            await device.acquire_group("status")
            first = (await http.get("/position?fresh=true")).json()
            boot = model.boot_id
            session = device.session_id
            await server.reboot()
            assert model.boot_id != boot
            lost = (await http.get("/state")).json()
            assert lost["position"]["value"] is None
            assert lost["status"]["general"]["value"] is None
            await until(lambda: device.client.ready, timeout=8)
            await device.acquire_group("status")
            after = (await http.get("/position?fresh=true")).json()
            assert after["quality"] == "valid" and after["value"] == first["value"]
            assert after["received_at"] != first["received_at"]
            assert (await http.get("/state")).json()["status"]["general"]["value"]["boot_id"] == model.boot_id
            assert device.session_id == session
            # The Device did not send hardware-modifying requests to recover.
            assert not any(e.kind == "tx" and e.verb in ("run", "cancel", "reboot") for e in device.client.evidence)
    asyncio.run(exercise())
