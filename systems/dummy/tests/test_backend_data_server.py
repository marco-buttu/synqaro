"""Independent SQDP wire and subscription checks for the approved contract."""

import asyncio
import json
import math
import socket
import struct

import pytest

from simquaro.server import HardwareServer
from synqaro_protocol.codec import parse_request, parse_response
from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig
from synqaro_dummy.hardware.fictitious_backend.model import FictitiousBackendSimulator
from synqaro_dummy.hardware.fictitious_backend import data_server, sqdp
from test_backend_simulator import ManualClock


BOOT = "1" * 32
ACQUISITION = "3c14736f-b03b-40ab-b445-1c0515145d1d"


def raw(kind, metadata, payload=b"", *, version=1, magic=b"SQDP"):
    if not isinstance(metadata, bytes):
        metadata = json.dumps(metadata, separators=(",", ":")).encode()
    return struct.pack(">4sHHII", magic, version, kind, len(metadata), len(payload)) + metadata + payload


async def receive(reader):
    async with asyncio.timeout(2):
        header = await reader.readexactly(16)
        magic, version, kind, metadata_length, payload_length = struct.unpack(">4sHHII", header)
        assert magic == b"SQDP" and version == 1
        assert 1 <= metadata_length <= 4096 and 0 <= payload_length <= 16384
        return kind, json.loads(await reader.readexactly(metadata_length)), await reader.readexactly(payload_length)


async def eof(reader):
    assert await asyncio.wait_for(reader.read(), 2) == b""


async def eventually(predicate):
    async with asyncio.timeout(2):
        while not predicate():
            await asyncio.sleep(.001)


class RunningBackend:
    async def __aenter__(self):
        self.clock = ManualClock()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.model = FictitiousBackendSimulator(BackendConfig(hardware_id="backend-a", data_port=port),
                                                clock=self.clock)
        self.control = HardwareServer(self.model, "127.0.0.1", 0)
        self.writers = []
        self.identifier = 0
        try:
            await self.model.start("127.0.0.1", self.control.port)
            self.server = self.model._data_server
            await self.control.start()
        except BaseException:
            await self.control.close()
            await self.model.close()
            raise
        return self

    async def __aexit__(self, *args):
        for writer in self.writers:
            writer.transport.abort()
        await self.control.close()
        await self.model.close()

    async def connect(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.model.config.data_port)
        self.writers.append(writer)
        return reader, writer

    async def subscribe(self, metadata):
        reader, writer = await self.connect()
        writer.write(raw(1, metadata))
        await writer.drain()
        return reader, writer, await receive(reader)

    async def command(self, verb, args=""):
        self.identifier += 1
        request = parse_request(f"#{verb} <id={self.identifier}>{': ' + args if args else ''}\n".encode())
        return (await self.model.handle(request, session_id="test")).response

    async def produce(self, count):
        for _ in range(count):
            await self.clock.advance(.11)

    async def acquisition(self):
        assert (await self.command("set", "name=integration_time, value=100, unit=ms")).verb == "ok"
        assert (await self.command("set", "name=channels, value=128")).verb == "ok"
        assert (await self.command("run", "name=acquire_continuous")).verb == "accepted"
        await self.clock.advance(0)


def test_independent_wire_and_modes():
    async def run():
        async with RunningBackend() as h:
            await h.acquisition()
            await h.produce(103)
            boot = h.model.boot_id
            r1, _, handshake = await h.subscribe({"mode": "resume", "boot_id": boot, "sequence": 1})
            assert handshake == (2, {"hardware_id": "backend-a", "boot_id": boot, "start_sequence": 1}, b"")
            assert await receive(r1) == (4, {"boot_id": boot, "first_sequence": 1, "last_sequence": 3}, b"")
            kind, meta, payload = await receive(r1)
            assert kind == 3 and meta["sequence"] == meta["spectrum_index"] == 4
            assert meta["channels"] == 128 and meta["integration_time"] == 100 and meta["bandwidth"] == 500
            assert set(meta) == {"boot_id", "acquisition_id", "sequence", "spectrum_index", "started_at",
                                 "finished_at", "bandwidth", "channels", "integration_time"}
            assert len(payload) == 512 and all(math.isfinite(x) and x >= 0 for x in struct.unpack(">128f", payload))
            assert payload == h.model.spectra[0].payload
            r2, _, hello = await h.subscribe({"mode": "earliest"})
            assert hello[1]["start_sequence"] == 4
            assert (await receive(r2))[1]["sequence"] == 4
            r3, _, hello = await h.subscribe({"mode": "live"})
            assert hello[1]["start_sequence"] == 104
            r4, _, hello = await h.subscribe({"mode": "resume", "boot_id": boot, "sequence": 104})
            assert hello[1]["start_sequence"] == 104
            await h.produce(1)
            assert (await receive(r3))[1]["sequence"] == (await receive(r4))[1]["sequence"] == 104
            assert h.server.data_clients == 4
            assert str((await h.command("get", "name=data_clients")).fields["value"]) == "4"
            r5, _ = await h.connect()
            assert await receive(r5) == (5, {"code": "MAX_DATA_CLIENTS", "limit": 4}, b"")
            await eof(r5)
            assert h.model.next_sequence == 105 and len(h.model.spectra) == 100
    asyncio.run(run())


