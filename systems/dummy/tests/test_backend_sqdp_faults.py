"""Public simulator fault scheduling and independent SQDP observations."""

import asyncio
import json
import struct

import pytest

from synqaro_dummy.hardware.fictitious_backend import data_client
from synqaro_dummy.hardware.fictitious_backend.data_client import DataSubscription
from synqaro_dummy.hardware.fictitious_backend.sqdp import SQDPError
from test_backend_data_server import RunningBackend, eventually, raw, receive
from test_backend_fault_control import control_peer, fault_control

EFFECTS = ("sqdp_disconnect", "sqdp_partial_frame", "sqdp_malformed_frame")
EVENTS = ("sqdp_subscribed_ready", "sqdp_data_ready")


async def schedule(action, effect, event):
    return (await action("fault.schedule", name=effect, when=event))["rule_id"]


async def consumed(action, rule, event, kind):
    snapshot = await action("fault.status")
    assert not snapshot["rules"] and not snapshot["active"]
    evidence = snapshot["last_event"]
    assert evidence["event"] == event and evidence["target"] == kind
    assert evidence["rule_ids"] == [rule]
    assert evidence["session_id"] and evidence["request_id"] is None


def assert_injected_wire(wire, effect, kind):
    if effect == "sqdp_disconnect":
        assert wire == b""
        return
    magic, version, actual, metadata, payload = struct.unpack(">4sHHII", wire[:16])
    assert (magic, version, actual) == (b"SQDP", 1, kind)
    assert 1 <= metadata <= 4096 and 0 <= payload <= 16384
    if effect == "sqdp_partial_frame":
        assert 16 < len(wire) < 16 + metadata + payload
    else:
        assert len(wire) == 16 + metadata + payload
        with pytest.raises(json.JSONDecodeError):
            json.loads(wire[16:16 + metadata])


@pytest.mark.parametrize("effect", EFFECTS)
@pytest.mark.parametrize("event", EVENTS)
def test_public_injection_wire_and_one_shot(effect, event):
    async def exercise():
        async with RunningBackend() as h, fault_control(h) as action:
            await h.acquisition()
            await h.produce(1)
            rule = await schedule(action, effect, event)
            async with control_peer(h) as (_, _, _, exchange):
                assert (await exchange("status")).fields["activity"] != "idle"
                reader, writer = await h.connect()
                writer.write(raw(1, {"mode": "earliest"}))
                if event == EVENTS[1]:
                    assert (await receive(reader))[0] == 2
                wire = await asyncio.wait_for(reader.read(), 2)
                assert_injected_wire(wire, effect, 2 if event == EVENTS[0] else 3)
                await consumed(action, rule, event, "subscribed" if event == EVENTS[0] else "spectrum")
                await eventually(lambda: h.server.data_clients == 0)
                healthy, _, hello = await h.subscribe({"mode": "earliest"})
                assert hello[1]["start_sequence"] == 1
                assert (await receive(healthy))[1]["sequence"] == 1
                await h.produce(1)
                assert (await receive(healthy))[1]["sequence"] == 2
                assert (await exchange("get", "name=buffer_occupancy")).fields["value"].text == "2"
    asyncio.run(exercise())


@pytest.mark.parametrize("effect", EFFECTS)
@pytest.mark.parametrize("event", EVENTS)
def test_public_injection_client_recovery_and_terminal_errors(monkeypatch, effect, event):
    monkeypatch.setattr(data_client, "RETRY_PAUSE", .01)

    async def exercise():
        async with RunningBackend() as h, fault_control(h) as action:
            await h.acquisition()
            await h.produce(1)
            subscription = DataSubscription("127.0.0.1", h.model.config.data_port,
                                            expected_hardware_id="backend-a",
                                            expected_boot_id=h.model.boot_id, mode="earliest")
            try:
                if event == EVENTS[1]:
                    assert (await subscription.receive()).sequence == 1
                    assert subscription.next_sequence == 2
                rule = await schedule(action, effect, event)
                if event == EVENTS[1]:
                    await h.produce(1)
                if effect == "sqdp_malformed_frame":
                    with pytest.raises(SQDPError) as caught:
                        await asyncio.wait_for(subscription.receive(), 2)
                    assert caught.value.code == "INVALID_METADATA" and subscription.closed
                    assert subscription.next_sequence == (None if event == EVENTS[0] else 2)
                else:
                    expected = 1 if event == EVENTS[0] else 2
                    received = await asyncio.wait_for(subscription.receive(), 2)
                    assert received.sequence == expected and subscription.next_sequence == expected + 1
                    assert subscription.initial_outcome_uncertain is (event == EVENTS[0])
                await consumed(action, rule, event, "subscribed" if event == EVENTS[0] else "spectrum")
            finally:
                subscription.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("effect", EFFECTS)
def test_one_data_subscriber_is_affected_and_other_continues(effect):
    async def exercise():
        async with RunningBackend() as h, fault_control(h) as action:
            await h.acquisition()
            first, _, _ = await h.subscribe({"mode": "live"})
            second, _, _ = await h.subscribe({"mode": "live"})
            rule = await schedule(action, effect, EVENTS[1])
            await h.produce(1)
            async def observe(reader):
                # Independently distinguish a complete valid frame from the
                # one failed connection; never assume the scheduling order.
                try:
                    message = await receive(reader)
                except (asyncio.IncompleteReadError, json.JSONDecodeError):
                    return None
                return message[1]["sequence"]
            observations = await asyncio.gather(observe(first), observe(second))
            assert sorted(observations, key=lambda item: item is None) == [1, None]
            await consumed(action, rule, EVENTS[1], "spectrum")
            survivor = first if observations[0] == 1 else second
            await h.produce(1)
            assert (await receive(survivor))[1]["sequence"] == 2
            assert h.model.next_sequence == 3
    asyncio.run(exercise())


