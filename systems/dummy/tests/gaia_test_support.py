"""Test-owned loopback UDP peers, independent of the production wire codec."""

import asyncio
import socket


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
