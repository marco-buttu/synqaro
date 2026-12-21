"""Exercise mount operation admission and evidence over real TCP and HTTP."""

import asyncio
from uuid import uuid4

import pytest

from test_mount_simulator import ManualClock

from .mount_test_support import entry, mount_hardware, running_device
from .publication_test_support import until


def wire_count(device, verb):
    return sum(e.kind == "tx" and e.verb == verb for e in device.client.evidence)


async def move(http, azimuth=20, elevation=55, oid=None):
    oid = str(oid or uuid4())
    response = await http.post("/move", json={"operation_id": oid, "azimuth": azimuth, "elevation": elevation})
    return oid, response


async def operation(http, oid):
    response = await http.get(f"/operations/{oid}")
    assert response.status_code == 200
    return response.json()


async def cancel(http, oid):
    return await http.post(f"/operations/{oid}/cancel")


async def settle(device, http, oid):
    await until(lambda: not device.operations.tasks, timeout=10)
    await device.operations.poll()
    return await operation(http, oid)


def test_original_move_json_validation(tmp_path):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            await device.acquire_group("status")
            oid = str(uuid4())
            fields = f'"operation_id":"{oid}",'
            malformed = [
                fields + f'"azimuth":{a},"elevation":{e}'
                for a, e in [("180.00000000000000001", "0"), ("0.00100000000000000001", "0"),
                             ("0", "-0.001"), ("0", "90.001"), ("NaN", "0"), ("0", "Infinity"),
                             ('"1"', "0"), ("true", "0"), ("0", "false"), ("1e-1000", "0")]
            ] + [fields + extra for extra in (
                '"azimuth":0,"azimuth":1,"elevation":0', '"azimuth":0',
                '"azimuth":0,"elevation":0,"speed":1',
                '"azimuth":0,"elevation":0,"operation_id":"' + oid + '"',
            )] + ['"operation_id":"invalid","azimuth":0,"elevation":0']
            for content in malformed:
                response = await http.post("/move", content="{" + content + "}",
                                           headers={"Content-Type": "application/json"})
                assert response.status_code == 422, (content, response.text)
                assert response.json()["error"]["code"] == "INVALID_REQUEST"
            assert wire_count(device, "run") == 0
            assert (await http.get(f"/operations/{oid}")).status_code == 404
            for az, el in [("-180", "0"), ("180", "90"), ("20.125", "55.340"), ("20.125", "55.340")]:
                oid = str(uuid4())
                response = await http.post("/move", content=f'{{"operation_id":"{oid}","azimuth":{az},"elevation":{el}}}',
                                           headers={"Content-Type": "application/json"})
                assert response.status_code == 202, response.text
                assert response.json()["status"] == "accepted"
                await settle(device, http, oid)
                await clock.advance(37)
                result = await settle(device, http, oid)
                assert result["status"] == "succeeded" and result["cessation_verified"]
                assert result["result"]["state"] == "succeeded"
                pos = (await http.get("/position?fresh=true")).json()
                assert pos["value"] == {"azimuth": float(az), "elevation": float(el)}
            assert wire_count(device, "run") == 4
    asyncio.run(exercise())


