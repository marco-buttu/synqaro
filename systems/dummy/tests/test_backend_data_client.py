"""Independent SQDP client oracles: raw bytes, not the production frame encoder."""

import asyncio
from contextlib import asynccontextmanager
import json
import struct

import pytest

from synqaro_dummy.hardware.fictitious_backend import data_client, sqdp
from synqaro_dummy.hardware.fictitious_backend.data_client import (
    DataConnection, Gap, PeerError, ReceivedSpectrum,
)
from synqaro_dummy.hardware.fictitious_backend.sqdp import SQDPError


BOOT = "1" * 32
OTHER_BOOT = "2" * 32
ACQUISITION = "3c14736f-b03b-40ab-b445-1c0515145d1d"


def wire(kind, fields, payload=b"", *, magic=b"SQDP", version=1):
    raw = json.dumps(fields, separators=(",", ":")).encode()
    return struct.pack(">4sHHII", magic, version, kind, len(raw), len(payload)) + raw + payload


def accepted(start=42, **changes):
    return wire(2, {"hardware_id": "backend-a", "boot_id": BOOT,
                    "start_sequence": start, **changes})


def spectrum(sequence=42, *, payload=None, **changes):
    fields = {"boot_id": BOOT, "acquisition_id": ACQUISITION, "sequence": sequence,
              "spectrum_index": 5, "started_at": "2026-12-02T09:50:00.000000Z",
              "finished_at": "2026-12-02T09:50:01.000000Z", "bandwidth": 500,
              "channels": 128, "integration_time": 1000, **changes}
    if payload is None:
        payload = struct.pack(">128f", *([0.0, 1.25, 2.5, 4.0] * 32))
    return wire(3, fields, payload)


def gap(first, last, **changes):
    return wire(4, {"boot_id": BOOT, "first_sequence": first,
                    "last_sequence": last, **changes})


