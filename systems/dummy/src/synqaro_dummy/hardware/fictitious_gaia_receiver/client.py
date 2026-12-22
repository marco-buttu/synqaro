"""Typed asynchronous client for the fictitious Gaia-inspired UDP receiver."""

import asyncio
import ipaddress
import math
import socket
import uuid
from dataclasses import dataclass
from typing import Literal, cast

from .protocol import ERRORS, encode_frame, parse_frame, parse_integer


WriteOutcome = Literal["not_sent", "rejected", "unknown"]
_Result = str | int | float | bool
_WRITES = frozenset(("SETD", "SETG", "ENABLE", "DISABLE"))


class GaiaClientError(Exception):
    """A failed exchange, including its correlation ID and write outcome."""

    def __init__(
        self,
        message: str,
        *,
        request_id: str | None = None,
        write_outcome: WriteOutcome | None = None,
    ) -> None:
        super().__init__(message)
        self.request_id = request_id
        self.write_outcome = write_outcome


class GaiaInputError(GaiaClientError):
    """Invalid local configuration or argument."""


class GaiaBusyError(GaiaClientError):
    """The client already has an active exchange."""


class GaiaClosedError(GaiaClientError):
    """The client has been permanently closed."""


class GaiaTimeoutError(GaiaClientError):
    """The absolute exchange deadline expired."""


class GaiaSocketError(GaiaClientError):
    """The socket failed and requires explicit reopening."""


class GaiaProtocolError(GaiaClientError):
    """A correlated response did not match the approved protocol."""


class GaiaRemoteError(GaiaClientError):
    """The receiver returned a validated protocol error."""

    def __init__(
        self, code: int, symbol: str, *, request_id: str,
        write_outcome: WriteOutcome | None,
    ) -> None:
        super().__init__(
            f"Receiver error {code}: {symbol}",
            request_id=request_id,
            write_outcome=write_outcome,
        )
        self.code = code
        self.symbol = symbol


class GaiaCancelledError(asyncio.CancelledError):
    """External cancellation with the same exchange metadata as other failures."""

    def __init__(
        self, *, request_id: str, write_outcome: WriteOutcome | None,
    ) -> None:
        super().__init__("Gaia exchange cancelled")
        self.request_id = request_id
        self.write_outcome = write_outcome


@dataclass
class _Exchange:
    request_id: str
    write: bool
    attempted: bool = False
    closed_by_client: bool = False
    task: asyncio.Task[_Result] | None = None

    @property
    def outcome(self) -> WriteOutcome | None:
        if not self.write:
            return None
        return "unknown" if self.attempted else "not_sent"


def _endpoint(host: str, port: int) -> tuple[str, int]:
    if not isinstance(host, str):
        raise GaiaInputError("Host must be an explicit IPv4 unicast address")
    try:
        address = ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError as exc:
        raise GaiaInputError("Host must be an explicit IPv4 unicast address") from exc
    if address.is_unspecified or address.is_multicast or int(address) == 0xFFFFFFFF:
        raise GaiaInputError("Host must be an explicit IPv4 unicast address")
    if type(port) is not int or not 1 <= port <= 65535:
        raise GaiaInputError("Port must be an integer in 1..65535")
    return str(address), port


def _timeout_seconds(timeout: float) -> float:
    if type(timeout) not in (int, float):
        raise GaiaInputError("Timeout must be a finite positive number")
    try:
        seconds = float(timeout)
    except OverflowError as exc:
        raise GaiaInputError("Timeout must be a finite positive number") from exc
    if not math.isfinite(seconds) or seconds <= 0:
        raise GaiaInputError("Timeout must be a finite positive number")
    return seconds


def _make_socket(peer: tuple[str, int]) -> socket.socket:
    try:
        # A local UDP route check sends no datagrams. On Linux, connecting
        # without SO_BROADCAST also rejects locally routed directed broadcasts.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.connect(peer)
            except PermissionError as exc:
                raise GaiaInputError("Host must be a permitted IPv4 unicast peer") from exc
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(("0.0.0.0", 0))
            sock.setblocking(False)
        except BaseException:
            sock.close()
            raise
        return sock
    except OSError as exc:
        raise GaiaSocketError("Could not open UDP socket") from exc