@pytest.mark.parametrize("metadata,code,context", [
    ({"mode": "resume", "boot_id": BOOT, "sequence": 1}, "BOOT_MISMATCH", "boot_id"),
    ({"mode": "future"}, "INVALID_SUBSCRIPTION", None),
    ({"mode": "live", "sequence": 1}, "INVALID_METADATA", None),
    (b'{"mode":"live","mode":"earliest"}', "INVALID_METADATA", None),
    (b'{"mode":"\xff"}', "INVALID_METADATA", None),
    (b'{"mode":NaN}', "INVALID_METADATA", None),
    (b'[]', "INVALID_METADATA", None),
])
def test_invalid_subscription(metadata, code, context):
    async def run():
        async with RunningBackend() as h:
            reader, writer = await h.connect()
            writer.write(raw(1, metadata))
            kind, fields, payload = await receive(reader)
            assert kind == 5 and fields["code"] == code and payload == b""
            if context:
                assert fields[context] == h.model.boot_id
            await eof(reader)
            await eventually(lambda: not h.server._clients)
            assert h.model.next_sequence == 1
    asyncio.run(run())


@pytest.mark.parametrize("wire,code", [
    (raw(1, {"mode": "live"}, magic=b"BAD!"), None),
    (struct.pack(">4sHHII", b"SQDP", 1, 1, 4097, 0), None),
    (struct.pack(">4sHHII", b"SQDP", 1, 1, 2, 16385), None),
    (struct.pack(">4sHHII", b"SQDP", 1, 1, 0, 0), None),
    (raw(1, {"mode": "live"}, version=2), "UNSUPPORTED_VERSION"),
    (raw(9, {}), "UNKNOWN_MESSAGE_TYPE"),
    (raw(4, {}), "INVALID_SUBSCRIPTION"),
    (raw(1, {"mode": "live"}, b"x"), "INVALID_PAYLOAD"),
])
def test_bad_header(wire, code):
    async def run():
        async with RunningBackend() as h:
            reader, writer = await h.connect()
            writer.write(wire)
            if code:
                assert await receive(reader) == (5, {"code": code}, b"")
            await eof(reader)
    asyncio.run(run())


def test_fragmentation_future_sequence_extra_bytes_and_idle_eof():
    async def run():
        async with RunningBackend() as h:
            reader, writer = await h.connect()
            wire = raw(1, {"mode": "live"})
            for byte in wire:
                writer.write(bytes((byte,)))
                await writer.drain()
                await asyncio.sleep(0)
            assert (await receive(reader))[1]["start_sequence"] == 1
            writer.write(raw(1, {"mode": "live"}))
            assert await receive(reader) == (5, {"code": "INVALID_SUBSCRIPTION"}, b"")
            await eof(reader)
            reader, _, response = await h.subscribe({"mode": "resume", "boot_id": h.model.boot_id, "sequence": 2})
            assert response == (5, {"code": "SEQUENCE_AHEAD", "next_sequence": 1}, b"")
            await eof(reader)
            reader, writer, response = await h.subscribe({"mode": "earliest"})
            assert response[0] == 2
            writer.close()
            await writer.wait_closed()
            await eventually(lambda: h.server.data_clients == 0)
    asyncio.run(run())


def test_handshake_slots_and_absolute_deadline(monkeypatch):
    monkeypatch.setattr(data_server, "FRAME_TIMEOUT", .08)
    async def run():
        async with RunningBackend() as h:
            handshakes = [await h.connect() for _ in range(4)]
            await eventually(lambda: len(h.server._clients) == 4)
            assert h.server.data_clients == 0
            r, _ = await h.connect()
            assert (await receive(r))[1]["code"] == "MAX_DATA_CLIENTS"
            reader, writer = handshakes[0]
            for chunk in (b"S", b"Q", b"D"):
                writer.write(chunk)
                await asyncio.sleep(.015)
            for reader, _ in handshakes:
                await eof(reader)
            await eventually(lambda: not h.server._clients)
            assert (await h.subscribe({"mode": "live"}))[2][0] == 2
    asyncio.run(run())


