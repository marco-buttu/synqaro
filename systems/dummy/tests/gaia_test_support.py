"""Test-owned loopback UDP peers, independent of the production wire codec."""

import asyncio
import socket
from dataclasses import dataclass, replace


class UdpPeer:
    """Own one nonblocking IPv4 UDP socket at an isolated endpoint."""

    def __init__(self):
        self._socket = None

    async def __aenter__(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind(("127.0.0.1", 0))
            sock.setblocking(False)
        except BaseException:
            sock.close()
            raise
        self._socket = sock
        return self

    async def __aexit__(self, *args):
        self._socket.close()
        self._socket = None

    @property
    def endpoint(self) -> tuple[str, int]:
        return self._socket.getsockname()

    async def send(self, data: bytes, target: tuple[str, int]) -> None:
        await asyncio.get_running_loop().sock_sendto(self._socket, data, target)

    async def receive(self, timeout: float = 1.0) -> tuple[bytes, tuple[str, int]]:
        # Receive a complete maximum-size IPv4 UDP datagram, never a prefix.
        return await asyncio.wait_for(
            asyncio.get_running_loop().sock_recvfrom(self._socket, 65536), timeout
        )


@dataclass(frozen=True)
class RoutedDatagram:
    direction: str
    data: bytes
    source: tuple[str, int]
    target: tuple[str, int]


class UdpRoute(asyncio.DatagramProtocol):
    """An opaque UDP forwarder for one client at a time and one real server.

    Holds intercept the next datagram in a selected direction without blocking
    the listener. The future is an event barrier proving actual receipt.
    Dropping a held packet means never releasing it; release can duplicate or
    replace its bytes. Records preserve original source and destination.
    Explicit injections originate from the route's bound socket.
    """

    def __init__(self, server: tuple[str, int]):
        self.server = server
        self.received: list[RoutedDatagram] = []
        self.forwarded: list[RoutedDatagram] = []
        self.injected: list[tuple[bytes, tuple[str, int]]] = []
        self._holds: dict[str, asyncio.Future[RoutedDatagram]] = {}
        self._client: tuple[str, int] | None = None
        self._transport = None
        self._closed = None
        self._errors: list[Exception] = []

    async def __aenter__(self):
        loop = asyncio.get_running_loop()
        self._closed = loop.create_future()
        await loop.create_datagram_endpoint(
            lambda: self, local_addr=("127.0.0.1", 0), family=socket.AF_INET,
        )
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        for future in self._holds.values():
            future.cancel()
        self._holds.clear()
        self._transport.close()
        await asyncio.wait_for(asyncio.shield(self._closed), 1)
        if exc_type is None and self._errors:
            raise AssertionError(f"UDP route errors: {self._errors!r}")

    @property
    def endpoint(self) -> tuple[str, int]:
        return self._transport.get_extra_info("sockname")

    def connection_made(self, transport):
        self._transport = transport

    def connection_lost(self, exc):
        if exc is not None:
            self._errors.append(exc)
        if not self._closed.done():
            self._closed.set_result(None)

    def error_received(self, exc):
        self._errors.append(exc)

    def hold_next(self, direction: str) -> asyncio.Future[RoutedDatagram]:
        if direction not in ("request", "response") or direction in self._holds:
            raise ValueError("Invalid or already armed direction")
        future = asyncio.get_running_loop().create_future()
        self._holds[direction] = future
        return future

    async def held(self, future: asyncio.Future[RoutedDatagram]) -> RoutedDatagram:
        return await asyncio.wait_for(asyncio.shield(future), 1)

    def datagram_received(self, data, addr):
        if addr == self.server:
            if self._client is None:
                self._errors.append(RuntimeError("Response before any client request"))
                return
            packet = RoutedDatagram("response", data, addr, self._client)
        else:
            self._client = addr
            packet = RoutedDatagram("request", data, addr, self.server)
        self.received.append(packet)
        future = self._holds.pop(packet.direction, None)
        if future is None:
            self.release(packet)
        elif not future.done():
            future.set_result(packet)

    def release(self, packet: RoutedDatagram, *, data: bytes | None = None):
        """Forward a selected packet once, unchanged unless explicitly replaced."""
        forwarded = packet if data is None else replace(packet, data=data)
        self.forwarded.append(forwarded)
        self._transport.sendto(forwarded.data, forwarded.target)

    def inject(self, data: bytes, target: tuple[str, int]):
        """Send explicit test bytes from this same bound route endpoint."""
        self.injected.append((data, target))
        self._transport.sendto(data, target)
