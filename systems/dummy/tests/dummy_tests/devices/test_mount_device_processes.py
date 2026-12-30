"""Real TCP, independent Device processes, and optional real NATS acceptance."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, closing
from datetime import datetime
import json
import shutil
import signal
import socket
import sys
from uuid import UUID, uuid4

import httpx
import pytest

from dummy_tests.devices.mount_test_support import entry, mount_hardware, position_requests, settings, store_for
from dummy_tests.devices.publication_test_support import until
from dummy_tests.devices.test_device_interface_conformance import CASES, MOUNT_CASE, representative_operation, wait_operation
from dummy_tests.devices.test_device_process_isolation import (
    foreground, foreground_cli, loopback_socket, process_environment, provision_peers,
)
from dummy_tests.devices.test_device_registry_processes import origin, published_value, real_nats_subscriber, wait_registered
from simquaro.config import InstanceConfig
from simquaro.configuration import InventoryEntry
from synqaro.registry.client import RegistryClient
from synqaro.registry.errors import DiscoveryError
from synqaro_dummy.devices.mount.config import ConfigurationStore, Timing
from synqaro_dummy.devices.mount.api import create_app
from synqaro_dummy.devices.mount.state import MountState
from synqaro_dummy.devices.publication import connect_nats
from synqaro_dummy.hardware.fictitious_mount.config import MountConfig


def broker_prerequisites():
    nats = pytest.importorskip("nats", reason="Install nats-py for actual broker verification")
    executable = shutil.which("nats-server")
    if not executable:
        pytest.skip("Install nats-server for actual broker verification")
    return nats, executable


@asynccontextmanager
async def real_mount(root, hardware, url, connect_allowed):
    store = store_for(root)
    with store.locked():
        timing = Timing(acquisition_period_ms=100, publication_period_ms=30,
                        cache_ttl_ms=30_000, stale_after_ms=30_000)
        store.initialize(settings(nats_url=url, position=timing, status=timing,
                                  health_publication_period_ms=60, operation_monitor_period_ms=100))
        async def connector(broker_url, disconnected):
            # Bound the reconnect ordering without replacing the NATS
            # transport: observers must subscribe before a new connection.
            await connect_allowed.wait()
            return await connect_nats(broker_url, disconnected)

        device = MountState(store, hardware, broker_connector=connector)
        device.publisher.RETRY_SECONDS = .5
        try:
            # Deliberately drive identical acquisition slots in both subscriber
            # conditions. The real publisher, broker, HTTP and TCP stay live.
            await device.acquire_group("status")
            await device.acquire_group("position")
            device.publisher.start()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                          base_url="http://test") as http:
                yield device, http
        finally:
            await device.close()


async def next_payload(sub):
    return json.loads((await sub.next_msg(timeout=8)).data)


async def matching(sub, predicate):
    async with asyncio.timeout(10):
        while True:
            payload = await next_payload(sub)
            if predicate(payload):
                return payload


def check_position(message, name, session, revision):
    assert (message["device_name"], message["category"], message["session_id"],
            message["schema_version"], message["configuration_revision"]) == (
                name, "mount", session, "2", revision)
    assert type(message["sequence"]) is int and message["sequence"] > 0
    assert message["published_at"].endswith("Z")
    datetime.fromisoformat(message["published_at"])
    message = message["data"]
    for key in ("acquired_at", "received_at"):
        assert message[key].endswith("Z")
        datetime.fromisoformat(message[key])
    assert message["quality"] == "valid"
    assert set(message["value"]) == {"azimuth", "elevation"}
    assert -180 <= message["value"]["azimuth"] <= 180
    assert 0 <= message["value"]["elevation"] <= 90


def test_mount_real_nats_fanout_and_no_read_amplification(tmp_path):
    nats, executable = broker_prerequisites()

    async def exercise():
        with loopback_socket() as reserved:
            port = reserved.getsockname()[1]
        url = f"nats://127.0.0.1:{port}"
        async with AsyncExitStack() as resources, mount_hardware() as (model, server):
            live = await resources.enter_async_context(AsyncExitStack())
            first = await live.enter_async_context(real_nats_subscriber(nats, executable, port))
            hardware = entry(server.port, model.config)
            subject = "state.mount.antenna-a.position"
            sub1 = await first.subscribe(subject)
            await first.flush(timeout=2)
            connect_allowed = asyncio.Event()
            connect_allowed.set()
            device, http = await resources.enter_async_context(real_mount(tmp_path, hardware, url, connect_allowed))
            session = device.session_id
            first_message = await matching(sub1, lambda m: m["data"]["quality"] == "valid")
            check_position(first_message, "antenna-a", session, 1)
            assert first_message["data"]["value"] == {"azimuth": 0, "elevation": 45}

            async def slots(subscriptions):
                initial_count = position_requests(device)
                last = None
                for _ in range(3):
                    await device.acquire_group("position")
                    observation = device.snapshot().position.model_dump(mode="json")
                    # Match the new physical observation, not just any old
                    # position publication queued before the acquisition.
                    messages = [await matching(sub, lambda m: m["data"]["received_at"] == observation["received_at"])
                                for sub in subscriptions]
                    assert all(m == messages[0] for m in messages)
                    for message in messages:
                        check_position(message, "antenna-a", session, 1)
                        assert message["data"] == observation
                    if last is not None:
                        assert messages[0]["sequence"] > last["sequence"]
                    last = messages[0]
                    # Publication and ordinary HTTP reads must not advance
                    # the control wire or assign a fresh observation time.
                    repeated = [await next_payload(sub) for sub in subscriptions]
                    assert all(m == repeated[0] for m in repeated)
                    assert repeated[0]["sequence"] == last["sequence"] + 1
                    assert repeated[0]["data"]["received_at"] == last["data"]["received_at"]
                    assert repeated[0]["data"]["acquired_at"] == last["data"]["acquired_at"]
                    assert (await http.get("/position")).json() == observation
                    assert (await http.get("/state")).json()["position"] == observation
                    last = repeated[0]
                assert position_requests(device) - initial_count == 3
                return last

            await slots([sub1])
            second = await nats.connect(url, allow_reconnect=False, connect_timeout=1)
            try:
                sub2 = await second.subscribe(subject)
                await second.flush(timeout=2)
                latest = await slots([sub1, sub2])
                before_fresh = position_requests(device)
                fresh = (await http.get("/position?fresh=true")).json()
                assert fresh["received_at"] != latest["data"]["received_at"]
                assert position_requests(device) == before_fresh + 1
                oid = str(uuid4())
                response = await http.post("/move", json={"operation_id": oid, "azimuth": 120, "elevation": 60})
                assert response.status_code == 202, response.text
                await until(lambda: model.snapshot()["reported"]["general"]["activity"] == "moving")
                latest = await slots([sub1, sub2])
                assert 0 < latest["data"]["value"]["azimuth"] < 120
                assert 45 < latest["data"]["value"]["elevation"] <= 60
                connect_allowed.clear()
                await live.aclose()  # Close the actual broker, not just a subscriber.
                await until(lambda: not device.publisher.connected, timeout=8)
                await device.acquire_group("status")
                assert (await http.get("/health")).json()["nats"]["status"] == "disconnected"
                assert (await http.get("/health")).json()["device"]["ready"]
                moving = (await http.get("/position?fresh=true")).json()
                assert moving["quality"] == "valid"
                assert 0 < moving["value"]["azimuth"] < 120
                assert 45 < moving["value"]["elevation"] <= 60
                cancelled = await http.post(f"/operations/{oid}/cancel")
                assert cancelled.status_code == 202, cancelled.text
                async with asyncio.timeout(5):
                    while not device.operations.get(UUID(oid)).cessation_verified:
                        await device.operations.poll()
                        await asyncio.sleep(.05)
                assert (await http.get(f"/operations/{oid}")).json()["status"] == "cancelled"
                changed = await http.patch("/configuration", json={
                    "configuration_revision": 1, "health_publication_period_ms": 200})
                assert changed.status_code == 200, changed.text
                final = (await http.get("/position?fresh=true")).json()
            finally:
                await asyncio.wait_for(second.close(), 5)

            # Subscribe before the publisher's next connection to check that
            # offline events are not replayed. Keep the original Device alive.
            restarted = await resources.enter_async_context(real_nats_subscriber(nats, executable, port))
            position = await restarted.subscribe(subject)
            operations = await restarted.subscribe("operations.mount.antenna-a")
            configs = await restarted.subscribe("configuration.mount.antenna-a")
            await restarted.flush(timeout=2)
            connect_allowed.set()
            recovered = await matching(position, lambda m: m["data"]["quality"] == "valid")
            check_position(recovered, "antenna-a", session, 2)
            assert recovered["sequence"] > latest["sequence"]
            assert recovered["data"]["value"] == final["value"]
            assert recovered["data"]["received_at"] == final["received_at"]
            # More than one periodic publication makes absence of replay
            # observable; a new operation then proves events are being sent.
            for _ in range(3):
                assert (await next_payload(position))["session_id"] == session
            assert operations.pending_msgs == configs.pending_msgs == 0
            online = str(uuid4())
            assert (await http.post("/move", json={"operation_id": online, **final["value"]})).status_code == 202
            async with asyncio.timeout(5):
                while not device.operations.get(UUID(online)).cessation_verified:
                    await device.operations.poll()
                    await asyncio.sleep(.05)
            seen = []
            async with asyncio.timeout(8):
                while True:
                    event = await next_payload(operations)
                    assert event["operation_id"] == online and event["session_id"] == session
                    seen.append(event["status"])
                    if event["status"] == "succeeded":
                        break
            assert seen[0] == "accepted" and seen[-1] == "succeeded"

    asyncio.run(exercise())


# Hardware in a separate OS process, using the actual simulator and control
# server. The test owns just this process and its private TCP listener; no
# dependency on the simulator supervisor's Unix socket or a user's inventory.
SIMULATOR = """
import asyncio
import signal
import sys
from simquaro.server import HardwareServer
from synqaro_dummy.hardware.fictitious_mount.config import MountConfig
from synqaro_dummy.hardware.fictitious_mount.model import FictitiousMountSimulator

