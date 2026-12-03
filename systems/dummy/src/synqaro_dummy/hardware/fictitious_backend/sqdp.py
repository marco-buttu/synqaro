"""Strict, bounded SQDP v1 framing for the Dummy backend."""

import asyncio
from dataclasses import dataclass
from datetime import datetime
from enum import IntEnum
import json
import math
import re
import struct

from synqaro_dummy.profiles.fictitious_backend import SETTINGS, _identity

HEADER = struct.Struct(">4sHHII")
VERSION = 1
MAX_METADATA = 4096
MAX_PAYLOAD = 16384
FRAME_TIMEOUT = 2.0
SEND_TIMEOUT = 5.0
BOOT = re.compile(r"[0-9a-f]{32}")
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z")
CODE = re.compile(r"[A-Z][A-Z0-9_]*")


class Kind(IntEnum):
    SUBSCRIBE = 1
    SUBSCRIBED = 2
    SPECTRUM = 3
    GAP = 4
    ERROR = 5


class SQDPError(Exception):
    """A deterministic violation; a missing code means close without reply."""

    def __init__(self, code, **context):
        super().__init__(code or "Invalid SQDP framing")
        self.code = code
        self.context = context


@dataclass(frozen=True)
class Frame:
    kind: Kind
    metadata: dict
    payload: bytes = b""


def _keys(fields, required, optional=()):
    return set(required) <= fields.keys() <= set(required) | set(optional)


def _match(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _positive(value):
    return type(value) is int and value > 0


def _timestamp(value):
    if not _match(UTC, value):
        return False
    try:
        datetime.fromisoformat(value)
        return True
    except ValueError:
        return False


def _setting(name, value):
    spec = SETTINGS[name]
    return (type(value) is int and spec["minimum"] <= value <= spec["maximum"]
            and ("enum" not in spec or value in spec["enum"])
            and ("resolution" not in spec or (value - spec["minimum"]) % spec["resolution"] == 0))


def validate(frame):
    kind, m, payload = frame.kind, frame.metadata, frame.payload
    if type(m) is not dict:
        raise SQDPError("INVALID_METADATA")
    if kind != Kind.SPECTRUM and payload:
        raise SQDPError("INVALID_PAYLOAD")
    if kind == Kind.SUBSCRIBE:
        mode = m.get("mode")
        if not isinstance(mode, str):
            raise SQDPError("INVALID_METADATA")
        if mode in ("live", "earliest"):
            valid = _keys(m, {"mode"})
        elif mode == "resume":
            valid = (_keys(m, {"mode", "boot_id", "sequence"})
                     and _match(BOOT, m["boot_id"]) and _positive(m["sequence"]))
        else:
            raise SQDPError("INVALID_SUBSCRIPTION")
    elif kind == Kind.SUBSCRIBED:
        valid = (_keys(m, {"hardware_id", "boot_id", "start_sequence"})
                 and _identity(m["hardware_id"]) and _match(BOOT, m["boot_id"])
                 and _positive(m["start_sequence"]))
    elif kind == Kind.GAP:
        valid = (_keys(m, {"boot_id", "first_sequence", "last_sequence"})
                 and _match(BOOT, m["boot_id"]) and _positive(m["first_sequence"])
                 and _positive(m["last_sequence"]) and m["first_sequence"] <= m["last_sequence"])
    elif kind == Kind.SPECTRUM:
        valid = (_keys(m, {"boot_id", "acquisition_id", "sequence", "spectrum_index", "started_at",
                           "finished_at", "bandwidth", "channels", "integration_time"})
                 and _match(BOOT, m["boot_id"]) and _match(UUID, m["acquisition_id"])
                 and _positive(m["sequence"]) and _positive(m["spectrum_index"])
                 and m["spectrum_index"] <= m["sequence"]
                 and all(_setting(name, m[name]) for name in SETTINGS)
                 and ((m["started_at"] is None and m["finished_at"] is None)
                      or (_timestamp(m["started_at"]) and _timestamp(m["finished_at"])
                          and m["started_at"] <= m["finished_at"])))
        if valid and (len(payload) != 4 * m["channels"] or any(
                not math.isfinite(value) or value < 0 for (value,) in struct.iter_unpack(">f", payload))):
            raise SQDPError("INVALID_PAYLOAD")
    elif kind == Kind.ERROR:
        code = m.get("code")
        if not _match(CODE, code):
            raise SQDPError("INVALID_METADATA")
        extra = {"BOOT_MISMATCH": "boot_id", "SEQUENCE_AHEAD": "next_sequence",
                 "MAX_DATA_CLIENTS": "limit"}.get(code)
        required = {"code"} | ({extra} if extra else set())
        valid = (_keys(m, required, {"description"})
                 and ("description" not in m or isinstance(m["description"], str)))
        if valid and extra:
            valid = {"boot_id": lambda v: _match(BOOT, v), "next_sequence": _positive,
                     "limit": lambda v: type(v) is int and v == 4}[extra](m[extra])
    else:
        raise SQDPError("UNKNOWN_MESSAGE_TYPE")
    if not valid:
        raise SQDPError("INVALID_METADATA")


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError("Nonfinite JSON number")


def _decode_metadata(raw):
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_nonfinite)
    except (ValueError, RecursionError) as error:
        raise SQDPError("INVALID_METADATA") from error


def encode_frame(frame):
    validate(frame)
    try:
        metadata = json.dumps(frame.metadata, allow_nan=False, separators=(",", ":"),
                              ensure_ascii=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError) as error:
        raise SQDPError("INVALID_METADATA") from error
    if not 1 <= len(metadata) <= MAX_METADATA or len(frame.payload) > MAX_PAYLOAD:
        raise SQDPError(None)
    return HEADER.pack(b"SQDP", VERSION, frame.kind, len(metadata), len(frame.payload)) + metadata + frame.payload


async def read_frame(reader, *, allowed=None):
    """Idle waits are unlimited; once the first byte arrives, one deadline applies."""
    first = await reader.readexactly(1)
    async with asyncio.timeout(FRAME_TIMEOUT):
        header = first + await reader.readexactly(HEADER.size - 1)
        magic, version, message_type, metadata_length, payload_length = HEADER.unpack(header)
        if magic != b"SQDP" or not 1 <= metadata_length <= MAX_METADATA or payload_length > MAX_PAYLOAD:
            raise SQDPError(None)
        if version != VERSION:
            raise SQDPError("UNSUPPORTED_VERSION")
        try:
            kind = Kind(message_type)
        except ValueError as error:
            raise SQDPError("UNKNOWN_MESSAGE_TYPE") from error
        if allowed is not None and kind not in allowed:
            raise SQDPError("INVALID_SUBSCRIPTION")
        if kind != Kind.SPECTRUM and payload_length:
            raise SQDPError("INVALID_PAYLOAD")
        metadata = _decode_metadata(await reader.readexactly(metadata_length))
        payload = await reader.readexactly(payload_length)
        frame = Frame(kind, metadata, payload)
        validate(frame)
        return frame


async def send_frame(writer, frame):
    async with asyncio.timeout(SEND_TIMEOUT):
        writer.write(encode_frame(frame))
        await writer.drain()
