"""Independent wire/state tests for Gaia-inspired protocol v1 and contract 0.1."""

import asyncio
import socket
import signal
import sys
import unittest

from gaia_test_support import UdpPeer


def frame(payload: bytes, request_id: bytes) -> bytes:
    """Construct a literal request/expected reply; never use the model codec."""
    return b"#" + payload + b" " + request_id + b"\n"


class ProtocolTests(unittest.TestCase):
    def test_frame_codec_and_integer_syntax(self):
        from synqaro_dummy.hardware.fictitious_gaia_receiver.protocol import (
            encode_frame, parse_frame, parse_integer,
        )

        request_id = "0000000000000000000000000000002a"
        self.assertEqual(
            parse_frame(b"#SETD 1 250 0000000000000000000000000000002a\n"),
            (("SETD", "1", "250"), request_id),
        )
        self.assertEqual(
            encode_frame(("GAIA-INSPIRED", "RECEIVER", "1"), request_id),
            b"#GAIA-INSPIRED RECEIVER 1 0000000000000000000000000000002a\n",
        )
        for token, expected in (("0", 0), ("1023", 1023), ("-1", -1),
                                ("+1", None), ("01", None), ("-0", None),
                                ("1.0", None), ("1e2", None), ("١", None),
                                ("1\n", None), ("", None)):
            with self.subTest(token=token):
                self.assertEqual(parse_integer(token), expected)
        for tokens, bad_id in (((), request_id), (("A B",), request_id),
                               (("",), request_id), (("A\n",), request_id),
                               (("é",), request_id), (("A",), "A" * 32),
                               (("X" * 222,), request_id)):
            with self.subTest(tokens=tokens, request_id=bad_id):
                with self.assertRaises(ValueError):
                    encode_frame(tokens, bad_id)


class SimulatorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from synqaro_dummy.hardware.fictitious_gaia_receiver.model import GaiaReceiverModel
        from synqaro_dummy.hardware.fictitious_gaia_receiver.server import GaiaReceiverServer

        self.model = GaiaReceiverModel()
        self.server = GaiaReceiverServer(self.model, "127.0.0.1", 0)
        self.addAsyncCleanup(self.server.close)
        await self.server.start()
        self.peer = await self.enterAsyncContext(UdpPeer())
        self._sequence = 0x1000

    def next_id(self) -> bytes:
        self._sequence += 1
        return f"{self._sequence:032x}".encode("ascii")

    async def raw(self, datagram: bytes, expected: bytes, *, peer=None):
        peer = self.peer if peer is None else peer
        await peer.send(datagram, self.server.endpoint)
        reply, source = await peer.receive()
        self.assertEqual(source, self.server.endpoint)
        self.assertEqual(reply, expected)
        return reply

    async def exchange(self, payload: bytes, expected: bytes, *, request_id=None, peer=None):
        request_id = self.next_id() if request_id is None else request_id
        return await self.raw(frame(payload, request_id), frame(expected, request_id), peer=peer)

    async def assert_silent(self, datagram: bytes):
        await self.peer.send(datagram, self.server.endpoint)
        with self.assertRaises(TimeoutError):
            await self.peer.receive(0.05)

    async def assert_channel(self, channel: int, drain: int, gate: int, enabled: bool):
        index = str(channel).encode("ascii")
        for command, value in ((b"GETVD", drain), (b"GETVG", gate),
                               (b"GETEN", int(enabled)), (b"GETID", 25 if enabled else 0)):
            await self.exchange(command + b" " + index, str(value).encode("ascii"))

    async def test_identity_and_startup(self):
        await self.raw(
            b"#*IDN? 0000000000000000000000000000002a\n",
            b"#GAIA-INSPIRED RECEIVER 1 0000000000000000000000000000002a\n",
        )
        await self.raw(
            b"#NAME? 0000000000000000000000000000002b\n",
            b"#DUMMY-GAIA-RECEIVER 0000000000000000000000000000002b\n",
        )
        for channel in range(1, 11):
            await self.assert_channel(channel, 0, 0, False)
        for request, expected in ((b"GETREF 1", b"2.5"), (b"GETREF 2", b"5"),
                                  (b"GETEMP 1", b"32"), (b"GETEMP 2", b"34")):
            await self.exchange(request, expected)

    async def test_codes_enable_and_isolation(self):
        await self.exchange(b"SETD 1 250", b"1")
        await self.exchange(b"SETG 10 1023", b"10")
        await self.assert_channel(1, 250, 0, False)
        await self.assert_channel(10, 0, 1023, False)
        for channel in range(2, 10):
            await self.assert_channel(channel, 0, 0, False)
        for channel in (1, 10):
            index = str(channel).encode("ascii")
            await self.exchange(b"SETD " + index + b" 1023", index)
            await self.exchange(b"SETG " + index + b" 0", index)
            await self.assert_channel(channel, 1023, 0, False)
            await self.exchange(b"SETD " + index + b" 0", index)
            await self.exchange(b"SETG " + index + b" 1023", index)
            await self.assert_channel(channel, 0, 1023, False)
        await self.exchange(b"ENABLE 1", b"1")
        await self.assert_channel(1, 0, 1023, True)
        await self.exchange(b"SETD 1 250", b"1")
        await self.exchange(b"SETG 1 17", b"1")
        await self.assert_channel(1, 250, 17, True)
        await self.exchange(b"DISABLE 1", b"1")
        await self.assert_channel(1, 250, 17, False)
        for channel in range(2, 10):
            await self.assert_channel(channel, 0, 0, False)
        await self.assert_channel(10, 0, 1023, False)

    async def test_invalid_frames(self):
        await self.exchange(b"SETD 1 5", b"1")
        bad_frames = (
            lambda rid: b"SETD 1 999 " + rid + b"\n",
            lambda rid: b"#SETD 1 999 " + rid,
            lambda rid: b"#SETD 1 999 " + rid + b"\r\n",
            lambda rid: b"#SETD\t1 999 " + rid + b"\n",
            lambda rid: b"#SETD 1 999\x00 " + rid + b"\n",
            lambda rid: b"#SETD 1 999\x7f " + rid + b"\n",
            lambda rid: b"#SETD 1 999\xff " + rid + b"\n",
            lambda rid: frame(b"SETD 1 999", rid) + b"\n",
            lambda rid: frame(b"SETD 1 999", rid) + frame(b"NAME?", b"f" * 32),
            lambda rid: frame(b"SETD  1 999", rid),
            lambda rid: frame(b" SETD 1 999", rid),
            lambda rid: frame(b"SETD 1 999 ", rid),
            lambda rid: frame(b"SETD 1 999", rid)[:-1] + b" \n",
            lambda rid: b"#" + rid + b"\n",
            lambda rid: frame(b"SETD 1 999", b"A" * 32),
            lambda rid: frame(b"SETD 1 999", rid[:-1]),
            lambda rid: frame(b"SETD 1 999", rid + b"0"),
            lambda rid: frame(b"SETD 1 999", rid[:-1] + b"g"),
            lambda rid: frame(b"SETD 1 999", rid[:16] + b" " + rid[16:]),
            lambda rid: frame(b"X" * 221, rid) + b"x",
            lambda rid: frame(b"X" * 222, rid),
            lambda rid: frame(b"X" * 1000, rid),
            lambda rid: b"",
        )
        for make_bad in bad_frames:
            rid = self.next_id()
            bad = make_bad(rid)
            with self.subTest(datagram=bad):
                await self.assert_silent(bad)
                await self.exchange(b"GETVD 1", b"5")
                # A valid ID on an invalid frame must not reserve its key.
                # The split-ID case is a valid framing with wrong argument
                # count only if the final token itself is a full valid ID.
                await self.exchange(b"GETVD 1", b"5", request_id=rid)
        rid = self.next_id()
        maximum = frame(b"X" * 221, rid)
        self.assertEqual(len(maximum), 256)
        await self.raw(maximum, frame(b"ERROR(1001)[ERROR_COMMAND_UNKNOWN]", rid))

    async def test_validation_order(self):
        await self.exchange(b"SETD 1 321", b"1")
        await self.exchange(b"SETG 1 123", b"1")
        await self.exchange(b"ENABLE 1", b"1")
        unknown = b"ERROR(1001)[ERROR_COMMAND_UNKNOWN]"
        arity = b"ERROR(1000)[ERROR_ARGS_NOT_VALID]"
        index_number = b"ERROR(1002)[ERROR_FIRST_ARG_NOT_NUMBER]"
        index_range = b"ERROR(1003)[ERROR_FIRST_ARG_OUT_OF_RANGE]"
        code_number = b"ERROR(1009)[ERROR_SECOND_ARG_NOT_NUMBER]"
        code_range = b"ERROR(1010)[ERROR_SECOND_ARG_OUT_OF_RANGE]"
        cases = (
            (b"IDN?", unknown), (b"setd 1 2", unknown),
            (b"UNKNOWN 01 -0 2", unknown), (b"FAULT 1", unknown),
            (b"REBOOT", unknown), (b"*IDN? 1", arity),
            (b"NAME? extra", arity), (b"SETD", arity),
            (b"SETD 01", arity), (b"SETG 1 2 3", arity),
            (b"GETVD 1 2", arity), (b"ENABLE", arity),
            (b"SETD +1 01", index_number), (b"SETG 01 1024", index_number),
            (b"SETD -0 2", index_number), (b"GETVD 1.0", index_number),
            (b"GETVD 1e0", index_number), (b"GETVG abc", index_number),
            (b"SETD -1 bad", index_range), (b"SETD 0 bad", index_range),
            (b"SETG 11 -0", index_range), (b"DISABLE 11", index_range),
            (b"SETD 1 +1", code_number), (b"SETG 1 01", code_number),
            (b"SETD 1 -0", code_number), (b"SETG 1 1.0", code_number),
            (b"SETD 1 1e2", code_number), (b"SETD 1 bad", code_number),
            (b"SETD 1 -1", code_range), (b"SETG 1 1024", code_range),
            (b"GETREF 0", index_range), (b"GETREF 3", index_range),
            (b"GETEMP 0", index_range), (b"GETEMP 3", index_range),
            (b"GETEMP 01", index_number), (b"GETREF 1.0", index_number),
        )
        for request, expected in cases:
            with self.subTest(request=request):
                await self.exchange(request, expected)
                await self.assert_channel(1, 321, 123, True)
        for channel in range(2, 11):
            await self.assert_channel(channel, 0, 0, False)
        await self.exchange(b"GETREF 1", b"2.5")
        await self.exchange(b"GETEMP 2", b"34")
        await self.exchange(b"SETD 10 1023", b"10")
        await self.exchange(b"SETG 1 0", b"1")

    async def test_channel_fault_and_priority(self):
        await self.exchange(b"SETD 1 250", b"1")
        await self.exchange(b"SETG 1 10", b"1")
        await self.exchange(b"ENABLE 1", b"1")
        self.model.set_channel_fault(1, True)
        fault = b"ERROR(1100)[ERROR_HARDWARE_FAULT]"
        for request in (b"SETD 1 42", b"SETG 1 43", b"GETVD 1", b"GETVG 1",
                        b"ENABLE 1", b"DISABLE 1", b"GETEN 1", b"GETID 1"):
            await self.exchange(request, fault)
        await self.exchange(b"SETD 1 +4", b"ERROR(1009)[ERROR_SECOND_ARG_NOT_NUMBER]")
        await self.exchange(b"SETG 1 1024", b"ERROR(1010)[ERROR_SECOND_ARG_OUT_OF_RANGE]")
        await self.exchange(b"SETD 01 4", b"ERROR(1002)[ERROR_FIRST_ARG_NOT_NUMBER]")
        await self.exchange(b"SETD 0 4", b"ERROR(1003)[ERROR_FIRST_ARG_OUT_OF_RANGE]")
        await self.exchange(b"SETD 1", b"ERROR(1000)[ERROR_ARGS_NOT_VALID]")
        await self.exchange(b"ENABLE 2", b"2")
        await self.exchange(b"SETG 2 17", b"2")
        await self.assert_channel(2, 0, 17, True)
        await self.exchange(b"*IDN?", b"GAIA-INSPIRED RECEIVER 1")
        await self.exchange(b"NAME?", b"DUMMY-GAIA-RECEIVER")
        for request, expected in ((b"GETREF 1", b"2.5"), (b"GETREF 2", b"5"),
                                  (b"GETEMP 1", b"32"), (b"GETEMP 2", b"34")):
            await self.exchange(request, expected)
        for channel, value in ((True, False), (0, True), (11, True),
                               (1.0, False), ("1", False), (1, 0),
                               (1, "false"), (2, None)):
            with self.subTest(channel=channel, value=value):
                with self.assertRaises(ValueError):
                    self.model.set_channel_fault(channel, value)
                await self.exchange(b"GETVD 1", fault)
                await self.exchange(b"GETVD 2", b"0")
        self.model.set_channel_fault(1, False)
        await self.assert_channel(1, 250, 10, True)
        await self.assert_channel(2, 0, 17, True)

    async def test_replay_and_conflict(self):
        a = self.next_id()
        original = await self.exchange(b"SETD 1 250", b"1", request_id=a)
        await self.exchange(b"SETD 1 10", b"1")
        await self.raw(frame(b"SETD 1 250", a), original)
        await self.exchange(b"GETVD 1", b"10")
        conflict = b"ERROR(1101)[ERROR_REQUEST_ID_CONFLICT]"
        await self.exchange(b"UNKNOWN wrong", conflict, request_id=a)
        await self.exchange(b"SETD 1 750", conflict, request_id=a)
        await self.raw(frame(b"SETD 1 250", a), original)
        await self.exchange(b"GETVD 1", b"10")
        # A validation error occupies the key, too.
        rejected_id = self.next_id()
        rejected = await self.exchange(b"GETVD 0", b"ERROR(1003)[ERROR_FIRST_ARG_OUT_OF_RANGE]",
                                       request_id=rejected_id)
        await self.exchange(b"GETVD 1", conflict, request_id=rejected_id)
        await self.raw(frame(b"GETVD 0", rejected_id), rejected)
        async with UdpPeer() as other:
            await self.exchange(b"SETD 1 750", b"1", request_id=a, peer=other)
            await self.exchange(b"GETVD 1", b"750")
        read_id = self.next_id()
        cached_read = await self.exchange(b"GETVD 1", b"750", request_id=read_id)
        await self.exchange(b"SETD 1 19", b"1")
        await self.raw(frame(b"GETVD 1", read_id), cached_read)
        self.model.set_channel_fault(1, True)
        await self.raw(frame(b"SETD 1 250", a), original)
        await self.raw(frame(b"GETVD 1", read_id), cached_read)
        fault_id = self.next_id()
        fault_reply = await self.exchange(b"SETD 1 5", b"ERROR(1100)[ERROR_HARDWARE_FAULT]",
                                          request_id=fault_id)
        self.model.set_channel_fault(1, False)
        await self.raw(frame(b"SETD 1 5", fault_id), fault_reply)
        await self.exchange(b"GETVD 1", b"19")

    async def test_fifo_and_restart(self):
        from synqaro_dummy.hardware.fictitious_gaia_receiver.model import GaiaReceiverModel
        from synqaro_dummy.hardware.fictitious_gaia_receiver.server import GaiaReceiverServer

        a = self.next_id()
        original = await self.exchange(b"SETD 1 250", b"1", request_id=a)
        await self.exchange(b"SETD 1 10", b"1")
        # Exactly 1024 keys, counting the first two, across two peers.
        async with UdpPeer() as other:
            for i in range(1022):
                if i % 2:
                    await self.exchange(b"NAME? extra", b"ERROR(1000)[ERROR_ARGS_NOT_VALID]",
                                        peer=other)
                else:
                    await self.exchange(b"NAME?", b"DUMMY-GAIA-RECEIVER")
        await self.assert_silent(b"#NAME? invalid-id\n")
        await self.raw(frame(b"SETD 1 250", a), original)
        await self.exchange(b"SETD 1 750", b"ERROR(1101)[ERROR_REQUEST_ID_CONFLICT]", request_id=a)
        # The first new key reads the state before evicting A. If a duplicate
        # had executed, or an invalid frame had evicted A, this would be 250.
        await self.exchange(b"GETVD 1", b"10")
        # Exactly one new key since capacity: A must now execute again.
        await self.raw(frame(b"SETD 1 250", a), original)
        await self.exchange(b"GETVD 1", b"250")

        await self.exchange(b"SETG 1 17", b"1")
        await self.exchange(b"ENABLE 1", b"1")
        self.model.set_channel_fault(2, True)
        prior_id = self.next_id()
        await self.exchange(b"GETVD 1", b"250", request_id=prior_id)
        endpoint = self.server.endpoint
        await self.server.close()
        self.model = GaiaReceiverModel()
        self.server = GaiaReceiverServer(self.model, *endpoint)
        self.addAsyncCleanup(self.server.close)
        await self.server.start()
        await self.exchange(b"GETVD 1", b"0", request_id=prior_id)
        for channel in range(1, 11):
            await self.assert_channel(channel, 0, 0, False)
        await self.exchange(b"SETD 1 250", b"1", request_id=a)
        await self.exchange(b"GETVD 1", b"250")

    async def test_two_peers(self):
        async with UdpPeer() as other:
            a = self.next_id()
            await self.exchange(b"SETD 1 250", b"1", request_id=a)
            await self.exchange(b"SETD 1 17", b"1", request_id=a, peer=other)
            await self.exchange(b"GETVD 1", b"17")
            # Independent channels allow concurrently scheduled requests
            # without assuming processing order for competing writes.
            await asyncio.gather(
                self.exchange(b"SETG 1 20", b"1"),
                self.exchange(b"SETG 2 21", b"2", peer=other),
            )
            await self.exchange(b"GETVG 1", b"20", peer=other)
            await self.exchange(b"GETVG 2", b"21")

    async def test_server_close(self):
        endpoint = self.server.endpoint
        self.assertGreater(endpoint[1], 0)
        self.assertIs(await self.server.start(), self.server)
        self.assertEqual(self.server.endpoint, endpoint)
        await self.exchange(b"SETD 1 17", b"1")
        await self.server.close()
        await self.server.close()
        with self.assertRaises(RuntimeError):
            _ = self.server.endpoint
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(endpoint)
        # Reopening the same server/model is a local listener lifecycle,
        # not a fictitious hardware reboot.
        await self.server.start()
        await self.exchange(b"GETVD 1", b"17")

    async def test_server_rejects_invalid_bind(self):
        from synqaro_dummy.hardware.fictitious_gaia_receiver.server import GaiaReceiverServer

        for host, port in (("", 0), ("::1", 0), ("224.0.0.1", 0),
                           ("127.0.0.1", -1), ("127.0.0.1", 65536),
                           ("127.0.0.1", True), ("127.0.0.1", "12400")):
            with self.subTest(host=host, port=port):
                with self.assertRaises(ValueError):
                    GaiaReceiverServer(self.model, host, port)
        collision = GaiaReceiverServer(self.model, *self.server.endpoint)
        self.addAsyncCleanup(collision.close)
        with self.assertRaises(OSError):
            await collision.start()
        with self.assertRaises(RuntimeError):
            _ = collision.endpoint

    async def launch_cli(self, *args):
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "synqaro_dummy.hardware.fictitious_gaia_receiver",
            *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )

        async def cleanup():
            if process.returncode is None:
                process.kill()
                await asyncio.wait_for(process.communicate(), 5)

        self.addAsyncCleanup(cleanup)
        return process

    async def test_foreground_cli_and_cleanup(self):
        process = await self.launch_cli("--host", "127.0.0.1", "--port", "0")
        line = await asyncio.wait_for(process.stdout.readline(), 5)
        self.assertRegex(line, rb"^Listening on 127\.0\.0\.1:[0-9]+\n$")
        port = int(line.split(b":")[-1])
        self.assertGreater(port, 0)
        endpoint = "127.0.0.1", port
        async with UdpPeer() as peer:
            await peer.send(b"#NAME? 000000000000000000000000000000aa\n", endpoint)
            reply, source = await peer.receive()
            self.assertEqual(source, endpoint)
            self.assertEqual(reply, b"#DUMMY-GAIA-RECEIVER 000000000000000000000000000000aa\n")
        process.send_signal(signal.SIGINT)
        stdout, stderr = await asyncio.wait_for(process.communicate(), 5)
        self.assertEqual(process.returncode, 0, stderr.decode(errors="replace"))
        self.assertEqual(stdout, b"")
        self.assertEqual(stderr, b"")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(endpoint)

    async def test_foreground_cli_binding_failures(self):
        for host, port in (("127.0.0.1", "-1"), ("127.0.0.1", "65536"),
                           ("::1", "0"), self.server.endpoint):
            with self.subTest(host=host, port=port):
                process = await self.launch_cli("--host", host, "--port", str(port))
                stdout, stderr = await asyncio.wait_for(process.communicate(), 5)
                self.assertNotEqual(process.returncode, 0)
                self.assertNotIn(b"Listening on", stdout)
                # A missing __main__ or import error is not the bind-error path.
                self.assertIn(b"error:", stderr)
                self.assertNotIn(b"Traceback", stderr)

    async def test_wildcard_and_limited_broadcast_bind_rejected(self):
        from synqaro_dummy.hardware.fictitious_gaia_receiver.server import GaiaReceiverServer

        for host in ("0.0.0.0", "255.255.255.255"):
            with self.subTest(host=host):
                with self.assertRaises(ValueError):
                    GaiaReceiverServer(self.model, host, 0)

    async def test_directed_broadcast_bind_rejected(self):
        from synqaro_dummy.hardware.fictitious_gaia_receiver.server import GaiaReceiverServer

        # On Linux a socket can bind to the loopback directed-broadcast
        # address, even without SO_BROADCAST. It must not serve writes.
        server = GaiaReceiverServer(self.model, "127.255.255.255", 0)
        self.addAsyncCleanup(server.close)
        with self.assertRaises((ValueError, OSError)):
            await server.start()

    async def test_concrete_nondefault_loopback_and_broadcast_isolation(self):
        from synqaro_dummy.hardware.fictitious_gaia_receiver.server import GaiaReceiverServer

        server = GaiaReceiverServer(self.model, "127.0.0.2", 0)
        self.addAsyncCleanup(server.close)
        await server.start()
        self.assertEqual(server.endpoint[0], "127.0.0.2")
        rid = b"000000000000000000000000000000bc"
        raw_write = frame(b"SETD 1 555", rid)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            sender.bind(("127.0.0.1", 0))
            sender.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sender.setblocking(False)
            loop = asyncio.get_running_loop()
            # This is an owned ephemeral port on loopback, not a LAN broadcast.
            await loop.sock_sendto(sender, raw_write, ("127.255.255.255", server.endpoint[1]))
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(loop.sock_recvfrom(sender, 65536), 0.05)
            await self.exchange(b"GETVD 1", b"0")
            # The same peer/ID sent to the concrete unicast endpoint is new.
            await loop.sock_sendto(sender, raw_write, server.endpoint)
            response, source = await asyncio.wait_for(loop.sock_recvfrom(sender, 65536), 1.0)
            self.assertEqual(source, server.endpoint)
            self.assertEqual(response, frame(b"1", rid))
            await self.exchange(b"GETVD 1", b"555")
