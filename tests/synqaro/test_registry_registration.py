"""Deterministic registration lifecycle and fault isolation tests."""

from dataclasses import asdict
import json
import threading
import time
from uuid import uuid4

import pytest

from synqaro.registry.client import RegistryClient
from synqaro.registry.leases import Advertisement, LeasePolicy, Registry, Owner
from synqaro.registry.inventory import Inventory, DeclaredDevice
from synqaro.registry.errors import RegistryError
from synqaro.registry.registration import RegistrationWorker

AD = Advertisement("receiver-1", "receiver", "model", "1", "1", str(uuid4()),
                   "/openapi.json", "http://device:8081")
POLICY = LeasePolicy(heartbeat_interval_ms=80, lease_duration_ms=240,
                     request_timeout_ms=40, retry_max_ms=80)


class RegistryTransport:
    def __init__(self):
        self.registry = self.new_registry()
        self.calls = []
        self.condition = threading.Condition()
        self.closed = threading.Event()
        self.failure = None
        self.inflight = 0
        self.max_inflight = 0

    @staticmethod
    def new_registry():
        return Registry(Inventory([DeclaredDevice(AD.name, AD.category, AD.hardware_model, ())]), POLICY)

    def request(self, method, origin, path, body, *, timeout_ms):
        data = json.loads(body)
        with self.condition:
            self.calls.append((path, data, timeout_ms))
            self.inflight += 1
            self.max_inflight = max(self.max_inflight, self.inflight)
            self.condition.notify_all()
        try:
            if self.failure:
                self.failure(path)
            if path == "/registrations":
                result = self.registry.register(Advertisement(**data))
            elif path.endswith("/renew"):
                result = self.registry.renew(AD.name, Owner(**data))
            elif path.endswith("/release"):
                self.registry.release(AD.name, Owner(**data))
                return 204, b""
            else:
                pytest.fail("Unexpected registry route")
            return 200, json.dumps(asdict(result)).encode()
        except RegistryError as error:
            return error.status, json.dumps({"error": {"code": error.code, "message": error.message}}).encode()
        finally:
            with self.condition:
                self.inflight -= 1
                self.condition.notify_all()

    def close(self):
        self.closed.set()

    def wait_calls(self, predicate, timeout=3):
        with self.condition:
            assert self.condition.wait_for(lambda: predicate(self.calls), timeout=timeout), self.calls


def worker(transport, *, ready=lambda: True, events=None):
    client = RegistryClient("http://registry:8090", timeout_ms=40, transport=transport)
    return RegistrationWorker(client, AD, ready=ready,
                              on_event=None if events is None else lambda event, reason: events.append((event, reason)))


def test_waits_for_listener_then_renews_and_releases():
    transport = RegistryTransport()
    ready = threading.Event()
    checked = threading.Event()
    events = []

    def is_ready():
        checked.set()
        return ready.is_set()

    registration = worker(transport, ready=is_ready, events=events)
    registration.start()
    try:
        assert checked.wait(1)
        assert transport.calls == []
        ready.set()
        transport.wait_calls(lambda calls: any(path.endswith("/renew") for path, _, _ in calls))
        assert transport.registry.get(AD.name).registered
    finally:
        registration.stop(timeout_ms=1000)
    assert transport.closed.wait(1)
    assert transport.calls[-1][0].endswith("/release")
    assert transport.calls[0][1] == asdict(AD)
    assert transport.calls[-1][1] == transport.calls[1][1]
    assert not transport.registry.get(AD.name).registered
    assert transport.max_inflight == 1
    assert any(event == "registered" for event, _ in events)
    count = len(transport.calls)
    registration.stop()
    assert len(transport.calls) == count


