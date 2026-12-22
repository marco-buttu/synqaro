"""Atomic simulated receiver behavior and bounded per-peer request replay."""

from collections import OrderedDict
from dataclasses import dataclass

from .protocol import encode_frame, error_frame, parse_frame, parse_integer


_CHANNEL_COUNT = 10
_CACHE_CAPACITY = 1024

_ARGUMENT_COUNTS = {
    "*IDN?": 0,
    "NAME?": 0,
    "SETD": 2,
    "SETG": 2,
    "GETVD": 1,
    "GETVG": 1,
    "ENABLE": 1,
    "DISABLE": 1,
    "GETEN": 1,
    "GETID": 1,
    "GETREF": 1,
    "GETEMP": 1,
}


@dataclass
class _Channel:
    drain_code: int = 0
    gate_code: int = 0
    enabled: bool = False
    faulted: bool = False


class GaiaReceiverModel:
    """One volatile receiver model, owned by the simulator event loop.

    Process each datagram synchronously, with no await between replay lookup,
    execution and cache insertion. Local fault changes must occur on the
    same event loop; no network command exposes this control.
    """

    def __init__(self):
        self._channels = [_Channel() for _ in range(_CHANNEL_COUNT)]
        self._cache: OrderedDict[tuple[str, int, str], tuple[bytes, bytes]] = OrderedDict()

    def set_channel_fault(self, channel: int, faulted: bool) -> None:
        if type(channel) is not int or not 1 <= channel <= _CHANNEL_COUNT:
            raise ValueError("Channel must be an integer from 1 through 10")
        if type(faulted) is not bool:
            raise ValueError("Fault state must be a boolean")
        self._channels[channel - 1].faulted = faulted

    def handle_datagram(self, data: bytes, peer: tuple[str, int]) -> bytes | None:
        parsed = parse_frame(data)
        if parsed is None:
            return None
        tokens, request_id = parsed
        key = peer[0], peer[1], request_id
        retained = self._cache.get(key)
        if retained is not None:
            original, response = retained
            if original == data:
                return response
            # Do not replace or refresh the original entry on a conflict.
            return error_frame(1101, request_id)

        response = self._execute(tokens, request_id)
        # Every correlatable new outcome is retained before delivery,
        # including validation and hardware errors. Lookups never refresh FIFO.
        if len(self._cache) == _CACHE_CAPACITY:
            self._cache.popitem(last=False)
        self._cache[key] = (data, response)
        return response

    def _execute(self, tokens: tuple[str, ...], request_id: str) -> bytes:
        command, *arguments = tokens
        count = _ARGUMENT_COUNTS.get(command)
        if count is None:
            return error_frame(1001, request_id)
        if len(arguments) != count:
            return error_frame(1000, request_id)
        if command == "*IDN?":
            return encode_frame(("GAIA-INSPIRED", "RECEIVER", "1"), request_id)
        if command == "NAME?":
            return encode_frame(("DUMMY-GAIA-RECEIVER",), request_id)

        index = parse_integer(arguments[0])
        if index is None:
            return error_frame(1002, request_id)
        board_read = command in ("GETREF", "GETEMP")
        maximum_index = 2 if board_read else _CHANNEL_COUNT
        if not 1 <= index <= maximum_index:
            return error_frame(1003, request_id)

        if board_read:
            values = ("2.5", "5") if command == "GETREF" else ("32", "34")
            return encode_frame((values[index - 1],), request_id)

        code = None
        if count == 2:
            code = parse_integer(arguments[1])
            if code is None:
                return error_frame(1009, request_id)
            if not 0 <= code <= 1023:
                return error_frame(1010, request_id)
        channel = self._channels[index - 1]
        if channel.faulted:
            return error_frame(1100, request_id)

        # Writes acknowledge the selected index, not the supplied code.
        match command:
            case "SETD":
                channel.drain_code = code
                value = index
            case "SETG":
                channel.gate_code = code
                value = index
            case "ENABLE":
                channel.enabled = True
                value = index
            case "DISABLE":
                channel.enabled = False
                value = index
            case "GETVD":
                value = channel.drain_code
            case "GETVG":
                value = channel.gate_code
            case "GETEN":
                value = int(channel.enabled)
            case "GETID":
                value = 25 if channel.enabled else 0
            case _:
                raise AssertionError(f"Unhandled recognized command: {command}")
        return encode_frame((str(value),), request_id)
