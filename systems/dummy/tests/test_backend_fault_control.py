"""Backend fault checks through the local simulator control and real TCP peers."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import socket
import tempfile

import pytest

from simquaro.control import ControlServer, control_request
from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken, parse_response
from synqaro_dummy.profiles.fictitious_backend import create_control_client
from test_backend_data_server import RunningBackend, eventually, receive, eof


@asynccontextmanager
async def fault_control(h):
    # Keep the Unix socket path short and owned by this test, never an installed instance.
    with tempfile.TemporaryDirectory(prefix="sqfault-") as directory:
        path = Path(directory) / "control.sock"
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(str(path))
        server = ControlServer(sock, h.model, h.model.faults,
                               run_token="test", hardware_server=h.control)
        try:
            await server.start()

            async def action(operation, **arguments):
                response = await control_request(path, operation, arguments)
                assert response["ok"], response
                return response["result"]

            yield action
        finally:
            await server.close()
            sock.close()


@asynccontextmanager
async def control_peer(h):
    reader, writer = await asyncio.open_connection(h.control.host, h.control.port)
    identifier = 0

    async def send(verb, fields=""):
        nonlocal identifier
        identifier += 1
        suffix = f": {fields}" if fields else ""
        writer.write(f"#{verb} <id={identifier}>{suffix}\n".encode())
        await writer.drain()
        return identifier

    async def reply():
        return parse_response(await asyncio.wait_for(reader.readline(), 2))

    async def exchange(verb, fields=""):
        expected = await send(verb, fields)
        response = await reply()
        assert response.request_id == expected
        return response

    try:
        yield reader, send, reply, exchange
    finally:
        writer.close()
        await writer.wait_closed()


async def schedule(action, name, **options):
    return (await action("fault.schedule", name=name, when="response_ready", **options))["rule_id"]


async def consumed(action, rule_id):
    snapshot = await action("fault.status")
    assert snapshot["rules"] == []
    assert rule_id in snapshot["last_event"]["rule_ids"]
    assert snapshot["last_event"]["event"] == "response_ready"
    return snapshot["last_event"]


def test_lost_set_reply_managed_recovery_does_not_replay():
    async def exercise():
        async with RunningBackend() as h, fault_control(h) as action:
            client = create_control_client(h.control.host, h.control.port,
                                           expected_hardware_id="backend-a")
            try:
                await client.connect()
                rule = await schedule(action, "drop_response")
                with pytest.raises(LocalFailure) as caught:
                    await client.request("set", {"name": "bandwidth", "value": NumericToken("600"), "unit": "MHz"})
                assert caught.value.code == "RESPONSE_TIMEOUT" and caught.value.uncertain
                evidence = await consumed(action, rule)
                assert evidence["command"] == "set" and evidence["target"] == "bandwidth"
                async with control_peer(h) as (_, _, _, observer):
                    observed = await observer("get", "name=bandwidth")
                    assert observed.fields["value"].text == "600"
                await eventually(lambda: client.writes_enabled)
                assert client.refreshed[("get", "bandwidth")].fields["value"].text == "600"
                assert len([e for e in client.evidence if e.kind == "tx" and e.verb == "set"]) == 1
            finally:
                await client.close()
    asyncio.run(exercise())


def test_run_disconnect_and_lost_cancel_keep_acquisition_owned_by_hardware():
    async def exercise():
        async with RunningBackend() as h, fault_control(h) as action:
            async with control_peer(h) as (reader, send, _, first), control_peer(h) as (_, send2, reply2, second):
                assert (await first("set", "name=integration_time, value=100, unit=ms")).verb == "ok"
                rule = await schedule(action, "disconnect")
                await send("run", "name=acquire_continuous")
                await eof(reader)
                event = await consumed(action, rule)
                assert event["command"] == "run" and event["target"] == "acquire_continuous"
                await h.clock.advance(0)
                await h.produce(1)
                status = await second("status", "name=acquire_continuous")
                assert status.fields["state"] == "running"
                assert status.fields["spectra_completed"].text == "1"
                data_reader, _, _ = await h.subscribe({"mode": "earliest"})
                assert (await receive(data_reader))[1]["sequence"] == 1
                rule = await schedule(action, "drop_response")
                lost = await send2("cancel", "name=acquire_continuous")
                # The next command is on the same connection. No reply for lost may appear.
                next_id = await send2("status", "name=acquire_continuous")
                response = await reply2()
                assert response.request_id == next_id and response.request_id != lost
                event = await consumed(action, rule)
                assert event["command"] == "cancel"
                await h.clock.advance(.02)
                terminal = await second("status", "name=acquire_continuous")
                assert terminal.fields["state"] == "cancelled"
                assert terminal.fields["acquisition_id"] == status.fields["acquisition_id"]
                assert terminal.fields["spectra_completed"].text == "1"
                assert (await second("get", "name=buffer_occupancy")).fields["value"].text == "1"
    asyncio.run(exercise())


def test_reboot_with_lost_acceptance_resets_boot_and_ring():
    async def exercise():
        async with RunningBackend() as h, fault_control(h) as action:
            await h.acquisition()
            await h.produce(1)
            async with control_peer(h) as (reader, send, _, exchange):
                assert (await exchange("cancel", "name=acquire_continuous")).verb == "accepted"
                await h.clock.advance(.02)
                old = (await exchange("status")).fields["boot_id"]
                data_reader, _, _ = await h.subscribe({"mode": "earliest"})
                assert (await receive(data_reader))[1]["sequence"] == 1
                rule = await schedule(action, "disconnect")
                await send("reboot")
                await eof(reader)
                await eof(data_reader)
                await eventually(lambda: h.control.listening and h.model.boot_id != old)
                event = await consumed(action, rule)
                assert event["command"] == "reboot"
                async with control_peer(h) as (_, _, _, fresh):
                    status = await fresh("status")
                    assert status.fields["boot_id"] != old and status.fields["activity"] == "idle"
                    assert (await fresh("status", "name=acquire_continuous")).fields["state"] == "unknown"
                    assert (await fresh("get", "name=buffer_occupancy")).fields["value"].text == "0"
                    assert (await fresh("get", "name=integration_time")).fields["value"].text == "1000"
    asyncio.run(exercise())


def test_delayed_control_reply_does_not_block_other_control_or_data():
    async def exercise():
        async with RunningBackend() as h, fault_control(h) as action:
            # New control sessions use the controllable clock for delivery delay.
            h.control.clock = h.clock
            await h.acquisition()
            data_reader, _, _ = await h.subscribe({"mode": "live"})
            async with control_peer(h) as (_, send, reply, _), control_peer(h) as (_, _, _, observer):
                rule = await schedule(action, "delay_response", parameters={"delay_ms": 1000})
                identifier = await send("status")
                pending = asyncio.create_task(reply())
                try:
                    await eventually(lambda: not h.model.faults.snapshot()["rules"])
                    event = await consumed(action, rule)
                    assert event["command"] == "status"
                    await h.produce(1)
                    assert (await receive(data_reader))[1]["sequence"] == 1
                    assert (await observer("get", "name=spectra_produced")).fields["value"].text == "1"
                    assert not pending.done()
                    await h.clock.advance(1)
                    assert (await pending).request_id == identifier
                finally:
                    if not pending.done():
                        pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)
    asyncio.run(exercise())


def test_persistent_configuration_fault_through_local_control():
    async def exercise():
        async with RunningBackend() as h, fault_control(h) as action:
            async with control_peer(h) as (_, _, _, exchange):
                await action("fault.activate", name="configuration_failure")
                snapshot = await action("fault.status")
                assert [f["name"] for f in snapshot["active"]] == ["configuration_failure"]
                reply = await exchange("set", "name=bandwidth, value=600, unit=MHz")
                assert reply.fields["code"] == "CONFIGURATION_FAILED"
                assert (await exchange("get", "name=bandwidth")).fields["value"].text == "500"
                assert "CONFIGURATION_FAILED" in (await exchange("status")).fields["fault_codes"]
                assert (await exchange("run", "name=acquire_single")).fields["code"] == "HARDWARE_FAULT"
                await action("fault.clear", name="configuration_failure")
                assert not (await action("fault.status"))["active"]
                assert (await exchange("set", "name=bandwidth, value=600, unit=MHz")).verb == "ok"
                assert (await exchange("status")).fields["health"] == "ok"
    asyncio.run(exercise())
