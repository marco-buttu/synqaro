"""Framework-only publication tests using a controlled asynchronous transport."""

import asyncio
from datetime import datetime, timezone
import json
import logging
import unittest

from synqaro.device.publication import DevicePublisher, connect_nats


async def until(predicate):
    async with asyncio.timeout(2):
        while not predicate():
            await asyncio.sleep(.002)


STATE = "state.instrument.unit-a.measurements"
HEALTH = "health.instrument.unit-a"
OPERATIONS = "operations.instrument.unit-a"
CONFIGURATION = "configuration.instrument.unit-a"


class Connection:
    def __init__(self, disconnected):
        self.disconnected = disconnected
        self.is_connected = True
        self.closed = False
        self.messages = []
        self.block = None
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def publish(self, subject, payload):
        if not self.is_connected:
            raise ConnectionError("Disconnected")
        if subject == self.block:
            self.entered.set()
            await self.release.wait()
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
    def __init__(self):
        self.available = True
        self.attempts = 0
        self.connections = []
        self.block_first = None

    async def connect(self, url, disconnected):
        self.attempts += 1
        if not self.available:
            raise OSError("nats://private-secret@localhost:4222")
        client = Connection(disconnected)
        if not self.connections:
            client.block = self.block_first
        self.connections.append(client)
        return client


class PublicationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.broker = Broker()
        self.policy = {"measurements": 30, "health": 30}
        self.revision = 7
        self.value = 42
        self.ready = True
        self.logs = []
        self.publisher = DevicePublisher(
            device_name="unit-a", category="instrument", session_id="session-a",
            utcnow=lambda: datetime(2026, 12, 1, 0, 0, 0, 123456, timezone.utc),
            broker_url=lambda: "nats://private-secret@localhost:4222",
            state_groups=("measurements",), periods=lambda: dict(self.policy),
            snapshot=lambda kind: {"configuration_revision": self.revision, "value": self.value,
                                   "received_at": "2026-11-30T23:59:59Z", "quality": "valid"},
            health=lambda: {"ready": self.ready, "connected": self.publisher.connected},
            serialize=dict, log=lambda level, event: self.logs.append((level, event)),
            connector=self.broker.connect,
        )
        self.publisher.RETRY_SECONDS = .01
        self.publisher.SEND_TIMEOUT = .15
        self.addAsyncCleanup(self.publisher.close)

    async def connected(self):
        self.publisher.start()
        await until(lambda: self.broker.connections and self.broker.connections[0].on(HEALTH))
        return self.broker.connections[0]

    async def test_passive_envelope_periods_and_hot_policy(self):
        connection = await self.connected()
        self.assertEqual(connection.on(STATE), [{
            "value": 42, "configuration_revision": 7, "received_at": "2026-11-30T23:59:59Z",
            "quality": "valid", "device_name": "unit-a", "category": "instrument", "session_id": "session-a",
            "schema_version": "1", "sequence": 1, "published_at": "2026-12-01T00:00:00.123456Z",
        }])
        self.assertEqual(connection.on(HEALTH)[0]["connected"], True)
        self.revision, self.value = 8, 43
        self.policy["measurements"] = .01
        self.publisher.configuration_changed({"configuration_revision": 8})
        await until(lambda: len(connection.on(STATE)) >= 2 and connection.on(CONFIGURATION))
        self.assertEqual(connection.on(STATE)[1]["sequence"], 2)
        self.assertEqual(connection.on(STATE)[1]["configuration_revision"], 8)
        self.assertEqual(connection.on(STATE)[1]["value"], 43)
        self.assertEqual(connection.on(STATE)[1]["received_at"], "2026-11-30T23:59:59Z")
        self.assertEqual(connection.on(CONFIGURATION)[0]["configuration_revision"], 8)

    async def test_offline_events_not_replayed_and_sequences_survive_reconnect(self):
        self.broker.available = False
        self.publisher.start()
        await until(lambda: self.broker.attempts > 0)
        self.publisher.offer("operations", {"value": 0})
        self.publisher.configuration_changed({"configuration_revision": 7})
        self.broker.available = True
        await until(lambda: self.broker.connections and self.broker.connections[0].on(HEALTH))
        first = self.broker.connections[0]
        self.assertFalse(first.on(OPERATIONS) or first.on(CONFIGURATION))
        self.publisher.offer("operations", {"value": 1}, correlation_id="request-a")
        await until(lambda: first.on(OPERATIONS))
        self.assertEqual(first.on(OPERATIONS)[0]["correlation_id"], "request-a")
        first.block = OPERATIONS
        self.publisher.offer("operations", {"value": 2})
        await asyncio.wait_for(first.entered.wait(), timeout=1)
        self.publisher.offer("operations", {"value": 3})
        await first.lose()
        self.publisher.offer("operations", {"value": 4})
        self.revision = 8
        first.release.set()
        await until(lambda: len(self.broker.connections) >= 2 and self.broker.connections[1].on(STATE))
        second = self.broker.connections[1]
        self.assertTrue(first.closed)
        self.assertFalse(second.on(OPERATIONS))
        self.assertEqual(second.on(STATE)[0]["sequence"], 2)
        self.assertEqual(second.on(STATE)[0]["configuration_revision"], 8)
        await first.disconnected()
        self.assertTrue(self.publisher.connected)
        self.publisher.offer("operations", {"value": 5})
        await until(lambda: second.on(OPERATIONS))
        self.assertEqual(second.on(OPERATIONS)[0]["sequence"], 4)
        self.assertEqual(second.on(OPERATIONS)[0]["value"], 5)
        self.assertNotIn("private-secret", json.dumps(self.logs))
        await self.publisher.close()
        self.assertTrue(second.closed)
        self.assertFalse(self.publisher.connected)

    async def test_queue_overflow_preserves_order_and_reports_once(self):
        connection = await self.connected()
        self.publisher.QUEUE_LIMIT = 2
        for value in (1, 2, 3, 4):
            self.publisher.offer("operations", {"value": value})
        await until(lambda: len(connection.on(OPERATIONS)) == 2)
        self.publisher.offer("operations", {"value": 5})
        await until(lambda: len(connection.on(OPERATIONS)) == 3)
        self.assertEqual([m["value"] for m in connection.on(OPERATIONS)], [1, 2, 5])
        self.assertEqual([m["sequence"] for m in connection.on(OPERATIONS)], [1, 2, 5])
        self.assertEqual(self.logs.count((logging.WARNING, "nats_event_queue_full")), 1)

    async def test_periodic_health_does_not_overtake_queued_transitions(self):
        self.broker.block_first = STATE
        self.publisher.start()
        await until(lambda: self.broker.connections and self.broker.connections[0].entered.is_set())
        connection = self.broker.connections[0]
        self.ready = False
        self.publisher.health_changed()
        self.ready = True
        self.publisher.health_changed()
        connection.release.set()
        await until(lambda: len(connection.on(HEALTH)) >= 3)
        messages = connection.on(HEALTH)[:3]
        self.assertEqual([m["sequence"] for m in messages], [1, 2, 3])
        self.assertEqual([m["ready"] for m in messages], [False, True, True])

    async def test_blocked_send_times_out_without_blocking_producers(self):
        connection = await self.connected()
        connection.block = OPERATIONS
        self.publisher.offer("operations", {"value": 1})
        await asyncio.wait_for(connection.entered.wait(), timeout=1)
        self.publisher.offer("operations", {"value": 2})
        await until(lambda: connection.closed and len(self.broker.connections) >= 2)
        second = self.broker.connections[1]
        self.assertFalse(second.on(OPERATIONS))
        self.publisher.offer("operations", {"value": 3})
        await until(lambda: second.on(OPERATIONS))
        self.assertEqual(second.on(OPERATIONS)[0]["sequence"], 3)