def test_move_admission_is_atomic(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            await device.acquire_group("status")
            original = device.client.request
            entered, release = asyncio.Event(), asyncio.Event()

            async def gated(verb, fields=None):
                if verb == "run":
                    entered.set()
                    await release.wait()
                return await original(verb, fields)

            monkeypatch.setattr(device.client, "request", gated)
            oid = str(uuid4())
            replies = await asyncio.gather(move(http, oid=oid), move(http, oid=oid))
            assert sorted(r.status_code for _, r in replies) == [202, 409]
            await asyncio.wait_for(entered.wait(), 2)
            _, duplicate = await move(http, oid=oid)
            assert duplicate.json()["error"]["code"] == "DUPLICATE_OPERATION_ID"
            other, busy = await move(http)
            assert busy.status_code == 409 and busy.json()["error"]["code"] == "BUSY"
            assert (await http.get(f"/operations/{other}")).status_code == 404
            release.set()
            assert (await settle(device, http, oid))["status"] == "running"
            status = (await http.get("/state")).json()["status"]
            assert (status["tracking"], status["operation_id"]) == ("tracked", oid)
            assert wire_count(device, "run") == 1
            model.faults.activate("movement_failure")
            await clock.advance(.1)
            result = await settle(device, http, oid)
            assert result["status"] == "failed" and result["error"]["code"] == "MOVE_FAILED"
            _, rejected = await move(http)
            assert rejected.status_code == 409 and rejected.json()["error"]["code"] == "HARDWARE_FAULT"
            model.faults.clear("movement_failure")
            model.faults.activate("position_read_failure")
            model.faults.activate("clock_untrusted")
            async def reject_on_hardware(verb, fields=None):
                if verb == "run":
                    model.faults.activate("movement_failure")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", reject_on_hardware)
            next_id, reply = await move(http)
            assert reply.status_code == 202
            failed = await settle(device, http, next_id)
            assert failed["status"] == "failed" and failed["error"]["code"] == "HARDWARE_FAULT"
            assert failed["cessation_verified"]
    asyncio.run(exercise())


def test_named_evidence_not_rounded_position(tmp_path):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            model.faults.activate("completion_unconfirmed")
            oid, reply = await move(http, 10, 55)
            assert reply.status_code == 202
            await settle(device, http, oid)
            await clock.advance(2)
            position = (await http.get("/position?fresh=true")).json()
            assert position["value"] == {"azimuth": 10, "elevation": 55}
            assert (await settle(device, http, oid))["status"] == "running"
            await clock.advance(40)
            failed = await settle(device, http, oid)
            assert failed["status"] == "failed" and failed["error"]["code"] == "MOVE_TIMEOUT"
            assert (await http.get("/state")).json()["status"]["general"]["value"]["fault_codes"] == []
            model.faults.clear("completion_unconfirmed")
            model.faults.activate("position_read_failure")
            next_id, response = await move(http, 20, 55)
            assert response.status_code == 202
            await settle(device, http, next_id)
            await clock.advance(2)
            assert (await settle(device, http, next_id))["status"] == "succeeded"
            assert (await http.get("/position?fresh=true")).json()["quality"] == "unavailable"
    asyncio.run(exercise())


def test_tracked_cancel_is_idempotent_and_completion_race(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            oid, reply = await move(http)
            assert reply.status_code == 202
            assert (await settle(device, http, oid))["cancellable"]
            await clock.advance(.35)
            original = device.client.request
            gate, entered = asyncio.Event(), asyncio.Event()
            async def pause_cancel(verb, fields=None):
                if verb == "cancel":
                    entered.set()
                    await gate.wait()
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", pause_cancel)
            first = asyncio.create_task(cancel(http, oid))
            await asyncio.wait_for(entered.wait(), 2)
            second = await asyncio.wait_for(cancel(http, oid), 2)
            assert second.status_code == 202
            gate.set()
            assert (await first).status_code == 202
            result = await settle(device, http, oid)
            assert result["status"] == "cancelled" and result["result"]["state"] == "cancelled"
            assert (await cancel(http, oid)).status_code == 200
            assert wire_count(device, "cancel") == 1
            stopped = (await http.get("/position?fresh=true")).json()["value"]
            assert stopped == {"azimuth": 3.5, "elevation": 48.5}
            await clock.advance(10)
            assert (await http.get("/position?fresh=true")).json()["value"] == stopped
            assert (await cancel(http, uuid4())).status_code == 404
            for expected in ("succeeded", "failed"):
                next_id, response = await move(http, 0, 45)
                assert response.status_code == 202
                await settle(device, http, next_id)
                gate.clear()
                entered.clear()
                pending = asyncio.create_task(cancel(http, next_id))
                await asyncio.wait_for(entered.wait(), 2)
                if expected == "failed":
                    model.faults.activate("movement_failure")
                await clock.advance(2)
                gate.set()
                assert (await pending).status_code == 202
                assert (await settle(device, http, next_id))["status"] == expected
                assert (await cancel(http, next_id)).status_code == 409
                model.faults.clear("movement_failure")
                # Force the next attempt to have a nonzero distance.
                if expected == "succeeded":
                    other, response = await move(http, 20, 55)
                    assert response.status_code == 202
                    await settle(device, http, other)
                    await clock.advance(3)
                    await settle(device, http, other)
            assert wire_count(device, "cancel") == 3
    asyncio.run(exercise())


@pytest.mark.parametrize("fault", ["drop_response", "malformed_response"])
def test_lost_move_reply_and_same_target_history(tmp_path, monkeypatch, fault):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            model.faults.activate("clock_untrusted")
            previous, reply = await move(http, 0, 45)
            assert reply.status_code == 202
            assert (await settle(device, http, previous))["status"] == "succeeded"
            original = device.client.request
            async def lose_reply(verb, fields=None):
                if verb == "run":
                    model.faults.schedule(fault, when="response_ready")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", lose_reply)
            oid, reply = await move(http, 0, 45)
            assert reply.status_code == 202
            await until(lambda: not device.operations.tasks, timeout=10)
            await until(lambda: device.client.writes_enabled, timeout=10)
            result = await settle(device, http, oid)
            assert result["status"] == "unknown" and result["cessation_verified"]
            assert result["uncertainty"] is not None and result["result"] is None
            assert wire_count(device, "run") == 2
    asyncio.run(exercise())


def test_lost_cancel_response(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            oid, reply = await move(http)
            assert reply.status_code == 202
            await settle(device, http, oid)
            original = device.client.request
            async def lose_reply(verb, fields=None):
                if verb == "cancel":
                    model.faults.schedule("drop_response", when="response_ready")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", lose_reply)
            assert (await cancel(http, oid)).status_code == 202
            await until(lambda: not device.operations.tasks, timeout=10)
            await until(lambda: device.client.writes_enabled, timeout=10)
            result = await settle(device, http, oid)
            assert result["status"] == "cancelled" and result["uncertainty"] is not None
            assert wire_count(device, "cancel") == 1
    asyncio.run(exercise())


def test_operation_retention_and_admitted_shutdown(tmp_path):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config), operation_retention_count=1
        ) as (device, http, _):
            assert device.store.settings.operation_retention_seconds == 86400
            old, reply = await move(http, 0, 45)
            assert reply.status_code == 202
            assert (await settle(device, http, old))["status"] == "succeeded"
            newer, reply = await move(http, 0, 45)
            assert reply.status_code == 202
            assert (await settle(device, http, newer))["status"] == "succeeded"
            assert (await http.get(f"/operations/{old}")).status_code == 404
            _, duplicate = await move(http, oid=newer)
            assert duplicate.json()["error"]["code"] == "DUPLICATE_OPERATION_ID"
            active, reply = await move(http, 30, 60)
            assert reply.status_code == 202
            assert (await settle(device, http, active))["status"] == "running"
            client = device.client
            await device.close()
            assert not [e for e in client.evidence if e.kind == "tx" and e.verb in ("cancel", "reboot")]
    asyncio.run(exercise())


def test_unattributed_active_history_blocks_work_and_retention(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config), operation_retention_count=1
        ) as (device, http, _):
            model.faults.activate("clock_untrusted")
            previous, reply = await move(http, 0, 45)
            assert reply.status_code == 202
            assert (await settle(device, http, previous))["status"] == "succeeded"
            original = device.client.request
            async def lose_reply(verb, fields=None):
                if verb == "run":
                    model.faults.schedule("malformed_response", when="response_ready")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", lose_reply)
            oid, reply = await move(http, 20, 55)
            assert reply.status_code == 202
            await until(lambda: not device.operations.tasks and device.client.writes_enabled, timeout=10)
            result = await settle(device, http, oid)
            assert result["status"] == "unknown" and not result["cessation_verified"]
            state = (await http.get("/state")).json()["status"]
            assert state["tracking"] == "untracked" and state["operation_id"] is None
            assert state["move"]["value"]["state"] == "running"
            assert (await cancel(http, oid)).status_code == 409
            other, rejected = await move(http)
            assert rejected.status_code == 409
            assert (await http.get(f"/operations/{other}")).status_code == 404
            assert (await operation(http, previous))["status"] == "succeeded"
            assert (await operation(http, oid))["status"] == "unknown"
            await clock.advance(3)
            result = await settle(device, http, oid)
            assert result["status"] == "unknown" and result["cessation_verified"]
            assert (await http.get(f"/operations/{previous}")).status_code == 404
            assert wire_count(device, "run") == 2 and wire_count(device, "cancel") == 0
    asyncio.run(exercise())


