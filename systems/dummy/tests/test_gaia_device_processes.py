"""Foreground acceptance of independent default-protocol and Gaia Devices."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, closing
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import re
import shutil
import signal
import socket
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from uuid import UUID, uuid4

import httpx

from gaia_device_test_support import requests
from gaia_test_support import UdpPeer, UdpRoute
from synqaro_dummy.devices.gaia_receiver.config import ConfigurationStore
from test_gaia_device_publication import (
    ENVELOPE, eventually, gaia_command, get_json, origin, port_reservation,
    process, provision, registry_command,
)


GAIA = "gaia-a"
DEFAULT = "default-a"
DRAIN = "/channels/1/drain_code"
FREQUENCY = "/frequency"
GAIA_SUBJECT = "state.receiver.gaia-a.drain_code"
DEFAULT_SUBJECT = "state.receiver.default-a.frequency"
REAL_NATS = bool(shutil.which("nats-server") and importlib.util.find_spec("nats"))


@asynccontextmanager
async def simulator_process(root):
    args = (sys.executable, "-m", "synqaro_dummy.hardware.fictitious_gaia_receiver",
            "--host", "127.0.0.1", "--port", "0")
    async with process(args, root) as child:
        line = await asyncio.wait_for(child.stdout.readline(), 8)
        match = re.fullmatch(rb"Listening on 127\.0\.0\.1:([0-9]+)\n", line)
        assert match is not None, line
        endpoint = ("127.0.0.1", int(match[1]))
        async with UdpRoute(endpoint) as route:
            yield child, endpoint, route


async def raw_read(endpoint, command):
    """Verify actual hardware through a different UDP socket and literal wire frames."""
    async with UdpPeer() as peer:
        rid = uuid4().hex.encode("ascii")
        await peer.send(b"#" + command + b" " + rid + b"\n", endpoint)
        payload, sender = await peer.receive()
        assert sender == endpoint, sender
        match = re.fullmatch(rb"#(0|[1-9][0-9]*) " + rid + rb"\n", payload)
        assert match is not None, payload
        return int(match[1])


async def write(http, path, value):
    operation_id = str(uuid4())
    response = await http.put(path, json={"operation_id": operation_id, "value": value})
    assert response.status_code == 200, response.text
    record = await get_json(http, "/operations/" + operation_id)
    assert record["status"] == "succeeded", record


async def ready(http, *, connected):
    return await eventually(
        lambda: get_json(http, "/health"),
        lambda h: h["device"]["ready"] and h["hardware"]["connected"]
        and h["nats"]["status"] == ("connected" if connected else "disconnected"),
        timeout=12)


async def registered(http, names):
    return await eventually(lambda: get_json(http, "/devices"),
                            lambda body: {r["name"] for r in body["devices"] if r["registered"]}
                            == set(names), timeout=12)


def declaration(path):
    path.write_text(json.dumps({"schema_version": 1, "devices": [
        {"name": DEFAULT, "category": "receiver", "hardware_model": "fictitious_receiver",
         "groups": ["science"]},
        {"name": GAIA, "category": "receiver", "hardware_model": "fictitious_gaia_receiver",
         "groups": ["science"]}]}))


class GaiaProcessTests(unittest.IsolatedAsyncioTestCase):
    async def identity(self, http, name, model):
        description = await eventually(lambda: get_json(http, "/description"),
                                       lambda d: True, timeout=12)
        self.assertEqual((description["name"], description["category"],
                          description["hardware_model"]), (name, "receiver", model))
        UUID(description["session_id"])
        self.assertEqual(description["api_version"], "1")
        schema = await get_json(http, description["openapi"])
        self.assertIn("/channels/{channel}/drain_code" if name == GAIA else FREQUENCY, schema["paths"])
        return description

    async def discovery(self, registry, peers):
        await registered(registry, peers)
        for name, (http, description) in peers.items():
            record = await get_json(registry, "/devices/" + name)
            self.assertEqual((record["name"], record["category"], record["hardware_model"]),
                             (name, description["category"], description["hardware_model"]))
            live = record["registration"]
            for key in ("session_id", "device_version", "openapi"):
                self.assertEqual(live[key], description[key])
            self.assertEqual(live["base_url"], str(http.base_url).rstrip("/"))
            self.assertEqual(await get_json(http, "/description"), description)

    async def sample(self, http, path, value):
        observed = await get_json(http, path + "?fresh=true")
        self.assertEqual(observed["quality"], "valid")
        self.assertEqual(observed["value"], value)
        self.assertIs(type(observed["value"]), type(value))
        return observed

    async def gaia_write(self, http, endpoint, route, value):
        count = requests(route).count(f"SETD 1 {value}")
        await write(http, DRAIN, value)
        observation = await self.sample(http, DRAIN, value)
        self.assertEqual(await raw_read(endpoint, b"GETVD 1"), value)
        self.assertEqual(requests(route).count(f"SETD 1 {value}"), count + 1)
        self.assertIn("GETVD 1", requests(route))
        return observation

    def assert_envelope(self, payload, description):
        self.assertEqual(payload["device_name"], description["name"])
        self.assertEqual(payload["category"], description["category"])
        self.assertEqual(payload["session_id"], description["session_id"])
        self.assertEqual(payload["schema_version"], "2")
        self.assertIs(type(payload["sequence"]), int)
        self.assertGreater(payload["sequence"], 0)
        self.assertTrue(payload["published_at"].endswith("Z"))
        datetime.fromisoformat(payload["published_at"])
        self.assertEqual(payload["configuration_revision"], 1)

    async def gaia_publication(self, subscription, description, observation, *, after=0):
        async with asyncio.timeout(8):
            while True:
                message = await subscription.next_msg(timeout=5)
                self.assertEqual(message.subject, GAIA_SUBJECT)
                payload = json.loads(message.data)
                self.assertEqual(set(payload), ENVELOPE | {"configuration_revision", "data"})
                self.assert_envelope(payload, description)
                if (payload["sequence"] > after
                        and payload["data"][0] == {"index": 1, **observation}):
                    return payload["sequence"]

    async def default_publication(self, subscription, description, value, *, after=0):
        async with asyncio.timeout(8):
            while True:
                message = await subscription.next_msg(timeout=5)
                self.assertEqual(message.subject, DEFAULT_SUBJECT)
                payload = json.loads(message.data)
                self.assertEqual(set(payload), ENVELOPE | {"configuration_revision", "data"})
                self.assertEqual(set(payload["data"]), {
                    "quality", "value", "acquired_at", "received_at", "reason"})
                self.assert_envelope(payload, description)
                if (payload["sequence"] > after and payload["data"]["quality"] == "valid"
                        and payload["data"]["value"] == value):
                    return payload["sequence"]

    def released(self, config, port, client):
        with ConfigurationStore(config, GAIA).locked() as store:
            store.load()
        with socket.socket() as tcp, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            tcp.bind(("127.0.0.1", port))
            udp.bind(("0.0.0.0", client[1]))

    async def standalone(self, broker_enabled):
        with TemporaryDirectory() as directory, port_reservation() as bp, \
                port_reservation() as dp, port_reservation() as rp:
            root = Path(directory)
            broker_port, device_port, registry_port = (s.getsockname()[1] for s in (bp, dp, rp))
            for sock in (bp, dp, rp):
                sock.close()
            async with AsyncExitStack() as resources:
                simulator, endpoint, route = await resources.enter_async_context(simulator_process(root))
                inventory, config = provision(root, route, device_port, broker_port)
                broker = None
                if broker_enabled:
                    import nats
                    from dummy_tests.devices.test_device_registry_processes import real_nats_subscriber
                    broker = await resources.enter_async_context(
                        real_nats_subscriber(nats, shutil.which("nats-server"), broker_port))
                    subscription = await broker.subscribe(GAIA_SUBJECT)
                    await broker.flush(timeout=1)
                registry = await resources.enter_async_context(
                    httpx.AsyncClient(base_url=origin(registry_port), timeout=1, trust_env=False))
                await resources.enter_async_context(process(registry_command(inventory, registry_port), root))
                await registered(registry, ())
                http = await resources.enter_async_context(
                    httpx.AsyncClient(base_url=origin(device_port), timeout=2, trust_env=False))
                flags = ("--registry-url", origin(registry_port), "--advertise-url", origin(device_port))
                async with process(gaia_command(config, *flags), root) as device:
                    description = await self.identity(http, GAIA, "fictitious_gaia_receiver")
                    await ready(http, connected=broker_enabled)
                    await self.discovery(registry, {GAIA: (http, description)})
                    self.assertNotEqual(simulator.pid, device.pid)
                    self.assertIsNone(simulator.returncode)
                    await self.gaia_write(http, endpoint, route, 250)
                    for enabled, current in ((True, 25), (False, 0)):
                        await write(http, "/channels/1/enabled", enabled)
                        await self.sample(http, "/channels/1/enabled", enabled)
                        await self.sample(http, "/channels/1/drain_current", current)
                        self.assertEqual(await raw_read(endpoint, b"GETID 1"), current)
                    self.assertEqual(requests(route).count("ENABLE 1"), 1)
                    self.assertEqual(requests(route).count("DISABLE 1"), 1)
                    # Restore a fresh drain observation after the enable writes.
                    observation = await self.sample(http, DRAIN, 250)
                    count = len(requests(route))
                    snapshot = await get_json(http, "/state")
                    self.assertEqual(snapshot["drain_code"][0], {"index": 1, **observation})
                    self.assertIsNone(observation["acquired_at"])
                    unknown = snapshot["drain_code"][1]
                    self.assertEqual((unknown["quality"], unknown["value"]), ("unavailable", None))
                    for path in ("/health", "/description", "/configuration", DRAIN):
                        await get_json(http, path)
                    if broker is not None:
                        await self.gaia_publication(subscription, description, observation)
                    self.assertEqual(await get_json(http, "/state"), snapshot)
                    self.assertEqual(len(requests(route)), count, "Passive interfaces performed UDP I/O")

                    # Lose a real read response, without fabricating an ACK or an unknown write.
                    held = route.hold_next("response")
                    pending = asyncio.create_task(http.get(DRAIN + "?fresh=true"))
                    try:
                        reply = await route.held(held)
                        self.assertTrue(reply.data.startswith(b"#250 "), reply)
                        # The same request ID from an unrelated UDP peer cannot satisfy
                        # the outstanding read. Only the genuine response is held.
                        async with UdpPeer() as outsider:
                            await outsider.send(reply.data.replace(b"#250 ", b"#999 ", 1), reply.target)
                        response = await pending
                        self.assertEqual(response.status_code, 502, response.text)
                        self.assertEqual(response.json()["error"]["code"], "GAIA_TIMEOUT")
                        state = await get_json(http, "/state")
                        lost = state["drain_code"][0]
                        self.assertEqual((lost["quality"], lost["value"]), ("unavailable", None))
                        self.assertEqual(state["status"]["write_inhibited_channels"], [])
                    finally:
                        if not pending.done():
                            pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)
                    await ready(http, connected=broker_enabled)
                    await self.sample(http, DRAIN, 250)
                    self.assertEqual(await raw_read(endpoint, b"GETVD 1"), 250)
                    await self.discovery(registry, {GAIA: (http, description)})
                    client = [p.source for p in route.received if p.direction == "request"][-1]
                    lease = (await get_json(registry, "/devices/" + GAIA))["registration"]
                    remaining = lease["expires_in_ms"] / 1000
                    before_stop = asyncio.get_running_loop().time()
                await registered(registry, ())
                self.assertLess(asyncio.get_running_loop().time() - before_stop, remaining,
                                "Registration may have expired instead of being released")
                self.released(config, device_port, client)
                self.assertIsNone(simulator.returncode)
                self.assertEqual(await raw_read(endpoint, b"GETVD 1"), 250)
                if broker is not None:
                    await broker.flush(timeout=1)

    async def test_standalone_gaia_process(self):
        await self.standalone(False)

    @unittest.skipUnless(REAL_NATS, "Real NATS requires nats-server and nats-py")
    async def test_standalone_gaia_process_with_nats(self):
        await self.standalone(True)

    @asynccontextmanager
    async def mixed(self):
        # These imports require the existing complete Dummy-system checkout.
        import nats
        from dummy_tests.devices.test_device_interface_conformance import CASES
        from dummy_tests.devices.test_device_process_isolation import (
            foreground, foreground_cli, loopback_socket, process_environment, provision_peers, registry,
        )
        from dummy_tests.devices.test_device_registry_processes import real_nats_subscriber
        from synqaro.registry.client import RegistryClient

        if not registry.MODELS:
            from synqaro_dummy.registration import initialize
            initialize()
        case = CASES[0]
        with TemporaryDirectory() as directory, loopback_socket() as bp, \
                loopback_socket() as rp, loopback_socket() as gp:
            root = Path(directory)
            environment = process_environment(root)
            broker_port, registry_port, gaia_port = (sock.getsockname()[1] for sock in (bp, rp, gp))
            url = origin(registry_port)
            async with AsyncExitStack() as resources:
                _, inventory, configs, ports, targets = await provision_peers(
                    root, resources, (case,), (DEFAULT,), f"nats://127.0.0.1:{broker_port}")
                default_port = ports[0]
                self.assertEqual(len({broker_port, registry_port, gaia_port, default_port}), 4)
                self.assertEqual(targets, [DEFAULT + "-target"])
                hardware = await resources.enter_async_context(AsyncExitStack())
                simulator, endpoint, route = await hardware.enter_async_context(simulator_process(root))
                # The single-Gaia provision helper writes inventory.json. Keep
                # that private to its own directory, not the default manager.
                gaia_root = root / "gaia"
                gaia_root.mkdir(mode=0o700)
                _, config = provision(gaia_root, route, gaia_port, broker_port)
                declared = root / "declared.json"
                declaration(declared)
                originals = {p: p.read_bytes() for p in (inventory.path, *configs, declared, config)}
                for sock in (bp, rp, gp):
                    sock.close()
                broker_stack = await resources.enter_async_context(AsyncExitStack())
                registry_stack = await resources.enter_async_context(AsyncExitStack())

                async def start_broker():
                    conn = await broker_stack.enter_async_context(
                        real_nats_subscriber(nats, shutil.which("nats-server"), broker_port))
                    subscriptions = (await conn.subscribe(DEFAULT_SUBJECT),
                                     await conn.subscribe(GAIA_SUBJECT))
                    await conn.flush(timeout=1)
                    return subscriptions

                async def start_registry(label):
                    server = await registry_stack.enter_async_context(foreground_cli(
                        root, environment, label, registry_port, "registry", "run",
                        "--inventory", declared, "--port", registry_port, "--heartbeat-ms", 250,
                        "--lease-ms", 4000, "--request-timeout-ms", 150, "--retry-max-ms", 500))
                    return server[1]

                subscriptions = await start_broker()
                directory_http = await start_registry("registry-first")
                await registered(directory_http, ())
                default = await resources.enter_async_context(foreground(
                    root, environment, inventory.path, DEFAULT, configs[0], default_port, "mixed",
                    "--registry-url", url, "--advertise-url", origin(default_port)))
                gaia_stack = await resources.enter_async_context(AsyncExitStack())
                gaia_child = await gaia_stack.enter_async_context(process(
                    gaia_command(config, "--registry-url", url, "--advertise-url", origin(gaia_port)),
                    gaia_root))
                gaia = await gaia_stack.enter_async_context(
                    httpx.AsyncClient(base_url=origin(gaia_port), timeout=2, trust_env=False))
                default_http = default[1]
                descriptions = (
                    await self.identity(default_http, DEFAULT, case.model),
                    await self.identity(gaia, GAIA, "fictitious_gaia_receiver"))
                self.assertNotEqual(descriptions[0]["session_id"], descriptions[1]["session_id"])
                self.assertEqual(len({default[0].pid, gaia_child.pid, simulator.pid}), 3)
                for http in (default_http, gaia):
                    await ready(http, connected=True)
                peers = dict(zip((DEFAULT, GAIA), zip((default_http, gaia), descriptions)))
                await self.discovery(directory_http, peers)
                directory_client = resources.enter_context(closing(RegistryClient(url, timeout_ms=500)))
                yield SimpleNamespace(
                    default=default, gaia=gaia, child=gaia_child, case=case,
                    endpoint=endpoint, route=route, simulator=simulator, gaia_stack=gaia_stack,
                    broker_stack=broker_stack, registry_stack=registry_stack,
                    start_broker=start_broker, start_registry=start_registry,
                    registry=directory_http, directory=directory_client, peers=peers,
                    subscriptions=subscriptions, descriptions=descriptions,
                    config=config, gaia_port=gaia_port, originals=originals,
                )
            for path, original in originals.items():
                self.assertEqual(path.read_bytes(), original, f"Unexpected change to {path.name}")

    async def independent_commands(self, mixed, frequency, code):
        from dummy_tests.devices.test_device_registry_processes import direct_command
        await direct_command(mixed.default[1], mixed.case, frequency)
        # A fresh default-protocol read, not a cached value or command ACK.
        actual = await get_json(mixed.default[1], FREQUENCY + "?fresh=true")
        self.assertEqual((actual["quality"], actual["value"]), ("valid", frequency))
        observation = await self.gaia_write(mixed.gaia, mixed.endpoint, mixed.route, code)
        self.assertEqual((await get_json(mixed.default[1], FREQUENCY + "?fresh=true"))["value"],
                         frequency)
        self.assertEqual(await raw_read(mixed.endpoint, b"GETVD 1"), code)
        self.assertEqual(await raw_read(mixed.endpoint, b"GETVD 2"), 0)
        return observation

    async def publications(self, mixed, frequency, observation, *, after=(0, 0)):
        default, gaia = mixed.subscriptions
        seq = await self.default_publication(default, mixed.descriptions[0], frequency, after=after[0])
        return seq, await self.gaia_publication(gaia, mixed.descriptions[1], observation, after=after[1])

    async def owners(self, mixed):
        from dummy_tests.devices.test_device_registry_processes import current_owner
        return (await current_owner(mixed.directory, mixed.default, DEFAULT),
                await current_owner(mixed.directory, (mixed.child, mixed.gaia), GAIA))

    @unittest.skipUnless(REAL_NATS, "Real NATS requires nats-server and nats-py")
    async def test_default_and_gaia_coexist(self):
        from dummy_tests.devices.test_device_registry_processes import direct_command
        async with self.mixed() as mixed:
            observation = await self.independent_commands(mixed, 6, 250)
            sequences = await self.publications(mixed, 6, observation)
            count = len(requests(mixed.route))
            for http, path in ((mixed.default[1], DRAIN), (mixed.gaia, FREQUENCY)):
                response = await http.put(path, json={"operation_id": str(uuid4()), "value": 7})
                self.assertEqual(response.status_code, 404)
            self.assertEqual(len(requests(mixed.route)), count)
            self.assertEqual(await raw_read(mixed.endpoint, b"GETVD 1"), 250)
            self.assertEqual((await get_json(mixed.default[1], FREQUENCY + "?fresh=true"))["value"], 6)

            # Stop only Gaia hardware, leaving its HTTP process and both services alive.
            mixed.simulator.send_signal(signal.SIGINT)
            await asyncio.wait_for(mixed.simulator.wait(), 8)
            self.assertEqual(mixed.simulator.returncode, 0)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as silent:
                silent.bind(mixed.endpoint)
                failed = await mixed.gaia.get(DRAIN + "?fresh=true")
                self.assertIn(failed.status_code, (502, 503), failed.text)
                await eventually(lambda: get_json(mixed.gaia, "/health"),
                                 lambda h: not h["device"]["ready"])
                await self.discovery(mixed.registry, mixed.peers)
                await ready(mixed.default[1], connected=True)
                await direct_command(mixed.default[1], mixed.case, 7)
                self.assertEqual((await get_json(mixed.default[1], FREQUENCY + "?fresh=true"))["value"], 7)
                sequence = await self.default_publication(
                    mixed.subscriptions[0], mixed.descriptions[0], 7, after=sequences[0])
                lease = (await get_json(mixed.registry, "/devices/" + GAIA))["registration"]
                remaining = lease["expires_in_ms"] / 1000
                before_stop = asyncio.get_running_loop().time()
                await mixed.gaia_stack.aclose()
                # Keep the route alive through shutdown: recovery may have rotated the client.
                client = [p.source for p in mixed.route.received if p.direction == "request"][-1]
            await self.discovery(mixed.registry, {DEFAULT: mixed.peers[DEFAULT]})
            self.assertLess(asyncio.get_running_loop().time() - before_stop, remaining,
                            "Registration may have expired instead of being released")
            self.released(mixed.config, mixed.gaia_port, client)
            await direct_command(mixed.default[1], mixed.case, 8)
            self.assertEqual((await get_json(mixed.default[1], FREQUENCY + "?fresh=true"))["value"], 8)
            await self.default_publication(mixed.subscriptions[0], mixed.descriptions[0], 8, after=sequence)

    @unittest.skipUnless(REAL_NATS, "Real NATS requires nats-server and nats-py")
    async def test_default_and_gaia_registry_outage(self):
        from dummy_tests.devices.test_device_registry_processes import reject_stale_owner
        async with self.mixed() as mixed:
            first = await self.independent_commands(mixed, 6, 250)
            sequences = await self.publications(mixed, 6, first)
            owners = await self.owners(mixed)
            await mixed.registry_stack.aclose()
            async with httpx.AsyncClient(base_url=mixed.registry.base_url, timeout=.5,
                                         trust_env=False) as absent:
                with self.assertRaises(httpx.TransportError):
                    await absent.get("/devices")
            for http, _ in mixed.peers.values():
                await ready(http, connected=True)
            second = await self.independent_commands(mixed, 7, 300)
            sequences = await self.publications(mixed, 7, second, after=sequences)
            mixed.registry = await mixed.start_registry("registry-restarted")
            await self.discovery(mixed.registry, mixed.peers)
            renewed = await self.owners(mixed)
            for name, previous, current in zip((DEFAULT, GAIA), owners, renewed):
                self.assertEqual(current.session_id, previous.session_id)
                self.assertNotEqual(current.lease_id, previous.lease_id)
                reject_stale_owner(mixed.directory, name, previous)
            third = await self.independent_commands(mixed, 8, 350)
            await self.publications(mixed, 8, third, after=sequences)

    @unittest.skipUnless(REAL_NATS, "Real NATS requires nats-server and nats-py")
    async def test_default_and_gaia_broker_outage(self):
        async with self.mixed() as mixed:
            first = await self.independent_commands(mixed, 6, 250)
            sequences = await self.publications(mixed, 6, first)
            owners = await self.owners(mixed)
            await mixed.broker_stack.aclose()
            for http, _ in mixed.peers.values():
                await ready(http, connected=False)
            second = await self.independent_commands(mixed, 7, 300)
            await self.discovery(mixed.registry, mixed.peers)
            self.assertEqual(await self.owners(mixed), owners)
            mixed.subscriptions = await mixed.start_broker()
            for http, _ in mixed.peers.values():
                await ready(http, connected=True)
            # The periodic publisher must resume from current observations, not
            # depend on a write after reconnect or replay the old value.
            await self.publications(mixed, 7, second, after=sequences)
            await self.discovery(mixed.registry, mixed.peers)
            self.assertEqual(await self.owners(mixed), owners)
