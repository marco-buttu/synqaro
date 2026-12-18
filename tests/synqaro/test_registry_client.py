"""Exercise the framework-only discovery client against untrusted wire data."""

from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time

import pytest

from synqaro.registry.client import RegistryClient, HttpTransport
from synqaro.registry.errors import DiscoveryError, RegistryError
from synqaro.registry.leases import Advertisement, Owner

SESSION = "811a8295-ad76-40e5-9d66-553867304ec0"
LEASE = "5c063445-69c6-438b-9ccb-18a99c9814a4"
ORIGIN = "http://registry:8090"
AD = Advertisement("receiver-1", "receiver", "fictitious_receiver", "1", "1",
                   SESSION, "/openapi.json", "http://receiver:8091")
OWNER = Owner(SESSION, LEASE)


def record(**changes):
    return {"name": AD.name, "category": AD.category, "hardware_model": AD.hardware_model,
            "groups": ["cryogenic", "l-band"], "registered": True,
            "registration": {"base_url": AD.base_url, "session_id": SESSION,
                             "device_version": "1", "api_version": "1",
                             "openapi": "/openapi.json", "expires_in_ms": 5000}} | changes


def receipt(**changes):
    return {"name": AD.name, "session_id": SESSION, "lease_id": LEASE,
            "heartbeat_interval_ms": 1000, "lease_duration_ms": 3000,
            "request_timeout_ms": 500, "retry_max_ms": 1000, "expires_in_ms": 3000} | changes


class FakeTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    def request(self, method, origin, path, body, *, timeout_ms):
        self.calls.append((method, origin, path, json.loads(body) if body else None, timeout_ms))
        value = self.responses.pop(0)
        if callable(value):
            value = value()
        if isinstance(value, Exception):
            raise value
        status, body = value
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()

    def close(self):
        self.closed = True


def make(*responses, clock=time.monotonic):
    transport = FakeTransport(*responses)
    return RegistryClient(ORIGIN, transport=transport, clock=clock), transport


def failure(code, call):
    with pytest.raises((DiscoveryError, RegistryError)) as error:
        call()
    assert error.value.code == code
    assert "secret-value" not in str(error.value)


def test_fresh_directory_and_filters():
    inactive = record(name="receiver-2", registered=False, registration=None)
    client, transport = make((200, {"schema_version": 1, "devices": [record(), inactive]}),
                             (200, inactive),
                             (200, {"schema_version": 1, "groups": [
                                 {"name": "l-band", "members": ["receiver-1", "receiver-2"]}]}))
    result = client.list(category="receiver", hardware_model="fictitious_receiver", group="l-band")
    assert [r.name for r in result] == ["receiver-1", "receiver-2"]
    assert result[1].registration is None
    assert client.get("receiver-2").registered is False
    assert client.groups()[0].members == ("receiver-1", "receiver-2")
    assert transport.calls == [
        ("GET", ORIGIN, "/devices?category=receiver&hardware_model=fictitious_receiver&group=l-band", None, 2000),
        ("GET", ORIGIN, "/devices/receiver-2", None, 2000),
        ("GET", ORIGIN, "/groups", None, 2000)]
    client.close()
    assert transport.closed


def test_resolve_uses_start_time_and_no_cache():
    now = [10.0]

    def delayed():
        now[0] = 11.0
        return 200, record()

    client, transport = make(delayed, (200, record(registered=False, registration=None)),
                             (200, record(registration=record()["registration"] | {"base_url": "http://new:8091"})),
                             clock=lambda: now[0])
    result = client.resolve(AD.name)
    assert result.valid_until == 15.0
    assert result.is_valid(14.999)
    assert not result.is_valid(15.0)
    failure("UNREGISTERED_DEVICE", lambda: client.resolve(AD.name))
    assert client.resolve(AD.name).record.registration.base_url == "http://new:8091"
    assert len(transport.calls) == 3


@pytest.mark.parametrize("remaining,elapsed", [(0, 0), (1000, 1), (1000, 2)])
def test_resolution_excludes_expired_transit(remaining, elapsed):
    now = [0.0]

    def delayed():
        now[0] += elapsed
        return 200, record(registration=record()["registration"] | {"expires_in_ms": remaining})

    client, _ = make(delayed, clock=lambda: now[0])
    failure("EXPIRED_REGISTRATION", lambda: client.resolve(AD.name))