def test_acknowledged_move_reconnect_and_hardware_restart(tmp_path):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            oid, reply = await move(http)
            assert reply.status_code == 202
            assert (await settle(device, http, oid))["status"] == "running"
            boot = model.boot_id
            descriptor = device.client.descriptor
            # Close only TCP sessions, leaving the actual firmware boot and motion intact.
            await asyncio.gather(*(session.close() for session in server.sessions))
            await until(lambda: not device.client.ready, timeout=2)
            assert not (await operation(http, oid))["cancellable"]
            await device.operations.poll()
            assert (await operation(http, oid))["status"] == "unknown"
            await until(lambda: device.client.ready and device.client.writes_enabled
                        and device.client.descriptor is not descriptor, timeout=10)
            await clock.advance(3)
            result = await settle(device, http, oid)
            assert result["status"] == "succeeded" and result["boot_id"] == boot
            assert result["uncertainty"] is not None
            assert wire_count(device, "run") == 1
            other, reply = await move(http, 40, 65)
            assert reply.status_code == 202
            await settle(device, http, other)
            await server.reboot()
            await until(lambda: device.client.ready and device.client.writes_enabled, timeout=10)
            result = await settle(device, http, other)
            assert result["status"] == "unknown" and result["cessation_verified"]
            assert result["boot_id"] == boot and model.boot_id != boot
            assert result["result"] is None
            assert wire_count(device, "run") == 2 and wire_count(device, "reboot") == 0
            fresh, reply = await move(http, 0, 45)
            assert reply.status_code == 202
            await settle(device, http, fresh)
            await clock.advance(4)
            assert (await settle(device, http, fresh))["status"] == "succeeded"
    asyncio.run(exercise())


