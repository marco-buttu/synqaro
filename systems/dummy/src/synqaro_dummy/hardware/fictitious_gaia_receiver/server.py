"""Standalone IPv4 UDP listener; no shared simulator registration or TCP bridge."""

import asyncio
import ipaddress
import logging
import socket

from .model import GaiaReceiverModel


_LOG = logging.getLogger(__name__)


class _DatagramListener(asyncio.DatagramProtocol):
    def __init__(self, model: GaiaReceiverModel):
        self.model = model
        self.closed = asyncio.get_running_loop().create_future()
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        # asyncio delivers the full UDP datagram. The model validates its size
        # before parsing, then commits the effect and cached reply before send.
        response = self.model.handle_datagram(data, addr)
        if response is not None:
            self.transport.sendto(response, addr)

    def error_received(self, exc):
        # UDP delivery failures do not roll back or replay hardware effects.
        _LOG.warning("UDP delivery failed: %s", exc)

    def connection_lost(self, exc):
        if exc is not None:
            _LOG.warning("UDP listener closed with error: %s", exc)
        if not self.closed.done():
            self.closed.set_result(None)


class GaiaReceiverServer:
    """Own the listener, not the lifetime or state of the simulated hardware."""

    def __init__(self, model: GaiaReceiverModel, host: str = "127.0.0.1", port: int = 12400):
        if not isinstance(host, str):
            raise ValueError("Bind address must be an IPv4 address")
        try:
            address = ipaddress.IPv4Address(host)
        except ValueError as exc:
            raise ValueError("Bind address must be an IPv4 address") from exc
        if address.is_unspecified or address.is_multicast or int(address) == 0xffffffff:
            raise ValueError("Bind address must be a concrete IPv4 unicast address")
        if type(port) is not int or not 0 <= port <= 65535:
            raise ValueError("Bind port must be an integer from 0 through 65535")
        self.model = model
        self.host = str(address)
        self.port = port
        self._transport = None
        self._listener = None
        self._lifecycle = asyncio.Lock()

    @property
    def endpoint(self) -> tuple[str, int]:
        if self._transport is None or self._transport.is_closing():
            raise RuntimeError("Gaia-inspired UDP server is not listening")
        return self._transport.get_extra_info("sockname")

    async def start(self) -> "GaiaReceiverServer":
        async with self._lifecycle:
            if self._transport is not None:
                if not self._transport.is_closing():
                    return self
                # A cancelled close may still be releasing the socket.
                await asyncio.shield(self._listener.closed)
                self._transport = self._listener = None
            # The kernel knows the interface's directed-broadcast address;
            # an address suffix or fixed netmask cannot classify it reliably.
            # Bind the temporary socket to the local address, then check the
            # route to that same address with SO_BROADCAST disabled. UDP
            # connect sends no datagram; the probe is closed before listening.
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.bind((self.host, 0))
                try:
                    probe.connect((self.host, 1))
                except PermissionError as exc:
                    raise ValueError("Bind address must be a concrete IPv4 unicast address") from exc
            transport, listener = await asyncio.get_running_loop().create_datagram_endpoint(
                lambda: _DatagramListener(self.model),
                local_addr=(self.host, self.port),
                family=socket.AF_INET,
            )
            self._transport = transport
            self._listener = listener
            return self

    async def close(self) -> None:
        async with self._lifecycle:
            if self._transport is None:
                return
            self._transport.close()
            await asyncio.shield(self._listener.closed)
            self._transport = self._listener = None