def test_incompatible_api_and_wrong_device():
    client, _ = make((200, record(registration=record()["registration"] | {"api_version": "2"})),
                     (200, record(name="receiver-other")))
    failure("INCOMPATIBLE_API", lambda: client.resolve(AD.name))
    failure("IDENTITY_MISMATCH", lambda: client.get(AD.name))


@pytest.mark.parametrize("bad", [
    b'{"x":1,"x":2}', b'NaN', b'\xff', b'{"x":1e999}', b'[]', b'{}',
    record(groups=["l-band", "l-band"]), record(groups=["l-band", "cryogenic"]),
    record(registered=1), record(registered=False), record(registration=None),
    record(registration=record()["registration"] | {"expires_in_ms": True}),
    record(registration=record()["registration"] | {"expires_in_ms": 300001}),
    record(registration=record()["registration"] | {"base_url": "http://secret-value@host:80"}),
    record(registration=record()["registration"] | {"openapi": "//other/api"}),
    record(registration=record()["registration"] | {"api_version": ""}),
    record(registration=record()["registration"] | {"session_id": 1}),
    record(registration=record()["registration"] | {"lease_id": LEASE}),
    record(health="ready"),
])
def test_invalid_wire_record(bad):
    client, _ = make((200, bad))
    failure("INVALID_RESPONSE", lambda: client.get(AD.name))


@pytest.mark.parametrize("body", [
    {"schema_version": True, "devices": []},
    {"schema_version": 1, "devices": [record(), record()]},
    {"schema_version": 1, "devices": [record(name="z"), record()]},
    {"schema_version": 1, "devices": [record()]},
])
def test_list_rejects_invalid_or_nonmatching_records(body):
    client, _ = make((200, body))
    failure("INVALID_RESPONSE", lambda: client.list(registered=False))


@pytest.mark.parametrize("body", [
    {"schema_version": 1, "groups": [{"name": "a", "members": ["all"]}]},
    {"schema_version": 1, "groups": [{"name": "a", "members": []}]},
    {"schema_version": 1, "groups": [{"name": "a", "members": ["b", "b"]}]},
    {"schema_version": 1, "groups": [{"name": "a", "members": ["b"], "ready": True}]},
])
def test_invalid_group_records(body):
    client, _ = make((200, body))
    failure("INVALID_RESPONSE", client.groups)


def test_strict_local_inputs_never_reach_transport():
    client, transport = make()
    for name in ("../other", "all", "a?b", "a%2fb", "a/b", "A", 1):
        failure("INVALID_REQUEST", lambda: client.get(name))
    failure("INVALID_REQUEST", lambda: client.list(registered=1))
    failure("INVALID_REQUEST", lambda: client.list(group="a&b"))
    failure("INVALID_REQUEST", lambda: RegistryClient("http://*:8090"))
    assert transport.calls == []


def test_error_codes_and_transport_failure_are_not_empty_directory():
    client, _ = make((404, {"error": {"code": "UNKNOWN_DEVICE", "message": "secret-value"}}),
                     (409, {"error": {"code": "LEASE_CONFLICT", "message": "secret-value"}}),
                     (302, b""), (404, {"error": {"code": "REGISTRATION_CONFLICT", "message": "bad"}}),
                     OSError("secret-value"), (200, b"x" * (8 * 1024 * 1024 + 1)))
    failure("UNKNOWN_DEVICE", lambda: client.get(AD.name))
    failure("LEASE_CONFLICT", lambda: client.renew(AD.name, OWNER))
    failure("INVALID_RESPONSE", client.groups)
    failure("INVALID_RESPONSE", client.groups)
    failure("TRANSPORT_FAILURE", client.list)
    failure("INVALID_RESPONSE", client.list)


def test_registration_receipts_and_release_contract():
    client, transport = make((200, receipt()), (200, receipt()), (204, b""))
    assert client.register(AD).lease_id == LEASE
    assert client.renew(AD.name, OWNER, timeout_ms=500).expires_in_ms == 3000
    assert client.release(AD.name, OWNER, timeout_ms=250) is None
    assert transport.calls == [
        ("POST", ORIGIN, "/registrations", asdict(AD), 2000),
        ("POST", ORIGIN, "/registrations/receiver-1/renew", asdict(OWNER), 500),
        ("POST", ORIGIN, "/registrations/receiver-1/release", asdict(OWNER), 250)]


