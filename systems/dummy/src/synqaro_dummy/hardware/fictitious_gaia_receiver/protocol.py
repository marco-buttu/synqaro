"""Strict, model-specific Gaia-inspired UDP version 1 wire syntax."""

import re


MAX_DATAGRAM_SIZE = 256
_FRAME = re.compile(rb"#([!-~]+(?: [!-~]+)*) ([0-9a-f]{32})\n")
_INTEGER = re.compile(r"(?:0|-?[1-9][0-9]*)")

ERRORS: dict[int, str] = {
    1101: "ERROR_REQUEST_ID_CONFLICT",
    1001: "ERROR_COMMAND_UNKNOWN",
    1000: "ERROR_ARGS_NOT_VALID",
    1002: "ERROR_FIRST_ARG_NOT_NUMBER",
    1003: "ERROR_FIRST_ARG_OUT_OF_RANGE",
    1009: "ERROR_SECOND_ARG_NOT_NUMBER",
    1010: "ERROR_SECOND_ARG_OUT_OF_RANGE",
    1100: "ERROR_HARDWARE_FAULT",
}


def parse_frame(data: bytes) -> tuple[tuple[str, ...], str] | None:
    """Return tokens and request ID, or None for a wholly invalid datagram."""
    if len(data) > MAX_DATAGRAM_SIZE:
        return None
    match = _FRAME.fullmatch(data)
    if match is None:
        return None
    tokens = tuple(match[1].decode("ascii").split(" "))
    return tokens, match[2].decode("ascii")


def encode_frame(tokens: tuple[str, ...], request_id: str) -> bytes:
    """Encode complete tokens, rejecting malformed or oversized output."""
    frame = ("#" + " ".join((*tokens, request_id)) + "\n").encode("ascii")
    if parse_frame(frame) != (tokens, request_id):
        raise ValueError("Invalid Gaia-inspired frame")
    return frame


def parse_integer(token: str) -> int | None:
    """Accept only canonical decimal integer syntax; range is separate."""
    if _INTEGER.fullmatch(token) is None:
        return None
    return int(token)


def error_frame(code: int, request_id: str) -> bytes:
    """Encode the exact symbolic error paired with a known protocol code."""
    return encode_frame((f"ERROR({code})[{ERRORS[code]}]",), request_id)