@asynccontextmanager
async def peer(handler):
    """Own a raw loopback peer and propagate assertion failures from its task."""
    tasks = []

    async def serve(reader, writer):
        try:
            header = await reader.readexactly(16)
            assert header[:8] == b"SQDP\x00\x01\x00\x01"
            length, payload = struct.unpack(">II", header[8:])
            assert 0 < length <= 4096 and payload == 0
            metadata = json.loads(await reader.readexactly(length))
            await handler(metadata, reader, writer)
        finally:
            writer.close()
            await writer.wait_closed()

    def connected(reader, writer):
        tasks.append(asyncio.create_task(serve(reader, writer)))

    server = await asyncio.start_server(connected, "127.0.0.1", 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()
        await server.wait_closed()
        if tasks:
            await asyncio.wait_for(asyncio.gather(*tasks), 2)


async def connect(port, **kwargs):
    return await DataConnection.connect("127.0.0.1", port,
                                        expected_hardware_id="backend-a",
                                        expected_boot_id=BOOT, **kwargs)


@pytest.mark.parametrize("mode,sequence", [("live", None), ("earliest", None), ("resume", 42)])
def test_subscription_and_ordered_delivery(mode, sequence):
    async def exercise():
        async def handler(metadata, reader, writer):
            expected = {"mode": mode}
            if mode == "resume":
                expected.update(boot_id=BOOT, sequence=42)
            assert metadata == expected
            # Fragment the handshake, then coalesce subsequent frames.
            reply = accepted()
            writer.write(reply[:7])
            await writer.drain()
            await asyncio.sleep(.01)
            writer.write(reply[7:] + spectrum() + gap(43, 45) + spectrum(
                46, spectrum_index=9, started_at=None, finished_at=None))
            await writer.drain()
            assert await reader.read() == b""  # No ACK or second subscribe.

        async with peer(handler) as port:
            connection = await connect(port, mode=mode, sequence=sequence)
            try:
                assert connection.next_sequence == 42
                first = await connection.receive()
                assert isinstance(first, ReceivedSpectrum)
                assert first.sequence == 42 and first.spectrum_index == 5
                assert first.acquisition_id == ACQUISITION and first.boot_id == BOOT
                assert first.bandwidth == 500 and first.integration_time == 1000
                assert first.values == (0.0, 1.25, 2.5, 4.0) * 32
                assert first.started_at == "2026-12-02T09:50:00.000000Z"
                assert connection.next_sequence == 43
                assert await connection.receive() == Gap(BOOT, 43, 45)
                assert connection.next_sequence == 46
                last = await connection.receive()
                assert last.sequence == 46 and last.started_at is None and last.finished_at is None
                assert connection.next_sequence == 47
            finally:
                connection.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("reply,code,mode", [
    (accepted(hardware_id="backend-b"), "HARDWARE_ID_MISMATCH", "live"),
    (accepted(boot_id=OTHER_BOOT), "BOOT_MISMATCH", "live"),
    (accepted(43), "SEQUENCE_MISMATCH", "resume"),
    (spectrum(), "INVALID_SUBSCRIPTION", "live"),
    (accepted(start_sequence=True), "INVALID_METADATA", "live"),
])
def test_invalid_handshake(reply, code, mode):
    async def exercise():
        async def handler(metadata, reader, writer):
            writer.write(reply)
            await writer.drain()
            assert await reader.read() == b""
        async with peer(handler) as port:
            with pytest.raises(SQDPError) as exc:
                await connect(port, mode=mode, sequence=42 if mode == "resume" else None)
            assert exc.value.code == code
    asyncio.run(exercise())


@pytest.mark.parametrize("metadata", [
    {"code": "MAX_DATA_CLIENTS", "limit": 4},
    {"code": "BOOT_MISMATCH", "boot_id": OTHER_BOOT},
    {"code": "SEQUENCE_AHEAD", "next_sequence": 12},
    {"code": "FUTURE_ERROR", "description": "Unrecognized diagnostic"},
])
def test_peer_error_preserved(metadata):
    async def exercise():
        async def handler(request, reader, writer):
            writer.write(wire(5, metadata))
            await writer.drain()
            assert await reader.read() == b""
        async with peer(handler) as port:
            with pytest.raises(PeerError) as exc:
                await connect(port)
            assert exc.value.code == metadata["code"]
            assert exc.value.metadata == metadata
    asyncio.run(exercise())


@pytest.mark.parametrize("message,code", [
    (spectrum(41), "SEQUENCE_MISMATCH"),
    (spectrum(43), "SEQUENCE_MISMATCH"),
    (gap(41, 43), "SEQUENCE_MISMATCH"),
    (gap(43, 45), "SEQUENCE_MISMATCH"),
    (gap(42, 41), "INVALID_METADATA"),
    (gap(42, 43, boot_id=OTHER_BOOT), "BOOT_MISMATCH"),
    (spectrum(boot_id=OTHER_BOOT), "BOOT_MISMATCH"),
    (spectrum(channels=129), "INVALID_METADATA"),
    (spectrum(bandwidth=501), "INVALID_METADATA"),
    (spectrum(payload=struct.pack(">f", 1.25)), "INVALID_PAYLOAD"),
    (spectrum(payload=struct.pack(">128f", *([float("nan")] * 128))), "INVALID_PAYLOAD"),
    (spectrum(payload=struct.pack(">128f", *([float("inf")] * 128))), "INVALID_PAYLOAD"),
    (spectrum(payload=struct.pack(">128f", *([-1.0] * 128))), "INVALID_PAYLOAD"),
    (spectrum(started_at=None), "INVALID_METADATA"),
    (accepted(), "INVALID_SUBSCRIPTION"),
    (wire(1, {"mode": "live"}), "INVALID_SUBSCRIPTION"),
    (wire(4, {}, magic=b"BAD!"), None),
    (struct.pack(">4sHHII", b"SQDP", 1, 3, 4097, 0), None),
    (wire(4, {}, version=2), "UNSUPPORTED_VERSION"),
    (wire(99, {}), "UNKNOWN_MESSAGE_TYPE"),
    (struct.pack(">4sHHII", b"SQDP", 1, 3, 1, 16385), None),
    (struct.pack(">4sHHII", b"SQDP", 1, 4, 1, 0) + b"{", "INVALID_METADATA"),
    (struct.pack(">4sHHII", b"SQDP", 1, 4, 13, 0) + b'{"x":1,"x":2}', "INVALID_METADATA"),
    (struct.pack(">4sHHII", b"SQDP", 1, 4, 1, 0) + b"\xff", "INVALID_METADATA"),
])
def test_invalid_stream_closes_without_advancing_cursor(message, code):
    async def exercise():
        async def handler(metadata, reader, writer):
            writer.write(accepted() + message)
            await writer.drain()
            assert await reader.read() == b""
        async with peer(handler) as port:
            connection = await connect(port)
            try:
                with pytest.raises(SQDPError) as exc:
                    await connection.receive()
                assert exc.value.code == code
                assert connection.closed and connection.next_sequence == 42
            finally:
                connection.close()
    asyncio.run(exercise())


def test_peer_error_after_subscription_preserves_cursor():
    async def exercise():
        async def handler(metadata, reader, writer):
            writer.write(accepted() + spectrum() + wire(5, {"code": "FUTURE_ERROR"}))
            await writer.drain()
            assert await reader.read() == b""
        async with peer(handler) as port:
            connection = await connect(port)
            try:
                assert (await connection.receive()).sequence == 42
                with pytest.raises(PeerError, match="FUTURE_ERROR"):
                    await connection.receive()
                assert connection.closed and connection.next_sequence == 43
            finally:
                connection.close()
    asyncio.run(exercise())


def test_incomplete_frame_eof_keeps_last_delivered_cursor():
    async def exercise():
        async def handler(metadata, reader, writer):
            writer.write(accepted() + spectrum() + spectrum(43)[:-2])
            await writer.drain()
        async with peer(handler) as port:
            connection = await connect(port)
            try:
                assert (await connection.receive()).sequence == 42
                with pytest.raises(asyncio.IncompleteReadError):
                    await connection.receive()
                assert connection.closed and connection.next_sequence == 43
            finally:
                connection.close()
    asyncio.run(exercise())


def test_handshake_timeout(monkeypatch):
    monkeypatch.setattr(data_client, "HANDSHAKE_TIMEOUT", .04)
    async def exercise():
        async def handler(metadata, reader, writer):
            assert await reader.read() == b""
        async with peer(handler) as port:
            with pytest.raises(TimeoutError):
                await connect(port)
    asyncio.run(exercise())


def test_incomplete_frame_timeout(monkeypatch):
    monkeypatch.setattr(sqdp, "FRAME_TIMEOUT", .04)
    async def exercise():
        async def handler(metadata, reader, writer):
            writer.write(accepted() + spectrum()[:20])
            await writer.drain()
            assert await reader.read() == b""
        async with peer(handler) as port:
            connection = await connect(port)
            try:
                with pytest.raises(TimeoutError):
                    await connection.receive()
                assert connection.closed and connection.next_sequence == 42
            finally:
                connection.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("cancel", [False, True])
def test_idle_receive_and_explicit_close_or_cancel(monkeypatch, cancel):
    monkeypatch.setattr(sqdp, "FRAME_TIMEOUT", .02)
    async def exercise():
        async def handler(metadata, reader, writer):
            writer.write(accepted())
            await writer.drain()
            assert await reader.read() == b""
        async with peer(handler) as port:
            connection = await connect(port)
            try:
                waiting = asyncio.create_task(connection.receive())
                await asyncio.sleep(.06)
                assert not waiting.done()  # No idle-frame deadline.
                with pytest.raises(RuntimeError, match="Only one"):
                    await connection.receive()
                if cancel:
                    waiting.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await waiting
                else:
                    connection.close()
                    with pytest.raises((ConnectionError, asyncio.IncompleteReadError)):
                        await asyncio.wait_for(waiting, .5)
                assert connection.closed and connection.next_sequence == 42
            finally:
                connection.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("mode,sequence", [("other", None), ("resume", None), ("resume", 0),
                                          ("resume", True), ("live", 1)])
def test_invalid_subscription_rejected_before_connect(monkeypatch, mode, sequence):
    async def unexpected(*args, **kwargs):
        pytest.fail("Invalid subscription attempted a connection")
    monkeypatch.setattr(asyncio, "open_connection", unexpected)
    with pytest.raises((SQDPError, ValueError)):
        asyncio.run(connect(12345, mode=mode, sequence=sequence))


def test_connection_attempt_timeout(monkeypatch):
    async def blocked(*args, **kwargs):
        await asyncio.Event().wait()
    monkeypatch.setattr(asyncio, "open_connection", blocked)
    monkeypatch.setattr(data_client, "CONNECT_TIMEOUT", .02)
    with pytest.raises(TimeoutError):
        asyncio.run(connect(12345))


# Recovery tests use the same independent raw peer, never the production encoder.


def subscription(port, **kwargs):
    return data_client.DataSubscription("127.0.0.1", port,
                                        expected_hardware_id="backend-a",
                                        expected_boot_id=BOOT, **kwargs)


def resume_at(sequence):
    return {"mode": "resume", "boot_id": BOOT, "sequence": sequence}


def test_recovery_after_spectrum_gap_and_partial_frame(monkeypatch):
    monkeypatch.setattr(data_client, "RETRY_PAUSE", .02)
    async def exercise():
        requests = []
        times = []

        async def handler(metadata, reader, writer):
            requests.append(metadata)
            times.append(asyncio.get_running_loop().time())
            if len(requests) == 1:
                writer.write(accepted() + spectrum())
            elif len(requests) == 2:
                writer.write(accepted(43) + gap(43, 45) + spectrum(46)[:-2])
            elif len(requests) == 3:
                writer.write(wire(5, {"code": "MAX_DATA_CLIENTS", "limit": 4}))
            else:
                writer.write(accepted(46) + spectrum(46))
            await writer.drain()

        async with peer(handler) as port:
            client = subscription(port)
            try:
                assert client.next_sequence is None
                assert (await client.receive()).sequence == 42
                assert client.next_sequence == 43
                assert await client.receive() == Gap(BOOT, 43, 45)
                assert client.next_sequence == 46
                assert (await asyncio.wait_for(client.receive(), 1)).sequence == 46
                assert client.next_sequence == 47 and not client.initial_outcome_uncertain
                assert requests == [{"mode": "live"}, resume_at(43), resume_at(46), resume_at(46)]
                assert times[3] - times[2] >= .018
            finally:
                client.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("mode,sequence", [("live", None), ("earliest", None), ("resume", 42)])
def test_unobserved_initial_acceptance_retries_original_mode(monkeypatch, mode, sequence):
    monkeypatch.setattr(data_client, "RETRY_PAUSE", .01)
    async def exercise():
        requests = []
        async def handler(metadata, reader, writer):
            requests.append(metadata)
            if len(requests) == 1:
                writer.write(accepted()[:12])
            else:
                start = sequence if mode == "resume" else 55
                writer.write(accepted(start) + spectrum(start))
            await writer.drain()
        async with peer(handler) as port:
            client = subscription(port, mode=mode, sequence=sequence)
            try:
                event = await asyncio.wait_for(client.receive(), 1)
                assert event.sequence == (42 if mode == "resume" else 55)
                assert client.initial_outcome_uncertain
                expected = resume_at(42) if mode == "resume" else {"mode": mode}
                assert requests == [expected, expected]
            finally:
                client.close()
    asyncio.run(exercise())


def test_initial_capacity_refusal_is_known_and_retryable(monkeypatch):
    monkeypatch.setattr(data_client, "RETRY_PAUSE", .02)
    async def exercise():
        requests = []
        times = []
        async def handler(metadata, reader, writer):
            requests.append(metadata)
            times.append(asyncio.get_running_loop().time())
            writer.write(wire(5, {"code": "MAX_DATA_CLIENTS", "limit": 4})
                         if len(requests) == 1 else accepted() + spectrum())
            await writer.drain()
        async with peer(handler) as port:
            client = subscription(port)
            try:
                assert (await asyncio.wait_for(client.receive(), 1)).sequence == 42
                assert not client.initial_outcome_uncertain
                assert requests == [{"mode": "live"}] * 2
                assert times[1] - times[0] >= .018
            finally:
                client.close()
    asyncio.run(exercise())


def test_partial_frame_timeout_recovers_without_advancing(monkeypatch):
    monkeypatch.setattr(sqdp, "FRAME_TIMEOUT", .03)
    async def exercise():
        requests = []
        async def handler(metadata, reader, writer):
            requests.append(metadata)
            if len(requests) == 1:
                writer.write(accepted() + spectrum() + spectrum(43)[:20])
                await writer.drain()
                assert await reader.read() == b""
            else:
                writer.write(accepted(43) + spectrum(43))
                await writer.drain()
        async with peer(handler) as port:
            client = subscription(port)
            try:
                assert (await client.receive()).sequence == 42
                assert (await asyncio.wait_for(client.receive(), 1)).sequence == 43
                assert requests == [{"mode": "live"}, resume_at(43)]
                assert client.next_sequence == 44
            finally:
                client.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("reply,exception,code", [
    (accepted(43, hardware_id="backend-b"), SQDPError, "HARDWARE_ID_MISMATCH"),
    (accepted(43, boot_id=OTHER_BOOT), SQDPError, "BOOT_MISMATCH"),
    (accepted(44), SQDPError, "SEQUENCE_MISMATCH"),
    (wire(5, {"code": "BOOT_MISMATCH", "boot_id": OTHER_BOOT}), PeerError, "BOOT_MISMATCH"),
    (wire(5, {"code": "SEQUENCE_AHEAD", "next_sequence": 12}), PeerError, "SEQUENCE_AHEAD"),
    (wire(5, {"code": "INVALID_SUBSCRIPTION"}), PeerError, "INVALID_SUBSCRIPTION"),
    (wire(5, {"code": "FUTURE_ERROR", "description": "Keep this"}), PeerError, "FUTURE_ERROR"),
    (wire(2, {"hardware_id": "backend-a", "boot_id": BOOT, "start_sequence": 43}, version=2),
     SQDPError, "UNSUPPORTED_VERSION"),
    (b"BAD!" + accepted(43)[4:], SQDPError, None),
    (struct.pack(">4sHHII", b"SQDP", 1, 2, 4097, 0), SQDPError, None),
    (accepted(43, start_sequence=True), SQDPError, "INVALID_METADATA"),
])
def test_terminal_recovery_errors_preserve_cursor_and_diagnostics(reply, exception, code):
    async def exercise():
        requests = []
        async def handler(metadata, reader, writer):
            requests.append(metadata)
            if len(requests) == 1:
                writer.write(accepted() + spectrum())
                await writer.drain()
            else:
                writer.write(reply)
                await writer.drain()
                assert await reader.read() == b""
        async with peer(handler) as port:
            client = subscription(port)
            try:
                assert (await client.receive()).sequence == 42
                with pytest.raises(exception) as exc:
                    await asyncio.wait_for(client.receive(), 1)
                assert exc.value.code == code
                if code == "FUTURE_ERROR":
                    assert exc.value.metadata["description"] == "Keep this"
                assert client.closed and client.next_sequence == 43
                with pytest.raises(ConnectionError):
                    await client.receive()
                assert requests == [{"mode": "live"}, resume_at(43)]
            finally:
                client.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("message,code", [
    (spectrum(44), "SEQUENCE_MISMATCH"),
    (spectrum(43, boot_id=OTHER_BOOT), "BOOT_MISMATCH"),
    (spectrum(43, payload=struct.pack(">128f", *([-1.0] * 128))), "INVALID_PAYLOAD"),
])
def test_complete_invalid_stream_frame_is_not_retried(message, code):
    async def exercise():
        requests = []
        async def handler(metadata, reader, writer):
            requests.append(metadata)
            writer.write(accepted() + spectrum() + message)
            await writer.drain()
            assert await reader.read() == b""
        async with peer(handler) as port:
            client = subscription(port)
            try:
                assert (await client.receive()).sequence == 42
                with pytest.raises(SQDPError) as exc:
                    await asyncio.wait_for(client.receive(), 1)
                assert exc.value.code == code
                assert client.closed and client.next_sequence == 43
                assert requests == [{"mode": "live"}]
            finally:
                client.close()
    asyncio.run(exercise())


@pytest.mark.parametrize("stage", ["connect", "pause", "idle"])
@pytest.mark.parametrize("cancel", [False, True])
def test_recovery_close_or_cancel_is_prompt(monkeypatch, stage, cancel):
    monkeypatch.setattr(sqdp, "FRAME_TIMEOUT", .02)
    async def exercise():
        entered = asyncio.Event()
        if stage != "idle":
            async def blocked(*args, **kwargs):
                entered.set()
                if stage == "pause":
                    raise ConnectionRefusedError("Test connection refusal")
                await asyncio.Event().wait()
            monkeypatch.setattr(asyncio, "open_connection", blocked)
        async def handler(metadata, reader, writer):
            writer.write(accepted())
            await writer.drain()
            entered.set()
            assert await reader.read() == b""
        async with peer(handler) as port:
            client = subscription(port)
            waiting = asyncio.create_task(client.receive())
            try:
                await asyncio.wait_for(entered.wait(), 1)
                if stage == "pause":
                    # The connection attempt failed before the default five-second pause.
                    assert client.initial_outcome_uncertain
                if stage == "idle":
                    await asyncio.sleep(.06)
                    assert not waiting.done()
                    assert client.next_sequence == 42
                with pytest.raises(RuntimeError, match="Only one"):
                    await client.receive()
                if cancel:
                    waiting.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await asyncio.wait_for(waiting, .5)
                else:
                    client.close()
                    with pytest.raises(ConnectionError):
                        await asyncio.wait_for(waiting, .5)
                assert client.closed
                with pytest.raises(ConnectionError):
                    await client.receive()
            finally:
                client.close()
                await asyncio.gather(waiting, return_exceptions=True)
    asyncio.run(exercise())


def test_recovery_defaults():
    assert data_client.CONNECT_TIMEOUT == 2
    assert data_client.RETRY_PAUSE == 5


@pytest.mark.parametrize("failure", ["connect_refused", "connect_timeout", "handshake_timeout"])
def test_failed_initial_attempt_recovers_after_pause(monkeypatch, failure):
    monkeypatch.setattr(data_client, "RETRY_PAUSE", .02)
    monkeypatch.setattr(data_client, "CONNECT_TIMEOUT", .03)
    monkeypatch.setattr(data_client, "HANDSHAKE_TIMEOUT", .03)

    async def exercise():
        real_connect = asyncio.open_connection
        attempts = []
        requests = []
        async def connect_once(*args, **kwargs):
            attempts.append(asyncio.get_running_loop().time())
            if len(attempts) == 1:
                if failure == "connect_refused":
                    raise ConnectionRefusedError("Test connection refusal")
                if failure == "connect_timeout":
                    await asyncio.Event().wait()
            return await real_connect(*args, **kwargs)
        monkeypatch.setattr(asyncio, "open_connection", connect_once)
        async def handler(metadata, reader, writer):
            requests.append(metadata)
            if failure == "handshake_timeout" and len(requests) == 1:
                assert await reader.read() == b""
            else:
                writer.write(accepted() + spectrum())
                await writer.drain()
        async with peer(handler) as port:
            client = subscription(port)
            try:
                assert (await asyncio.wait_for(client.receive(), 1)).sequence == 42
                assert client.initial_outcome_uncertain
                assert len(attempts) == 2 and attempts[1] - attempts[0] >= .018
                assert requests == [{"mode": "live"}] * (2 if failure == "handshake_timeout" else 1)
            finally:
                client.close()
    asyncio.run(exercise())
