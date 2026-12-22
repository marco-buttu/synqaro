"""Independent end-to-end UDP conformance and delivery-fault tests, revision 0.1."""

import asyncio
import errno
import re
import signal
import socket
import sys
import unittest
from unittest.mock import patch

from gaia_test_support import UdpPeer, UdpRoute
from synqaro_dummy.hardware.fictitious_gaia_receiver.client import (
    GaiaBusyError,
    GaiaCancelledError,
    GaiaClosedError,
    GaiaProtocolError,
    GaiaReceiverClient,
    GaiaRemoteError,
    GaiaSocketError,
    GaiaTimeoutError,
)
from synqaro_dummy.hardware.fictitious_gaia_receiver.model import GaiaReceiverModel
from synqaro_dummy.hardware.fictitious_gaia_receiver.server import GaiaReceiverServer


# Independent literal wire grammar and expected payloads, not the production codec.
_FRAME = re.compile(rb"#([!-~]+(?: [!-~]+)*) ([0-9a-f]{32})\n")
_TIMEOUT = 0.35


def frame(payload: bytes, rid: bytes) -> bytes:
    return b"#" + payload + b" " + rid + b"\n"


class ConformanceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.model = GaiaReceiverModel()
        self.server = GaiaReceiverServer(self.model, "127.0.0.1", 0)
        self.addAsyncCleanup(self.server.close)
        await self.server.start()
        self.raw_peer = await self.enterAsyncContext(UdpPeer())
        self.route = await self.enterAsyncContext(UdpRoute(self.server.endpoint))
        self.client = await self.open_client(self.route)
        self.ids = set()
        self.sequence = 0

    async def open_client(self, route, *, timeout=_TIMEOUT):
        client = await GaiaReceiverClient.open(*route.endpoint, timeout=timeout)
        self.addAsyncCleanup(client.close)
        return client

    def start(self, coro):
        task = asyncio.create_task(coro)

        async def settle():
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        self.addAsyncCleanup(settle)
        return task

    async def raw(self, command, expected, *, endpoint=None):
        """Observe server state with another bound peer and literal wire assertions."""
        server = self.server.endpoint if endpoint is None else endpoint
        self.sequence += 1
        rid = f"{self.sequence:032x}".encode("ascii")
        await self.raw_peer.send(frame(command, rid), server)
        data, source = await self.raw_peer.receive()
        self.assertEqual(source, server)
        self.assertEqual(data, frame(expected, rid))

    @staticmethod
    def requests(route):
        return [packet for packet in route.received if packet.direction == "request"]

    def assert_request(self, packet, command, route):
        match = _FRAME.fullmatch(packet.data)
        self.assertIsNotNone(match, packet.data)
        self.assertEqual(match[1], command)
        self.assertEqual(packet.direction, "request")
        self.assertEqual(packet.target, route.server)
        self.assertEqual(packet.source[0], "127.0.0.1")
        rid = match[2]
        self.assertEqual(rid[12:13], b"4", "UUID version must be 4")
        self.assertIn(rid[16:17], (b"8", b"9", b"a", b"b"), "UUID variant must be RFC-compatible")
        self.assertNotIn(rid, self.ids)
        self.ids.add(rid)
        return rid

    def assert_response(self, packet, request, payload, rid, route):
        self.assertEqual(packet.direction, "response")
        self.assertEqual(packet.source, route.server)
        self.assertEqual(packet.target, request.source)
        self.assertEqual(packet.data, frame(payload, rid))

    async def successful(self, command, method, args, payload, expected,
                         *, route=None, client=None):
        route = self.route if route is None else route
        client = self.client if client is None else client
        previous = len(route.received)
        result = await asyncio.wait_for(getattr(client, method)(*args), 2)
        self.assertIs(type(result), type(expected))
        self.assertEqual(result, expected)
        packets = route.received[previous:]
        self.assertEqual(len(packets), 2, packets)
        request, response = packets
        rid = self.assert_request(request, command, route)
        self.assert_response(response, request, payload, rid, route)
        return request, response, rid

    async def hold_response(self, command, method, args, payload, *,
                            route=None, client=None):
        route = self.route if route is None else route
        client = self.client if client is None else client
        previous = len(route.received)
        held = route.hold_next("response")
        task = self.start(getattr(client, method)(*args))
        response = await route.held(held)
        packets = route.received[previous:]
        self.assertEqual(len(packets), 2, packets)
        request = packets[0]
        rid = self.assert_request(request, command, route)
        self.assertIs(packets[1], response)
        self.assert_response(response, request, payload, rid, route)
        self.assertNotIn(response, route.forwarded)
        return task, request, response, rid

    async def hold_request(self, command, method, args):
        held = self.route.hold_next("request")
        task = self.start(getattr(self.client, method)(*args))
        request = await self.route.held(held)
        rid = self.assert_request(request, command, self.route)
        self.assertNotIn(request, self.route.forwarded)
        return task, request, rid

    async def outcome(self, task, error, rid, write_outcome):
        # Observe completion without cancelling the exchange. Await the
        # original task directly to preserve the CancelledError subclass and
        # metadata (a shield future would replace it with plain CancelledError).
        done, _ = await asyncio.wait((task,), timeout=2)
        self.assertIn(task, done, "Exchange did not finish before watchdog")
        with self.assertRaises(error) as caught:
            await task
        self.assertEqual(caught.exception.request_id, rid.decode("ascii"))
        self.assertEqual(caught.exception.write_outcome, write_outcome)
        return caught.exception

    async def pending(self, task):
        done, _ = await asyncio.wait((task,), timeout=0.025)
        self.assertFalse(done, "Unrelated response completed the active exchange")

    def assert_one_request(self, request, *, route=None):
        route = self.route if route is None else route
        self.assertEqual(sum(packet.data == request.data for packet in self.requests(route)), 1)

    async def assert_disabled_board_state(self):
        for channel in range(1, 11):
            index = str(channel).encode("ascii")
            drain = b"250" if channel == 1 else b"0"
            gate = {1: b"17", 10: b"1023"}.get(channel, b"0")
            for command, value in ((b"GETVD", drain), (b"GETVG", gate),
                                   (b"GETEN", b"0"), (b"GETID", b"0")):
                await self.raw(command + b" " + index, value)

    def observe_deadlines(self, deadlines):
        # Keep the actual timeout context and UDP I/O. Observe only its
        # monotonic deadline argument at the call boundary rather than
        # estimating it from wall-clock arrival or scheduler timing.
        real_timeout_at = asyncio.timeout_at
        loop = asyncio.get_running_loop()

        def observed(deadline):
            deadlines.append((deadline, loop.time()))
            return real_timeout_at(deadline)

        return patch.object(asyncio, "timeout_at", new=observed)

    def assert_deadline(self, deadlines, seconds):
        self.assertEqual(len(deadlines), 1, "The exchange must create one absolute deadline")
        deadline, observed_at = deadlines[0]
        self.assertAlmostEqual(deadline - observed_at, seconds, delta=0.08)

    async def test_default_timeout_deadline(self):
        # Omit timeout to exercise the actual default, not a test default.
        client = await GaiaReceiverClient.open(*self.route.endpoint)
        self.addAsyncCleanup(client.close)
        deadlines = []
        with self.observe_deadlines(deadlines):
            task, request, _, rid = await self.hold_response(
                b"GETVD 1", "get_drain_code", (1,), b"0", client=client,
            )
            await self.outcome(task, GaiaTimeoutError, rid, None)
        self.assert_deadline(deadlines, 0.5)
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"0", 0, client=client)
        self.assert_one_request(request)
        self.assertEqual(len(self.requests(self.route)), 2)

    async def test_end_to_end_all_methods(self):
        await self.successful(b"*IDN?", "identity", (), b"GAIA-INSPIRED RECEIVER 1",
                              "GAIA-INSPIRED RECEIVER 1")
        await self.successful(b"NAME?", "board_name", (), b"DUMMY-GAIA-RECEIVER",
                              "DUMMY-GAIA-RECEIVER")
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"0", 0)
        await self.successful(b"GETVG 10", "get_gate_code", (10,), b"0", 0)
        await self.successful(b"GETEN 1", "is_enabled", (1,), b"0", False)
        await self.successful(b"GETID 1", "get_drain_current", (1,), b"0", 0)
        await self.successful(b"SETD 1 250", "set_drain_code", (1, 250), b"1", 1)
        await self.successful(b"SETG 10 1023", "set_gate_code", (10, 1023), b"10", 10)
        await self.successful(b"SETG 1 17", "set_gate_code", (1, 17), b"1", 1)
        await self.successful(b"ENABLE 1", "enable", (1,), b"1", 1)
        await self.successful(b"GETEN 1", "is_enabled", (1,), b"1", True)
        await self.successful(b"GETID 1", "get_drain_current", (1,), b"25", 25)
        await self.raw(b"GETVD 1", b"250")
        await self.raw(b"GETVG 1", b"17")
        await self.raw(b"GETVG 10", b"1023")
        await self.raw(b"GETVD 10", b"0")
        await self.raw(b"GETEN 10", b"0")
        await self.raw(b"GETID 10", b"0")
        await self.successful(b"DISABLE 1", "disable", (1,), b"1", 1)
        await self.successful(b"GETEN 1", "is_enabled", (1,), b"0", False)
        await self.successful(b"GETID 1", "get_drain_current", (1,), b"0", 0)
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"250", 250)
        await self.successful(b"GETVG 1", "get_gate_code", (1,), b"17", 17)
        await self.assert_disabled_board_state()
        for index, voltage, literal, temperature in ((1, 2.5, b"2.5", 32), (2, 5.0, b"5", 34)):
            suffix = str(index).encode("ascii")
            await self.successful(b"GETREF " + suffix, "get_reference_voltage",
                                  (index,), literal, voltage)
            await self.successful(b"GETEMP " + suffix, "get_adc_temperature",
                                  (index,), str(temperature).encode("ascii"), temperature)
        await self.assert_disabled_board_state()
        self.model.set_channel_fault(1, True)
        for command, method, args, write_outcome in (
            (b"SETD 1 42", "set_drain_code", (1, 42), "rejected"),
            (b"GETVD 1", "get_drain_code", (1,), None),
        ):
            task, _, response, rid = await self.hold_response(
                command, method, args, b"ERROR(1100)[ERROR_HARDWARE_FAULT]",
            )
            self.route.release(response)
            err = await self.outcome(task, GaiaRemoteError, rid, write_outcome)
            self.assertEqual((err.code, err.symbol), (1100, "ERROR_HARDWARE_FAULT"))
        await self.successful(b"GETVG 10", "get_gate_code", (10,), b"1023", 1023)
        await self.successful(b"GETREF 1", "get_reference_voltage", (1,), b"2.5", 2.5)
        self.model.set_channel_fault(1, False)
        await self.raw(b"GETVD 1", b"250")
        await self.raw(b"GETVG 1", b"17")
        await self.raw(b"GETEN 1", b"0")
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"250", 250)

    async def test_lost_response_and_lost_request(self):
        await self.successful(b"SETD 1 10", "set_drain_code", (1, 10), b"1", 1)
        task, request, response, rid = await self.hold_response(
            b"SETD 1 250", "set_drain_code", (1, 250), b"1",
        )
        # Actual server response proves execution before suppression.
        await self.raw(b"GETVD 1", b"250")
        await self.outcome(task, GaiaTimeoutError, rid, "unknown")
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"250", 250)
        self.assertNotIn(response, self.route.forwarded)
        self.assert_one_request(request)
        dropped, request2, rid2 = await self.hold_request(b"SETD 1 300", "set_drain_code", (1, 300))
        await self.outcome(dropped, GaiaTimeoutError, rid2, "unknown")
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"250", 250)
        await self.raw(b"GETVD 1", b"250")
        self.assertNotIn(request2, self.route.forwarded)
        self.assert_one_request(request2)
        self.assertEqual(len(self.requests(self.route)), 5)

    async def test_delayed_request_after_readback(self):
        await self.successful(b"SETD 1 250", "set_drain_code", (1, 250), b"1", 1)
        task, request, rid = await self.hold_request(b"SETD 1 400", "set_drain_code", (1, 400))
        await self.outcome(task, GaiaTimeoutError, rid, "unknown")
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"250", 250)
        held = self.route.hold_next("response")
        self.route.release(request)
        late = await self.route.held(held)
        self.assert_response(late, request, b"1", rid, self.route)
        await self.raw(b"GETVD 1", b"400")
        self.route.release(late)
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"400", 400)
        self.assert_one_request(request)
        self.assertEqual(len(self.requests(self.route)), 4)

    async def test_unrelated_frames_and_fixed_deadline(self):
        _, previous, previous_id = await self.successful(b"ENABLE 1", "enable", (1,), b"1", 1)
        task, request, response, rid = await self.hold_response(
            b"SETD 1 52", "set_drain_code", (1, 52), b"1",
        )
        async with UdpPeer() as foreign:
            await foreign.send(response.data, request.source)
            await self.pending(task)
            self.route.inject(frame(b"1", b"f" * 32 if rid != b"f" * 32 else b"e" * 32), request.source)
            await self.pending(task)
            self.route.inject(b"#1  " + rid + b"\n", request.source)
            await self.pending(task)
            self.assertNotEqual(previous_id, rid)
            self.route.release(previous)
            await self.pending(task)
        self.route.release(response)
        self.assertEqual(await asyncio.wait_for(task, 2), 1)
        self.assert_one_request(request)

        deadlines = []
        with self.observe_deadlines(deadlines):
            timed, timed_request, held, timed_id = await self.hold_response(
                b"SETD 1 53", "set_drain_code", (1, 53), b"1",
            )
            noise_count = 0
            async with UdpPeer() as foreign:
                async def noisy():
                    nonlocal noise_count
                    while True:
                        await foreign.send(held.data, timed_request.source)
                        self.route.inject(b"#1  " + timed_id + b"\n", timed_request.source)
                        self.route.release(response)
                        noise_count += 1
                        await asyncio.sleep(0.02)

                noise = self.start(noisy())
                try:
                    # Continuous noise lasts until the client's own deadline or the
                    # generous outer watchdog. A reset-on-noise client cannot finish.
                    await self.outcome(timed, GaiaTimeoutError, timed_id, "unknown")
                finally:
                    noise.cancel()
                    await asyncio.gather(noise, return_exceptions=True)
        self.assert_deadline(deadlines, _TIMEOUT)
        self.assertGreaterEqual(noise_count, 2)
        self.assertNotIn(held, self.route.forwarded)
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"53", 53)
        self.assert_one_request(timed_request)
        self.assertEqual(len(self.requests(self.route)), 4)

    async def test_delayed_duplicate_corrupt_response(self):
        timed, original_req, old, old_id = await self.hold_response(
            b"SETD 1 250", "set_drain_code", (1, 250), b"1",
        )
        await self.outcome(timed, GaiaTimeoutError, old_id, "unknown")
        current, current_req, fresh, current_id = await self.hold_response(
            b"GETVD 1", "get_drain_code", (1,), b"250",
        )
        self.route.release(old)
        self.route.release(old)
        await self.pending(current)
        self.assertNotEqual(old_id, current_id)
        self.route.release(fresh)
        self.assertEqual(await asyncio.wait_for(current, 2), 250)
        self.assert_one_request(original_req)
        self.assert_one_request(current_req)

        corrupt, original, normal, rid = await self.hold_response(
            b"SETD 1 300", "set_drain_code", (1, 300), b"1",
        )
        self.route.release(normal, data=frame(b"2", rid))
        await self.outcome(corrupt, GaiaProtocolError, rid, "unknown")
        await self.raw(b"GETVD 1", b"300")
        await self.successful(b"SETD 1 301", "set_drain_code", (1, 301), b"1", 1)
        replay = self.route.hold_next("response")
        # Send exact original request bytes from the same server-facing peer.
        self.route.inject(original.data, self.server.endpoint)
        cached = await self.route.held(replay)
        self.assert_response(cached, original, b"1", rid, self.route)
        self.assertEqual(cached.data, normal.data)
        await self.raw(b"GETVD 1", b"301")
        self.assert_one_request(original)

        malformed, request, valid, rid2 = await self.hold_response(
            b"SETD 1 302", "set_drain_code", (1, 302), b"1",
        )
        self.route.release(valid, data=b"#1  " + rid2 + b"\n")
        await self.pending(malformed)
        self.route.release(valid)
        self.assertEqual(await asyncio.wait_for(malformed, 2), 1)
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"302", 302)
        self.assert_one_request(request)
        self.assertEqual(len(self.requests(self.route)), 6)

    async def test_close_and_recovery_integration(self):
        cancelled, request, response, rid = await self.hold_response(
            b"SETD 1 401", "set_drain_code", (1, 401), b"1",
        )
        cancelled.cancel()
        await self.outcome(cancelled, GaiaCancelledError, rid, "unknown")
        self.route.release(response)
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"401", 401)
        self.assert_one_request(request)

        closed, request2, _, rid2 = await self.hold_response(
            b"SETD 1 402", "set_drain_code", (1, 402), b"1",
        )
        await self.client.close()
        await self.outcome(closed, GaiaClosedError, rid2, "unknown")
        await self.client.close()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(request2.source)
        with self.assertRaises(GaiaClosedError) as caught:
            await self.client.set_drain_code(1, 999)
        self.assertIsNone(caught.exception.request_id)
        self.assertEqual(caught.exception.write_outcome, "not_sent")
        self.assert_one_request(request2)
        replacement = await self.open_client(self.route)
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"402", 402, client=replacement)

        # Hold the real server ACK and inject a receive-side OSError only
        # at the production client's socket I/O boundary, after actual receipt.
        loop = asyncio.get_running_loop()
        received = self.route.hold_next("response")
        failed_sockets = []

        async def fail_receive(sock, size):
            failed_sockets.append(sock)
            await self.route.held(received)
            raise OSError(errno.EIO, "Injected receive failure")

        previous = len(self.route.received)
        # No other raw peer receives while this boundary is patched.
        with patch.object(loop, "sock_recvfrom", new=fail_receive):
            failed = self.start(replacement.set_drain_code(1, 403))
            ack = await self.route.held(received)
            self.assertEqual(len(self.route.received[previous:]), 2)
            request3 = self.route.received[previous]
            rid3 = self.assert_request(request3, b"SETD 1 403", self.route)
            self.assert_response(ack, request3, b"1", rid3, self.route)
            await self.outcome(failed, GaiaSocketError, rid3, "unknown")
        self.assertEqual(len(failed_sockets), 1)
        self.assertEqual(failed_sockets[0].fileno(), -1)
        count = len(self.requests(self.route))
        with self.assertRaises(GaiaSocketError) as caught:
            await replacement.set_drain_code(1, 999)
        self.assertEqual(caught.exception.write_outcome, "not_sent")
        self.assertIsNone(caught.exception.request_id)
        await replacement.reopen()
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"403", 403, client=replacement)
        self.assertEqual(len(self.requests(self.route)), count + 1)
        self.assert_one_request(request3)
        await self.raw(b"GETVD 1", b"403")
        self.assertEqual(len(self.requests(self.route)), 6)

    async def test_concurrent_clients(self):
        other_route = await self.enterAsyncContext(UdpRoute(self.server.endpoint))
        other_client = await self.open_client(other_route)
        task, request, response, rid = await self.hold_response(
            b"SETD 1 601", "set_drain_code", (1, 601), b"1",
        )
        with self.assertRaises(GaiaBusyError) as caught:
            await self.client.set_drain_code(1, 999)
        self.assertIsNone(caught.exception.request_id)
        self.assertEqual(caught.exception.write_outcome, "not_sent")
        # Receipt of the first ACK proves server execution before the second
        # write. This does not assume order based on caller scheduling.
        other_request, _, _ = await self.successful(
            b"SETD 1 602", "set_drain_code", (1, 602), b"1", 1,
            route=other_route, client=other_client,
        )
        self.assertNotEqual(request.source, other_request.source)
        self.assertNotEqual(self.route.endpoint, other_route.endpoint)
        self.assertFalse(task.done())
        await self.raw(b"GETVD 1", b"602")
        self.route.release(response)
        self.assertEqual(await asyncio.wait_for(task, 2), 1)
        await self.successful(b"GETVD 1", "get_drain_code", (1,), b"602", 602)
        self.assertEqual(len(self.requests(self.route)), 2)
        self.assertEqual(len(self.requests(other_route)), 1)
        self.assert_one_request(request)

    async def test_foreground_simulator_with_typed_client(self):
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "synqaro_dummy.hardware.fictitious_gaia_receiver",
            "--host", "127.0.0.1", "--port", "0",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )

        async def cleanup():
            if process.returncode is None:
                process.kill()
                await asyncio.wait_for(process.communicate(), 5)

        self.addAsyncCleanup(cleanup)
        line = await asyncio.wait_for(process.stdout.readline(), 5)
        self.assertRegex(line, rb"^Listening on 127\.0\.0\.1:[0-9]+\n$")
        port = int(line.split(b":")[-1])
        self.assertGreater(port, 0)
        endpoint = ("127.0.0.1", port)
        async with UdpRoute(endpoint) as route:
            client = await self.open_client(route)
            await self.successful(b"NAME?", "board_name", (), b"DUMMY-GAIA-RECEIVER",
                                  "DUMMY-GAIA-RECEIVER", route=route, client=client)
            task, request, _, rid = await self.hold_response(
                b"SETG 1 42", "set_gate_code", (1, 42), b"1",
                route=route, client=client,
            )
            await self.outcome(task, GaiaTimeoutError, rid, "unknown")
            await self.successful(b"GETVG 1", "get_gate_code", (1,), b"42", 42,
                                  route=route, client=client)
            await self.raw(b"GETVG 1", b"42", endpoint=endpoint)
            self.assert_one_request(request, route=route)
            self.assertEqual(len(self.requests(route)), 3)
            await client.close()
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind(request.source)
            route_endpoint = route.endpoint
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(route_endpoint)
        process.send_signal(signal.SIGINT)
        stdout, stderr = await asyncio.wait_for(process.communicate(), 5)
        self.assertEqual(process.returncode, 0, stderr.decode(errors="replace"))
        self.assertEqual(stdout, b"")
        self.assertEqual(stderr, b"")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(endpoint)