def test_registry_restart_recovers_with_same_advertisement_new_lease():
    transport = RegistryTransport()
    registration = worker(transport)
    registration.start()
    try:
        transport.wait_calls(lambda c: any(path.endswith("/renew") for path, _, _ in c))
        old = next(data for path, data, _ in transport.calls if path.endswith("/renew"))
        transport.registry = transport.new_registry()
        transport.wait_calls(lambda c: len([d for p, d, _ in c if p == "/registrations"]) >= 2
                             and any(p.endswith("/renew") and d != old for p, d, _ in c))
        assert transport.registry.get(AD.name).registration.session_id == AD.session_id
        assert all(d == asdict(AD) for p, d, _ in transport.calls if p == "/registrations")
    finally:
        registration.stop(timeout_ms=1000)


def test_lost_registration_response_retries_identical_request():
    transport = RegistryTransport()
    lost = threading.Event()
    original = transport.request

    def request(*args, **kwargs):
        result = original(*args, **kwargs)
        if args[2] == "/registrations" and not lost.is_set():
            lost.set()
            raise OSError("secret-value")
        return result

    transport.request = request
    registration = worker(transport)
    registration.start()
    try:
        assert lost.wait(1)
        transport.wait_calls(lambda c: len([d for p, d, _ in c if p == "/registrations"]) >= 2, timeout=5)
        assert transport.calls[0][1] == transport.calls[1][1] == asdict(AD)
    finally:
        registration.stop(timeout_ms=1000)


def test_conflict_diagnostics_are_bounded_and_never_evict_owner():
    transport = RegistryTransport()
    other = Advertisement(AD.name, AD.category, AD.hardware_model, "1", "1", str(uuid4()),
                          AD.openapi, "http://other:8081")
    # Keep the competing registration live on every attempted claim.
    def maintain(path):
        if path == "/registrations":
            transport.registry.register(other)

    transport.failure = maintain
    events = []
    registration = worker(transport, events=events)
    registration.start()
    try:
        transport.wait_calls(lambda c: len(c) >= 3, timeout=7)
        assert transport.registry.get(AD.name).registration.session_id == other.session_id
    finally:
        registration.stop(timeout_ms=1000)
    assert all(p == "/registrations" for p, _, _ in transport.calls)
    assert sum(reason == "REGISTRATION_CONFLICT" for _, reason in events) == 1


def test_stalled_transport_stop_returns_and_late_response_cannot_restart():
    transport = RegistryTransport()
    entered, unblock = threading.Event(), threading.Event()

    def stall(path):
        entered.set()
        unblock.wait(3)

    transport.failure = stall
    events = []
    registration = worker(transport, events=events)
    registration.start()
    try:
        assert entered.wait(1)
        start = time.monotonic()
        registration.stop(timeout_ms=50)
        assert time.monotonic() - start < 0.75
        assert len(transport.calls) == 1
    finally:
        unblock.set()
    assert transport.closed.wait(2)
    assert len(transport.calls) == 1
    assert not any(event == "registered" for event, _ in events)


def test_monotonic_schedule_and_retry_with_fake_clock(monkeypatch):
    """Registration and renewals follow the receipt, not wall clock or a backlog."""
    now = [100.0]
    events = []
    calls = []

    class ScriptedTransport:
        def request(self, method, origin, path, body, *, timeout_ms):
            calls.append((now[0], path, json.loads(body), timeout_ms))
            index = len(calls)
            if index in (1, 2, 5, 6, 7):
                raise OSError("secret-value")
            if index == 10:
                return 204, b""
            return 200, json.dumps({
                "name": AD.name, "session_id": AD.session_id, "lease_id": str(lease),
                "heartbeat_interval_ms": 1000, "lease_duration_ms": 3000,
                "request_timeout_ms": 200, "retry_max_ms": 500, "expires_in_ms": 3000,
            }).encode()

        def close(self):
            pass

    lease = uuid4()
    client = RegistryClient("http://registry:8090", timeout_ms=100,
                            transport=ScriptedTransport(), clock=lambda: now[0])
    registration = RegistrationWorker(client, AD, ready=lambda: True,
                                      on_event=lambda event, reason: events.append((event, reason)))

    def wait(delay):
        now[0] += max(0.01, delay)
        if len(calls) >= 9:
            registration.stop(timeout_ms=1000)

    monkeypatch.setattr(registration, "_wait", wait)
    registration.start()
    registration._thread.join(2)
    assert not registration._thread.is_alive()
    assert [c[1] for c in calls[:4]] == ["/registrations"] * 3 + [f"/registrations/{AD.name}/renew"]
    assert [c[0] - 100 for c in calls[:4]] == pytest.approx([0, 0.1, 0.3, 1.3])
    assert [c[3] for c in calls[:4]] == [100, 100, 100, 200]
    assert all(c[2] == asdict(AD) for c in calls[:3])
    assert [c[0] - calls[4][0] for c in calls[4:8]] == pytest.approx([0, 0.2, 0.6, 1.1])
    assert calls[-1][1].endswith("/release")
    assert calls[-1][2] == {"session_id": AD.session_id, "lease_id": str(lease)}
    assert len(events) <= 3


