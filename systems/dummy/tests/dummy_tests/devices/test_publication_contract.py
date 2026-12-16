"""Both Device publisher adapters obey the same notification-loss contract."""

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from types import SimpleNamespace
import unittest

from synqaro_dummy.devices.backend.publication import BackendPublisher
from synqaro_dummy.devices.receiver.publication import ReceiverPublisher


async def until(predicate):
    async with asyncio.timeout(2):
        while not predicate():
            await asyncio.sleep(.002)


@dataclass(frozen=True)
class Payload:
    value: int

    def model_dump(self, *, mode):
        assert mode == "json"
        return {"value": self.value}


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

    def on(self, subject):
        return [message for name, message in self.messages if name == subject]


class Broker:
    def __init__(self, *, lose_first_attempt=False):
        self.connections = []
        self.lose_first_attempt = lose_first_attempt

    async def connect(self, url, disconnected):
        client = Connection(disconnected)
        self.connections.append(client)
        if self.lose_first_attempt and len(self.connections) == 1:
            # A loss/error callback can arrive before connect() returns even
            # when the client's transport still reports itself connected.
            await disconnected()
        return client


class PassiveDevice:
    def __init__(self, publisher_type, broker):
        timing = SimpleNamespace(publication_period_ms=30_000)
        self.store = SimpleNamespace(name="device-a", settings=SimpleNamespace(
            nats_url="nats://private@localhost:4222", frequency=timing,
            settings=timing, status=timing, diagnostics=timing, health_publication_period_ms=30_000,
        ))
        self.session_id = "test-session"
        self.clock = SimpleNamespace(utcnow=lambda: datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.publisher = publisher_type(self, connector=broker.connect)
        self.publisher.RETRY_SECONDS = .01
        self.publisher.QUEUE_LIMIT = 2

    def snapshot(self):
        return SimpleNamespace(configuration_revision=7, frequency=Payload(10),
                               settings=Payload(20), status=Payload(30), diagnostics=Payload(40))

    def health(self):
        return Payload(int(self.publisher.connected))

    def _log(self, level, event):
        pass


CASES = ((ReceiverPublisher, "receiver", "frequency"), (BackendPublisher, "backend", "settings"))


class PublicationContracts(unittest.IsolatedAsyncioTestCase):
    async def test_overflow_leaves_gap_in_enqueue_order(self):
        for publisher_type, category, group in CASES:
            with self.subTest(category=category):
                broker = Broker()
                device = PassiveDevice(publisher_type, broker)
                publisher = device.publisher
                publisher.start()
                try:
                    await until(lambda: broker.connections and
                                broker.connections[0].on(f"state.{category}.device-a.{group}"))
                    connection = broker.connections[0]
                    subject = f"operations.{category}.device-a"
                    for value in (1, 2, 3):
                        publisher.offer("operations", Payload(value))
                    await until(lambda: len(connection.on(subject)) == 2)
                    context = {"correlation_id": "correlation"} if category == "backend" else {}
                    publisher.offer("operations", Payload(4), **context)
                    await until(lambda: len(connection.on(subject)) == 3)
                    self.assertEqual([m["sequence"] for m in connection.on(subject)], [1, 2, 4])
                    self.assertEqual([m["value"] for m in connection.on(subject)], [1, 2, 4])
                    self.assertEqual(connection.on(subject)[-1].get("correlation_id"), context.get("correlation_id"))
                finally:
                    await publisher.close()

    async def test_loss_during_connection_rejects_client(self):
        for publisher_type, category, group in CASES:
            with self.subTest(category=category):
                broker = Broker(lose_first_attempt=True)
                publisher = PassiveDevice(publisher_type, broker).publisher
                publisher.start()
                try:
                    subject = f"state.{category}.device-a.{group}"
                    await until(lambda: broker.connections and
                                (broker.connections[0].closed or broker.connections[0].on(subject)))
                    first = broker.connections[0]
                    self.assertTrue(first.closed, "Client lost during establishment was accepted")
                    self.assertEqual(first.messages, [])
                    await until(lambda: len(broker.connections) >= 2 and broker.connections[1].on(subject))
                    second = broker.connections[1]
                    self.assertEqual(second.on(subject)[0]["sequence"], 1)
                    self.assertEqual(second.on(subject)[0]["configuration_revision"], 7)
                    await first.disconnected()
                    self.assertTrue(publisher.connected, "Retired callback disconnected the active client")
                finally:
                    await publisher.close()


if __name__ == "__main__":
    unittest.main()
