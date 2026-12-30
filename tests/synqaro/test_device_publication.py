"""Framework-only publication tests using a controlled asynchronous transport."""

import asyncio
from datetime import datetime, timezone
import json
import logging
import unittest
from unittest.mock import patch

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
            snapshot=lambda kind: {"configuration_revision": self.revision,
                                   "data": {"value": self.value,
                                            "received_at": "2026-11-30T23:59:59Z", "quality": "valid"}},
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

    async def test_nested_data_cannot_replace_metadata(self):
        data = [{"index": 1, "sequence": 99, "session_id": "nested", "value": True},
                {"index": 2, "value": None, "quality": "unavailable"}]
        self.publisher._snapshot = lambda kind: {"data": data, "configuration_revision": 1}
        connection = await self.connected()
        message = connection.on(STATE)[0]
        self.assertEqual(message["sequence"], 1)
        self.assertEqual(message["session_id"], "session-a")
        self.assertEqual(message["schema_version"], "2")
        self.assertEqual(message["data"], data)
        self.assertIs(message["data"][0]["value"], True)
        self.publisher.offer("operations", {"status": "running"})
        self.publisher.configuration_changed({"configuration_revision": 2})
        await until(lambda: connection.on(CONFIGURATION))
        for subject in (HEALTH, OPERATIONS, CONFIGURATION):
            event = connection.on(subject)[0]
            self.assertEqual(event["schema_version"], "1")
            self.assertNotIn("data", event)

    async def test_invalid_samples_are_skipped_without_interrupting_health(self):
        sample = {"data": {"value": "secret-value"}, "configuration_revision": 1}
        invalid = [{"value": 42, "configuration_revision": 1}, {"data": {}},
                   {**sample, "sequence": 99}, {**sample, "data": [float("nan")]},
                   *({**sample, "configuration_revision": r} for r in (True, 0, -1, 1.5, "1"))]
        samples = iter([*invalid, sample])
        self.policy["measurements"] = .01
        self.publisher._snapshot = lambda kind: next(samples, sample)
        connection = await self.connected()
        await until(lambda: connection.on(STATE))
        self.assertEqual(connection.on(STATE)[0]["data"], sample["data"])
        self.assertEqual(len(self.broker.connections), 1)
        self.assertEqual([e for _, e in self.logs].count("invalid_state_sample"), 1)
        self.assertNotIn("secret-value", str(self.logs))

    async def test_passive_envelope_periods_and_hot_policy(self):
        connection = await self.connected()
        self.assertEqual(connection.on(STATE), [{
            "configuration_revision": 7,
            "data": {"value": 42, "quality": "valid", "received_at": "2026-11-30T23:59:59Z"},
            "device_name": "unit-a", "category": "instrument", "session_id": "session-a",
            "schema_version": "2", "sequence": 1, "published_at": "2026-12-01T00:00:00.123456Z",
        }])
        self.assertEqual(connection.on(HEALTH)[0]["connected"], True)
        self.revision, self.value = 8, 43
        self.policy["measurements"] = .01
        self.publisher.configuration_changed({"configuration_revision": 8})
        await until(lambda: len(connection.on(STATE)) >= 2 and connection.on(CONFIGURATION))
        self.assertEqual(connection.on(STATE)[1]["sequence"], 2)
        self.assertEqual(connection.on(STATE)[1]["configuration_revision"], 8)
        self.assertEqual(connection.on(STATE)[1]["data"]["value"], 43)
        self.assertEqual(connection.on(STATE)[1]["data"]["received_at"], "2026-11-30T23:59:59Z")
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


class TimedWake:
    """A tagged wait at the virtual scheduler boundary."""

    def __init__(self):
        self.signalled = False

    def set(self):
        self.signalled = True

    def clear(self):
        self.signalled = False

    def wait(self):
        return self


class ScheduleClock:
    """Control only scheduler time and wakeups, not publication logic."""

    def __init__(self, publisher, *, end, first_lateness=1, actions=()):
        self.publisher = publisher
        self.wake = TimedWake()
        self.now = 0
        self.end = end
        self.lateness = first_lateness
        self.actions = list(actions)
        self.waits = 0

    def get_running_loop(self):
        return self

    def time(self):
        return self.now

    async def wait_for(self, awaitable, timeout):
        if awaitable is not self.wake:
            # Run the original transport coroutine and timeout for _send.
            return await asyncio.wait_for(awaitable, timeout=timeout)
        if self.wake.signalled:
            return True
        self.waits += 1
        if self.waits > 200:
            raise AssertionError("Scheduler did not advance")
        target = self.now + timeout + self.lateness
        if self.actions and self.actions[0][0] <= target:
            self.now, action = self.actions.pop(0)
            action()
            return True
        self.now = target
        self.lateness = 1
        if self.now >= self.end:
            self.publisher._closing = True
        raise TimeoutError