def test_http_cancellation_after_admission_keeps_worker(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            oid = str(uuid4())
            admitted, release = asyncio.Event(), asyncio.Event()
            original = device.operations.start_move
            async def hold_http_response(*args):
                result = await original(*args)
                admitted.set()
                await release.wait()
                return result
            monkeypatch.setattr(device.operations, "start_move", hold_http_response)
            pending = asyncio.create_task(move(http, oid=oid))
            await asyncio.wait_for(admitted.wait(), 2)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            assert (await settle(device, http, oid))["status"] == "running"
            await clock.advance(3)
            assert (await settle(device, http, oid))["status"] == "succeeded"
            assert wire_count(device, "run") == 1 and wire_count(device, "cancel") == 0
    asyncio.run(exercise())


def test_operation_monitor_publication_and_schema(tmp_path):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config), passive=False, operation_monitor_period_ms=50
        ) as (device, http, broker):
            await until(lambda: device.client is not None and device.client.writes_enabled and
                        device.publisher.connected)
            schema = (await http.get("/openapi.json")).json()
            for model_name in ("MoveRequest", "MoveParameters"):
                properties = schema["components"]["schemas"][model_name]["properties"]
                for axis, low, high in (("azimuth", -180, 180), ("elevation", 0, 90)):
                    assert properties[axis]["type"] == "number"
                    assert properties[axis]["minimum"] == low and properties[axis]["maximum"] == high
                    assert properties[axis]["multipleOf"] == .001 and properties[axis]["x-unit"] == "deg"
            oid, response = await move(http)
            assert response.status_code == 202
            subject = "operations.mount.antenna-a"
            messages = lambda: broker.connections[0].on(subject)
            await until(lambda: any(m["status"] == "running" for m in messages()))
            await clock.advance(3)
            await until(lambda: any(m["status"] == "succeeded" for m in messages()))
            assert [m["status"] for m in messages()] == ["accepted", "running", "succeeded"]
            assert all(m["operation_id"] == oid and m["session_id"] == device.session_id for m in messages())
            assert all(m["correlation_id"] == response.headers["X-Correlation-ID"] for m in messages())
            assert [m["sequence"] for m in messages()] == [1, 2, 3]
    asyncio.run(exercise())