def test_gap_injection_resumes_without_skipping_gap():
    async def exercise():
        async with RunningBackend() as h, fault_control(h) as action:
            await h.acquisition()
            await h.produce(103)
            rule = await schedule(action, "sqdp_partial_frame", EVENTS[1])
            subscription = DataSubscription("127.0.0.1", h.model.config.data_port,
                                            expected_hardware_id="backend-a", expected_boot_id=h.model.boot_id,
                                            mode="resume", sequence=1)
            try:
                gap = await asyncio.wait_for(subscription.receive(), 2)
                assert (gap.first_sequence, gap.last_sequence, subscription.next_sequence) == (1, 3, 4)
                assert (await subscription.receive()).sequence == 4
                await consumed(action, rule, EVENTS[1], "gap")
            finally:
                subscription.close()
    asyncio.run(exercise())


def test_cli_catalog_admission_and_real_worker():
    from pathlib import Path
    import sys
    import tempfile

    from simquaro.config import InstanceConfig, instance_record
    from simquaro.runtime import Runtime
    from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig
    from test_backend_runtime import reserve, cleanup, subscribe

    async def exercise():
        host = "127.0.0.1"
        with reserve(host) as control, reserve(host) as data:
            control_port, data_port = control.getsockname()[1], data.getsockname()[1]
        config = InstanceConfig("backend-a", "fictitious_backend", host, control_port,
                                BackendConfig(hardware_id="backend-a", data_port=data_port))
        # A short Unix socket path is required by the platform.
        with tempfile.TemporaryDirectory(prefix="sq-cli-data-") as directory:
            runtime = Runtime(Path(directory) / "run")
            result, writers = None, []
            script = (
                "import json,sys; from pathlib import Path; "
                "from synqaro.control_system import initialize_system; initialize_system(); "
                "from simquaro.config import instance_from_record; from simquaro.cli import main; "
                "config=instance_from_record(json.loads(sys.argv[1])); "
                "sys.exit(main(sys.argv[3:],inventory={config.name:config},runtime_root=Path(sys.argv[2])))"
            )

            async def cli(*args, expected=0):
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-c", script, json.dumps(instance_record(config)), str(runtime.root),
                    "--json", "fault", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                try:
                    stdout, stderr = await asyncio.wait_for(process.communicate(), 5)
                finally:
                    if process.returncode is None:
                        process.kill()
                        await process.wait()
                assert process.returncode == expected, (stdout, stderr)
                return json.loads(stdout)

            try:
                catalog = (await cli("list", config.name))["result"]["catalog"]
                definitions = {item["name"]: item for item in catalog}
                for effect in EFFECTS:
                    assert definitions[effect]["events"] == list(EVENTS)
                    assert not definitions[effect]["activation_allowed"]
                await cli("schedule", config.name, "sqdp_disconnect", "--when", "response_ready", expected=2)
                await cli("activate", config.name, "sqdp_disconnect", expected=2)
                result = await runtime.start(config)
                assert result.outcome["ok"], result.outcome
                scheduled = await cli("schedule", config.name, "sqdp_partial_frame", "--when", EVENTS[0])
                rule = scheduled["result"]["rule_id"]
                reader, writer = await asyncio.open_connection(host, data_port)
                writers.append(writer)
                writer.write(raw(1, {"mode": "earliest"}))
                assert_injected_wire(await asyncio.wait_for(reader.read(), 2), "sqdp_partial_frame", 2)
                state = (await cli("status", config.name))["result"]
                assert not state["rules"] and state["last_event"]["rule_ids"] == [rule]
                reader, hello = await subscribe(host, data_port, writers)
                assert hello["start_sequence"] == 1
                stopped = await runtime.stop(config.name)
                assert stopped["ok"], stopped
                assert await asyncio.wait_for(reader.read(), 2) == b""
                assert await asyncio.wait_for(result.child.wait(), 2) == 0
            finally:
                await cleanup(runtime, result, writers)
    asyncio.run(exercise())


def test_protocol_errors_and_capacity_rejections_do_not_consume_rules():
    async def exercise():
        async with RunningBackend() as h, fault_control(h) as action:
            rule = await schedule(action, "sqdp_disconnect", EVENTS[1])
            invalid, writer = await h.connect()
            writer.write(raw(1, {"mode": "invalid"}))
            assert (await receive(invalid))[1]["code"] == "INVALID_SUBSCRIPTION"
            await eventually(lambda: not h.server._clients)
            readers = []
            for _ in range(4):
                reader, _, reply = await h.subscribe({"mode": "live"})
                assert reply[0] == 2
                readers.append(reader)
            rejected, _ = await h.connect()
            assert (await receive(rejected))[1]["code"] == "MAX_DATA_CLIENTS"
            snapshot = await action("fault.status")
            assert snapshot["rules"][0]["rule_id"] == rule
            assert snapshot["rules"][0]["remaining"] == 1
            await action("fault.cancel", rule_id=rule)
            assert not (await action("fault.status"))["rules"]
            await h.acquisition()
            await h.produce(1)
            for reader in readers:
                assert (await receive(reader))[1]["sequence"] == 1
    asyncio.run(exercise())
