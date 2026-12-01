"""Best-effort Core NATS publication for the receiver; never replay on reconnect."""

import asyncio
from collections import defaultdict, deque
import json
import logging


async def connect_nats(url, disconnected):
    # A new client for each connection attempt: nats.py must not retain and
    # replay its pending publications across a reconnect.
    from nats.aio.client import Client

    client = Client()

    async def handle_error(_error):
        # Library exceptions can contain private server addresses/credentials.
        # Treat an asynchronous publish/permission error as a broken connection
        # rather than presenting a silently nonfunctional publisher as healthy.
        if client.is_connected:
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


class ReceiverPublisher:
    """One bounded, connected-only event queue and a dedicated I/O task.

    Periodic observations are constructed when due, not buffered. A slow or
    unavailable broker never blocks a hardware request or HTTP handler.
    """

    QUEUE_LIMIT = 256
    RETRY_SECONDS = 1
    HEALTH_CHECK_SECONDS = 0.05
    SEND_TIMEOUT = 1

    def __init__(self, device, *, connector=connect_nats):
        self.device = device
        self.connector = connector
        self.client = None
        self._connected = False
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
        prefix = f"receiver.{self.device.store.name}"
        if kind in ("frequency", "status"):
            return f"state.{prefix}.{kind}"
        return f"{kind}.{prefix}"

    def offer(self, kind, model):
        if not self.connected or self._closing:
            return
        if len(self._events) >= self.QUEUE_LIMIT:
            # No unbounded backlog or backpressure on the control path. A gap
            # in live events is recoverable through the HTTP interface.
            self._sequences[self._subject(kind)] += 1
            if not self._overflow_reported:
                self.device._log(logging.WARNING, "nats_event_queue_full")
                self._overflow_reported = True
            return
        self._events.append((kind, model.model_dump(mode="json")))
        self._wake.set()

    def health_changed(self):
        health = self.device.health()
        if health != self._last_health:
            self._last_health = health
            self.offer("health", health)

    def configuration_changed(self, configuration):
        self.offer("configuration", configuration)
        self._wake.set()  # Re-evaluate hot publication intervals immediately.

    def start(self):
        if self._task is not None:
            raise RuntimeError("Publisher already started")
        self._task = asyncio.create_task(self._run(), name="receiver-nats")

    def _lost(self):
        was_connected = self._connected
        self._connected = False
        self._events.clear()
        self._overflow_reported = False
        self._last_health = None
        self._wake.set()
        if was_connected and not self._closing:
            self.device._log(logging.WARNING, "nats_disconnected")

    async def _close_client(self):
        self._lost()
        client, self.client = self.client, None
        if client is not None:
            try:
                # Do not drain: pending notifications must not be delivered
                # on a later connection. Never reuse the old client.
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

    async def _send(self, kind, payload):
        if not self.connected:
            return
        from .state import utc
        subject = self._subject(kind)
        # Reserve a sequence before attempting transmission; an uncertain
        # send never reuses its number. Counters survive broker reconnects.
        self._sequences[subject] += 1
        message = {**payload, "device_name": self.device.store.name,
                   "category": "receiver", "session_id": self.device.session_id,
                   "schema_version": "1", "sequence": self._sequences[subject],
                   "published_at": utc(self.device.clock)}
        data = json.dumps(message, allow_nan=False, separators=(",", ":")).encode("utf-8")
        client = self.client

        async def transmit():
            await client.publish(subject, data)
            # A bounded transport flush detects a broken connection. It is
            # not an acknowledgment from subscribers or durable storage.
            await client.flush(timeout=self.SEND_TIMEOUT)

        await asyncio.wait_for(transmit(), timeout=self.SEND_TIMEOUT)

    def _periods(self):
        settings = self.device.store.settings
        return {"frequency": settings.frequency.publication_period_ms / 1000,
                "status": settings.status.publication_period_ms / 1000,
                "health": settings.health_publication_period_ms / 1000}

    def _current(self, kind):
        if kind == "health":
            return self.device.health().model_dump(mode="json")
        snapshot = self.device.snapshot()
        return {**getattr(snapshot, kind).model_dump(mode="json"),
                "configuration_revision": snapshot.configuration_revision}

    async def _serve(self):
        loop = asyncio.get_running_loop()
        last = {}
        # Publish current state immediately on a new connection, with no
        # replay of missed operation/configuration transitions.
        self._last_health = self.device.health()
        while self.connected and not self._closing:
            self._wake.clear()
            self.health_changed()
            if self._events:
                kind, payload = self._events.popleft()
                await self._send(kind, payload)
                if len(self._events) < self.QUEUE_LIMIT:
                    self._overflow_reported = False
            for kind, period in self._periods().items():
                if not self.connected:
                    return
                now = loop.time()
                if kind not in last or now - last[kind] >= period:
                    # Do not overtake queued health transitions with a newer
                    # periodic health snapshot on the same subject.
                    if kind == "health" and any(k == kind for k, _ in self._events):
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
                # Ignore late callbacks from a retired connection.
                identity = object()
                self._connection_identity = identity

                async def disconnected(current=identity):
                    if self._connection_identity is current:
                        self._lost()

                try:
                    self.client = await self.connector(self.device.store.settings.nats_url, disconnected)
                    self._connected = bool(self.client.is_connected)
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