class TimedConnection(Connection):
    def __init__(self, clock, *, first_send_delay=0):
        super().__init__(None)
        self.clock = clock
        self.first_send_delay = first_send_delay
        self.instants = []

    async def publish(self, subject, payload):
        await super().publish(subject, payload)
        self.instants.append((self.clock.time(), subject))
        if subject == STATE and self.first_send_delay:
            self.clock.now += self.first_send_delay
            self.first_send_delay = 0

    def times(self, subject):
        return [at for at, name in self.instants if name == subject]


class ScheduleTests(unittest.IsolatedAsyncioTestCase):
    async def schedule(self, *, end, health_period=200, first_lateness=1,
                       first_send_delay=0, new_period=None):
        # Use exactly representable time units to exercise scheduler behavior
        # without depending on wall-clock load or asyncio timer resolution.
        policy = {"measurements": 8, "health": health_period}
        publisher = DevicePublisher(
            device_name="unit-a", category="instrument", session_id="session-a",
            utcnow=lambda: datetime(2026, 12, 1, tzinfo=timezone.utc),
            broker_url=lambda: "nats://localhost:4222", state_groups=("measurements",),
            periods=lambda: dict(policy), snapshot=lambda kind: {"configuration_revision": 1, "data": {"value": 42}},
            health=lambda: {"ready": True}, serialize=dict, log=lambda level, event: None,
            connector=None,
        )
        publisher.HEALTH_CHECK_SECONDS = 200

        def change_period():
            policy["measurements"] = new_period
            publisher.configuration_changed({"configuration_revision": 2})

        actions = () if new_period is None else ((12, change_period),)
        clock = ScheduleClock(publisher, end=end, first_lateness=first_lateness, actions=actions)
        connection = TimedConnection(clock, first_send_delay=first_send_delay)
        publisher.client = connection
        publisher._connected = True
        publisher._wake = clock.wake
        # The entire real _serve, _send, event handling and serializer run
        # against deterministic scheduling and a controlled transport only.
        with patch("synqaro.device.publication.asyncio", clock):
            await publisher._serve()
        await publisher.close()
        return connection

    async def test_periodic_lateness_does_not_accumulate(self):
        connection = await self.schedule(end=42)
        self.assertEqual(connection.times(STATE), [0, 9, 17, 25, 33, 41])
        self.assertEqual([m["sequence"] for m in connection.on(STATE)], [1, 2, 3, 4, 5, 6])

    async def test_late_wakeup_skips_expired_periods_without_burst(self):
        connection = await self.schedule(end=42, first_lateness=20)
        self.assertEqual(connection.times(STATE), [0, 28, 33, 41])
        self.assertEqual([m["sequence"] for m in connection.on(STATE)], [1, 2, 3, 4])

    async def test_slow_send_skips_expired_periods_without_immediate_retry(self):
        connection = await self.schedule(end=42, first_send_delay=25)
        self.assertEqual(connection.times(STATE), [0, 33, 41])

    async def test_publication_kinds_keep_independent_cadences(self):
        connection = await self.schedule(end=42, health_period=12)
        self.assertEqual(connection.times(STATE), [0, 9, 17, 25, 33, 41])
        self.assertEqual(connection.times(HEALTH), [0, 13, 25, 37])

    async def test_shortened_period_rebases_on_last_actual_dispatch(self):
        connection = await self.schedule(end=23, new_period=4)
        self.assertEqual(connection.times(STATE), [0, 9, 14, 18, 22])
        self.assertEqual(connection.times(CONFIGURATION), [12])

    async def test_lengthened_period_rebases_on_last_actual_dispatch(self):
        connection = await self.schedule(end=43, new_period=16)
        self.assertEqual(connection.times(STATE), [0, 9, 26, 42])
        self.assertEqual(connection.times(CONFIGURATION), [12])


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
