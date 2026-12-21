"""Exercise explicit stop and firmware reboot over the real control transport."""

import asyncio
from uuid import uuid4

import pytest

from synqaro_protocol.codec import NumericToken, Response
from simquaro.model import ModelReply
from synqaro_dummy.hardware.fictitious_mount.client import MountClient
from test_mount_simulator import ManualClock

from .mount_test_support import TARGET, entry, mount_hardware, running_device
from .publication_test_support import until
from .test_mount_device_operations import cancel, move, operation, settle, wire_count


async def stop(http, boot, oid=None):
    oid = str(oid or uuid4())
    return oid, await http.post("/stop_move", json={"operation_id": oid, "boot_id": boot})


async def reboot(http, oid=None):
    oid = str(oid or uuid4())
    return oid, await http.post("/reboot", json={"operation_id": oid})


async def external_move(server, az=20, el=55):
    client = await MountClient.connect("127.0.0.1", server.port, expected_hardware_id=TARGET)
    try:
        response = await client.request("run", {"name": "move", "azimuth": NumericToken(str(az)),
                                               "elevation": NumericToken(str(el)), "unit": "deg"})
        assert response.verb == "accepted"
    finally:
        await client.close()


async def await_reboot(device, http, model, old_boot, oid):
    await until(lambda: model.boot_id != old_boot and device.client.ready
                and device.client.writes_enabled and not device.operations.tasks, timeout=12)
    return await settle(device, http, oid)


def test_restart_preserves_untracked_motion_until_explicit_stop(tmp_path):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server):
            target = entry(server.port, model.config)
            async with running_device(tmp_path, target) as (device, http, _):
                oid, response = await move(http)
                assert response.status_code == 202
                assert (await settle(device, http, oid))["status"] == "running"
                boot, session = model.boot_id, device.session_id
                assert (await stop(http, boot))[1].status_code == 409
                previous_client = device.client
            assert not [e for e in previous_client.evidence if e.kind == "tx" and e.verb in ("cancel", "reboot")]
            await clock.advance(.35)
            async with running_device(tmp_path, target) as (device, http, _):
                assert device.session_id != session
                assert (await http.get(f"/operations/{oid}")).status_code == 404
                await device.acquire_group("status")
                status = (await http.get("/state")).json()["status"]
                assert status["tracking"] == "untracked" and status["operation_id"] is None
                assert status["general"]["value"]["boot_id"] == boot
                assert (await move(http))[1].status_code == 409
                assert (await stop(http, "stale-boot"))[1].status_code == 409
                assert not wire_count(device, "cancel") and not wire_count(device, "reboot")
                stop_id, response = await stop(http, boot)
                assert response.status_code == 202 and response.json()["name"] == "stop_move"
                assert not response.json()["cancellable"]
                result = await settle(device, http, stop_id)
                assert result["status"] == "succeeded" and result["cessation_verified"]
                assert result["result"]["state"] == "cancelled"
                assert result["parameters"] == {"boot_id": boot}
                assert result["operation_id"] == stop_id and stop_id != oid
                assert wire_count(device, "cancel") == 1
                assert (await cancel(http, stop_id)).status_code == 409
                assert (await stop(http, boot))[1].status_code == 409
                assert (await stop(http, boot, stop_id))[1].json()["error"]["code"] == "DUPLICATE_OPERATION_ID"
                assert (await reboot(http, stop_id))[1].json()["error"]["code"] == "DUPLICATE_OPERATION_ID"
                assert (await move(http, oid=stop_id))[1].json()["error"]["code"] == "DUPLICATE_OPERATION_ID"
                assert (await http.get("/position?fresh=true")).json()["value"] == {"azimuth": 3.5, "elevation": 48.5}
                await clock.advance(3)
                assert (await http.get("/position?fresh=true")).json()["value"] == {"azimuth": 3.5, "elevation": 48.5}
    asyncio.run(exercise())


