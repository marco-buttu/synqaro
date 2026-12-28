"""Real loopback lifecycle and passive public interface acceptance tests."""

import asyncio
import errno
import json
import os
from pathlib import Path
import re
import signal
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID

import httpx

from gaia_device_test_support import device_http, routed_simulator, wait_ready
from gaia_test_support import UdpPeer
from synqaro_dummy.devices.gaia_receiver.config import ConfigurationStore
from synqaro_dummy.hardware.fictitious_gaia_receiver.client import GaiaBusyError


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def capture(self, peer, command, *, timeout=1):
        data, source = await peer.receive(timeout)
        match = re.fullmatch(rb"#" + re.escape(command) + rb" ([0-9a-f]{32})\n", data)
        self.assertIsNotNone(match, data)
        return match[1], source

    async def reply(self, peer, source, request_id, value):
        await peer.send(b"#" + value + b" " + request_id + b"\n", source)

    async def test_identity_and_passive_endpoints(self):
        async with UdpPeer() as peer, device_http(peer.endpoint) as (device, http):
            first, source = await self.capture(peer, b"*IDN?")
            self.assertFalse((await http.get("/health")).json()["device"]["ready"])
            await self.reply(peer, source, first, b"GAIA-INSPIRED RECEIVER 1")
            second, source = await self.capture(peer, b"NAME?")
            self.assertNotEqual(first, second)
            self.assertFalse((await http.get("/health")).json()["device"]["ready"])
            await self.reply(peer, source, second, b"DUMMY-GAIA-RECEIVER")
            health = await wait_ready(http)
            self.assertEqual(health, {"device": {"health": "degraded", "ready": True},
                "hardware": {"connected": True, "health": "unknown"}, "nats": {"status": "disconnected"}})
            description = (await http.get("/description")).json()
            UUID(description["session_id"])
            self.assertEqual(description, {"name": "gaia-a", "category": "receiver",
                "hardware_model": "fictitious_gaia_receiver", "device_version": "0.1.0",
                "api_version": "1", "openapi": "/openapi.json", "session_id": device.session_id})
            state = (await http.get("/state")).json()
            for key, value in (("identity", "GAIA-INSPIRED RECEIVER 1"), ("board_name", "DUMMY-GAIA-RECEIVER")):
                obs = state["status"][key]
                self.assertEqual((obs["quality"], obs["value"], obs["acquired_at"]), ("valid", value, None))
                self.assertTrue(obs["received_at"].endswith("Z"))
            self.assertEqual(state, (await http.get("/state")).json())
            config = (await http.get("/configuration")).json()
            updated = await http.patch("/configuration", json={"configuration_revision": 1,
                        "drain_code": {"cache_ttl_ms": 0}})
            self.assertEqual(updated.status_code, 200)
            self.assertEqual(updated.json()["configuration_revision"], 2)
            self.assertEqual(updated.json()["drain_code"]["cache_ttl_ms"], 0)
            self.assertNotIn("udp_host", config)
            conflict = await http.patch("/configuration", json={"configuration_revision": 1})
            self.assertEqual(conflict.status_code, 409)
            self.assertEqual(conflict.json()["error"]["code"], "CONFIGURATION_REVISION_MISMATCH")
            bad = await http.patch("/configuration", json={"configuration_revision": 2, "udp_host": "private-secret"})
            self.assertEqual(bad.status_code, 422)
            self.assertNotIn("private-secret", bad.text)
            self.assertEqual(bad.headers["X-Correlation-ID"], bad.json()["error"]["correlation_id"])
            with patch("synqaro.device.configuration.os.replace", side_effect=OSError("private-secret")):
                failed = await http.patch("/configuration", json={"configuration_revision": 2,
                                          "health_publication_period_ms": 500})
            self.assertEqual(failed.status_code, 500)
            self.assertEqual(failed.json()["error"]["code"], "CONFIGURATION_SAVE_FAILED")
            self.assertNotIn("private-secret", failed.text)
            self.assertEqual((await http.get("/configuration")).json(), updated.json())
            duplicate = await http.patch("/configuration", content='{"configuration_revision":2,"status":{"cache_ttl_ms":1,"cache_ttl_ms":2}}',
                                         headers={"Content-Type": "application/json"})
            self.assertEqual(duplicate.status_code, 422)
            malformed = await http.patch("/configuration", content=b'{"x":"\xff"}',
                                         headers={"Content-Type": "application/json"})
            self.assertEqual(malformed.status_code, 422)
            self.assertEqual(malformed.json()["error"]["code"], "INVALID_REQUEST")
            with self.assertRaises(TimeoutError):
                await peer.receive(0.05)

    async def test_wrong_or_unavailable_peer(self):
        async with UdpPeer() as peer, device_http(peer.endpoint, udp_timeout_ms=100) as (_, http):
            first, source = await self.capture(peer, b"*IDN?")
            await self.reply(peer, source, first, b"WRONG DEVICE")
            self.assertEqual((await http.get("/description")).status_code, 200)
            self.assertFalse((await http.get("/health")).json()["device"]["ready"])
            with self.assertRaises(TimeoutError):
                await peer.receive(0.8)
            second, _ = await self.capture(peer, b"*IDN?", timeout=1.2)
            # Drop this reply. Recovery must use a new ID and revalidate both readings.
            third, source = await self.capture(peer, b"*IDN?", timeout=1.8)
            self.assertEqual(len({first, second, third}), 3)
            self.assertIsNone((await http.get("/state")).json()["status"]["identity"]["value"])
            await self.reply(peer, source, third, b"GAIA-INSPIRED RECEIVER 1")
            fourth, source = await self.capture(peer, b"NAME?")
            self.assertNotIn(fourth, (first, second, third))
            await self.reply(peer, source, fourth, b"DUMMY-GAIA-RECEIVER")
            await wait_ready(http)

    async def test_socket_failure_reopens_before_fresh_identity(self):
        async with UdpPeer() as peer:
            loop = asyncio.get_running_loop()
            send = loop.sock_sendto
            failed = []
            attempted = asyncio.Event()

            async def fail_first_send(sock, data, target):
                if target == peer.endpoint and not failed:
                    failed.append((sock, data))
                    attempted.set()
                    raise OSError(errno.EIO, "Injected local send failure")
                return await send(sock, data, target)

            with patch.object(loop, "sock_sendto", new=fail_first_send):
                async with device_http(peer.endpoint) as (_, http):
                    await asyncio.wait_for(attempted.wait(), 1)
                    self.assertFalse((await http.get("/health")).json()["device"]["ready"])
                    with self.assertRaises(TimeoutError):
                        await peer.receive(0.7)
                    old_socket, old_packet = failed[0]
                    self.assertEqual(old_socket.fileno(), -1)
                    failed_id = re.fullmatch(rb"#\*IDN\? ([0-9a-f]{32})\n", old_packet)[1]
                    new_id, source = await self.capture(peer, b"*IDN?", timeout=1.5)
                    self.assertNotEqual(failed_id, new_id)
                    await self.reply(peer, source, new_id, b"GAIA-INSPIRED RECEIVER 1")
                    board_id, source = await self.capture(peer, b"NAME?")
                    self.assertNotIn(board_id, (failed_id, new_id))
                    await self.reply(peer, source, board_id, b"DUMMY-GAIA-RECEIVER")
                    await wait_ready(http)

    async def test_periodic_loss_and_hot_timing_change(self):
        async with UdpPeer() as peer, device_http(peer.endpoint, udp_timeout_ms=100) as (_, http):
            first, source = await self.capture(peer, b"*IDN?")
            await self.reply(peer, source, first, b"GAIA-INSPIRED RECEIVER 1")
            second, source = await self.capture(peer, b"NAME?")
            await self.reply(peer, source, second, b"DUMMY-GAIA-RECEIVER")
            await wait_ready(http)
            with self.assertRaises(TimeoutError):
                await peer.receive(0.05)
            updated = await http.patch("/configuration", json={"configuration_revision": 1,
                                       "status": {"acquisition_period_ms": 20}})
            self.assertEqual(updated.status_code, 200)
            periodic, source = await self.capture(peer, b"*IDN?")
            self.assertNotIn(periodic, (first, second))
            await self.reply(peer, source, periodic, b"GAIA-INSPIRED RECEIVER 1")
            periodic_name, _ = await self.capture(peer, b"NAME?")
            # Leave this periodic exchange unanswered.
            async with asyncio.timeout(1):
                while (await http.get("/health")).json()["device"]["ready"]:
                    await asyncio.sleep(0.01)
            state = (await http.get("/state")).json()
            self.assertIsNone(state["status"]["identity"]["value"])
            self.assertIsNone(state["status"]["board_name"]["value"])
            self.assertFalse((await http.get("/health")).json()["hardware"]["connected"])
            with self.assertRaises(TimeoutError):
                await peer.receive(0.6)
            # Changing timing must not bypass the minimum recovery interval.
            updated = await http.patch("/configuration", json={"configuration_revision": 2,
                                       "status": {"acquisition_period_ms": 60000}})
            self.assertEqual(updated.status_code, 200)
            recovery, source = await self.capture(peer, b"*IDN?", timeout=1.5)
            self.assertNotIn(recovery, (first, second, periodic, periodic_name))
            await self.reply(peer, source, recovery, b"GAIA-INSPIRED RECEIVER 1")
            recovered_name, source = await self.capture(peer, b"NAME?")
            self.assertNotIn(recovered_name, (first, second, periodic, periodic_name, recovery))
            await self.reply(peer, source, recovered_name, b"DUMMY-GAIA-RECEIVER")
            await wait_ready(http)

    async def test_unexpected_local_client_failure_is_fatal(self):
        async with UdpPeer() as peer:
            attempts = 0
            async def broken_factory(host, port, *, timeout):
                nonlocal attempts
                attempts += 1
                raise GaiaBusyError("Unexpected internal client ownership conflict")
            async with device_http(peer.endpoint, client_factory=broken_factory) as (_, http):
                async with asyncio.timeout(0.5):
                    while (await http.get("/health")).json()["device"]["health"] != "unhealthy":
                        await asyncio.sleep(0.01)
                self.assertFalse((await http.get("/health")).json()["device"]["ready"])
                with self.assertRaises(TimeoutError):
                    await peer.receive(1.1)
                self.assertEqual(attempts, 1)

    async def test_close_during_long_startup_exchange(self):
        async with UdpPeer() as peer:
            async with device_http(peer.endpoint, udp_timeout_ms=60000) as (device, http):
                _, source = await self.capture(peer, b"*IDN?")
                self.assertFalse((await http.get("/health")).json()["device"]["ready"])
                loop = asyncio.get_running_loop()
                started = loop.time()
                await asyncio.wait_for(device.close(), 2.5)
                self.assertLess(loop.time() - started, 2)
                self.assertFalse(device.health().device.ready)
                # The old client's ephemeral UDP port must have been released.
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    sock.bind(("0.0.0.0", source[1]))
                with self.assertRaises(TimeoutError):
                    await peer.receive(0.05)

    async def test_distinct_process_session(self):
        async with routed_simulator() as (_, route):
            async with device_http(route.endpoint) as (_, http):
                await wait_ready(http)
                old = (await http.get("/description")).json()["session_id"]
            barrier = route.hold_next("request")
            async with device_http(route.endpoint) as (_, http):
                await route.held(barrier)
                new = (await http.get("/description")).json()["session_id"]
                self.assertNotEqual(old, new)
                state = (await http.get("/state")).json()
                self.assertEqual(state["session_id"], new)
                self.assertIsNone(state["status"]["identity"]["value"])
                self.assertIsNone(state["status"]["board_name"]["received_at"])

    async def test_init_run_and_cleanup(self):
        async with routed_simulator() as (simulator, route):
            with TemporaryDirectory() as directory, socket.socket() as offline_broker:
                # Hold a private, non-listening endpoint for the full process test.
                offline_broker.bind(("127.0.0.1", 0))
                path = Path(directory) / "device.json"
                with socket.socket() as reserved:
                    reserved.bind(("127.0.0.1", 0))
                    port = reserved.getsockname()[1]
                root = Path(__file__).resolve().parents[3]
                env = {**os.environ, "HOME": directory, "XDG_CONFIG_HOME": directory,
                       "PYTHONPATH": os.pathsep.join(str(root / part) for part in ("src", "systems/dummy/src"))}
                async def launch(*args):
                    return await asyncio.create_subprocess_exec(
                        sys.executable, "-m", "synqaro_dummy.devices.gaia_receiver", *args,
                        "--device-config", str(path), cwd=directory, env=env,
                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
                async def finish(process):
                    try:
                        stdout, stderr = await asyncio.wait_for(process.communicate(), 8)
                        return process.returncode, stdout + stderr
                    finally:
                        if process.returncode is None:
                            process.kill()
                            await process.communicate()
                args = ("init", "gaia-a", "--udp-host", route.endpoint[0],
                        "--udp-port", str(route.endpoint[1]), "--http-port", str(port))
                code, output = await finish(await launch(*args))
                self.assertEqual(code, 0, output)
                original = path.read_bytes()
                self.assertEqual(route.received, [])
                code, output = await finish(await launch(*args))
                self.assertNotEqual(code, 0, output)
                self.assertEqual(path.read_bytes(), original)
                path.write_text(json.dumps({**json.loads(original), "udp_port": 0}))
                code, output = await finish(await launch("run", "gaia-a"))
                self.assertNotEqual(code, 0, output)
                self.assertEqual(route.received, [])
                path.write_text(json.dumps({**json.loads(original),
                                            "nats_url": f"nats://127.0.0.1:{offline_broker.getsockname()[1]}"}))
                code, output = await finish(await launch("run", "gaia-a", "--registry-url", "http://127.0.0.1:8000"))
                self.assertNotEqual(code, 0, output)
                code, output = await finish(await launch("run", "gaia-a", "--registry-url", "http://127.0.0.1:8000",
                                                       "--advertise-url", f"http://127.0.0.1:{port % 65535 + 1}"))
                self.assertNotEqual(code, 0, output)
                self.assertEqual(route.received, [])
                process = await launch("run", "gaia-a")
                try:
                    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=0.5, trust_env=False) as http:
                        async with asyncio.timeout(8):
                            while True:
                                try:
                                    await wait_ready(http, timeout=0.5)
                                    break
                                except (httpx.TransportError, TimeoutError):
                                    self.assertIsNone(process.returncode)
                                    await asyncio.sleep(0.05)
                        old_session = (await http.get("/description")).json()["session_id"]
                    with self.assertRaises(ValueError):
                        with ConfigurationStore(path, "gaia-a").locked():
                            self.fail("Running process did not retain the file lock")
                    self.assertTrue(any(packet.direction == "request" for packet in route.received))
                    process.send_signal(signal.SIGINT)
                    code, output = await finish(process)
                    self.assertIn(code, (0, -signal.SIGINT), output)
                finally:
                    if process.returncode is None:
                        process.kill()
                        await process.communicate()
                with ConfigurationStore(path, "gaia-a").locked() as store:
                    store.load()
                held = route.hold_next("request")
                restarted = await launch("run", "gaia-a")
                try:
                    packet = await asyncio.wait_for(asyncio.shield(held), 5)
                    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=0.5, trust_env=False) as http:
                        async with asyncio.timeout(5):
                            while True:
                                try:
                                    description = (await http.get("/description")).json()
                                    break
                                except httpx.TransportError:
                                    await asyncio.sleep(0.01)
                        self.assertNotEqual(description["session_id"], old_session)
                        state = (await http.get("/state")).json()
                        self.assertIsNone(state["status"]["board_name"]["received_at"])
                        self.assertFalse((await http.get("/health")).json()["device"]["ready"])
                        route.release(packet)
                    restarted.send_signal(signal.SIGINT)
                    code, output = await finish(restarted)
                    self.assertIn(code, (0, -signal.SIGINT), output)
                finally:
                    if restarted.returncode is None:
                        restarted.kill()
                        await restarted.communicate()
                async with UdpPeer() as peer:
                    rid = b"0123456789abcdef0123456789abcdef"
                    await peer.send(b"#*IDN? " + rid + b"\n", simulator.endpoint)
                    data, _ = await peer.receive()
                    self.assertEqual(data, b"#GAIA-INSPIRED RECEIVER 1 " + rid + b"\n")