def test_stop_before_start_closes_client_without_contacting_registry():
    transport = RegistryTransport()
    registration = worker(transport)
    registration.stop(timeout_ms=1000)
    registration.start()
    assert transport.closed.wait(1)
    assert transport.calls == []


def test_stop_during_register_releases_receipt_if_budget_remains():
    transport = RegistryTransport()
    entered, unblock = threading.Event(), threading.Event()
    events = []

    def stall(path):
        if path == "/registrations":
            entered.set()
            unblock.wait(2)

    transport.failure = stall
    registration = worker(transport, events=events)
    registration.start()
    assert entered.wait(1)
    stopper = threading.Thread(target=registration.stop, kwargs={"timeout_ms": 1000})
    stopper.start()
    assert registration._stop.wait(1)
    unblock.set()
    stopper.join(2)
    assert not stopper.is_alive()
    assert transport.closed.wait(1)
    assert [path for path, _, _ in transport.calls] == [
        "/registrations", f"/registrations/{AD.name}/release"]
    assert not transport.registry.get(AD.name).registered
    assert events == []


def test_lost_renewals_after_local_expiry_use_ordinary_admission(monkeypatch):
    now = [0.0]
    calls = []
    events = []
    lease = str(uuid4())
    replacement = str(uuid4())

    class ScriptedTransport:
        def request(self, method, origin, path, body, *, timeout_ms):
            calls.append((now[0], path, json.loads(body)))
            index = len(calls)
            if 2 <= index <= 5:
                raise OSError("secret-value")
            if path.endswith("/release"):
                return 204, b""
            return 200, json.dumps({
                "name": AD.name, "session_id": AD.session_id,
                "lease_id": lease if index == 1 else replacement,
                "heartbeat_interval_ms": 400, "lease_duration_ms": 1000,
                "request_timeout_ms": 100, "retry_max_ms": 200, "expires_in_ms": 1000,
            }).encode()

        def close(self):
            pass

    client = RegistryClient("http://registry:8090", transport=ScriptedTransport(),
                            clock=lambda: now[0])
    registration = RegistrationWorker(client, AD, ready=lambda: True,
                                      on_event=lambda event, reason: events.append((event, reason)))

    def wait(delay):
        now[0] += max(0.01, delay)
        if len(calls) >= 6:
            registration.stop(timeout_ms=1000)

    monkeypatch.setattr(registration, "_wait", wait)
    registration.start()
    registration._thread.join(2)
    assert not registration._thread.is_alive()
    assert [c[1] for c in calls] == [
        "/registrations", *[f"/registrations/{AD.name}/renew"] * 4,
        "/registrations", f"/registrations/{AD.name}/release"]
    assert calls[5][0] >= 1.0
    assert calls[5][2] == asdict(AD)
    assert calls[6][2] == {"session_id": AD.session_id, "lease_id": replacement}
    assert events == [("registered", None), ("registration_failed", "TRANSPORT_FAILURE"),
                      ("registered", None)]