def test_unattributed_move_acceptance_can_be_explicitly_stopped(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            model.faults.activate("clock_untrusted")
            old, response = await move(http, 0, 45)
            assert response.status_code == 202
            assert (await settle(device, http, old))["status"] == "succeeded"
            original = device.client.request
            async def lose(verb, fields=None):
                if verb == "run":
                    model.faults.schedule("malformed_response", when="response_ready")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", lose)
            oid, response = await move(http)
            assert response.status_code == 202
            await until(lambda: not device.operations.tasks and device.client.writes_enabled, timeout=10)
            assert (await settle(device, http, oid))["status"] == "unknown"
            assert (await cancel(http, oid)).status_code == 409
            async def bad_status(verb, fields=None):
                if verb == "status":
                    from synqaro_protocol.client import LocalFailure
                    raise LocalFailure("UNUSABLE_STATUS")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", bad_status)
            assert (await stop(http, model.boot_id))[1].status_code == 503
            assert (await reboot(http))[1].status_code == 503
            assert wire_count(device, "cancel") == wire_count(device, "reboot") == 0
            monkeypatch.setattr(device.client, "request", original)
            stop_id, response = await stop(http, model.boot_id)
            assert response.status_code == 202
            stopped = await settle(device, http, stop_id)
            assert stopped["status"] == "succeeded" and stopped["result"]["state"] == "cancelled"
            original_move = await operation(http, oid)
            assert original_move["status"] == "unknown" and original_move["cessation_verified"]
            assert original_move["result"] is None and original_move["uncertainty"] is not None
            assert wire_count(device, "cancel") == 1 and wire_count(device, "run") == 2
            next_id, response = await move(http, 0, 45)
            assert response.status_code == 202
            assert (await settle(device, http, next_id))["status"] == "succeeded"
    asyncio.run(exercise())


@pytest.mark.parametrize("outcome", ["succeeded", "failed", "lost", "rejected"])
def test_untracked_stop_race_and_uncertain_response(tmp_path, monkeypatch, outcome):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            await external_move(server)
            await device.acquire_group("status")
            original = device.client.request
            gate, entered = asyncio.Event(), asyncio.Event()
            async def pause(verb, fields=None):
                if verb == "cancel":
                    entered.set()
                    await gate.wait()
                    if outcome == "lost":
                        model.faults.schedule("drop_response", when="response_ready")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", pause)
            if outcome == "rejected":
                original_handle = model.handle
                async def reject(request, *, session_id):
                    if request.verb == "cancel":
                        return ModelReply(Response("error", request.request_id, {"code": "BUSY"}))
                    return await original_handle(request, session_id=session_id)
                monkeypatch.setattr(model, "handle", reject)
            oid, reply = await stop(http, model.boot_id)
            assert reply.status_code == 202
            await asyncio.wait_for(entered.wait(), 2)
            assert (await asyncio.wait_for(stop(http, model.boot_id), 2))[1].status_code == 409
            assert (await asyncio.wait_for(reboot(http), 2))[1].status_code == 409
            if outcome in ("succeeded", "failed"):
                if outcome == "failed":
                    model.faults.activate("movement_failure")
                await clock.advance(3)
            gate.set()
            await until(lambda: not device.operations.tasks and device.client.writes_enabled, timeout=12)
            result = await settle(device, http, oid)
            if outcome == "rejected":
                assert result["status"] == "failed" and result["error"]["code"] == "BUSY"
                assert not result["cessation_verified"]
                assert (await move(http))[1].status_code == 409
                await clock.advance(3)
                result = await settle(device, http, oid)
                assert result["status"] == "failed" and result["cessation_verified"]
            else:
                assert result["status"] == "succeeded" and result["cessation_verified"]
                assert result["result"]["state"] == ("cancelled" if outcome == "lost" else outcome)
                if outcome == "lost":
                    assert result["uncertainty"] is not None
            assert wire_count(device, "cancel") == 1
    asyncio.run(exercise())


@pytest.mark.parametrize("moving", [False, True])
def test_reboot_interrupts_and_changes_boot_without_restarting_device(tmp_path, monkeypatch, moving):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            prior, reply = await move(http, 0, 45)
            assert reply.status_code == 202 and (await settle(device, http, prior))["status"] == "succeeded"
            active = None
            if moving:
                active, reply = await move(http)
                assert reply.status_code == 202 and (await settle(device, http, active))["status"] == "running"
                await clock.advance(.35)
            initial = (await http.get("/position?fresh=true")).json()
            old_boot, session = model.boot_id, device.session_id
            original = device.client.request
            gate, entered = asyncio.Event(), asyncio.Event()
            async def pause(verb, fields=None):
                if verb == "reboot":
                    entered.set()
                    await gate.wait()
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", pause)
            oid, response = await reboot(http)
            assert response.status_code == 202 and not response.json()["cancellable"]
            assert response.json()["name"] == "reboot" and response.json()["parameters"] == {}
            await asyncio.wait_for(entered.wait(), 2)
            assert (await asyncio.wait_for(reboot(http), 2))[1].status_code == 409
            assert (await asyncio.wait_for(stop(http, old_boot), 2))[1].status_code == 409
            assert (await asyncio.wait_for(move(http), 2))[1].status_code == 409
            if active:
                assert (await asyncio.wait_for(cancel(http, active), 2)).status_code == 409
            # Passive cache must not expose old valid position after reboot transmission begins.
            assert (await http.get("/state")).json()["position"]["quality"] != "valid"
            gate.set()
            result = await await_reboot(device, http, model, old_boot, oid)
            assert result["status"] == "succeeded" and result["cessation_verified"]
            assert result["result"] == {"previous_boot_id": old_boot, "boot_id": model.boot_id}
            assert model.boot_id != old_boot
            assert (await http.get("/description")).json()["session_id"] == session
            position = (await http.get("/position?fresh=true")).json()
            assert position["quality"] == "valid" and position["value"] == initial["value"]
            assert position["received_at"] != initial["received_at"]
            assert (await operation(http, prior))["status"] == "succeeded"
            if active:
                old = await operation(http, active)
                assert old["status"] == "unknown" and old["cessation_verified"] and old["result"] is None
            assert wire_count(device, "reboot") == 1 and wire_count(device, "cancel") == 0
            assert (await cancel(http, oid)).status_code == 409
            assert (await http.get("/state")).json()["status"]["tracking"] == "none"
    asyncio.run(exercise())


@pytest.mark.parametrize("lost", [False, True])
def test_reboot_with_position_fault_and_lost_acceptance(tmp_path, monkeypatch, lost):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            assert (await http.get("/position?fresh=true")).json()["quality"] == "valid"
            model.faults.activate("position_read_failure")
            model.faults.activate("movement_failure")
            original = device.client.request
            if lost:
                async def lose(verb, fields=None):
                    if verb == "reboot":
                        model.faults.schedule("drop_response", when="response_ready")
                    return await original(verb, fields)
                monkeypatch.setattr(device.client, "request", lose)
            old_boot = model.boot_id
            oid, response = await reboot(http)
            assert response.status_code == 202
            result = await await_reboot(device, http, model, old_boot, oid)
            assert result["status"] == ("unknown" if lost else "succeeded")
            assert result["cessation_verified"]
            if lost:
                assert result["result"] is None and result["uncertainty"] is not None
            else:
                assert result["result"]["boot_id"] == model.boot_id
            position = (await http.get("/position?fresh=true")).json()
            assert position["quality"] == "unavailable" and position["value"] is None
            assert wire_count(device, "reboot") == 1
            model.faults.clear("position_read_failure")
            assert (await http.get("/position?fresh=true")).json()["value"] == {"azimuth": 0, "elevation": 45}
    asyncio.run(exercise())


def test_stop_and_reboot_original_json_validation(tmp_path):
    async def exercise():
        async with mount_hardware() as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            await device.acquire_group("status")
            oid = str(uuid4())
            prefix = f'"operation_id":"{oid}"'
            for route, fields in [
                ("/stop_move", [prefix, prefix+', "boot_id":""', prefix+', "boot_id":5',
                                prefix+', "boot_id":"x\\n"', prefix+', "boot_id":"é"',
                                prefix+', "boot_id":"a","boot_id":"b"', prefix+', "boot_id":"a","extra":0']),
                ("/reboot", [prefix+', "boot_id":"x"', prefix+', "operation_id":"'+oid+'"',
                             '"operation_id":"not-a-uuid"']),
            ]:
                for body in fields:
                    response = await http.post(route, content="{"+body+"}", headers={"Content-Type": "application/json"})
                    assert response.status_code == 422, response.text
            assert (await http.get(f"/operations/{oid}")).status_code == 404
            assert wire_count(device, "reboot") == wire_count(device, "cancel") == 0
    asyncio.run(exercise())


def test_rejected_stop_preserves_code_when_cessation_temporarily_unverifiable(tmp_path, monkeypatch):
    async def exercise():
        from synqaro_protocol.client import LocalFailure
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            await external_move(server)
            await device.acquire_group("status")
            handle = model.handle
            async def reject(request, *, session_id):
                if request.verb == "cancel":
                    return ModelReply(Response("error", request.request_id, {"code": "BUSY"}))
                return await handle(request, session_id=session_id)
            monkeypatch.setattr(model, "handle", reject)
            original = device.client.request
            unavailable = False
            async def make_status_unavailable(verb, fields=None):
                nonlocal unavailable
                if verb == "status" and unavailable:
                    raise LocalFailure("UNUSABLE_STATUS")
                response = await original(verb, fields)
                if verb == "cancel":
                    unavailable = True
                return response
            monkeypatch.setattr(device.client, "request", make_status_unavailable)
            oid, response = await stop(http, model.boot_id)
            assert response.status_code == 202
            result = await settle(device, http, oid)
            assert result["status"] == "unknown" and result["error"]["code"] == "BUSY"
            assert not result["cessation_verified"]
            unavailable = False
            assert (await move(http))[1].status_code == 409
            await clock.advance(3)
            result = await settle(device, http, oid)
            assert result["status"] == "failed" and result["cessation_verified"]
            assert wire_count(device, "cancel") == 1
    asyncio.run(exercise())


def test_lost_stop_still_moving_waits_for_cessation(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            await external_move(server)
            await device.acquire_group("status")
            handle = model.handle
            async def reject(request, *, session_id):
                if request.verb == "cancel":
                    return ModelReply(Response("error", request.request_id, {"code": "BUSY"}))
                return await handle(request, session_id=session_id)
            monkeypatch.setattr(model, "handle", reject)
            original = device.client.request
            async def lose(verb, fields=None):
                if verb == "cancel":
                    model.faults.schedule("drop_response", when="response_ready")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", lose)
            oid, response = await stop(http, model.boot_id)
            assert response.status_code == 202
            await until(lambda: not device.operations.tasks and device.client.writes_enabled, timeout=10)
            result = await settle(device, http, oid)
            assert result["status"] == "unknown" and not result["cessation_verified"]
            assert (await move(http))[1].status_code == 409
            await clock.advance(3)
            result = await settle(device, http, oid)
            assert result["status"] == "succeeded" and result["cessation_verified"]
            assert result["result"]["state"] == "succeeded" and result["uncertainty"] is not None
            assert wire_count(device, "cancel") == 1
    asyncio.run(exercise())


def test_lost_reboot_cannot_use_old_idle_or_external_restart_as_success(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            await device.acquire_group("status")
            old_boot = model.boot_id
            handle = model.handle
            async def reject(request, *, session_id):
                if request.verb == "reboot":
                    return ModelReply(Response("error", request.request_id, {"code": "BUSY"}))
                return await handle(request, session_id=session_id)
            monkeypatch.setattr(model, "handle", reject)
            original = device.client.request
            async def lose(verb, fields=None):
                if verb == "reboot":
                    model.faults.schedule("drop_response", when="response_ready")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", lose)
            oid, result = await reboot(http)
            assert result.status_code == 202
            await until(lambda: not device.operations.tasks and device.client.writes_enabled, timeout=10)
            result = await settle(device, http, oid)
            assert result["status"] == "unknown" and not result["cessation_verified"]
            assert model.boot_id == old_boot
            assert (await move(http))[1].status_code == 409
            await server.reboot()
            result = await await_reboot(device, http, model, old_boot, oid)
            assert result["status"] == "unknown" and result["cessation_verified"]
            assert result["result"] is None and result["uncertainty"] is not None
            assert wire_count(device, "reboot") == 1
    asyncio.run(exercise())


def test_rejected_reboot_does_not_discard_tracked_move(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            move_id, reply = await move(http)
            assert reply.status_code == 202
            assert (await settle(device, http, move_id))["status"] == "running"
            handle = model.handle
            async def reject(request, *, session_id):
                if request.verb == "reboot":
                    return ModelReply(Response("error", request.request_id, {"code": "BUSY"}))
                return await handle(request, session_id=session_id)
            monkeypatch.setattr(model, "handle", reject)
            boot = model.boot_id
            oid, reply = await reboot(http)
            assert reply.status_code == 202
            result = await settle(device, http, oid)
            assert result["status"] == "failed" and result["error"]["code"] == "BUSY"
            assert model.boot_id == boot
            assert (await settle(device, http, move_id))["status"] == "running"
            assert (await cancel(http, move_id)).status_code == 202
            assert (await settle(device, http, move_id))["status"] == "cancelled"
            assert wire_count(device, "reboot") == wire_count(device, "cancel") == 1
    asyncio.run(exercise())


def test_stop_pre_send_recheck_does_not_claim_cessation(tmp_path, monkeypatch):
    async def exercise():
        from synqaro_protocol.client import LocalFailure
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            await external_move(server)
            await device.acquire_group("status")
            original = device.client.request
            async def unavailable_at_recheck(verb, fields=None):
                active = device.operations.active
                if verb == "status" and active and active.operation.name == "stop_move" and not active.sent:
                    raise LocalFailure("UNUSABLE_STATUS")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", unavailable_at_recheck)
            oid, reply = await stop(http, model.boot_id)
            assert reply.status_code == 202
            result = await settle(device, http, oid)
            assert result["status"] == "failed" and not result["cessation_verified"]
            assert wire_count(device, "cancel") == 0
            monkeypatch.setattr(device.client, "request", original)
            await device.acquire_group("status")
            status = (await http.get("/state")).json()["status"]
            assert status["tracking"] == "untracked"
            assert status["general"]["value"]["activity"] == "moving"
            assert (await move(http))[1].status_code == 409
            next_id, reply = await stop(http, model.boot_id)
            assert reply.status_code == 202
            assert (await settle(device, http, next_id))["status"] == "succeeded"
    asyncio.run(exercise())


def test_reboot_admission_does_not_overtake_queued_tracked_cancel(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            oid, response = await move(http)
            assert response.status_code == 202
            assert (await settle(device, http, oid))["status"] == "running"
            original = device.operations._fresh_locked
            entered, gate = asyncio.Event(), asyncio.Event()
            first = True
            async def pause_admission():
                nonlocal first
                if first:
                    first = False
                    entered.set()
                    await gate.wait()
                return await original()
            monkeypatch.setattr(device.operations, "_fresh_locked", pause_admission)
            cancelling = asyncio.create_task(cancel(http, oid))
            await asyncio.wait_for(entered.wait(), 2)
            rebooting = asyncio.create_task(reboot(http))
            await until(lambda: device.operations.admitting)
            gate.set()
            assert (await cancelling).status_code == 202
            reboot_id, response = await rebooting
            assert response.status_code == 409
            assert (await http.get(f"/operations/{reboot_id}")).status_code == 404
            assert (await settle(device, http, oid))["status"] == "cancelled"
            assert wire_count(device, "cancel") == 1
            assert wire_count(device, "reboot") == 0
    asyncio.run(exercise())
