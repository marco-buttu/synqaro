"""Passive publication, loss isolation and real foreground Device discovery."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from dummy_tests.devices.publication_test_support import Broker, until
from gaia_device_test_support import ManualClock, device_http, requests, routed_simulator, wait_ready
from synqaro_dummy.devices.gaia_receiver.config import ConfigurationStore, Settings


GROUPS = ("drain_code", "gate_code", "enabled", "drain_current",
          "reference_voltage", "adc_temperature", "status")
STATE = "state.receiver.gaia-a."
HEALTH = "health.receiver.gaia-a"
OPERATIONS = "operations.receiver.gaia-a"
CONFIGURATION = "configuration.receiver.gaia-a"
ENVELOPE = {"device_name", "category", "session_id", "schema_version", "sequence", "published_at"}
ROOT = Path(__file__).resolve().parents[3]


def timings(*, publication=60, acquisition=600000):
    return {group: {"acquisition_period_ms": acquisition,
                    "publication_period_ms": publication,
                    "stale_after_ms": 600000} for group in GROUPS}


def origin(port):
    return f"http://127.0.0.1:{port}"


def port_reservation():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    return sock


async def eventually(get, predicate, *, timeout=5):
    async with asyncio.timeout(timeout):
        while True:
            try:
                value = await get()
                if predicate(value):
                    return value
            except httpx.TransportError:
                pass
            await asyncio.sleep(.02)


async def put(http, channel, value):
    body = {"operation_id": str(uuid4()), "value": value}
    response = await http.put(f"/channels/{channel}/drain_code", json=body)
    return response


@asynccontextmanager
async def process(args, root, *, check_exit=True, stop_signal=signal.SIGINT,
                  nats_shutdown=False):
    env = {**os.environ, "HOME": str(root), "XDG_CONFIG_HOME": str(root),
           "PYTHONPATH": os.pathsep.join(str(ROOT / part) for part in ("src", "systems/dummy/src"))}
    child = await asyncio.create_subprocess_exec(
        *args, cwd=root, env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        yield child
    finally:
        requested_stop = child.returncode is None
        if requested_stop:
            child.send_signal(stop_signal)
        try:
            stdout, stderr = await asyncio.wait_for(child.communicate(), 8)
        except TimeoutError:
            child.kill()
            await child.communicate()
            raise AssertionError("Foreground process did not shut down")
        if check_exit:
            normal_exit = child.returncode in (0, -stop_signal)
            if nats_shutdown:
                # Some nats-server builds return 1 on an intentional SIGTERM,
                # despite completing their own orderly shutdown. Require
                # positive shutdown evidence and reject premature exits.
                shutdown = stderr.partition(b"[INF] Initiating Shutdown")
                orderly_exit = (bool(shutdown[1])
                                and b"[INF] Server Exiting" in shutdown[2]
                                and b"[FTL]" not in stderr
                                and b"[ERR]" not in shutdown[2])
                normal_exit = requested_stop and (
                    normal_exit or (child.returncode == 1 and orderly_exit))
            assert normal_exit, (args[1:3], child.returncode, stdout, stderr)


def gaia_command(config, *flags):
    return (sys.executable, "-m", "synqaro_dummy.devices.gaia_receiver", "run",
            "gaia-a", "--device-config", str(config), *flags)


def registry_command(inventory, port):
    # Invoke the real registry CLI parser and launcher in a separate process.
    # This isolates its runtime from unrelated associated-system commands.
    script = (
        "import argparse; from synqaro.registry.cli import add_registry_parser, run_registry; "
        "p=argparse.ArgumentParser(); add_registry_parser(p.add_subparsers(dest='command',required=True)); "
        "raise SystemExit(run_registry(p.parse_args(), emit=lambda *a, **kw: print(a, kw)))"
    )
    return (sys.executable, "-c", script, "registry", "run", "--inventory", str(inventory),
            "--port", str(port), "--heartbeat-ms", "250", "--lease-ms", "4000",
            "--request-timeout-ms", "150", "--retry-max-ms", "500")


def provision(root, route, port, broker_port):
    inventory = root / "inventory.json"
    inventory.write_text(json.dumps({"schema_version": 1, "devices": [
        {"name": "gaia-a", "category": "receiver",
         "hardware_model": "fictitious_gaia_receiver", "groups": ["science"]}]}))
    config = root / "device.json"
    with ConfigurationStore(config, "gaia-a").locked() as store:
        store.initialize(Settings.model_validate({
            "name": "gaia-a", "udp_host": route.endpoint[0], "udp_port": route.endpoint[1],
            "http_port": port, "nats_url": f"nats://127.0.0.1:{broker_port}",
            **timings(publication=100), "health_publication_period_ms": 100,
        }))
    return inventory, config


async def get_json(http, path):
    response = await http.get(path)
    response.raise_for_status()
    return response.json()


class GaiaPublicationTests(unittest.IsolatedAsyncioTestCase):
    def assert_envelope(self, message, session, *, state=True):
        self.assertEqual(message["device_name"], "gaia-a")
        self.assertEqual(message["category"], "receiver")
        self.assertEqual(message["session_id"], session)
        self.assertEqual(message["schema_version"], "2" if state else "1")
        self.assertIs(type(message["sequence"]), int)
        self.assertGreater(message["sequence"], 0)
        self.assertTrue(message["published_at"].endswith("Z"))
        datetime.fromisoformat(message["published_at"])

    async def test_state_group_payload_and_sequences(self):
        sessions = []
        async with routed_simulator() as (_, route):
            for _ in range(2):
                clock = ManualClock()
                policy = timings()
                policy["drain_code"]["stale_after_ms"] = 10000
                broker = Broker()
                async with device_http(route.endpoint, clock=clock, broker_connector=broker.connect,
                                       **policy, health_publication_period_ms=60) as (device, http):
                    await wait_ready(http)
                    await until(lambda: broker.connections and all(
                        broker.connections[0].on(STATE + g) for g in GROUPS))
                    conn = broker.connections[0]
                    session = (await get_json(http, "/description"))["session_id"]
                    sessions.append(session)
                    for group in GROUPS:
                        self.assertEqual(conn.on(STATE + group)[0]["sequence"], 1)
                    first = await get_json(http, "/channels/1/drain_code?fresh=true")
                    clock.advance(.1)
                    second = await get_json(http, "/channels/2/drain_code?fresh=true")
                    self.assertNotEqual(first["received_at"], second["received_at"])
                    for path, value_type in (
                            ("/channels/1/gate_code", int), ("/channels/1/enabled", bool),
                            ("/channels/1/drain_current", int), ("/reference_voltage/1", float),
                            ("/adc_temperature/1", int)):
                        clock.advance(.1)
                        sample = await get_json(http, path + "?fresh=true")
                        self.assertEqual(sample["quality"], "valid")
                        self.assertIs(type(sample["value"]), value_type)
                        self.assertIsNone(sample["acquired_at"])
                    snapshot = await get_json(http, "/state")
                    count = len(requests(route))
                    for group in GROUPS:
                        with self.subTest(group=group):
                            self.assertEqual(conn.on(STATE + group)[0]["schema_version"], "2")
                            def matches():
                                return [m for m in conn.on(STATE + group)
                                        if m["data"] == snapshot[group]]
                            await until(lambda: len(matches()) >= 2)
                            messages = conn.on(STATE + group)
                            self.assertEqual([m["sequence"] for m in messages], list(range(1, len(messages) + 1)))
                            for message in matches():
                                self.assert_envelope(message, session)
                                self.assertEqual(message["configuration_revision"], 1)
                                self.assertEqual(set(message), ENVELOPE | {"data", "configuration_revision"})
                            self.assertEqual(json.dumps(matches()[-1]["data"], sort_keys=True),
                                             json.dumps(snapshot[group], sort_keys=True))
                    self.assertEqual(len(requests(route)), count, "Passive publication triggered UDP")
                    self.assertEqual(snapshot["drain_code"][0], {"index": 1, **first})
                    self.assertEqual(snapshot["drain_code"][1], {"index": 2, **second})
                    self.assertEqual(snapshot["drain_code"][2]["quality"], "unavailable")
                    for group in GROUPS[:-1]:
                        self.assertEqual(snapshot[group][0]["quality"], "valid")
                        size = 2 if group in ("reference_voltage", "adc_temperature") else 10
                        self.assertEqual([item["index"] for item in snapshot[group]], list(range(1, size + 1)))
                        self.assertTrue(all(item["acquired_at"] is None for item in snapshot[group]))
                    # The first index reaches the stale boundary before the second.
                    clock.advance(10 - clock.monotonic())
                    stale = (await get_json(http, "/state"))["drain_code"]
                    self.assertEqual(stale[0], {**snapshot["drain_code"][0],
                                                "quality": "stale", "reason": "STALE"})
                    self.assertEqual(stale[1], snapshot["drain_code"][1])
                    await until(lambda: conn.on(STATE + "drain_code")[-1]["data"] == stale)
                    self.assertEqual(len(requests(route)), count)
                    observed = {subject for subject, _ in conn.messages if subject.startswith("state.")}
                    self.assertEqual(observed, {STATE + g for g in GROUPS})
                self.assertTrue(conn.closed)
        self.assertNotEqual(*sessions)

    async def test_operation_config_and_health_publication(self):
        broker = Broker()
        async with routed_simulator() as (sim, route), device_http(
                route.endpoint, broker_connector=broker.connect, udp_timeout_ms=300,
                **timings(), health_publication_period_ms=60) as (_, http):
            await wait_ready(http)
            await until(lambda: broker.connections and broker.connections[0].on(HEALTH))
            conn = broker.connections[0]
            await until(lambda: any(m["device"] == {"health": "healthy", "ready": True}
                                    for m in conn.on(HEALTH)))
            successful = (await put(http, 2, 7)).json()
            self.assertEqual(successful["status"], "succeeded")
            held = route.hold_next("response")
            task = asyncio.create_task(put(http, 1, 250))
            try:
                await route.held(held)
                result = await task
            finally:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            self.assertEqual(result.status_code, 502)
            unknown = result.json()
            self.assertEqual(unknown["status"], "unknown")
            await wait_ready(http)
            sim.model.set_channel_fault(3, True)
            self.assertEqual((await http.get("/channels/3/drain_code?fresh=true")).status_code, 502)
            for record, expected in ((successful, "succeeded"), (unknown, "unknown")):
                def events():
                    return [m for m in conn.on(OPERATIONS) if m["operation_id"] == record["operation_id"]]
                await until(lambda: any(m["status"] == expected for m in events()))
                self.assertEqual([m["status"] for m in events()], ["accepted", "running", expected])
                self.assertEqual({k: v for k, v in events()[-1].items() if k not in ENVELOPE}, record)
                self.assertEqual(await get_json(http, "/operations/" + record["operation_id"]), record)
            state = await get_json(http, "/state")
            self.assertEqual(state["status"]["current_fault_channels"], [3])
            self.assertEqual(state["status"]["write_inhibited_channels"], [1, 3])
            await until(lambda: any(m["data"] == state["status"] for m in conn.on(STATE + "status")))
            blocked = await put(http, 1, 250)
            self.assertEqual(blocked.status_code, 409)
            previous = len(conn.on(OPERATIONS))
            self.assertEqual((await http.patch("/configuration", json={"configuration_revision": 1})).status_code, 200)
            patch_response = await http.patch("/configuration", json={
                "configuration_revision": 1, "health_publication_period_ms": 80})
            self.assertEqual(patch_response.status_code, 200)
            self.assertEqual(patch_response.json()["configuration_revision"], 2)
            self.assertEqual((await http.patch("/configuration", json={"configuration_revision": 1})).status_code, 409)
            self.assertEqual((await http.patch("/configuration", json={
                "configuration_revision": 2, "udp_host": "secret"})).status_code, 422)
            await until(lambda: len(conn.on(CONFIGURATION)) == 1)
            health = await get_json(http, "/health")
            self.assertEqual(health["device"], {"health": "degraded", "ready": True})
            self.assertEqual(health["hardware"], {"connected": True, "health": "fault"})
            await until(lambda: sum({k: v for k, v in m.items() if k not in ENVELOPE} == health
                                   for m in conn.on(HEALTH)) >= 2)
            self.assertEqual(len(conn.on(OPERATIONS)), previous)
            self.assertEqual(len(conn.on(CONFIGURATION)), 1)
            self.assertEqual(conn.on(CONFIGURATION)[0]["sequence"], 1)
            health_events = conn.on(HEALTH)
            healthy = next(i for i, m in enumerate(health_events) if m["device"]["health"] == "healthy")
            self.assertTrue(any(not m["device"]["ready"] for m in health_events[healthy + 1:]))
            for subject in (HEALTH, OPERATIONS):
                sequences = [m["sequence"] for m in conn.on(subject)]
                self.assertEqual(sequences[0], 1)
                self.assertEqual(sequences, sorted(set(sequences)))
            self.assertEqual({k: v for k, v in conn.on(CONFIGURATION)[0].items() if k not in ENVELOPE},
                             await get_json(http, "/configuration"))
            def keys(value):
                if isinstance(value, dict):
                    return set(value) | set().union(*(keys(v) for v in value.values()))
                if isinstance(value, list):
                    return set().union(*(keys(v) for v in value))
                return set()

            for subject, message in conn.messages:
                self.assert_envelope(message, state["session_id"], state=subject.startswith(STATE))
                self.assertFalse({"udp_host", "udp_port", "nats_url", "http_host",
                                  "registry_url", "advertise_url"} & keys(message), subject)

    async def test_broker_loss_and_recovery(self):
        broker = Broker(available=False)
        async with routed_simulator() as (_, route), device_http(
                route.endpoint, broker_connector=broker.connect, udp_timeout_ms=300,
                **timings(), health_publication_period_ms=60) as (device, http):
            health = await wait_ready(http)
            self.assertEqual(health["nats"]["status"], "disconnected")
            self.assertEqual(health["device"], {"health": "degraded", "ready": True})
            offline = (await put(http, 2, 9)).json()
            self.assertEqual(offline["status"], "succeeded")
            broker.available = True
            await until(lambda: broker.connections and broker.connections[0].on(HEALTH), timeout=4)
            first = broker.connections[0]
            self.assertEqual(first.on(OPERATIONS), [])
            self.assertEqual((await get_json(http, "/health"))["device"]["health"], "healthy")
            device.publisher.SEND_TIMEOUT = 3
            entered = asyncio.Event()
            unblock = asyncio.Event()

            async def stalled_flush(timeout):
                entered.set()
                await unblock.wait()

            try:
                with patch.object(first, "flush", new=stalled_flush):
                    await asyncio.wait_for(entered.wait(), 1)
                    self.assertEqual((await asyncio.wait_for(put(http, 3, 12), .5)).json()["status"], "succeeded")
                    # A hot period change schedules actual acquisition while
                    # the broker transport is still blocked.
                    self.assertEqual((await http.patch("/configuration", json={
                        "configuration_revision": 1, "reference_voltage": {"acquisition_period_ms": 50}})).status_code, 200)
                    await until(lambda: any(r.startswith("GETREF ") for r in requests(route)), timeout=.5)
                    self.assertFalse(unblock.is_set())
                    broker.available = False
                    await first.lose()
                    unblock.set()
            finally:
                unblock.set()
            await until(lambda: first.closed)
            self.assertEqual((await get_json(http, "/health"))["nats"]["status"], "disconnected")
            # Pause board polling before deterministically targeting a lost ACK.
            self.assertEqual((await http.patch("/configuration", json={
                "configuration_revision": 2, "reference_voltage": {"acquisition_period_ms": 600000}})).status_code, 200)
            await until(lambda: device._idle.is_set())
            held = route.hold_next("response")
            task = asyncio.create_task(put(http, 1, 250))
            try:
                await route.held(held)
                unknown = (await task).json()
            finally:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            self.assertEqual(unknown["status"], "unknown")
            await wait_ready(http)
            broker.available = True
            await until(lambda: len(broker.connections) >= 2 and broker.connections[1].on(STATE + "status"),
                        timeout=4)
            fresh = broker.connections[1]
            self.assertEqual(fresh.on(OPERATIONS), [])
            self.assertEqual(fresh.on(CONFIGURATION), [])
            self.assertGreater(fresh.on(STATE + "status")[0]["sequence"], first.on(STATE + "status")[-1]["sequence"])
            state = await get_json(http, "/state")
            await until(lambda: any(m["data"] == state["status"] for m in fresh.on(STATE + "status")))
            self.assertEqual(state["status"]["write_inhibited_channels"], [1])
            self.assertEqual((await put(http, 1, 250)).status_code, 409)
            self.assertEqual(await get_json(http, "/operations/" + unknown["operation_id"]), unknown)
            self.assertEqual(await get_json(http, "/operations/" + offline["operation_id"]), offline)
            self.assertEqual((await get_json(http, "/health"))["nats"]["status"], "connected")
            self.assertEqual((await get_json(http, "/health"))["device"]["health"], "degraded")
            self.assertEqual(requests(route).count("SETD 1 250"), 1)
            self.assertEqual((await put(http, 4, 15)).status_code, 200)
        self.assertTrue(fresh.closed)

    async def test_close_keeps_broker_cleanup_independent(self):
        broker = Broker()
        async with routed_simulator() as (_, route), device_http(
                route.endpoint, broker_connector=broker.connect, udp_timeout_ms=60000,
                **timings()) as (device, http):
            await wait_ready(http)
            await until(lambda: broker.connections and broker.connections[0].on(STATE + "status"))
            conn = broker.connections[0]
            original_close = conn.close
            original_write = device.client.set_drain_code
            validated = asyncio.Event()
            release_write = asyncio.Event()
            broker_closing = asyncio.Event()
            release_broker = asyncio.Event()

            async def held_ack(channel, value):
                ack = await original_write(channel, value)
                validated.set()
                await release_write.wait()
                return ack

            async def held_close():
                broker_closing.set()
                await release_broker.wait()
                await original_close()

            write = close = None
            try:
                with patch.object(device.client, "set_drain_code", new=held_ack), \
                        patch.object(conn, "close", new=held_close):
                    write = asyncio.create_task(put(http, 1, 250))
                    await asyncio.wait_for(validated.wait(), 1)
                    close = asyncio.create_task(device.close())
                    # Both external cleanups can progress before either
                    # barrier is released. The broker cannot postpone UDP.
                    await asyncio.wait_for(broker_closing.wait(), .5)
                    self.assertFalse(device.ready)
                    release_write.set()
                    record = (await asyncio.wait_for(write, 1)).json()
                    self.assertEqual(record["status"], "succeeded")
                    self.assertFalse(close.done())
                    self.assertIsNone(device.publisher.client)
                    release_broker.set()
                    await asyncio.wait_for(close, 2)
                    self.assertTrue(conn.closed)
                    self.assertEqual(requests(route).count("SETD 1 250"), 1)
                    self.assertEqual(await get_json(http, "/operations/" + record["operation_id"]), record)
            finally:
                release_write.set()
                release_broker.set()
                for pending in (write, close):
                    if pending is not None:
                        await asyncio.gather(pending, return_exceptions=True)

    async def test_registry_stop_does_not_delay_hardware_close(self):
        entered = Event()
        release = Event()

        class Worker:
            def start(self):
                pass

            def stop(self):
                entered.set()
                if not release.wait(2):
                    raise AssertionError("Registry stop barrier was not released")

        async with routed_simulator() as (_, route):
            context = device_http(route.endpoint, registration=Worker())
            device, http = await context.__aenter__()
            closing = None
            try:
                await wait_ready(http)
                closing = asyncio.create_task(context.__aexit__(None, None, None))
                await until(entered.is_set)
                await until(lambda: not device.ready, timeout=.5)
                self.assertFalse(closing.done())
            finally:
                release.set()
                if closing is None:
                    await context.__aexit__(None, None, None)
                else:
                    await closing

    async def test_registry_optional_and_unavailable(self):
        async with routed_simulator() as (_, route):
            with TemporaryDirectory() as directory, port_reservation() as broker_port, \
                    port_reservation() as device_port, port_reservation() as registry_port:
                root = Path(directory)
                dp, rp = device_port.getsockname()[1], registry_port.getsockname()[1]
                inventory, config = provision(root, route, dp, broker_port.getsockname()[1])
                device_port.close()
                registry_port.close()
                registry_args = registry_command(inventory, rp)
                flags = ("--registry-url", origin(rp), "--advertise-url", origin(dp))
                async with httpx.AsyncClient(base_url=origin(dp), timeout=2, trust_env=False) as http, \
                        httpx.AsyncClient(base_url=origin(rp), timeout=.5, trust_env=False) as registry:
                    async def discover(registered, *, timeout=10):
                        return await eventually(lambda: get_json(registry, "/devices/gaia-a"),
                                                lambda record: record["registered"] is registered,
                                                timeout=timeout)

                    async with process(registry_args, root):
                        await discover(False)
                        for invalid in (flags[:2], flags[2:], flags[:2] + ("--advertise-url", origin(rp))):
                            async with process(gaia_command(config, *invalid), root, check_exit=False) as child:
                                self.assertNotEqual(await asyncio.wait_for(child.wait(), 5), 0)
                        self.assertEqual(requests(route), [])
                        async with process(gaia_command(config), root):
                            await eventually(lambda: get_json(http, "/health"),
                                             lambda h: h["device"]["ready"])
                            await asyncio.sleep(.6)
                            self.assertFalse((await get_json(registry, "/devices/gaia-a"))["registered"])
                            self.assertEqual((await put(http, 2, 5)).status_code, 200)
                    # Start with the registry absent and suppress all identity
                    # responses until the registry has independently discovered
                    # the actual Device, even while hardware readiness is false.
                    release_identity = asyncio.Event()

                    async def suppress():
                        while True:
                            packet = await route.hold_next("response")
                            if release_identity.is_set():
                                route.release(packet)
                                return

                    before_identity = len(requests(route))
                    suppression = asyncio.create_task(suppress())
                    try:
                        async with process(gaia_command(config, *flags), root):
                            await eventually(lambda: get_json(http, "/description"), bool)
                            description = await get_json(http, "/description")
                            self.assertFalse((await get_json(http, "/health"))["device"]["ready"])
                            self.assertEqual((await get_json(http, "/state"))["status"]["identity"]["value"], None)
                            async with process(registry_args, root):
                                record = await discover(True)
                                self.assertFalse((await get_json(http, "/health"))["device"]["ready"])
                                self.assertEqual(record["name"], description["name"])
                                self.assertEqual(record["category"], description["category"])
                                self.assertEqual(record["hardware_model"], description["hardware_model"])
                                for key in ("session_id", "api_version", "device_version", "openapi"):
                                    self.assertEqual(record["registration"][key], description[key])
                                self.assertEqual(record["registration"]["base_url"], origin(dp))
                                self.assertEqual(set(requests(route)[before_identity:]), {"*IDN?"})
                                release_identity.set()
                                await asyncio.wait_for(suppression, 4)
                                await eventually(lambda: get_json(http, "/health"),
                                                 lambda h: h["device"]["ready"])
                                self.assertEqual((await put(http, 2, 6)).status_code, 200)
                            # Registry is now down; the same Device and its
                            # own hardware transport continue without it.
                            self.assertEqual((await put(http, 2, 7)).status_code, 200)
                            self.assertEqual((await get_json(http, "/channels/2/drain_code?fresh=true"))["value"], 7)
                            held = route.hold_next("response")
                            write = asyncio.create_task(put(http, 1, 250))
                            try:
                                await route.held(held)
                                response = await write
                                self.assertEqual(response.status_code, 502)
                                unknown = response.json()
                                self.assertEqual(unknown["status"], "unknown")
                            finally:
                                if not write.done():
                                    write.cancel()
                                await asyncio.gather(write, return_exceptions=True)
                            await eventually(lambda: get_json(http, "/health"), lambda h: h["device"]["ready"])
                            async with process(registry_args, root):
                                record = await discover(True)
                                self.assertEqual(record["registration"]["session_id"], description["session_id"])
                                self.assertEqual(await get_json(http, "/description"), description)
                                self.assertEqual(await get_json(http, "/operations/" + unknown["operation_id"]), unknown)
                                self.assertEqual((await get_json(http, "/state"))["status"]["write_inhibited_channels"], [1])
                                self.assertEqual((await put(http, 1, 250)).status_code, 409)
                                self.assertEqual(requests(route).count("SETD 1 250"), 1)
                        # The registry from the nested context has stopped.
                        # Explicit release is checked with a live registry below.
                        async with process(registry_args, root):
                            await discover(False)
                            async with process(gaia_command(config, *flags), root):
                                record = await discover(True)
                                self.assertNotEqual(record["registration"]["session_id"], description["session_id"])
                                remaining = record["registration"]["expires_in_ms"] / 1000
                                before_stop = asyncio.get_running_loop().time()
                            await discover(False, timeout=2)
                            self.assertLess(asyncio.get_running_loop().time() - before_stop, remaining,
                                            "Lease could have expired instead of being released")
                    finally:
                        if not suppression.done():
                            suppression.cancel()
                        await asyncio.gather(suppression, return_exceptions=True)
                with ConfigurationStore(config, "gaia-a").locked() as store:
                    store.load()

    @unittest.skipUnless(shutil.which("nats-server") and importlib.util.find_spec("nats"),
                         "Real NATS requires nats-server and nats-py")
    async def test_real_nats_during_registry_and_broker_outages(self):
        import nats

        async with routed_simulator() as (_, route):
            with TemporaryDirectory() as directory, port_reservation() as broker_port, \
                    port_reservation() as device_port, port_reservation() as registry_port:
                root = Path(directory)
                bp, dp, rp = (sock.getsockname()[1] for sock in (broker_port, device_port, registry_port))
                inventory, config = provision(root, route, dp, bp)
                for sock in (broker_port, device_port, registry_port):
                    sock.close()
                broker_args = (shutil.which("nats-server"), "-a", "127.0.0.1", "-p", str(bp))
                registry_args = registry_command(inventory, rp)
                flags = ("--registry-url", origin(rp), "--advertise-url", origin(dp))

                @asynccontextmanager
                async def subscriber():
                    async with process(broker_args, root, stop_signal=signal.SIGTERM, nats_shutdown=True) as broker:
                        conn = None
                        try:
                            async with asyncio.timeout(8):
                                while conn is None:
                                    assert broker.returncode is None, "Test broker exited before connecting"
                                    try:
                                        conn = await nats.connect(f"nats://127.0.0.1:{bp}",
                                                                  allow_reconnect=False,
                                                                  max_reconnect_attempts=1, connect_timeout=.2)
                                    except Exception:
                                        await asyncio.sleep(.05)
                            assert broker.returncode is None, "Test broker exited during connection"
                            sub = await conn.subscribe(STATE + "drain_code")
                            await conn.flush(timeout=1)
                            yield sub
                        finally:
                            if conn is not None:
                                await asyncio.wait_for(conn.close(), 3)

                async def published(sub, session, value, *, after=0):
                    async with asyncio.timeout(8):
                        while True:
                            msg = json.loads((await sub.next_msg(timeout=5)).data)
                            self.assert_envelope(msg, session)
                            item = msg["data"][0]
                            if msg["sequence"] > after and item["quality"] == "valid" and item["value"] == value:
                                return msg["sequence"]

                async with httpx.AsyncClient(base_url=origin(dp), timeout=2, trust_env=False) as http, \
                        httpx.AsyncClient(base_url=origin(rp), timeout=.5, trust_env=False) as registry:
                    async with process(gaia_command(config, *flags), root):
                        await eventually(lambda: get_json(http, "/health"), lambda h: h["device"]["ready"])
                        session = (await get_json(http, "/description"))["session_id"]
                        self.assertEqual((await get_json(http, "/health"))["nats"]["status"], "disconnected")
                        async with subscriber() as sub:
                            await eventually(lambda: get_json(http, "/health"),
                                             lambda h: h["nats"]["status"] == "connected")
                            self.assertEqual((await put(http, 1, 21)).status_code, 200)
                            await get_json(http, "/channels/1/drain_code?fresh=true")
                            seq = await published(sub, session, 21)
                            async with process(registry_args, root):
                                await eventually(lambda: get_json(registry, "/devices/gaia-a"),
                                                 lambda record: record["registered"], timeout=12)
                                self.assertEqual((await put(http, 1, 22)).status_code, 200)
                                await get_json(http, "/channels/1/drain_code?fresh=true")
                                seq = await published(sub, session, 22, after=seq)
                            self.assertEqual((await put(http, 1, 23)).status_code, 200)
                            await get_json(http, "/channels/1/drain_code?fresh=true")
                            seq = await published(sub, session, 23, after=seq)
                        await eventually(lambda: get_json(http, "/health"),
                                         lambda h: h["nats"]["status"] == "disconnected")
                        self.assertEqual((await put(http, 1, 24)).status_code, 200)
                        await get_json(http, "/channels/1/drain_code?fresh=true")
                        async with process(registry_args, root):
                            await eventually(lambda: get_json(registry, "/devices/gaia-a"),
                                             lambda record: record["registered"], timeout=12)
                            async with subscriber() as sub:
                                await published(sub, session, 24, after=seq)
                                self.assertEqual((await get_json(registry, "/devices/gaia-a"))
                                                 ["registration"]["session_id"], session)