@pytest.mark.parametrize("changes", [
    {"name": "receiver-2"}, {"session_id": LEASE}, {"lease_id": "secret-value"},
    {"lease_duration_ms": True}, {"heartbeat_interval_ms": 3000},
    {"request_timeout_ms": 1000}, {"retry_max_ms": 100}, {"expires_in_ms": 3001},
    {"expires_in_ms": -1}, {"extra": 1},
])
def test_invalid_receipt(changes):
    client, _ = make((200, receipt(**changes)))
    failure("INVALID_RESPONSE", lambda: client.register(AD))


def test_renew_cannot_change_owner_and_release_must_be_empty():
    client, _ = make((200, receipt(lease_id=SESSION)), (204, b"{}"))
    failure("INVALID_RESPONSE", lambda: client.renew(AD.name, OWNER))
    failure("INVALID_RESPONSE", lambda: client.release(AD.name, OWNER))


def test_real_http_truncated_redirect_and_proxy_independence(monkeypatch):
    paths = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            if self.path == "/devices":
                self.send_response(302)
                self.send_header("Location", "/secret")
                self.end_headers()
            else:
                self.send_response(200)
                self.send_header("Content-Length", "999")
                self.end_headers()
                self.wfile.write(json.dumps(record()).encode())

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
        monkeypatch.setenv("no_proxy", "")
        client = RegistryClient(f"http://127.0.0.1:{server.server_port}")
        try:
            failure("INVALID_RESPONSE", client.list)
            failure("TRANSPORT_FAILURE", lambda: client.get(AD.name))
            assert paths == ["/devices", "/devices/receiver-1"]
        finally:
            client.close()
            server.shutdown()
            thread.join(timeout=2)


def test_blocked_dns_caller_deadline_no_queue_and_recovery(monkeypatch):
    import socket

    entered, unblock = threading.Event(), threading.Event()
    original = socket.getaddrinfo
    calls = []

    def stalled(*args, **kwargs):
        calls.append(args)
        entered.set()
        unblock.wait(3)
        return original("127.0.0.1", 1)

    monkeypatch.setattr(socket, "getaddrinfo", stalled)
    transport = HttpTransport()
    client = RegistryClient(ORIGIN, timeout_ms=50, transport=transport)
    start = time.monotonic()
    try:
        failure("TRANSPORT_FAILURE", client.list)
        assert entered.is_set() and time.monotonic() - start < 0.75
        for _ in range(3):
            failure("TRANSPORT_FAILURE", client.list)
        assert len(calls) == 1
    finally:
        unblock.set()
        client.close()
    with pytest.raises(DiscoveryError):
        transport.request("GET", ORIGIN, "/devices", None, timeout_ms=50)


def test_real_http_stalled_body_deadline_and_later_recovery():
    entered, unblock = threading.Event(), threading.Event()
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            payload = json.dumps(record()).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if len(requests) == 1:
                self.wfile.write(payload[:1])
                self.wfile.flush()
                entered.set()
                unblock.wait(3)
                try:
                    self.wfile.write(payload[1:])
                except OSError:
                    pass
            else:
                self.wfile.write(payload)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        client = RegistryClient(f"http://127.0.0.1:{server.server_port}", timeout_ms=100)
        try:
            start = time.monotonic()
            failure("TRANSPORT_FAILURE", lambda: client.get(AD.name))
            assert entered.is_set()
            assert time.monotonic() - start < 0.75
            unblock.set()
            deadline = time.monotonic() + 2
            while True:
                try:
                    assert client.get(AD.name).name == AD.name
                    break
                except DiscoveryError as error:
                    assert error.code == "TRANSPORT_FAILURE"
                    assert time.monotonic() < deadline
                    time.sleep(0.02)
        finally:
            unblock.set()
            client.close()
            server.shutdown()
            thread.join(timeout=2)


@pytest.mark.parametrize("body", [
    {"schema_version": 1, "devices": [record(), record(name="receiver-2")]},
    {"schema_version": 1, "devices": [
        record(),
        record(name="receiver-2", registration=record()["registration"] | {"base_url": "http://other:80"}),
    ]},
    {"schema_version": 1, "devices": [
        record(),
        record(name="receiver-2", registration=record()["registration"] | {"session_id": LEASE}),
    ]},
])
def test_directory_rejects_duplicate_live_session_or_endpoint(body):
    client, _ = make((200, body))
    failure("INVALID_RESPONSE", client.list)
