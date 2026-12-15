"""Backend-specific best-effort Core NATS publication, without offline replay."""

import asyncio
from collections import defaultdict, deque
import json
import logging


STATE_GROUPS = ("settings", "status", "diagnostics")


async def connect_nats(url, disconnected):
    """Use a new client per connection; never let nats.py replay pending data."""
    from nats.aio.client import Client

    client = Client()

    async def handle_error(_error):
        # Do not log library exceptions, which may contain private URLs.
        await disconnected()

    try:
        await asyncio.wait_for(client.connect(
            servers=[url], allow_reconnect=False, max_reconnect_attempts=1,
            connect_timeout=1, reconnect_time_wait=0.1, ping_interval=1,
            max_outstanding_pings=2, error_cb=handle_error,
            disconnected_cb=disconnected, pending_size=0,
        ), timeout=2)
        return client
    except BaseException:
        try:
            await asyncio.wait_for(client.close(), timeout=2)
        except Exception:
            pass
        raise


class BackendPublisher:
    """Publish passive snapshots and bounded, connected-only notifications.

    Only this task performs broker I/O. Producers never await broker work.
    Events waiting for transmission are discarded when the connection is lost.
    """

    QUEUE_LIMIT = 256
    RETRY_SECONDS = 1
    HEALTH_CHECK_SECONDS = .05
    SEND_TIMEOUT = 1

    def __init__(self, device, *, connector=connect_nats):
        self.device = device
        self.connector = connector
        self.client = None
        self._connected = False
        self._connection_identity = None
        self._events = deque()
        self._wake = asyncio.Event()
        self._task = None
        self._closing = False
        self._last_health = None
        self._sequences = defaultdict(int)
        self._overflow_reported = False

    @property
    def connected(self):
        return bool(self._connected and self.client is not None and self.client.is_connected)

    def _subject(self, kind):
        prefix = f"backend.{self.device.store.name}"
        if kind in STATE_GROUPS:
            return f"state.{prefix}.{kind}"
        return f"{kind}.{prefix}"

    def _reserve(self, kind):
        subject = self._subject(kind)
        self._sequences[subject] += 1
        return self._sequences[subject]

    def offer(self, kind, model, **context):
        if not self.connected or self._closing:
            return
        # Reserve in enqueue order, so even a dropped event leaves a sequence
        # gap without moving a later event ahead of queued earlier events.
        sequence = self._reserve(kind)
        if len(self._events) >= self.QUEUE_LIMIT:
            if not self._overflow_reported:
                self.device._log(logging.WARNING, "nats_event_queue_full")
                self._overflow_reported = True
            return
        self._events.append((kind, {**model.model_dump(mode="json"), **context}, sequence))
        self._wake.set()

    def health_changed(self):
        health = self.device.health()
        if health != self._last_health:
            self._last_health = health
            self.offer("health", health)

    def configuration_changed(self, configuration):
        self.offer("configuration", configuration)
        self._wake.set()

    def start(self):
        if self._task is not None or self._closing:
            raise RuntimeError("Publisher cannot be started twice")
        self._task = asyncio.create_task(self._run(), name="backend-nats")

    def _lost(self):
        was_connected = self._connected
        self._connected = False
        self._events.clear()
        self._last_health = None
        self._overflow_reported = False
        self._wake.set()
        if was_connected and not self._closing:
            self.device._log(logging.WARNING, "nats_disconnected")

    async def _close_client(self):
        self._lost()
        client, self.client = self.client, None
        if client is not None:
            try:
                # Close, not drain: never deliver pending data on reconnect.
                await asyncio.wait_for(client.close(), timeout=2)
            except Exception:
                self.device._log(logging.WARNING, "nats_close_failed")

    async def close(self):
        self._closing = True
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        await self._close_client()

    async def _send(self, kind, payload, sequence=None):
        if not self.connected:
            return
        if sequence is None:
            sequence = self._reserve(kind)
        subject = self._subject(kind)
        timestamp = self.device.clock.utcnow().isoformat(timespec="microseconds").replace("+00:00", "Z")
        message = {**payload, "device_name": self.device.store.name,
                   "category": "backend", "session_id": self.device.session_id,
                   "schema_version": "1", "sequence": sequence,
                   "published_at": timestamp}
        data = json.dumps(message, allow_nan=False, separators=(",", ":")).encode("utf-8")
        client = self.client

        async def transmit():
            await client.publish(subject, data)
            # A flush is only transport evidence, not subscriber delivery or durability.
            await client.flush(timeout=self.SEND_TIMEOUT)

        await asyncio.wait_for(transmit(), timeout=self.SEND_TIMEOUT)

    def _periods(self):
        policy = self.device.store.settings
        return {**{kind: getattr(policy, kind).publication_period_ms / 1000 for kind in STATE_GROUPS},
                "health": policy.health_publication_period_ms / 1000}

    def _current(self, kind):
        if kind == "health":
            return self.device.health().model_dump(mode="json")
        snapshot = self.device.snapshot()
        return {**getattr(snapshot, kind).model_dump(mode="json"),
                "configuration_revision": snapshot.configuration_revision}

    async def _serve(self):
        loop = asyncio.get_running_loop()
        last = {}
        self._last_health = self.device.health()
        while self.connected and not self._closing:
            self._wake.clear()
            self.health_changed()
            if self._events:
                kind, payload, sequence = self._events.popleft()
                await self._send(kind, payload, sequence)
                if len(self._events) < self.QUEUE_LIMIT:
                    self._overflow_reported = False
            # Evaluate current policy and snapshots at send time, not at hardware
            # acquisition time. Skip missed periodic instants instead of queuing.
            for kind, period in self._periods().items():
                if not self.connected:
                    return
                now = loop.time()
                if kind not in last or now - last[kind] >= period:
                    if kind == "health" and any(k == kind for k, _, _ in self._events):
                        continue
                    last[kind] = now
                    await self._send(kind, self._current(kind))
            if self._events:
                continue
            delay = min(self.HEALTH_CHECK_SECONDS, *(max(0, last.get(k, 0) + p - loop.time())
                                                    for k, p in self._periods().items()))
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
            except TimeoutError:
                pass

    async def _run(self):
        unavailable_reported = False
        try:
            while not self._closing:
                identity = object()
                self._connection_identity = identity
                lost_during_connect = False

                async def disconnected(current=identity):
                    nonlocal lost_during_connect
                    if self._connection_identity is current:
                        lost_during_connect = True
                        self._lost()

                try:
                    self.client = await self.connector(self.device.store.settings.nats_url, disconnected)
                    self._connected = bool(self.client.is_connected and not lost_during_connect)
                    if not self.connected:
                        raise ConnectionError("Broker connection unavailable")
                    unavailable_reported = False
                    self.device._log(logging.INFO, "nats_connected")
                    await self._serve()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    if not unavailable_reported and not self._closing:
                        self.device._log(logging.WARNING, "nats_unavailable")
                        unavailable_reported = True
                finally:
                    self._connection_identity = None
                    await self._close_client()
                if not self._closing:
                    await asyncio.sleep(self.RETRY_SECONDS)
        finally:
            self._connection_identity = None
            self._lost()