def test_retention_age_is_monotonic_and_never_removes_unresolved_work(tmp_path, monkeypatch):
    async def exercise():
        hardware_clock, device_clock = ManualClock(), ManualClock()
        async with mount_hardware(clock=hardware_clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config), clock=device_clock, operation_retention_seconds=1
        ) as (device, http, _):
            assert device.store.settings.operation_retention_count == 1000
            model.faults.activate("clock_untrusted")
            previous, reply = await move(http, 0, 45)
            assert reply.status_code == 202
            assert (await settle(device, http, previous))["status"] == "succeeded"
            original = device.client.request
            async def lose_reply(verb, fields=None):
                if verb == "run":
                    model.faults.schedule("malformed_response", when="response_ready")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", lose_reply)
            oid, reply = await move(http, 20, 55)
            assert reply.status_code == 202
            await until(lambda: not device.operations.tasks and device.client.writes_enabled, timeout=10)
            assert not (await settle(device, http, oid))["cessation_verified"]
            device_clock.utc_offset += 86400
            assert (await operation(http, previous))["status"] == "succeeded"
            await device_clock.advance(2)
            assert (await http.get(f"/operations/{previous}")).status_code == 404
            assert not (await operation(http, oid))["cessation_verified"]
            await hardware_clock.advance(3)
            assert (await settle(device, http, oid))["cessation_verified"]
            await device_clock.advance(1)
            assert (await http.get(f"/operations/{oid}")).status_code == 404
    asyncio.run(exercise())


def test_lost_acceptance_distinct_same_boot_history(tmp_path, monkeypatch):
    async def exercise():
        clock = ManualClock()
        async with mount_hardware(clock=clock) as (model, server), running_device(
            tmp_path, entry(server.port, model.config)
        ) as (device, http, _):
            previous, reply = await move(http, 0, 45)
            assert reply.status_code == 202
            first = await settle(device, http, previous)
            assert first["status"] == "succeeded"
            await clock.advance(1)
            original = device.client.request
            async def lose_reply(verb, fields=None):
                if verb == "run":
                    model.faults.schedule("malformed_response", when="response_ready")
                return await original(verb, fields)
            monkeypatch.setattr(device.client, "request", lose_reply)
            oid, reply = await move(http, 20, 55)
            assert reply.status_code == 202
            await until(lambda: not device.operations.tasks and device.client.writes_enabled, timeout=10)
            tracked = await settle(device, http, oid)
            assert tracked["status"] == "running" and tracked["cancellable"]
            assert tracked["uncertainty"] is not None
            assert tracked["move"]["started_at"] != first["move"]["started_at"]
            await clock.advance(3)
            result = await settle(device, http, oid)
            assert result["status"] == "succeeded" and result["uncertainty"] is not None
            assert wire_count(device, "run") == 2
    asyncio.run(exercise())