class GaiaReceiverClient:
    """One explicit peer, one active request, no automatic retries or discovery."""

    def __init__(
        self, peer: tuple[str, int], timeout: float, sock: socket.socket,
    ) -> None:
        self._peer = peer
        self._timeout = timeout
        self._socket: socket.socket | None = sock
        self._active: _Exchange | None = None
        self._closed = False
        self._close_task: asyncio.Task[None] | None = None

    @classmethod
    async def open(
        cls, host: str, port: int, *, timeout: float = 0.5,
    ) -> "GaiaReceiverClient":
        peer = _endpoint(host, port)
        seconds = _timeout_seconds(timeout)
        return cls(peer, seconds, _make_socket(peer))

    async def reopen(self) -> None:
        """Replace only a failed socket; never replay the previous request."""
        if self._closed:
            raise GaiaClosedError("Client is closed")
        if self._active is not None:
            raise GaiaBusyError("Client has an active exchange")
        if self._socket is None:
            self._socket = _make_socket(self._peer)

    async def close(self) -> None:
        """Permanently close the client, terminating any active exchange."""
        if self._close_task is None:
            self._closed = True
            sock, self._socket = self._socket, None
            active = self._active
            task = active.task if active is not None else None
            if active is not None and task is not None and not task.done():
                active.closed_by_client = True
                task.cancel()
            self._close_task = asyncio.create_task(self._finish_close(sock, task))
        # A cancelled close caller must not interrupt socket cleanup.
        await asyncio.shield(self._close_task)

    @staticmethod
    async def _finish_close(
        sock: socket.socket | None, task: asyncio.Task[_Result] | None,
    ) -> None:
        try:
            if task is not None:
                await asyncio.gather(task, return_exceptions=True)
        finally:
            if sock is not None:
                sock.close()

    async def identity(self) -> str:
        return cast(str, await self._call("*IDN?"))

    async def board_name(self) -> str:
        return cast(str, await self._call("NAME?"))

    async def set_drain_code(self, channel: int, code: int) -> int:
        return cast(int, await self._call("SETD", channel, code))

    async def set_gate_code(self, channel: int, code: int) -> int:
        return cast(int, await self._call("SETG", channel, code))

    async def get_drain_code(self, channel: int) -> int:
        return cast(int, await self._call("GETVD", channel))

    async def get_gate_code(self, channel: int) -> int:
        return cast(int, await self._call("GETVG", channel))

    async def enable(self, channel: int) -> int:
        return cast(int, await self._call("ENABLE", channel))

    async def disable(self, channel: int) -> int:
        return cast(int, await self._call("DISABLE", channel))

    async def is_enabled(self, channel: int) -> bool:
        return cast(bool, await self._call("GETEN", channel))

    async def get_drain_current(self, channel: int) -> int:
        """Return the fictional drain current in mA."""
        return cast(int, await self._call("GETID", channel))

    async def get_reference_voltage(self, index: int) -> float:
        """Return the fictional reference voltage in V."""
        return cast(float, await self._call("GETREF", index))

    async def get_adc_temperature(self, index: int) -> int:
        """Return the fictional ADC temperature in degrees Celsius."""
        return cast(int, await self._call("GETEMP", index))

    async def _call(self, command: str, *args: int) -> _Result:
        write = command in _WRITES
        not_sent: WriteOutcome | None = "not_sent" if write else None
        if self._closed:
            raise GaiaClosedError("Client is closed", write_outcome=not_sent)
        if self._active is not None:
            raise GaiaBusyError("Client has an active exchange", write_outcome=not_sent)
        sock = self._socket
        if sock is None:
            raise GaiaSocketError("Socket failed; explicitly reopen it", write_outcome=not_sent)
        if args:
            limit = 2 if command in ("GETREF", "GETEMP") else 10
            if type(args[0]) is not int or not 1 <= args[0] <= limit:
                raise GaiaInputError(f"Index must be an integer in 1..{limit}", write_outcome=not_sent)
        if len(args) == 2 and (type(args[1]) is not int or not 0 <= args[1] <= 1023):
            raise GaiaInputError("Code must be an integer in 0..1023", write_outcome=not_sent)

        state = _Exchange(uuid.uuid4().hex, write)
        datagram = encode_frame((command, *(str(arg) for arg in args)), state.request_id)
        self._active = state
        try:
            task = asyncio.create_task(self._perform(state, sock, datagram, command, args))
            state.task = task
            try:
                # Wait for completion without propagating child cancellation
                # into the caller or inferring its origin from cancellation counts.
                await asyncio.wait((task,))
            except asyncio.CancelledError as exc:
                task.cancel()
                try:
                    await asyncio.gather(task, return_exceptions=True)
                except asyncio.CancelledError:
                    # A second external cancellation still waits for the
                    # cancelled child through gather; preserve our metadata.
                    pass
                raise GaiaCancelledError(
                    request_id=state.request_id, write_outcome=state.outcome,
                ) from exc
            if task.cancelled():
                if state.closed_by_client:
                    raise GaiaClosedError(
                        "Client closed during exchange",
                        request_id=state.request_id, write_outcome=state.outcome,
                    )
                raise GaiaCancelledError(
                    request_id=state.request_id, write_outcome=state.outcome,
                )
            return task.result()
        finally:
            self._active = None

    async def _perform(
        self, state: _Exchange, sock: socket.socket, datagram: bytes,
        command: str, args: tuple[int, ...],
    ) -> _Result:
        # Let pending caller cancellation or local close take effect
        # before the first transmission attempt, even with eager task start.
        await asyncio.sleep(0)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._timeout
        timer = asyncio.timeout_at(deadline)

        def timeout_error() -> GaiaTimeoutError:
            return GaiaTimeoutError(
                "Gaia exchange deadline expired",
                request_id=state.request_id, write_outcome=state.outcome,
            )

        try:
            async with timer:
                state.attempted = True
                if await loop.sock_sendto(sock, datagram, self._peer) != len(datagram):
                    raise OSError("Incomplete UDP transmission")
                while True:
                    if loop.time() >= deadline:
                        raise timeout_error()
                    data, source = await loop.sock_recvfrom(sock, 65536)
                    if loop.time() >= deadline:
                        raise timeout_error()
                    if source != self._peer:
                        continue
                    frame = parse_frame(data)
                    if frame is None or frame[1] != state.request_id:
                        continue
                    return self._decode(state, command, args, frame[0])
        except OSError as exc:
            if isinstance(exc, TimeoutError) and timer.expired():
                raise timeout_error() from exc
            if self._socket is sock:
                self._socket = None
            sock.close()
            raise GaiaSocketError(
                "UDP socket failed",
                request_id=state.request_id, write_outcome=state.outcome,
            ) from exc

    @staticmethod
    def _decode(
        state: _Exchange, command: str, args: tuple[int, ...], tokens: tuple[str, ...],
    ) -> _Result:
        for code, symbol in ERRORS.items():
            if tokens == (f"ERROR({code})[{symbol}]",):
                raise GaiaRemoteError(
                    code, symbol, request_id=state.request_id,
                    write_outcome="rejected" if state.write else None,
                )
        if command == "*IDN?" and tokens == ("GAIA-INSPIRED", "RECEIVER", "1"):
            return "GAIA-INSPIRED RECEIVER 1"
        if command == "NAME?" and tokens == ("DUMMY-GAIA-RECEIVER",):
            return tokens[0]
        if len(tokens) == 1:
            token = tokens[0]
            if state.write and token == str(args[0]):
                return args[0]
            if command in ("GETVD", "GETVG"):
                value = parse_integer(token)
                if value is not None and 0 <= value <= 1023:
                    return value
            if command == "GETEN" and token in ("0", "1"):
                return token == "1"
            if command == "GETID" and token in ("0", "25"):
                return int(token)
            if command == "GETREF" and token == ("2.5" if args[0] == 1 else "5"):
                return float(token)
            if command == "GETEMP" and token == ("32" if args[0] == 1 else "34"):
                return int(token)
        raise GaiaProtocolError(
            "Unexpected correlated Gaia response",
            request_id=state.request_id, write_outcome=state.outcome,
        )
