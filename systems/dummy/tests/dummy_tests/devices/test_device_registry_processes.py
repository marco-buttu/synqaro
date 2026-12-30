"""Single-host discovery acceptance using independent CLI processes and direct HTTP."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import shutil
import signal
from threading import Thread
import time
from uuid import uuid4

from fastapi.openapi.models import OpenAPI
import httpx
import pytest

from dummy_tests.devices.test_device_interface_conformance import CASES
from dummy_tests.devices.test_device_process_isolation import (
    foreground, foreground_cli, loopback_socket, process_environment, provision_peers, wait_health,
)
from synqaro.registry.client import RegistryClient
from synqaro.registry.errors import DiscoveryError, RegistryError
from synqaro.registry.leases import Advertisement, Owner
from synqaro_dummy.devices.backend.state import Health as BackendHealth
from synqaro_dummy.devices.receiver.state import Health as ReceiverHealth


def origin(port):
    return f"http://127.0.0.1:{port}"


@asynccontextmanager
async def real_nats_subscriber(nats, executable, port):
    """Own an isolated loopback broker and an ordinary Core NATS subscriber."""
    process = await asyncio.create_subprocess_exec(
        executable, "-a", "127.0.0.1", "-p", str(port),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    client = None
    try:
        async with asyncio.timeout(8):
            while process.returncode is None:
                try:
                    client = await nats.connect(f"nats://127.0.0.1:{port}",
                                                allow_reconnect=False, max_reconnect_attempts=1,
                                                reconnect_time_wait=.05, connect_timeout=.2)
                    break
                except Exception:
                    await asyncio.sleep(.05)
        assert client is not None and process.returncode is None, "Test broker did not start"
        yield client
    finally:
        try:
            if client is not None:
                await asyncio.wait_for(client.close(), timeout=5)
        finally:
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=5)
                except TimeoutError:
                    process.kill()
                    await process.wait()
                    raise AssertionError("Test broker did not stop promptly")


async def published_value(subscription, case, name, session, value, *, after=0):
    """Require a fresh, valid observation from the expected Device session."""
    async with asyncio.timeout(8):
        while True:
            payload = json.loads((await subscription.next_msg(timeout=5)).data)
            assert payload["device_name"] == name and payload["category"] == case.category
            assert payload["session_id"] == session
            assert type(payload["sequence"]) is int and payload["sequence"] > 0
            assert payload["schema_version"] == "2"
            observation = case.observation(payload["data"])
            if (payload["sequence"] > after and observation["quality"] == "valid"
                    and observation["value"] == value):
                return payload["sequence"]


async def direct_command(http, case, value):
    operation_id = str(uuid4())
    response = await http.put(f"/{case.operation}", json={"operation_id": operation_id, "value": value})
    response.raise_for_status()
    status = await http.get(f"/operations/{operation_id}")
    status.raise_for_status()
    assert status.json()["status"] == "succeeded"


async def verified_command(directory, name, case, value):
    """Ordinary caller exercising a single, independently selected model operation."""
    resolution = directory.resolve(name)
    record = resolution.record
    live = record.registration
    if (record.category, record.hardware_model) != (case.category, case.model):
        raise ValueError("Resolved Device does not match the selected model")
    expected = dict(name=record.name, category=record.category, hardware_model=record.hardware_model,
                    session_id=live.session_id, device_version=live.device_version,
                    api_version="1", openapi=live.openapi)

    def check_deadline():
        if not resolution.is_valid(directory.clock()):
            raise ValueError("Resolution expired before use")

    async with httpx.AsyncClient(base_url=live.base_url, timeout=2, trust_env=False,
                                 follow_redirects=False) as http:
        check_deadline()
        response = await http.get("/description")
        response.raise_for_status()
        if response.json() != expected:
            raise ValueError("Unexpected direct Device description")
        check_deadline()
        response = await http.get(live.openapi)
        response.raise_for_status()
        schema = response.json()
        OpenAPI.model_validate(schema)
        operation = schema.get("paths", {}).get(f"/{case.operation}", {}).get("put", {})
        if "200" not in operation.get("responses", {}):
            raise ValueError("Expected operation missing from OpenAPI")
        response = await http.get("/health")
        response.raise_for_status()
        health_model = {"receiver": ReceiverHealth, "backend": BackendHealth}[record.category]
        health = health_model.model_validate(response.json(), strict=True)
        assert health.device.ready and health.hardware.connected
        check_deadline()
        await direct_command(http, case, value)
    return live.session_id


@contextmanager
def http_stub(respond):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def handle_request(self):
            calls.append((self.command, self.path))
            status, body, headers = respond(self.command, self.path)
            payload = json.dumps(body).encode()
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        do_GET = do_PUT = do_POST = do_PATCH = do_DELETE = handle_request

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        try:
            yield origin(server.server_port), calls
        finally:
            server.shutdown()
            thread.join(timeout=2)
            assert not thread.is_alive()


@pytest.mark.parametrize("problem, error", [
    ("name", ValueError), ("session_id", ValueError), ("category", ValueError),
    ("hardware_model", ValueError), ("api_version", ValueError), ("openapi", ValueError),
    ("bad-description", ValueError), ("bad-schema", ValueError), ("directory-model", ValueError),
    ("expires-during-health", ValueError),
    ("redirect", httpx.HTTPStatusError), ("unregistered", DiscoveryError),
    ("expired", DiscoveryError), ("expires-during-description", ValueError),
    ("unreachable", httpx.ConnectError), ("health-unavailable", httpx.HTTPStatusError),
    ("command-response-lost", httpx.HTTPStatusError),
])
def test_caller_rejects_unverified_targets_and_never_replays(problem, error):
    receiver = CASES[0]
    name = "receiver-one"
    now = [10.0]
    description = dict(name=name, category="receiver", hardware_model="fictitious_receiver",
                       session_id=str(uuid4()), api_version="1", device_version="0.1.0",
                       openapi="/openapi.json")
    with (http_stub(lambda *_: (200, {}, {})) as (other, redirected),
          loopback_socket() as unreachable):

        def respond(method, path):
            if path == f"/devices/{name}":
                registration = {k: description[k] for k in
                                ("session_id", "api_version", "device_version", "openapi")}
                registration.update(base_url=endpoint, expires_in_ms=0 if problem == "expired" else 5000)
                if problem == "unreachable":
                    registration["base_url"] = origin(unreachable.getsockname()[1])
                active = problem != "unregistered"
                model = "other" if problem == "directory-model" else description["hardware_model"]
                return 200, dict(name=name, category="receiver", hardware_model=model,
                                 groups=[], registered=active,
                                 registration=registration if active else None), {}
            if path == "/description":
                if problem == "expires-during-description":
                    now[0] += 5
                if problem == "bad-description":
                    return 200, [], {}
                changes = {problem: "unexpected"} if problem in description else {}
                return 200, description | changes, {}
            if path == "/openapi.json":
                if problem == "redirect":
                    return 307, {}, {"Location": other + "/schema"}
                if problem == "bad-schema":
                    return 200, {}, {}
                put = {"responses": {"200": {"description": "Success"}}}
                return 200, {"openapi": "3.1.0", "info": {"title": "Receiver", "version": "1"},
                             "paths": {"/frequency": {"put": put}}}, {}
            if path == "/health":
                if problem == "expires-during-health":
                    now[0] += 5
                health = {"device": {"health": "healthy", "ready": True},
                          "hardware": {"health": "healthy", "connected": True},
                          "nats": {"status": "disconnected"}}
                return (503 if problem == "health-unavailable" else 200), health, {}
            if method == "PUT" and path == "/frequency":
                # A gateway timeout leaves the caller uncertain of the outcome.
                return 504, {}, {}
            return 404, {}, {}

        with (http_stub(respond) as (endpoint, calls),
              closing(RegistryClient(endpoint, clock=lambda: now[0])) as client):
            with pytest.raises(error) as caught:
                asyncio.run(verified_command(client, name, receiver, receiver.values[0]))
            if problem in ("unregistered", "expired"):
                assert caught.value.code == {"unregistered": "UNREGISTERED_DEVICE",
                                             "expired": "EXPIRED_REGISTRATION"}[problem]
            writes = [call for call in calls if call[0] != "GET"]
            assert writes == ([("PUT", "/frequency")] if problem == "command-response-lost" else [])
            if problem == "expires-during-description":
                assert ("GET", "/openapi.json") not in calls
            assert calls.count(("GET", f"/devices/{name}")) == 1
            assert redirected == []


async def wait_registered(server, names, *, first_response=False):
    """Wait for the exact live set; include registry diagnostics on timeout/exit."""
    process, http, stdout, stderr = server
    observed = None
    try:
        async with asyncio.timeout(15):
            while process.returncode is None:
                try:
                    response = await http.get("/devices")
                    response.raise_for_status()
                    observed = [r["name"] for r in response.json()["devices"] if r["registered"]]
                    if first_response:
                        assert observed == sorted(names), "Restart restored live registrations"
                    if observed == sorted(names):
                        return
                except httpx.TransportError:
                    pass
                await asyncio.sleep(.05)
    except TimeoutError:
        pass
    raise AssertionError(f"Expected registrations {names}, observed {observed}. "
                         f"{stdout.read_text()[-2000:]}\n{stderr.read_text()[-2000:]}")


def check_directory(directory, names, inactive):
    records = directory.list()
    assert [r.name for r in records] == sorted((*names, inactive))
    assert [r.name for r in records if r.registered] == sorted(names)
    assert directory.get(inactive).registration is None
    assert [(g.name, g.members) for g in directory.groups()] == [
        ("cold", (names[0], names[1])), ("science", tuple(sorted((names[0], names[2], inactive))))]
    assert [r.name for r in directory.list(category="receiver", hardware_model="fictitious_receiver",
                                           group="science", registered=True)] == [names[0]]
    assert [r.name for r in directory.list(group="science", registered=False)] == [inactive]


async def current_owner(directory, running, name):
    # Retry the identical advertisement only after independently observing the
    # worker's registration. This test holds the receipt outside of discovery.
    response = await running[1].get("/description")
    response.raise_for_status()
    live = directory.resolve(name).record.registration
    assert live.session_id == response.json()["session_id"]
    receipt = directory.register(Advertisement(**response.json(), base_url=live.base_url))
    return Owner(receipt.session_id, receipt.lease_id)


def reject_stale_owner(directory, name, owner):
    for mutation in (directory.renew, directory.release):
        with pytest.raises(RegistryError) as rejected:
            mutation(name, owner)
        assert rejected.value.code == "LEASE_CONFLICT"


def test_independent_processes_discover_recover_and_relocate(tmp_path):
    asyncio.run(exercise_processes(tmp_path))


def test_independent_processes_preserve_real_nats_during_registry_outage(tmp_path):
    nats = pytest.importorskip("nats", reason="Install nats-py for actual broker verification")
    executable = shutil.which("nats-server")
    if not executable:
        pytest.skip("Install nats-server for actual broker verification")
    asyncio.run(exercise_processes(tmp_path, real_broker=(nats, executable)))


async def exercise_processes(root, *, real_broker=None):
    receiver, backend = CASES
    cases = (receiver, receiver, backend)
    names = ("receiver-one", "receiver-two", "backend-one")
    inactive = "receiver-idle"
    groups = (["science", "cold"], ["cold"], ["science"], ["science"])
    declared = root / "declared.json"
    declared.write_text(json.dumps({"schema_version": 1, "devices": [
        dict(name=name, category=case.category, hardware_model=case.model, groups=members)
        for name, case, members in zip((*names, inactive), (*cases, receiver), groups, strict=True)]}))
    env = process_environment(root)
    async with AsyncExitStack() as resources:
        broker = resources.enter_context(loopback_socket())
        reserved = resources.enter_context(loopback_socket())
        moved = resources.enter_context(loopback_socket())
        moved_port = moved.getsockname()[1]
        registry_port = reserved.getsockname()[1]
        url = origin(registry_port)
        directory = resources.enter_context(closing(RegistryClient(url, timeout_ms=500)))
        hardware, inventory, configs, ports, _ = await provision_peers(
            root, resources, cases, names, f"nats://127.0.0.1:{broker.getsockname()[1]}")
        originals = {path: path.read_bytes() for path in (declared, inventory.path, *configs)}

        async def start_peer(i, suffix, port):
            return await resources.enter_async_context(foreground(
                root, env, inventory.path, names[i], configs[i], port, suffix,
                "--registry-url", url, "--advertise-url", origin(port)))

        async def start_registry(label):
            return await resources.enter_async_context(foreground_cli(
                root, env, label, registry_port, "registry", "run", "--inventory", declared,
                "--port", registry_port, "--heartbeat-ms", 250, "--lease-ms", 4000,
                "--request-timeout-ms", 150, "--retry-max-ms", 500))

        peers = [await start_peer(i, "initial", port) for i, port in enumerate(ports)]
        for peer, case in zip(peers, cases):
            await wait_health(peer, ready=True)
            await direct_command(peer[1], case, case.values[0])
        with pytest.raises(DiscoveryError) as absent:
            directory.list()
        assert absent.value.code == "TRANSPORT_FAILURE"

        reserved.close()
        server = await start_registry("initial-registry")
        await wait_registered(server, names)
        check_directory(directory, names, inactive)
        sessions = {}
        for i, (case, name) in enumerate(zip(cases, names)):
            record = directory.get(name)
            assert (record.category, record.hardware_model, record.groups) == (
                case.category, case.model, tuple(sorted(groups[i])))
            assert record.registration.base_url == origin(ports[i])
            sessions[name] = await verified_command(directory, name, case, case.values[1])
        assert len(set(sessions.values())) == 3
        first_owner = await current_owner(directory, peers[0], names[0])

        if real_broker is not None:
            # Keep the broker absent through initial Device startup, then
            # observe genuine state publication before losing only the registry.
            nats, executable = real_broker
            broker_port = broker.getsockname()[1]
            broker.close()
            broker_resources = await resources.enter_async_context(AsyncExitStack())
            subscriber = await broker_resources.enter_async_context(
                real_nats_subscriber(nats, executable, broker_port))
            subscriptions = [await subscriber.subscribe(
                f"state.{case.category}.{name}.{case.representative_group}")
                for case, name in zip(cases, names)]
            await subscriber.flush(timeout=2)
            sequences = [await published_value(sub, case, name, sessions[name], case.values[1])
                         for sub, case, name in zip(subscriptions, cases, names)]

        server[0].terminate()
        await asyncio.wait_for(server[0].wait(), timeout=10)
        with pytest.raises(DiscoveryError) as lost:
            directory.list()
        assert lost.value.code == "TRANSPORT_FAILURE"
        for peer, case in zip(peers, cases):
            await direct_command(peer[1], case, case.values[2])
        if real_broker is not None:
            # The command values were not published before this outage. A
            # matching later observation proves delivery while discovery fails.
            sequences = [await published_value(sub, case, name, sessions[name], case.values[2], after=seq)
                         for sub, case, name, seq in zip(subscriptions, cases, names, sequences)]
            with pytest.raises(DiscoveryError) as still_lost:
                directory.list()
            assert still_lost.value.code == "TRANSPORT_FAILURE"

        # Pause the three Device processes only for the empty-directory observation.
        # This eliminates the race between HTTP startup and automatic renewal.
        paused = []
        try:
            for peer in peers:
                peer[0].send_signal(signal.SIGSTOP)
                paused.append(peer[0])
            server = await start_registry("restarted-registry")
            await wait_registered(server, (), first_response=True)
            assert [r.name for r in directory.list(registered=False)] == sorted((*names, inactive))
        finally:
            for process in paused:
                process.send_signal(signal.SIGCONT)
        await wait_registered(server, names)
        assert {n: directory.get(n).registration.session_id for n in names} == sessions
        owner = await current_owner(directory, peers[0], names[0])
        assert owner.lease_id != first_owner.lease_id
        reject_stale_owner(directory, names[0], first_owner)

        if real_broker is not None:
            # Recovery must not change the Device sessions or reset publication
            # sequences. Deliver one more distinct value after re-registration.
            for case, name, sub, seq in zip(cases, names, subscriptions, sequences):
                assert await verified_command(directory, name, case, case.values[1]) == sessions[name]
                await published_value(sub, case, name, sessions[name], case.values[1], after=seq)
            # Also exercise a real broker loss while the registry stays live.
            await broker_resources.aclose()
            for peer in peers:
                await wait_health(peer, ready=True)
            check_directory(directory, names, inactive)

        # Losing hardware changes only that Device's direct health. Observe
        # it registered beyond its previous lease to prove renewal continues.
        await hardware[1].aclose()
        await wait_health(peers[1], ready=False)
        remaining_ms = directory.get(names[1]).registration.expires_in_ms
        # The registry rounds remaining time down to whole milliseconds.
        expiry = time.monotonic() + (remaining_ms + 1) / 1000
        for i in (0, 2):
            assert await verified_command(directory, names[i], cases[i], cases[i].values[0]) == sessions[names[i]]
        while time.monotonic() <= expiry:
            assert directory.resolve(names[1]).record.registration.session_id == sessions[names[1]]
            await asyncio.sleep(.05)
        assert directory.resolve(names[1]).record.registration.session_id == sessions[names[1]]

        # Normal exit removes its own record before the observed lease expires.
        start = time.monotonic()
        live = directory.get(names[1]).registration
        peers[1][0].terminate()
        await asyncio.wait_for(peers[1][0].wait(), timeout=10)
        assert directory.get(names[1]).registration is None
        assert time.monotonic() - start < live.expires_in_ms / 1000

        peers[0][0].kill()
        assert await asyncio.wait_for(peers[0][0].wait(), timeout=10) == -signal.SIGKILL
        assert directory.get(names[0]).registered
        await wait_registered(server, [names[2]])
        assert directory.get(names[0]).registration is None
        with pytest.raises(DiscoveryError) as expired:
            directory.resolve(names[0])
        assert expired.value.code == "UNREGISTERED_DEVICE"
        assert await verified_command(directory, names[2], backend, backend.values[1]) == sessions[names[2]]

        assert {p: p.read_bytes() for p in originals} == originals
        # The test operator changes only the stopped receiver's listener.
        with receiver.config.ConfigurationStore(configs[0], names[0]).locked() as store:
            store.load()
            store.update(store.revision, lambda settings: settings.model_dump() | {"http_port": moved_port})
        originals[configs[0]] = configs[0].read_bytes()
        moved.close()
        replacement = await start_peer(0, "relocated", moved_port)
        await wait_health(replacement, ready=True)
        await wait_registered(server, (names[0], names[2]))
        assert directory.get(names[0]).registration.base_url == origin(moved_port)
        assert all(r.registration.base_url != origin(ports[0]) for r in directory.list(registered=True))
        reject_stale_owner(directory, names[0], owner)
        assert await verified_command(directory, names[0], receiver, receiver.values[1]) not in sessions.values()
        assert await verified_command(directory, names[2], backend, backend.values[2]) == sessions[names[2]]
    assert {p: p.read_bytes() for p in originals} == originals
    # Check the actual foreground process logs, not only response schemas or
    # object representations, for both the original and recovered lease token.
    for path in (*root.glob("*.jsonl"), *root.glob("*.stderr")):
        content = path.read_bytes()
        assert first_owner.lease_id.encode() not in content, path.name
        assert owner.lease_id.encode() not in content, path.name
