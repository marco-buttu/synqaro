"""Optional independent Device registration, renewal and best-effort release."""

from collections.abc import Callable
import math
from threading import Event, Lock, Thread, current_thread
import time

from .client import RegistryClient
from .errors import DiscoveryError, RegistryError, invalid_request
from .leases import Advertisement, Owner


_MIN_SLEEP = 0.01
_READY_POLL = 0.1
_DIAGNOSTIC_COOLDOWN = 30.0
_LOST_LEASE = {"LEASE_NOT_FOUND", "LEASE_CONFLICT", "UNKNOWN_DEVICE"}
_FAILURE_REASONS = {"TRANSPORT_FAILURE", "INVALID_RESPONSE", "UNKNOWN_DEVICE",
                    "LEASE_NOT_FOUND", "LEASE_CONFLICT", "IDENTITY_MISMATCH",
                    "REGISTRATION_CONFLICT", "ENDPOINT_CONFLICT", "SESSION_CONFLICT",
                    "INVALID_REQUEST", "INTERNAL_ERROR"}


class RegistrationWorker:
    """Own one client and one advertisement for a single Device lifetime.

    The ready callback is passive and bounded by the caller. Registration
    never waits on hardware or blocks the Device startup path. Stop bounds
    the caller's wait, not cancellation of an arbitrary injected callback
    or underlying network operation.
    """

    def __init__(self, client: RegistryClient, advertisement: Advertisement, *,
                 ready: Callable[[], bool],
                 on_event: Callable[[str, str | None], None] | None = None):
        if not isinstance(advertisement, Advertisement) or not callable(ready):
            raise invalid_request("Invalid Device registration worker configuration")
        self._client = client
        self._advertisement = advertisement
        self._ready = ready
        self._on_event = on_event
        self._clock = client.clock
        self._stop = Event()
        self._lock = Lock()
        self._thread = None
        self._stop_deadline = None
        self._last_events = {}
        self._last_event = None

    def start(self):
        with self._lock:
            if self._thread is not None or self._stop.is_set():
                return
            self._start_locked()

    def _start_locked(self):
        self._thread = Thread(target=self._run, name="synqaro-device-registration", daemon=True)
        self._thread.start()

    def stop(self, *, timeout_ms: int = 2000):
        if type(timeout_ms) is not int or not 0 <= timeout_ms <= 300000:
            raise invalid_request("Invalid registration shutdown timeout")
        # Shutdown budget uses actual monotonic time even if the scheduling
        # clock has been replaced for a deterministic test.
        deadline = time.monotonic() + timeout_ms / 1000
        with self._lock:
            if self._stop_deadline is None:
                self._stop_deadline = deadline
            self._stop.set()
            if self._thread is None:
                # A never-started worker still owns its client. Cleanup on
                # the daemon, without starting any registration attempts.
                self._start_locked()
            thread = self._thread
        if thread is not None and thread is not current_thread():
            thread.join(max(0.0, deadline - time.monotonic()))

    def _emit(self, event, reason=None):
        if self._on_event is None or self._stop.is_set():
            return
        now = self._clock()
        pair = (event, reason)
        previous = self._last_events.get(pair, -math.inf)
        if event == "registered":
            # Emit recovery after an emitted failure, not every heartbeat.
            if self._last_event == pair:
                return
        elif now - previous < _DIAGNOSTIC_COOLDOWN:
            return
        self._last_event = pair
        self._last_events[pair] = now
        try:
            self._on_event(event, reason)
        except Exception:
            # Diagnostics are optional and must not interrupt registration.
            pass

    def _wait(self, seconds):
        return self._stop.wait(max(_MIN_SLEEP, seconds))

    def _run(self):
        client = self._client
        advertisement = self._advertisement
        owner = None
        expires = 0.0
        timeout_ms = client.timeout_ms
        retry_max = max(timeout_ms, 5000) / 1000
        retry = timeout_ms / 1000
        try:
            while not self._stop.is_set():
                try:
                    ready = self._ready() is True
                except Exception:
                    ready = False
                if self._stop.is_set():
                    break
                if not ready:
                    self._wait(_READY_POLL)
                    continue
                start = self._clock()
                if start >= expires:
                    owner = None
                try:
                    if owner is None:
                        receipt = client.register(advertisement, timeout_ms=timeout_ms)
                    else:
                        receipt = client.renew(advertisement.name, owner, timeout_ms=timeout_ms)
                except (DiscoveryError, RegistryError) as error:
                    if self._stop.is_set():
                        break
                    reason = error.code if error.code in _FAILURE_REASONS else "INVALID_RESPONSE"
                    if reason in _LOST_LEASE:
                        owner = None
                    self._emit("registration_failed", reason)
                    delay = retry
                    retry = min(retry_max, max(_MIN_SLEEP, retry * 2))
                    if owner is not None:
                        delay = min(delay, max(_MIN_SLEEP, expires - self._clock()))
                    self._wait(delay)
                    continue
                expires = start + receipt.expires_in_ms / 1000
                timeout_ms = receipt.request_timeout_ms
                if self._stop.is_set():
                    # A receipt that arrives during shutdown can only be
                    # used for best-effort release within the remaining
                    # budget. It must not reactivate the worker.
                    owner = Owner(receipt.session_id, receipt.lease_id)
                    break
                retry_max = receipt.retry_max_ms / 1000
                retry = timeout_ms / 1000
                if expires <= self._clock():
                    owner = None
                    self._emit("registration_failed", "LEASE_NOT_FOUND")
                    self._wait(retry)
                    continue
                owner = Owner(receipt.session_id, receipt.lease_id)
                self._emit("registered")
                next_heartbeat = min(start + receipt.heartbeat_interval_ms / 1000,
                                     expires - timeout_ms / 1000)
                self._wait(next_heartbeat - self._clock())
        finally:
            try:
                if owner is not None and self._stop_deadline is not None:
                    remaining = min(expires - self._clock(),
                                    self._stop_deadline - time.monotonic())
                    budget = min(timeout_ms, math.floor(remaining * 1000))
                    if budget > 0:
                        try:
                            client.release(advertisement.name, owner, timeout_ms=budget)
                        except (DiscoveryError, RegistryError):
                            pass
            finally:
                try:
                    client.close()
                except Exception:
                    # An injected transport may fail during cleanup.
                    pass