class TransportClient:
    def __init__(self, *, fail=False):
        self.fail = fail
        self.options = {}
        self.closed = False

    async def connect(self, **options):
        self.options = options
        if self.fail:
            raise OSError("Private broker error")

    async def close(self):
        self.closed = True


class ConnectionPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_fresh_client_no_library_reconnect_or_pending_buffer(self):
        clients = []
        losses = []

        def factory():
            client = TransportClient()
            clients.append(client)
            return client

        async def disconnected():
            losses.append("lost")

        for _ in range(2):
            client = await connect_nats("nats://private@localhost:4222", disconnected,
                                        client_factory=factory)
            self.assertEqual(client.options["servers"], ["nats://private@localhost:4222"])
            self.assertFalse(client.options["allow_reconnect"])
            self.assertEqual(client.options["pending_size"], 0)
        self.assertIsNot(clients[0], clients[1])
        # Asynchronous errors (including before connection establishment) use
        # the same loss callback; exceptions are not forwarded as diagnostics.
        await clients[0].options["error_cb"](OSError("Private broker error"))
        await clients[1].options["disconnected_cb"]()
        self.assertEqual(losses, ["lost", "lost"])

    async def test_failed_connect_closes_client(self):
        client = TransportClient(fail=True)

        async def disconnected():
            pass

        with self.assertRaises(OSError):
            await connect_nats("nats://localhost:4222", disconnected, client_factory=lambda: client)
        self.assertTrue(client.closed)


if __name__ == "__main__":
    unittest.main()
