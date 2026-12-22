"""Independent scripted-UDP-peer tests for the Gaia-inspired typed client."""

import asyncio
import errno
import re
import socket
import unittest
from unittest.mock import patch

from gaia_test_support import UdpPeer


# Test literals are deliberately independent of the production codec.
_REQUEST = re.compile(rb"#([!-~]+(?: [!-~]+)*) ([0-9a-f]{32})\n")


def reply(payload: bytes, request_id: bytes) -> bytes:
    return b"#" + payload + b" " + request_id + b"\n"


async def settle(task):
    if not task.done():
        task.cancel()
    await asyncio.gather(task, return_exceptions=True)


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from synqaro_dummy.hardware.fictitious_gaia_receiver import client
        self.api = client
        self.peer = await self.enterAsyncContext(UdpPeer())
        self.ids = set()
        self.client = await self.open_client()

    async def open_client(self, **kwargs):
        client = await self.api.GaiaReceiverClient.open(*self.peer.endpoint, **kwargs)
        self.addAsyncCleanup(client.close)
        return client

    async def assert_no_packet(self, peer=None, timeout=0.04):
        peer = self.peer if peer is None else peer
        with self.assertRaises(TimeoutError):
            await peer.receive(timeout)

    async def capture(self, command):
        packet, source = await self.peer.receive()
        match = _REQUEST.fullmatch(packet)
        self.assertIsNotNone(match, packet)
        self.assertEqual(match[1], command)
        request_id = match[2]
        self.assertNotIn(request_id, self.ids)
        self.ids.add(request_id)
        self.assertEqual(len(packet), len(command) + 35)
        return request_id, source

    async def start_call(self, command, method, *args, client=None):
        target = self.client if client is None else client
        task = asyncio.create_task(getattr(target, method)(*args))
        self.addAsyncCleanup(settle, task)
        rid, source = await self.capture(command)
        return task, rid, source

    async def exchange(self, command, method, args, payload, expected, *, client=None):
        task, rid, source = await self.start_call(command, method, *args, client=client)
        await self.peer.send(reply(payload, rid), source)
        result = await asyncio.wait_for(task, 1)
        self.assertIs(type(result), type(expected))
        self.assertEqual(result, expected)
        return rid, source

    def assert_error(self, error, outcome, rid=None):
        self.assertEqual(error.write_outcome, outcome)
        self.assertEqual(error.request_id, None if rid is None else rid.decode("ascii"))

    async def test_typed_methods_and_wire(self):
        # Opening is local-only; no discovery, identification or handshake.
        await self.assert_no_packet()
        cases = (
            (b"*IDN?", "identity", (), b"GAIA-INSPIRED RECEIVER 1", "GAIA-INSPIRED RECEIVER 1"),
            (b"NAME?", "board_name", (), b"DUMMY-GAIA-RECEIVER", "DUMMY-GAIA-RECEIVER"),
            (b"SETD 1 0", "set_drain_code", (1, 0), b"1", 1),
            (b"SETD 10 1023", "set_drain_code", (10, 1023), b"10", 10),
            (b"SETG 10 0", "set_gate_code", (10, 0), b"10", 10),
            (b"SETG 1 1023", "set_gate_code", (1, 1023), b"1", 1),
            (b"GETVD 1", "get_drain_code", (1,), b"0", 0),
            (b"GETVD 10", "get_drain_code", (10,), b"1023", 1023),
            (b"GETVG 10", "get_gate_code", (10,), b"0", 0),
            (b"GETVG 1", "get_gate_code", (1,), b"1023", 1023),
            (b"ENABLE 1", "enable", (1,), b"1", 1),
            (b"DISABLE 10", "disable", (10,), b"10", 10),
            (b"GETEN 1", "is_enabled", (1,), b"1", True),
            (b"GETEN 10", "is_enabled", (10,), b"0", False),
            (b"GETID 1", "get_drain_current", (1,), b"25", 25),
            (b"GETID 10", "get_drain_current", (10,), b"0", 0),
            (b"GETREF 1", "get_reference_voltage", (1,), b"2.5", 2.5),
            (b"GETREF 2", "get_reference_voltage", (2,), b"5", 5.0),
            (b"GETEMP 1", "get_adc_temperature", (1,), b"32", 32),
            (b"GETEMP 2", "get_adc_temperature", (2,), b"34", 34),
        )
        endpoint = None
        for command, method, args, response, expected in cases:
            with self.subTest(method=method, args=args):
                _, source = await self.exchange(command, method, args, response, expected)
                if endpoint is None:
                    endpoint = source
                self.assertEqual(source, endpoint, "one healthy client owns one UDP endpoint")
        await self.assert_no_packet()

    async def test_invalid_local_input(self):
        for value in (True, False, 0, 11, -1, 1.0, "1", None):
            for method in ("get_drain_code", "get_gate_code", "is_enabled", "get_drain_current",
                           "enable", "disable"):
                with self.subTest(method=method, value=value):
                    with self.assertRaises(self.api.GaiaInputError) as caught:
                        await getattr(self.client, method)(value)
                    self.assert_error(caught.exception, "not_sent" if method in ("enable", "disable") else None)
            for method in ("set_drain_code", "set_gate_code"):
                with self.subTest(method=method, channel=value):
                    with self.assertRaises(self.api.GaiaInputError) as caught:
                        await getattr(self.client, method)(value, 0)
                    self.assert_error(caught.exception, "not_sent")
        for value in (True, False, -1, 1024, 1.0, "1", None):
            for method in ("set_drain_code", "set_gate_code"):
                with self.subTest(method=method, code=value):
                    with self.assertRaises(self.api.GaiaInputError) as caught:
                        await getattr(self.client, method)(1, value)
                    self.assert_error(caught.exception, "not_sent")
        for value in (True, False, 0, 3, -1, 1.0, "1", None):
            for method in ("get_reference_voltage", "get_adc_temperature"):
                with self.subTest(method=method, index=value):
                    with self.assertRaises(self.api.GaiaInputError) as caught:
                        await getattr(self.client, method)(value)
                    self.assert_error(caught.exception, None)
        for host in ("localhost", "", "::1", "127.0.0.999", "0.0.0.0",
                     "224.0.0.1", "255.255.255.255", "127.255.255.255", 123):
            with self.subTest(host=host):
                with self.assertRaises(self.api.GaiaInputError) as caught:
                    await self.api.GaiaReceiverClient.open(host, self.peer.endpoint[1])
                self.assert_error(caught.exception, None)
        for port in (True, 0, -1, 65536, 1.0, "12400", None):
            with self.subTest(port=port):
                with self.assertRaises(self.api.GaiaInputError):
                    await self.api.GaiaReceiverClient.open("127.0.0.1", port)
        for timeout in (True, False, 0, -1, float("nan"), float("inf"),
                        float("-inf"), "0.5", None, 10**1000):
            with self.subTest(timeout=timeout):
                with self.assertRaises(self.api.GaiaInputError):
                    await self.api.GaiaReceiverClient.open(*self.peer.endpoint, timeout=timeout)
        await self.assert_no_packet()
        await self.exchange(b"GETVD 1", "get_drain_code", (1,), b"123", 123)

    async def test_client_close(self):
        await self.assert_no_packet()
        _, source = await self.exchange(b"NAME?", "board_name", (), b"DUMMY-GAIA-RECEIVER",
                                        "DUMMY-GAIA-RECEIVER")
        await self.client.close()
        await self.client.close()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(source)
        with self.assertRaises(self.api.GaiaClosedError) as caught:
            await self.client.set_drain_code(1, 17)
        self.assert_error(caught.exception, "not_sent")
        with self.assertRaises(self.api.GaiaClosedError) as caught:
            await self.client.identity()
        self.assert_error(caught.exception, None)
        with self.assertRaises(self.api.GaiaClosedError):
            await self.client.reopen()
        await self.assert_no_packet()

    async def test_known_errors_and_validation(self):
        errors = (
            (1101, "ERROR_REQUEST_ID_CONFLICT", b"ERROR(1101)[ERROR_REQUEST_ID_CONFLICT]"),
            (1001, "ERROR_COMMAND_UNKNOWN", b"ERROR(1001)[ERROR_COMMAND_UNKNOWN]"),
            (1000, "ERROR_ARGS_NOT_VALID", b"ERROR(1000)[ERROR_ARGS_NOT_VALID]"),
            (1002, "ERROR_FIRST_ARG_NOT_NUMBER", b"ERROR(1002)[ERROR_FIRST_ARG_NOT_NUMBER]"),
            (1003, "ERROR_FIRST_ARG_OUT_OF_RANGE", b"ERROR(1003)[ERROR_FIRST_ARG_OUT_OF_RANGE]"),
            (1009, "ERROR_SECOND_ARG_NOT_NUMBER", b"ERROR(1009)[ERROR_SECOND_ARG_NOT_NUMBER]"),
            (1010, "ERROR_SECOND_ARG_OUT_OF_RANGE", b"ERROR(1010)[ERROR_SECOND_ARG_OUT_OF_RANGE]"),
            (1100, "ERROR_HARDWARE_FAULT", b"ERROR(1100)[ERROR_HARDWARE_FAULT]"),
        )
        for code, symbol, payload in errors:
            with self.subTest(code=code):
                task, rid, source = await self.start_call(b"SETD 1 17", "set_drain_code", 1, 17)
                await self.peer.send(reply(payload, rid), source)
                with self.assertRaises(self.api.GaiaRemoteError) as caught:
                    await task
                self.assertEqual((caught.exception.code, caught.exception.symbol), (code, symbol))
                self.assert_error(caught.exception, "rejected", rid)
        task, rid, source = await self.start_call(b"GETVD 1", "get_drain_code", 1)
        await self.peer.send(reply(b"ERROR(1100)[ERROR_HARDWARE_FAULT]", rid), source)
        with self.assertRaises(self.api.GaiaRemoteError) as caught:
            await task
        self.assert_error(caught.exception, None, rid)
        await self.assert_no_packet()
        await self.exchange(b"GETVD 1", "get_drain_code", (1,), b"17", 17)

    async def test_invalid_matching_payloads(self):
        cases = (
            (b"SETD 1 17", "set_drain_code", (1, 17), b"2", "unknown"),
            (b"SETG 10 8", "set_gate_code", (10, 8), b"010", "unknown"),
            (b"ENABLE 1", "enable", (1,), b"+1", "unknown"),
            (b"DISABLE 1", "disable", (1,), b"1 1", "unknown"),
            (b"SETD 1 17", "set_drain_code", (1, 17), b"ERROR(9999)[ERROR_HARDWARE_FAULT]", "unknown"),
            (b"SETD 1 17", "set_drain_code", (1, 17), b"ERROR(1100)[ERROR_COMMAND_UNKNOWN]", "unknown"),
            (b"SETD 1 17", "set_drain_code", (1, 17), b"ERROR(01100)[ERROR_HARDWARE_FAULT]", "unknown"),
            (b"SETD 1 17", "set_drain_code", (1, 17), b"ERROR(1100)[ERROR_HARDWARE_FAULT] extra", "unknown"),
            (b"GETVD 1", "get_drain_code", (1,), b"1024", None),
            (b"GETVD 1", "get_drain_code", (1,), b"-1", None),
            (b"GETVG 1", "get_gate_code", (1,), b"01", None),
            (b"GETVG 1", "get_gate_code", (1,), b"1.0", None),
            (b"GETVG 1", "get_gate_code", (1,), b"-0", None),
            (b"GETEN 1", "is_enabled", (1,), b"2", None),
            (b"GETEN 1", "is_enabled", (1,), b"true", None),
            (b"GETID 1", "get_drain_current", (1,), b"24", None),
            (b"GETREF 1", "get_reference_voltage", (1,), b"5", None),
            (b"GETREF 2", "get_reference_voltage", (2,), b"5.0", None),
            (b"GETREF 2", "get_reference_voltage", (2,), b"2.5", None),
            (b"GETEMP 1", "get_adc_temperature", (1,), b"34", None),
            (b"GETEMP 2", "get_adc_temperature", (2,), b"032", None),
            (b"*IDN?", "identity", (), b"GAIA-INSPIRED RECEIVER 1 extra", None),
            (b"*IDN?", "identity", (), b"Gaia-inspired RECEIVER 1", None),
            (b"NAME?", "board_name", (), b"DUMMY-GAIA-RECEIVER extra", None),
        )
        for command, method, args, payload, outcome in cases:
            with self.subTest(method=method, payload=payload):
                task, rid, source = await self.start_call(command, method, *args)
                await self.peer.send(reply(payload, rid), source)
                with self.assertRaises(self.api.GaiaProtocolError) as caught:
                    await task
                self.assert_error(caught.exception, outcome, rid)
        await self.assert_no_packet()
        await self.exchange(b"GETVD 1", "get_drain_code", (1,), b"17", 17)

    async def test_wrong_peer_id_and_malformed_frames_ignored(self):
        old_id, old_source = await self.exchange(b"GETVD 1", "get_drain_code", (1,), b"8", 8)
        task, rid, source = await self.start_call(b"GETVD 1", "get_drain_code", 1)
        self.assertEqual(old_source, source)
        async with UdpPeer() as foreign:
            await foreign.send(reply(b"6", rid), source)
            await self.peer.send(reply(b"7", old_id), source)
            await self.peer.send(reply(b"8", rid).replace(b"\n", b"\r\n"), source)
            await self.peer.send(b"#9  " + rid + b"\n", source)
            await self.peer.send(b"#9\xff " + rid + b"\n", source)
            maximum = reply(b"X" * 221, rid)
            self.assertEqual(len(maximum), 256)
            await self.peer.send(maximum + b"x", source)
            await self.peer.send(reply(b"123", rid), source)
            self.assertEqual(await task, 123)
        await self.assert_no_packet()
        await self.exchange(b"GETVD 1", "get_drain_code", (1,), b"11", 11)

    async def test_one_active_call(self):
        task, rid, source = await self.start_call(b"GETVD 1", "get_drain_code", 1)
        with self.assertRaises(self.api.GaiaBusyError) as caught:
            await self.client.set_drain_code(1, 11)
        self.assert_error(caught.exception, "not_sent")
        with self.assertRaises(self.api.GaiaBusyError) as caught:
            await self.client.get_gate_code(1)
        self.assert_error(caught.exception, None)
        with self.assertRaises(self.api.GaiaBusyError):
            await self.client.reopen()
        await self.assert_no_packet()
        await self.peer.send(reply(b"7", rid), source)
        self.assertEqual(await task, 7)
        await self.exchange(b"SETD 1 11", "set_drain_code", (1, 11), b"1", 1)

    async def test_timeout_and_retry_policy(self):
        client = await self.open_client(timeout=0.15)
        task, rid, source = await self.start_call(b"SETD 1 55", "set_drain_code", 1, 55, client=client)
        with self.assertRaises(self.api.GaiaTimeoutError) as caught:
            await asyncio.wait_for(task, 1)
        self.assert_error(caught.exception, "unknown", rid)
        await self.assert_no_packet(timeout=0.15)
        # Timeout does not replace the healthy socket or retry the write.
        new_id, new_source = await self.exchange(b"GETVD 1", "get_drain_code", (1,), b"55", 55,
                                                  client=client)
        self.assertNotEqual(rid, new_id)
        self.assertEqual(source, new_source)
        task, rid, _ = await self.start_call(b"GETVG 1", "get_gate_code", 1, client=client)
        with self.assertRaises(self.api.GaiaTimeoutError) as caught:
            await asyncio.wait_for(task, 1)
        self.assert_error(caught.exception, None, rid)
        await self.assert_no_packet()

    async def test_noise_does_not_extend_deadline(self):
        client = await self.open_client(timeout=0.15)
        task, rid, source = await self.start_call(b"SETD 1 55", "set_drain_code", 1, 55, client=client)
        wrong = b"f" * 32 if rid != b"f" * 32 else b"e" * 32

        async def noise():
            while True:
                await self.peer.send(reply(b"1", wrong), source)
                await self.peer.send(b"#1  " + rid + b"\n", source)
                await asyncio.sleep(0.01)

        noise_task = asyncio.create_task(noise())
        try:
            # A reset-on-noise implementation would loop until this generous
            # watchdog, rather than raising its own fixed-deadline timeout.
            with self.assertRaises(self.api.GaiaTimeoutError) as caught:
                await asyncio.wait_for(asyncio.shield(task), 1)
            self.assert_error(caught.exception, "unknown", rid)
        finally:
            await settle(noise_task)
        await self.assert_no_packet()
        await self.exchange(b"GETVD 1", "get_drain_code", (1,), b"55", 55, client=client)

    async def test_external_cancellation_after_send(self):
        task, rid, source = await self.start_call(b"ENABLE 1", "enable", 1)
        task.cancel()
        with self.assertRaises(self.api.GaiaCancelledError) as caught:
            await task
        self.assertIsInstance(caught.exception, asyncio.CancelledError)
        self.assert_error(caught.exception, "unknown", rid)
        await self.assert_no_packet()
        _, new_source = await self.exchange(b"GETEN 1", "is_enabled", (1,), b"1", True)
        self.assertEqual(source, new_source)

    async def test_external_cancellation_before_send(self):
        # Cancel the caller at scheduling of its owned exchange, before the
        # inner task can execute any I/O. asyncio task scheduling is real.
        create_task = asyncio.create_task
        pending = None

        def cancel_before_inner_runs(coro, *args, **kwargs):
            inner = create_task(coro, *args, **kwargs)
            pending.cancel()
            return inner

        with patch.object(asyncio, "create_task", new=cancel_before_inner_runs):
            pending = create_task(self.client.set_drain_code(1, 17))
            self.addAsyncCleanup(settle, pending)
            with self.assertRaises(self.api.GaiaCancelledError) as caught:
                await pending
        self.assertIsInstance(caught.exception, asyncio.CancelledError)
        self.assertEqual(caught.exception.write_outcome, "not_sent")
        # An admitted exchange may have allocated its request ID already.
        self.assertRegex(caught.exception.request_id, r"^[0-9a-f]{32}$")
        await self.assert_no_packet()
        await self.exchange(b"GETVD 1", "get_drain_code", (1,), b"0", 0)

    async def test_pending_external_cancellation_races_close(self):
        async def caller():
            closer = asyncio.create_task(self.client.close())
            self.addAsyncCleanup(settle, closer)
            asyncio.current_task().cancel()
            await self.client.enable(1)

        task = asyncio.create_task(caller())
        self.addAsyncCleanup(settle, task)
        with self.assertRaises(self.api.GaiaCancelledError) as caught:
            await task
        self.assertEqual(caught.exception.write_outcome, "not_sent")
        self.assertRegex(caught.exception.request_id, r"^[0-9a-f]{32}$")
        await self.client.close()
        await self.assert_no_packet()

    async def test_local_close_before_send(self):
        client = self.client
        task = asyncio.create_task(client.enable(1))
        self.addAsyncCleanup(settle, task)
        # The caller admits its exchange before the close task runs.
        await asyncio.sleep(0)
        await client.close()
        with self.assertRaises(self.api.GaiaClosedError) as caught:
            await task
        self.assertEqual(caught.exception.write_outcome, "not_sent")
        self.assertRegex(caught.exception.request_id, r"^[0-9a-f]{32}$")
        await self.assert_no_packet()

    async def test_timeout_during_suspended_send(self):
        client = await self.open_client(timeout=0.15)
        loop = asyncio.get_running_loop()
        attempted = []

        async def suspended_send(sock, data, addr):
            attempted.append((sock, data, addr))
            await asyncio.Future()

        with patch.object(loop, "sock_sendto", new=suspended_send):
            with self.assertRaises(self.api.GaiaTimeoutError) as caught:
                await asyncio.wait_for(client.enable(1), 1)
        self.assertEqual(len(attempted), 1)
        sock, packet, target = attempted[0]
        match = _REQUEST.fullmatch(packet)
        self.assertIsNotNone(match)
        self.assertEqual(match[1], b"ENABLE 1")
        self.assertEqual(target, self.peer.endpoint)
        self.ids.add(match[2])
        self.assert_error(caught.exception, "unknown", match[2])
        self.assertNotEqual(sock.fileno(), -1)
        await self.assert_no_packet()
        _, source = await self.exchange(b"GETEN 1", "is_enabled", (1,), b"0", False, client=client)
        self.assertEqual(source[1], sock.getsockname()[1])

    async def test_close_active_exchange(self):
        task, rid, source = await self.start_call(b"DISABLE 1", "disable", 1)
        await asyncio.gather(self.client.close(), self.client.close())
        with self.assertRaises(self.api.GaiaClosedError) as caught:
            await task
        self.assert_error(caught.exception, "unknown", rid)
        await self.client.close()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(source)
        with self.assertRaises(self.api.GaiaClosedError) as caught:
            await self.client.enable(1)
        self.assert_error(caught.exception, "not_sent")
        await self.assert_no_packet()

    async def test_send_socket_failure_and_explicit_reopen(self):
        loop = asyncio.get_running_loop()
        failed = []

        async def broken_send(sock, data, addr):
            failed.append((sock, data, addr))
            raise OSError(errno.EIO, "Injected send failure")

        with patch.object(loop, "sock_sendto", new=broken_send):
            with self.assertRaises(self.api.GaiaSocketError) as caught:
                await self.client.set_gate_code(1, 17)
        self.assertEqual(len(failed), 1)
        old_socket, packet, target = failed[0]
        match = _REQUEST.fullmatch(packet)
        self.assertIsNotNone(match)
        self.assertEqual(match[1], b"SETG 1 17")
        self.assertEqual(target, self.peer.endpoint)
        self.ids.add(match[2])
        self.assert_error(caught.exception, "unknown", match[2])
        self.assertEqual(old_socket.fileno(), -1)
        with self.assertRaises(self.api.GaiaSocketError) as caught:
            await self.client.set_gate_code(1, 18)
        self.assert_error(caught.exception, "not_sent")
        await self.assert_no_packet()
        await self.client.reopen()
        await self.assert_no_packet()
        await self.exchange(b"GETVG 1", "get_gate_code", (1,), b"0", 0)
        # Healthy reopen is a no-op and emits no traffic.
        _, source = await self.exchange(b"NAME?", "board_name", (), b"DUMMY-GAIA-RECEIVER",
                                        "DUMMY-GAIA-RECEIVER")
        await self.client.reopen()
        await self.assert_no_packet()
        _, fresh_source = await self.exchange(b"NAME?", "board_name", (), b"DUMMY-GAIA-RECEIVER",
                                              "DUMMY-GAIA-RECEIVER")
        self.assertEqual(source, fresh_source)

    async def test_receive_socket_failure_after_real_send(self):
        loop = asyncio.get_running_loop()
        failed = []

        async def broken_receive(sock, size):
            failed.append(sock)
            raise OSError(errno.EIO, "Injected receive failure")

        with patch.object(loop, "sock_recvfrom", new=broken_receive):
            with self.assertRaises(self.api.GaiaSocketError) as caught:
                await self.client.set_drain_code(1, 17)
        rid, _ = await self.capture(b"SETD 1 17")
        self.assert_error(caught.exception, "unknown", rid)
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0].fileno(), -1)
        with self.assertRaises(self.api.GaiaSocketError) as caught:
            await self.client.get_drain_code(1)
        self.assert_error(caught.exception, None)
        await self.assert_no_packet()
        await self.client.reopen()
        await self.exchange(b"GETVD 1", "get_drain_code", (1,), b"17", 17)
