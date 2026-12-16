"""Controlled broker transport shared by the Device conformance tests."""

import asyncio
import json


async def until(predicate, timeout=2):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(.002)


class Connection:
    def __init__(self, disconnected):
        self.disconnected = disconnected
        self.is_connected = True
        self.messages = []
        self.closed = False

    async def publish(self, subject, payload):
        if not self.is_connected:
            raise ConnectionError("Disconnected")
        self.messages.append((subject, json.loads(payload)))

    async def flush(self, timeout):
        if not self.is_connected:
            raise ConnectionError("Disconnected")

    async def close(self):
        self.closed = True
        self.is_connected = False

    async def lose(self):
        self.is_connected = False
        await self.disconnected()

    def on(self, subject):
        return [message for name, message in self.messages if name == subject]


class Broker:
    """Capture actual publisher output; only the external transport is replaced."""

    def __init__(self, *, available=True, lose_first_attempt=False):
        self.available = available
        self.attempts = 0
        self.connections = []
        self.lose_first_attempt = lose_first_attempt

    async def connect(self, url, disconnected):
        self.attempts += 1
        if not self.available:
            raise OSError(f"Private broker unavailable: {url}")
        client = Connection(disconnected)
        self.connections.append(client)
        if self.lose_first_attempt and len(self.connections) == 1:
            # A loss/error callback can arrive before connect() returns even
            # if the client's transport still reports itself connected.
            await disconnected()
        return client
