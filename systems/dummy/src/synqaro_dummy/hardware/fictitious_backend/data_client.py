"""One validated SQDP subscription; no automatic reconnect or control operations."""

import asyncio
from dataclasses import dataclass
import struct

from .sqdp import (
    BOOT, HEADER, MAX_METADATA, MAX_PAYLOAD, Frame, Kind, SQDPError,
    read_frame, send_frame, validate,
)
from synqaro_dummy.profiles.fictitious_backend import _identity


CONNECT_TIMEOUT = 2.0
HANDSHAKE_TIMEOUT = 2.0


class PeerError(Exception):
    """A validated error response from the backend, not a local framing error."""

    def __init__(self, metadata):
        self.metadata = dict(metadata)
        self.code = self.metadata["code"]
        super().__init__(self.code)


@dataclass(frozen=True)
class ReceivedSpectrum:
    boot_id: str
    acquisition_id: str
    sequence: int
    spectrum_index: int
    started_at: str | None
    finished_at: str | None
    bandwidth: int
    channels: int
    integration_time: int
    values: tuple[float, ...]


@dataclass(frozen=True)
class Gap:
    boot_id: str
    first_sequence: int
    last_sequence: int


class DataConnection:
    """A single TCP subscription with a cursor advanced only on delivery.

    Expected identity and port must come from validated control information.
    One caller may receive at a time. A cancelled receive closes the stream,
    since part of a frame may already have been consumed. No background reads,
    application queue, implicit subscription retry or control request is made.
    """

    def __init__(self, reader, writer, boot_id, start_sequence):
        self._reader = reader
        self._writer = writer
        self._boot_id = boot_id
        self._next_sequence = start_sequence
        self._closed = False
        self._receiving = False

    @classmethod
    async def connect(cls, host, port, *, expected_hardware_id, expected_boot_id,
                      mode="live", sequence=None):
        """Connect once, send subscribe, and verify subscribed before returning.

        Resume uses the expected boot ID and the inclusive sequence. Transport
        errors (including timeouts and incomplete reads), peer error responses
        and local SQDP violations remain distinguishable for a recovery layer.
        """
        if not isinstance(host, str) or not host.strip():
            raise ValueError("host must be nonempty")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("port must be an integer from 1 through 65535")
        if not _identity(expected_hardware_id):
            raise ValueError("Expected a valid hardware ID")
        if not isinstance(expected_boot_id, str) or BOOT.fullmatch(expected_boot_id) is None:
            raise ValueError("Expected a valid boot ID")
        metadata = {"mode": mode}
        if mode == "resume":
            metadata.update(boot_id=expected_boot_id, sequence=sequence)
        elif sequence is not None:
            raise ValueError("sequence is only valid for resume")
        request = Frame(Kind.SUBSCRIBE, metadata)
        validate(request)
        async with asyncio.timeout(CONNECT_TIMEOUT):
            reader, writer = await asyncio.open_connection(
                host, port, limit=HEADER.size + MAX_METADATA + MAX_PAYLOAD)
        try:
            await send_frame(writer, request)
            async with asyncio.timeout(HANDSHAKE_TIMEOUT):
                reply = await read_frame(reader, allowed={Kind.SUBSCRIBED, Kind.ERROR})
            if reply.kind == Kind.ERROR:
                raise PeerError(reply.metadata)
            fields = reply.metadata
            if fields["hardware_id"] != expected_hardware_id:
                raise SQDPError("HARDWARE_ID_MISMATCH", hardware_id=fields["hardware_id"])
            if fields["boot_id"] != expected_boot_id:
                raise SQDPError("BOOT_MISMATCH", boot_id=fields["boot_id"])
            start = fields["start_sequence"]
            if mode == "resume" and start != sequence:
                raise SQDPError("SEQUENCE_MISMATCH", expected=sequence, received=start)
            return cls(reader, writer, expected_boot_id, start)
        except BaseException:
            writer.transport.abort()
            raise

    @property
    def next_sequence(self):
        """Next expected sequence, including after a terminal connection error."""
        return self._next_sequence

    @property
    def closed(self):
        return self._closed

    def close(self):
        """Abort this data connection, including a pending receive. Idempotent."""
        if not self._closed:
            self._closed = True
            self._writer.transport.abort()

    async def receive(self) -> ReceivedSpectrum | Gap:
        """Deliver one validated event; wait indefinitely when the stream is idle."""
        if self._closed:
            raise ConnectionError("Data connection is closed")
        if self._receiving:
            raise RuntimeError("Only one receive may be pending")
        self._receiving = True
        try:
            frame = await read_frame(self._reader, allowed={Kind.SPECTRUM, Kind.GAP, Kind.ERROR})
            if self._closed:
                raise ConnectionError("Data connection is closed")
            if frame.kind == Kind.ERROR:
                raise PeerError(frame.metadata)
            fields = frame.metadata
            if fields["boot_id"] != self._boot_id:
                raise SQDPError("BOOT_MISMATCH", boot_id=fields["boot_id"])
            start = fields["sequence"] if frame.kind == Kind.SPECTRUM else fields["first_sequence"]
            if start != self._next_sequence:
                raise SQDPError("SEQUENCE_MISMATCH", expected=self._next_sequence, received=start)
            if frame.kind == Kind.SPECTRUM:
                values = struct.unpack(f'>{fields["channels"]}f', frame.payload)
                event = ReceivedSpectrum(**fields, values=values)
                next_sequence = event.sequence + 1
            else:
                event = Gap(**fields)
                next_sequence = event.last_sequence + 1
            # No await between cursor update and returning the validated event.
            self._next_sequence = next_sequence
            return event
        except BaseException:
            self.close()
            raise
        finally:
            self._receiving = False
