"""Best-effort Core NATS publication without a Device runtime or a client dependency."""

import asyncio
from collections import defaultdict, deque
import json
import logging


async def connect_nats(url, disconnected, *, client_factory):
    """Open a fresh compatible NATS client, with no library reconnect or replay."""
    client = client_factory()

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


class DevicePublisher:
    """Publish passive snapshots and bounded, connected-only notifications.

    All producers and callbacks belong to the Device's event loop. Callbacks
    supply current policy, passive state, health, serialization and diagnostics.
    The snapshot callback returns exactly data and configuration_revision
    from one passive snapshot. Only state uses schema 2.
    No callback may perform hardware I/O or await the broker. The connector owns client
    creation; only the publisher's task performs broker I/O. One instance
    belongs to one Device session, with no replay across broker connections.
    """

    QUEUE_LIMIT = 256
    RETRY_SECONDS = 1
    HEALTH_CHECK_SECONDS = .05
    SEND_TIMEOUT = 1

    def __init__(self, *, device_name, category, session_id, utcnow, broker_url,
                 state_groups, periods, snapshot, health, serialize, log, connector):
        self.device_name = device_name
        self.category = category
        self.session_id = session_id
        self._utcnow = utcnow
        self._broker_url = broker_url
        self._state_groups = tuple(state_groups)
        self._periods = periods
        self._snapshot = snapshot
        self._health = health
        self._serialize = serialize
        self._log = log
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
        self._invalid_groups = set()
        self._overflow_reported = False

    @property
    def connected(self):
        return bool(self._connected and self.client is not None and self.client.is_connected)

    def _subject(self, kind):
        prefix = f"{self.category}.{self.device_name}"
        if kind in self._state_groups:
            return f"state.{prefix}.{kind}"
        return f"{kind}.{prefix}"

    def _reserve(self, kind):
        subject = self._subject(kind)
        self._sequences[subject] += 1
        return self._sequences[subject]

    def offer(self, kind, model, **context):
        """Offer an event without waiting for broker I/O (drop if offline/full)."""
        if not self.connected or self._closing:
            return
        # Reserve in enqueue order, including dropped events.
        sequence = self._reserve(kind)
        if len(self._events) >= self.QUEUE_LIMIT:
            if not self._overflow_reported:
                self._log(logging.WARNING, "nats_event_queue_full")
                self._overflow_reported = True
            return
        self._events.append((kind, {**self._serialize(model), **context}, sequence))
        self._wake.set()

    def health_changed(self):
        health = self._health()
        if health != self._last_health:
            self._last_health = health
            self.offer("health", health)

    def configuration_changed(self, configuration):
        self.offer("configuration", configuration)
        self._wake.set()  # Re-evaluate hot publication intervals immediately.

    def start(self):
        if self._task is not None:
            raise RuntimeError("Publisher already started")
        self._task = asyncio.create_task(self._run(), name=f"{self.category}-nats")

    def _lost(self):
        was_connected = self._connected
        self._connected = False
        self._events.clear()
        self._last_health = None
        self._overflow_reported = False
        self._wake.set()
        if was_connected and not self._closing:
            self._log(logging.WARNING, "nats_disconnected")

    async def _close_client(self):
        self._lost()
        client, self.client = self.client, None
        if client is not None:
            try:
                # Close, not drain: never deliver pending data on reconnect.
                await asyncio.wait_for(client.close(), timeout=2)
            except Exception:
                self._log(logging.WARNING, "nats_close_failed")

    async def close(self):
        """Cancel the I/O task and close the connection without draining."""
        self._closing = True
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        await self._close_client()

    def _invalid_sample(self, kind):
        # Report once per group until a valid sample restores publication.
        if kind not in self._invalid_groups:
            self._invalid_groups.add(kind)
            self._log(logging.WARNING, "invalid_state_sample")

    async def _send(self, kind, payload, sequence=None):
        if not self.connected:
            return
        state = kind in self._state_groups
        if state and (not isinstance(payload, dict)
                      or payload.keys() != {"data", "configuration_revision"}
                      or type(payload["configuration_revision"]) is not int
                      or payload["configuration_revision"] < 1):
            self._invalid_sample(kind)
            return
        if sequence is None:
            sequence = self._reserve(kind)
        subject = self._subject(kind)
        timestamp = self._utcnow().isoformat(timespec="microseconds").replace("+00:00", "Z")
        message = {**payload, "device_name": self.device_name,
                   "category": self.category, "session_id": self.session_id,
                   "schema_version": "2" if state else "1", "sequence": sequence,
                   "published_at": timestamp}
        try:
            data = json.dumps(message, allow_nan=False, separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError, RecursionError):
            if not state:
                raise
            self._invalid_sample(kind)
            return
        if state:
            self._invalid_groups.discard(kind)
        client = self.client

        async def transmit():
            await client.publish(subject, data)
            # A flush is transport evidence, not subscriber delivery or durability.
            await client.flush(timeout=self.SEND_TIMEOUT)

        await asyncio.wait_for(transmit(), timeout=self.SEND_TIMEOUT)

    def _current(self, kind):
        if kind == "health":
            return self._serialize(self._health())
        return self._snapshot(kind)

    async def _send_periodic(self, kind, payload, due, period):
        """Send a due snapshot and advance its deadline without replay."""
        await self._send(kind, payload)
        # Advance along the original deadline lattice. Skip all deadlines
        # elapsed through completion of this send rather than catching up.
        finished = asyncio.get_running_loop().time()
        next_due = due + (int((finished - due) / period) + 1) * period
        if next_due <= finished:
            next_due += period  # Floating-point boundary.
        return next_due

    async def _serve(self):
        loop = asyncio.get_running_loop()
        # A connection starts with an independent schedule for each kind.
        # Keep the last actual dispatch only to rebase explicit policy changes.
        schedule = {}
        self._last_health = self._health()
        while self.connected and not self._closing:
            self._wake.clear()
            self.health_changed()
            if self._events:
                kind, payload, sequence = self._events.popleft()
                await self._send(kind, payload, sequence)
                if len(self._events) < self.QUEUE_LIMIT:
                    self._overflow_reported = False
            # Evaluate current policy and snapshots when due. Skip missed
            # periodic instants rather than accumulating a backlog.
            for kind, period in self._periods().items():
                if not self.connected:
                    return
                now = loop.time()
                previous_period, due, last_dispatch = schedule.get(kind, (period, now, None))
                if period != previous_period:
                    # Preserve the hot-policy rule: a changed interval is
                    # measured from the last actual dispatch, not the old phase.
                    due = now if last_dispatch is None else last_dispatch + period
                schedule[kind] = (period, due, last_dispatch)
                if now >= due:
                    if kind == "health" and any(k == kind for k, _, _ in self._events):
                        continue
                    next_due = await self._send_periodic(kind, self._current(kind), due, period)
                    schedule[kind] = (period, next_due, now)
            if self._events:
                continue
            # Policy may have changed while broker I/O was in flight. Wake
            # immediately to rebase any changed period or new kind.
            delay = self.HEALTH_CHECK_SECONDS
            for kind, period in self._periods().items():
                if kind not in schedule or schedule[kind][0] != period:
                    delay = 0
                    break
                delay = min(delay, max(0, schedule[kind][1] - loop.time()))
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
                    self.client = await self.connector(self._broker_url(), disconnected)
                    self._connected = bool(self.client.is_connected and not lost_during_connect)
                    if not self.connected:
                        raise ConnectionError("Broker connection unavailable")
                    unavailable_reported = False
                    self._log(logging.INFO, "nats_connected")
                    await self._serve()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    if not unavailable_reported and not self._closing:
                        self._log(logging.WARNING, "nats_unavailable")
                        unavailable_reported = True
                finally:
                    self._connection_identity = None
                    await self._close_client()
                if not self._closing:
                    await asyncio.sleep(self.RETRY_SECONDS)
        finally:
            self._connection_identity = None
            self._lost()