def test_slow_client_gap_and_independent_acquisition(monkeypatch):
    async def run():
        async with RunningBackend() as h:
            original = data_server.send_frame
            entered, release = asyncio.Event(), asyncio.Event()
            blocked_writer = None
            async def gated(writer, frame):
                nonlocal blocked_writer
                if frame.kind == sqdp.Kind.SPECTRUM and blocked_writer is None:
                    blocked_writer = writer
                    entered.set()
                    await release.wait()
                await original(writer, frame)
            monkeypatch.setattr(data_server, "send_frame", gated)
            slow, _, _ = await h.subscribe({"mode": "live"})
            await h.acquisition()
            await h.produce(1)
            await asyncio.wait_for(entered.wait(), 2)
            await h.produce(104)
            fast, _, response = await h.subscribe({"mode": "live"})
            assert response[1]["start_sequence"] == 106
            await h.produce(1)
            assert (await receive(fast))[1]["sequence"] == 106
            release.set()
            assert (await receive(slow))[1]["sequence"] == 1
            assert await receive(slow) == (4, {"boot_id": h.model.boot_id, "first_sequence": 2, "last_sequence": 6}, b"")
            assert (await receive(slow))[1]["sequence"] == 7
    asyncio.run(run())


def test_reboot_closes_data_and_binds_again():
    async def run():
        async with RunningBackend() as h:
            reader, _, _ = await h.subscribe({"mode": "live"})
            boot = h.model.boot_id
            await h.acquisition()
            await h.produce(1)
            await receive(reader)
            await h.command("cancel", "name=acquire_continuous")
            await h.clock.advance(.02)
            # Use the real control server reboot path, not a separate SQDP restart.
            cr, cw = await asyncio.open_connection(h.control.host, h.control.port)
            h.writers.append(cw)
            cw.write(b"#reboot <id=1>\n")
            assert parse_response(await asyncio.wait_for(cr.readline(), 2)).verb == "accepted"
            await eof(reader)
            await eventually(lambda: h.control.listening and h.model.boot_id != boot)
            assert h.server.listening and h.server.data_clients == 0
            reader, _, error = await h.subscribe({"mode": "resume", "boot_id": boot, "sequence": 1})
            assert error == (5, {"code": "BOOT_MISMATCH", "boot_id": h.model.boot_id}, b"")
            await eof(reader)
            assert (await h.subscribe({"mode": "earliest"}))[2][1]["start_sequence"] == 1
            assert not h.model.spectra
    asyncio.run(run())


def test_port_collision_and_failed_bind():
    async def run():
        model = FictitiousBackendSimulator(BackendConfig())
        try:
            with pytest.raises(ValueError):
                await model.start("127.0.0.1", model.config.data_port)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                sock.listen()
                other = FictitiousBackendSimulator(BackendConfig(data_port=sock.getsockname()[1]))
                try:
                    with pytest.raises(OSError):
                        await other.start("127.0.0.1", 1)
                    assert other._data_server is None
                finally:
                    await other.close()
        finally:
            await model.close()
    asyncio.run(run())


def test_codec_independent_float_and_metadata_validation():
    metadata = {"boot_id": BOOT, "acquisition_id": ACQUISITION, "sequence": 1, "spectrum_index": 1,
                "started_at": None, "finished_at": None, "bandwidth": 500, "channels": 128,
                "integration_time": 100}
    payload = struct.pack(">128f", *([1.5] * 128))
    async def decode(wire):
        reader = asyncio.StreamReader()
        reader.feed_data(wire)
        reader.feed_eof()
        return await sqdp.read_frame(reader)
    frame = asyncio.run(decode(raw(3, metadata, payload)))
    assert frame.metadata == metadata and frame.payload == payload
    for bad in (float("nan"), float("inf"), -1.):
        with pytest.raises(sqdp.SQDPError, match="INVALID_PAYLOAD"):
            asyncio.run(decode(raw(3, metadata, struct.pack(">f", bad) + payload[4:])))
    for updates in ({"sequence": True}, {"channels": 129}, {"bandwidth": 501}, {"integration_time": 100.0},
                    {"started_at": "2026-02-30T00:00:00.000000Z"}, {"extra": 1}):
        with pytest.raises(sqdp.SQDPError, match="INVALID_METADATA"):
            asyncio.run(decode(raw(3, {**metadata, **updates}, payload)))
    with pytest.raises(sqdp.SQDPError, match="INVALID_PAYLOAD"):
        asyncio.run(decode(raw(3, metadata, payload[:-1])))
    encoded = sqdp.encode_frame(frame)
    assert encoded[:4] == b"SQDP"
    assert struct.unpack(">HHII", encoded[4:16]) == (1, 3, len(encoded)-16-512, 512)
    assert encoded[-512:] == payload