async def run():
    model = FictitiousMountSimulator(MountConfig(hardware_id=sys.argv[2]))
    server = HardwareServer(model, "127.0.0.1", int(sys.argv[1]))
    stopped = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stopped.set)
    try:
        await model.start("127.0.0.1", int(sys.argv[1]))
        await server.start()
        print(model.boot_id, flush=True)
        await stopped.wait()
    finally:
        await server.close()
        await model.close()

asyncio.run(run())
"""


@asynccontextmanager
async def simulator(root, env, port, identity, label):
    with (root / f"{label}.stderr").open("wb") as stderr:
        worker = await asyncio.create_subprocess_exec(
            sys.executable, "-c", SIMULATOR, str(port), identity, env=env, cwd=root,
            stdout=asyncio.subprocess.PIPE, stderr=stderr)
        try:
            boot = (await asyncio.wait_for(worker.stdout.readline(), 10)).decode().strip()
            assert boot and worker.returncode is None, (root / f"{label}.stderr").read_text()
            yield worker, boot
        finally:
            if worker.returncode is None:
                worker.terminate()
                try:
                    await asyncio.wait_for(worker.wait(), 10)
                except TimeoutError:
                    worker.kill()
                    await worker.wait()
                    raise


async def http_until(running, path, predicate, timeout=12):
    process, http, stdout, stderr = running
    observed = None
    try:
        async with asyncio.timeout(timeout):
            while process.returncode is None:
                try:
                    response = await http.get(path)
                    if response.status_code == 200:
                        observed = response.json()
                        if predicate(observed):
                            return observed
                except httpx.TransportError:
                    pass
                await asyncio.sleep(.05)
    except TimeoutError:
        pass
    raise AssertionError(f"{path}: {observed!r}\n{stdout.read_text()[-2000:]}\n{stderr.read_text()[-2000:]}")


async def health(running, *, ready, broker):
    return await http_until(running, "/health", lambda h: (
        h["device"]["ready"] is ready and h["hardware"]["connected"] is ready
        and h["nats"]["status"] == broker))


async def status(running, predicate):
    return (await http_until(running, "/state", lambda state: predicate(state["status"])))["status"]


async def description(running, case, name):
    result = await http_until(running, "/description", lambda d: True)
    assert (result["name"], result["category"], result["hardware_model"]) == (name, case.category, case.model)
    UUID(result["session_id"])
    return result


def released(port):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen()


@asynccontextmanager
async def deployment(root, *, peers, real_broker):
    """Provision distinct logical IDs/targets/ports; no package defaults."""
    env = process_environment(root)
    cases = CASES if peers else (CASES[0],)
    names = ("receiver-peer", "backend-peer") if peers else ("receiver-peer",)
    mount_name, target, identity = "antenna-one", "mount-target", "mount-hardware-id"
    async with AsyncExitStack() as resources:
        reservations = [resources.enter_context(loopback_socket()) for _ in range(4)]
        broker_socket, registry_socket, control_socket, http_socket = reservations
        broker_port, registry_port, control_port, http_port = [s.getsockname()[1] for s in reservations]
        url = f"nats://127.0.0.1:{broker_port}"
        _, inventory, configs, ports, _ = await provision_peers(root, resources, cases, names, url)
        snapshot = inventory.load()
        inventory.save({**snapshot.entries, target: InventoryEntry(
            InstanceConfig(target, MOUNT_CASE.model, "127.0.0.1", control_port,
                           MountConfig(hardware_id=identity)), "simulator")}, expected_revision=snapshot.revision)
        config = root / f"{mount_name}.json"
        store = ConfigurationStore(config, mount_name)
        with store.locked():
            store.initialize(settings(name=mount_name, target=target, http_port=http_port, nats_url=url,
                                      status=Timing(acquisition_period_ms=100, publication_period_ms=100,
                                                    stale_after_ms=1500),
                                      operation_monitor_period_ms=100))
        declared = root / "declared.json"
        declared.write_text(json.dumps({"schema_version": 1, "devices": [
            {"name": name, "category": case.category, "hardware_model": case.model, "groups": []}
            for name, case in zip((*names, mount_name), (*cases, MOUNT_CASE), strict=True)]}))
        originals = {p: p.read_bytes() for p in (inventory.path, declared, config, *configs)}
        directory = resources.enter_context(closing(RegistryClient(origin(registry_port), timeout_ms=500)))

        async def launch_broker():
            stack = await resources.enter_async_context(AsyncExitStack())
            nats, executable = real_broker
            client = await stack.enter_async_context(real_nats_subscriber(nats, executable, broker_port))
            sub = await client.subscribe(f"state.mount.{mount_name}.position")
            await client.flush(timeout=2)
            return stack, sub

        async def launch_registry(label):
            return await resources.enter_async_context(foreground_cli(
                root, env, label, registry_port, "registry", "run", "--inventory", declared,
                "--port", registry_port, "--heartbeat-ms", 250, "--lease-ms", 4000,
                "--request-timeout-ms", 150, "--retry-max-ms", 500))

        async def launch_mount(label, *, registered):
            stack = await resources.enter_async_context(AsyncExitStack())
            options = ("--registry-url", origin(registry_port), "--advertise-url", origin(http_port)) if registered else ()
            running = await stack.enter_async_context(foreground(
                root, env, inventory.path, mount_name, config, http_port, label, *options))
            return stack, running

        async def launch_simulator(label):
            stack = await resources.enter_async_context(AsyncExitStack())
            process, boot = await stack.enter_async_context(simulator(root, env, control_port, identity, label))
            return stack, process, boot

        registry_socket.close()
        control_socket.close()
        http_socket.close()
        registry_server = await launch_registry("registry-initial")
        simulator_stack, simulator_process, boot = await launch_simulator("hardware-initial")
        peer_processes = [await resources.enter_async_context(foreground(
            root, env, inventory.path, name, path, port, "initial",
            "--registry-url", origin(registry_port), "--advertise-url", origin(port)))
            for name, path, port in zip(names, configs, ports)]
        if real_broker:
            broker_socket.close()
            broker_stack, sub = await launch_broker()
        else:
            broker_stack, sub = None, None
        broker_status = "connected" if real_broker else "disconnected"
        for member in peer_processes:
            await health(member, ready=True, broker=broker_status)
        await wait_registered(registry_server, names)
        sessions = [await description(member, case, name)
                    for member, case, name in zip(peer_processes, cases, names, strict=True)]
        yield {
            "cases": cases, "names": names, "mount_name": mount_name, "target": target,
            "config": config, "http_port": http_port, "directory": directory,
            "peer_processes": peer_processes, "sessions": sessions,
            "registry_server": registry_server, "simulator_stack": simulator_stack,
            "simulator_process": simulator_process, "boot": boot, "broker_status": broker_status,
            "broker_stack": broker_stack, "sub": sub, "launch_broker": launch_broker,
            "launch_registry": launch_registry, "launch_mount": launch_mount,
            "launch_simulator": launch_simulator,
        }
        assert {p: p.read_bytes() for p in originals} == originals
    assert {p: p.read_bytes() for p in originals} == originals
    for port in (http_port, control_port, *ports):
        released(port)


def test_mount_standalone_runner_does_not_allocate_registry_transport(tmp_path, monkeypatch):
    from synqaro_dummy.devices import discovery
    from synqaro_dummy.devices.mount import cli

    def forbidden(*args, **kwargs):
        pytest.fail("Standalone mount constructed a registry transport or worker")

    monkeypatch.setattr(discovery, "HttpTransport", forbidden)
    monkeypatch.setattr(discovery, "RegistrationWorker", forbidden)
    served = []

    def serve(app, **kwargs):
        # The independent-process test exercises the live HTTP listener.
        served.append(app.title)

    monkeypatch.setattr("uvicorn.run", serve)
    with loopback_socket() as reserved:
        store = store_for(tmp_path)
        with store.locked():
            store.initialize(settings())
            assert cli.run(store, entry(reserved.getsockname()[1])) == 0
    assert served == ["Fictitious mount Device"]


@pytest.mark.parametrize("with_broker", [False, True], ids=["broker-absent", "real-nats"])
def test_mount_registry_outage_is_not_hardware_or_broker_failure(tmp_path, with_broker):
    real_broker = broker_prerequisites() if with_broker else None

    async def exercise():
        async with deployment(tmp_path, peers=False, real_broker=real_broker) as d:
            peer = d["peer_processes"][0]
            name, directory, names = d["mount_name"], d["directory"], d["names"]
            registry = d["registry_server"]
            stack, mount = await d["launch_mount"]("standalone", registered=False)
            await health(mount, ready=True, broker=d["broker_status"])
            standalone = await description(mount, MOUNT_CASE, name)
            await representative_operation(mount[1], MOUNT_CASE, str(uuid4()), MOUNT_CASE.values[0])
            assert not directory.get(name).registered
            assert "registry_registered" not in mount[2].read_text()
            assert "registry_registration_failed" not in mount[2].read_text()
            await stack.aclose()
            released(d["http_port"])
            stack, mount = await d["launch_mount"]("registered", registered=True)
            await health(mount, ready=True, broker=d["broker_status"])
            desc = await description(mount, MOUNT_CASE, name)
            assert desc["session_id"] != standalone["session_id"]
            await wait_registered(registry, (*names, name))
            record = directory.resolve(name).record
            assert record.registration.session_id == desc["session_id"]
            assert record.registration.base_url == origin(d["http_port"])
            assert record.category == "mount" and record.hardware_model == "fictitious_mount"
            if with_broker:
                current = await matching(d["sub"], lambda m: m["session_id"] == desc["session_id"]
                                         and m["data"]["quality"] == "valid" and m["data"]["value"] == MOUNT_CASE.values[0])
                check_position(current, name, desc["session_id"], 1)
                sequence = current["sequence"]
            registry[0].terminate()
            await asyncio.wait_for(registry[0].wait(), 10)
            with pytest.raises(DiscoveryError) as lost:
                directory.list()
            assert lost.value.code == "TRANSPORT_FAILURE"
            await representative_operation(mount[1], MOUNT_CASE, str(uuid4()), MOUNT_CASE.values[1])
            await representative_operation(peer[1], CASES[0], str(uuid4()), CASES[0].values[0])
            await health(mount, ready=True, broker=d["broker_status"])
            assert d["simulator_process"].returncode is None
            if with_broker:
                sequence = await published_value(d["sub"], MOUNT_CASE, name, desc["session_id"],
                                                 MOUNT_CASE.values[1], after=sequence)
            async with asyncio.timeout(8):
                while "registry_registration_failed" not in mount[2].read_text():
                    await asyncio.sleep(.05)
            registry = await d["launch_registry"]("registry-restarted")
            await wait_registered(registry, (*names, name))
            assert directory.resolve(name).record.registration.session_id == desc["session_id"]
            assert directory.resolve(names[0]).record.registration.session_id == d["sessions"][0]["session_id"]
            if with_broker:
                await representative_operation(mount[1], MOUNT_CASE, str(uuid4()), MOUNT_CASE.values[2])
                await published_value(d["sub"], MOUNT_CASE, name, desc["session_id"],
                                      MOUNT_CASE.values[2], after=sequence)
            assert mount[2].read_text().count("registry_registered") >= 2
            await stack.aclose()
            assert not directory.get(name).registered
            assert directory.get(names[0]).registered
            assert d["simulator_process"].returncode is None
            await representative_operation(peer[1], CASES[0], str(uuid4()), CASES[0].values[1])
            released(d["http_port"])

    asyncio.run(exercise())


@pytest.mark.parametrize("with_broker", [False, True], ids=["broker-absent", "real-nats"])
def test_mount_independent_process_restart_and_shutdown(tmp_path, with_broker):
    real_broker = broker_prerequisites() if with_broker else None

    async def exercise():
        async with deployment(tmp_path, peers=True, real_broker=real_broker) as d:
            name, original_boot, directory = d["mount_name"], d["boot"], d["directory"]
            registry = d["registry_server"]

            async def assert_peers():
                for member, case, peer_name, identity in zip(
                        d["peer_processes"], d["cases"], d["names"], d["sessions"], strict=True):
                    assert (await description(member, case, peer_name)) == identity
                    await representative_operation(member[1], case, str(uuid4()), case.values[0])

            stack, mount = await d["launch_mount"]("initial", registered=False)
            await health(mount, ready=True, broker=d["broker_status"])
            first = await description(mount, MOUNT_CASE, name)
            oid = str(uuid4())
            response = await mount[1].post("/move", json={"operation_id": oid, "azimuth": 150, "elevation": 45})
            assert response.status_code == 202, response.text
            await status(mount, lambda s: s["tracking"] == "tracked" and s["operation_id"] == oid)
            with pytest.raises(ValueError, match="already in use"):
                with ConfigurationStore(d["config"], name).locked():
                    pass
            mount[0].kill()
            assert await asyncio.wait_for(mount[0].wait(), 10) == -signal.SIGKILL
            await stack.aclose()
            released(d["http_port"])
            assert d["simulator_process"].returncode is None
            await assert_peers()
            stack, mount = await d["launch_mount"]("replacement", registered=True)
            await health(mount, ready=True, broker=d["broker_status"])
            replacement = await description(mount, MOUNT_CASE, name)
            assert replacement["session_id"] != first["session_id"]
            untracked = await status(mount, lambda s: s["tracking"] == "untracked")
            assert untracked["general"]["value"]["boot_id"] == original_boot
            assert untracked["operation_id"] is None
            assert (await mount[1].get(f"/operations/{oid}")).status_code == 404
            stop_id = str(uuid4())
            stopped = await mount[1].post("/stop_move", json={"operation_id": stop_id, "boot_id": original_boot})
            assert stopped.status_code == 202, stopped.text
            assert (await wait_operation(mount[1], stop_id))["cessation_verified"]
            stationary = (await mount[1].get("/position?fresh=true")).json()
            assert 0 < stationary["value"]["azimuth"] < 150
            assert (await mount[1].get("/position?fresh=true")).json()["value"] == stationary["value"]
            await wait_registered(registry, (*d["names"], name))
            # Stop only the simulator process. The Device remains active
            # but must invalidate old observations before another boot.
            await d["simulator_stack"].aclose()
            await health(mount, ready=False, broker=d["broker_status"])
            assert (await mount[1].get("/state")).json()["position"]["quality"] != "valid"
            assert directory.resolve(name).record.registration.session_id == replacement["session_id"]
            await assert_peers()
            simulator_stack, hardware, boot = await d["launch_simulator"]("hardware-restarted")
            assert boot != original_boot
            await health(mount, ready=True, broker=d["broker_status"])
            current = await status(mount, lambda s: s["general"]["value"] is not None
                                   and s["general"]["value"]["boot_id"] == boot and s["tracking"] == "none")
            assert current["general"]["value"]["activity"] == "idle"
            initial = (await mount[1].get("/position?fresh=true")).json()
            assert initial["value"] == {"azimuth": 0, "elevation": 45}
            # Observe successive independently acquired positions after the
            # new boot; neither the old move nor explicit stop is replayed.
            for _ in range(3):
                state = await http_until(mount, "/state", lambda state: (
                    state["position"]["quality"] == "valid"
                    and state["position"]["received_at"] != initial["received_at"]))
                initial = state["position"]
                assert initial["value"] == {"azimuth": 0, "elevation": 45}
                assert state["status"]["tracking"] == "none"
                assert state["status"]["general"]["value"]["boot_id"] == boot
            assert (await description(mount, MOUNT_CASE, name)) == replacement


            await assert_peers()
            if with_broker:
                current = await matching(d["sub"], lambda m: m["session_id"] == replacement["session_id"]
                                         and m["data"]["quality"] == "valid" and m["data"]["value"] == {"azimuth": 0, "elevation": 45})
                check_position(current, name, replacement["session_id"], 1)
                sequence = current["sequence"]
                await d["broker_stack"].aclose()
                await health(mount, ready=True, broker="disconnected")
                await wait_registered(registry, (*d["names"], name))
                await assert_peers()
                await representative_operation(mount[1], MOUNT_CASE, str(uuid4()), MOUNT_CASE.values[0])
                _, sub = await d["launch_broker"]()
                await health(mount, ready=True, broker="connected")
                await published_value(sub, MOUNT_CASE, name, replacement["session_id"], MOUNT_CASE.values[0],
                                      after=sequence)
            registry[0].terminate()
            await asyncio.wait_for(registry[0].wait(), 10)
            await assert_peers()
            registry = await d["launch_registry"]("registry-restarted")
            await wait_registered(registry, (*d["names"], name))
            assert directory.resolve(name).record.registration.session_id == replacement["session_id"]
            assert hardware.returncode is None
            await stack.aclose()
            assert not directory.get(name).registered
            assert hardware.returncode is None
            await assert_peers()
            released(d["http_port"])
            with ConfigurationStore(d["config"], name).locked() as store:
                assert store.load().target == d["target"]
            await simulator_stack.aclose()

    asyncio.run(exercise())