def test_send_deadline_covers_blocked_transport(monkeypatch):
    monkeypatch.setattr(sqdp, "SEND_TIMEOUT", .03)

    class BlockedWriter:
        def __init__(self):
            self.writes = []

        def write(self, data):
            self.writes.append(data)

        async def drain(self):
            await asyncio.Event().wait()

    async def run():
        writer = BlockedWriter()
        with pytest.raises(TimeoutError):
            await sqdp.send_frame(writer, sqdp.Frame(sqdp.Kind.SUBSCRIBE, {"mode": "live"}))
        assert writer.writes == [raw(1, {"mode": "live"})]
    asyncio.run(run())


def test_partial_frame_timeout_and_coalesced_messages(monkeypatch):
    monkeypatch.setattr(sqdp, "FRAME_TIMEOUT", .05)

    async def run():
        reader = asyncio.StreamReader()
        reader.feed_data(b"S")
        with pytest.raises(TimeoutError):
            await sqdp.read_frame(reader)
        reader = asyncio.StreamReader()
        reader.feed_data(raw(1, {"mode": "earliest"}) + raw(1, {"mode": "live"}))
        assert (await sqdp.read_frame(reader)).metadata == {"mode": "earliest"}
        assert (await sqdp.read_frame(reader)).metadata == {"mode": "live"}
        reader = asyncio.StreamReader()
        reader.feed_data(b"SQDP")
        reader.feed_eof()
        with pytest.raises(asyncio.IncompleteReadError):
            await sqdp.read_frame(reader)
    asyncio.run(run())


def test_data_failure_leaves_other_client_and_control_usable():
    async def run():
        async with RunningBackend() as h:
            reader, _, _ = await h.subscribe({"mode": "live"})
            await h.acquisition()
            bad_reader, bad_writer = await h.connect()
            bad_writer.write(raw(1, b'{"mode":"live","mode":"live"}'))
            assert (await receive(bad_reader))[1]["code"] == "INVALID_METADATA"
            await eof(bad_reader)
            await h.produce(1)
            assert (await receive(reader))[1]["sequence"] == 1
            cr, cw = await asyncio.open_connection(h.control.host, h.control.port)
            h.writers.append(cw)
            cw.write(b"#status <id=1>\n")
            reply = parse_response(await asyncio.wait_for(cr.readline(), 2))
            assert reply.fields["activity"] == "acquiring_continuous"
            assert h.server.data_clients == 1
    asyncio.run(run())


def test_logical_subscription_recovers_after_real_ring_eviction_and_stops_on_reboot():
    from synqaro_dummy.hardware.fictitious_backend.data_client import DataSubscription, Gap, PeerError

    async def run():
        async with RunningBackend() as h:
            await h.acquisition()
            await h.produce(1)
            boot = h.model.boot_id
            client = DataSubscription("127.0.0.1", h.model.config.data_port,
                                      expected_hardware_id="backend-a", expected_boot_id=boot,
                                      mode="earliest")
            try:
                assert (await asyncio.wait_for(client.receive(), 1)).sequence == 1
                assert client.next_sequence == 2
                # Abort only the selected subscriber. This is a test injection,
                # not an implemented public fault-injection capability.
                assert h.server.data_clients == 1
                for writer in tuple(h.server._clients.values()):
                    writer.transport.abort()
                await eventually(lambda: h.server.data_clients == 0)
                await h.produce(103)
                assert h.model.next_sequence == 105
                assert h.model.spectra[0].sequence == 5
                assert (await h.command("status")).fields["activity"] == "acquiring_continuous"
                assert await asyncio.wait_for(client.receive(), 1) == Gap(boot, 2, 4)
                assert (await asyncio.wait_for(client.receive(), 1)).sequence == 5
                assert client.next_sequence == 6
                assert (await h.command("cancel", "name=acquire_continuous")).verb == "accepted"
                await h.clock.advance(.02)
                assert (await h.command("status")).fields["activity"] == "idle"
                # Consume all complete old-boot frames before reboot. They may
                # legitimately already be buffered in the TCP stream.
                for sequence in range(6, 105):
                    assert (await asyncio.wait_for(client.receive(), 1)).sequence == sequence
                assert client.next_sequence == 105
                cr, cw = await asyncio.open_connection(h.control.host, h.control.port)
                h.writers.append(cw)
                cw.write(b"#reboot <id=1>\n")
                await cw.drain()
                assert parse_response(await asyncio.wait_for(cr.readline(), 2)).verb == "accepted"
                await eventually(lambda: h.control.listening and h.model.boot_id != boot)
                assert h.model.next_sequence == 1
                with pytest.raises(PeerError, match="BOOT_MISMATCH"):
                    await asyncio.wait_for(client.receive(), 1)
                assert client.closed and client.next_sequence == 105
            finally:
                client.close()
    asyncio.run(run())
