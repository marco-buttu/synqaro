"""Bounded, framework-only registry clients; no Device commands or endpoint cache."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
import http.client
import json
import socket
from threading import Event, Lock, Thread
import time
from typing import Protocol
from urllib.parse import urlencode, urlsplit

from .address import normalize_origin
from .errors import DiscoveryError, RegistryError, invalid_request
from .inventory import DeclaredDevice, MAX_DEVICES, decode_json, validate_identifier
from .leases import (Advertisement, DeviceRecord, GroupRecord, LeasePolicy, LeaseReceipt,
                     Owner, RegistrationView, _version)


MAX_RESPONSE_BYTES = 8 * 1024 * 1024
_MAX_DURATION = 300000
_REMOTE_ERRORS = {
    (404, "UNKNOWN_DEVICE"): "Device is not declared",
    (404, "LEASE_NOT_FOUND"): "No live matching lease",
    (409, "IDENTITY_MISMATCH"): "Device identity does not match inventory",
    (409, "REGISTRATION_CONFLICT"): "Device name has a different live registration",
    (409, "ENDPOINT_CONFLICT"): "Public endpoint is already registered",
    (409, "SESSION_CONFLICT"): "Process session is already registered",
    (409, "LEASE_CONFLICT"): "Lease owner does not match",
    (422, "INVALID_REQUEST"): "Registry rejected request",
    (500, "INTERNAL_ERROR"): "Registry request failed",
}


def _invalid_response():
    return DiscoveryError("INVALID_RESPONSE", "Invalid registry response")


def _transport_failure():
    return DiscoveryError("TRANSPORT_FAILURE", "Registry HTTP transport failed or timed out")


def _timeout(value):
    if type(value) is not int or not 1 <= value <= _MAX_DURATION:
        raise invalid_request("Invalid registry request timeout")
    return value


class Transport(Protocol):
    """One request, no redirect or implicit retries; close owned resources."""

    def request(self, method: str, origin: str, path: str, body: bytes | None,
                *, timeout_ms: int) -> tuple[int, bytes]: ...

    def close(self) -> None: ...


class _Flight:
    def __init__(self):
        self.done = Event()
        self.cancelled = Event()
        self.socket = None
        self.result = None


class HttpTransport:
    """Single outstanding stdlib HTTP operation with a bounded caller wait.

    A daemon thread isolates blocking DNS and reads. Cancellation is best
    effort: DNS cannot be reliably interrupted, so no replacement thread is
    admitted until the previous I/O returns. Late results are discarded.
    """

    def __init__(self):
        self._lock = Lock()
        self._active = None
        self._closed = False

    def _cancel(self, flight):
        flight.cancelled.set()
        with self._lock:
            peer = flight.socket
        if peer is not None:
            try:
                peer.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _perform(self, flight, method, origin, path, body, timeout_ms):
        connection = None
        try:
            target = urlsplit(origin)
            connection = http.client.HTTPConnection(target.hostname, target.port,
                                                    timeout=timeout_ms / 1000)
            connection.connect()
            with self._lock:
                flight.socket = connection.sock
            if flight.cancelled.is_set():
                return
            headers = {"Accept": "application/json", "Cache-Control": "no-store",
                       "Connection": "close"}
            if body is not None:
                headers["Content-Type"] = "application/json"
            connection.request(method, path, body=body, headers=headers)
            with connection.getresponse() as response:
                # Read at most limit+1, including for chunked/unframed bodies.
                if response.length is not None and response.length > MAX_RESPONSE_BYTES:
                    raise _invalid_response()
                data = response.read(MAX_RESPONSE_BYTES + 1)
                if len(data) > MAX_RESPONSE_BYTES:
                    raise _invalid_response()
                if response.length not in (None, 0):
                    raise _transport_failure()
                if not flight.cancelled.is_set():
                    flight.result = (response.status, data)
        except DiscoveryError as error:
            if not flight.cancelled.is_set():
                flight.result = error
        except Exception:
            if not flight.cancelled.is_set():
                flight.result = _transport_failure()
        finally:
            if connection is not None:
                try:
                    connection.close()
                except OSError:
                    pass
            with self._lock:
                flight.socket = None
                self._active = None
                flight.done.set()

    def request(self, method, origin, path, body, *, timeout_ms):
        _timeout(timeout_ms)
        origin = normalize_origin(origin)
        # This transport also supports direct passive same-origin reads.
        if (method not in ("GET", "POST") or not isinstance(path, str)
                or not path.startswith("/") or path.startswith("//")
                or any(not 33 <= ord(char) <= 126 for char in path)
                or "#" in path or "\\" in path):
            raise invalid_request("Invalid registry HTTP request")
        with self._lock:
            if self._closed or self._active is not None:
                raise _transport_failure()
            flight = self._active = _Flight()
            try:
                Thread(target=self._perform, args=(flight, method, origin, path, body, timeout_ms),
                       name="synqaro-registry-http", daemon=True).start()
            except RuntimeError:
                self._active = None
                raise _transport_failure() from None
        if not flight.done.wait(timeout_ms / 1000):
            self._cancel(flight)
            raise _transport_failure()
        if flight.cancelled.is_set() or flight.result is None:
            raise _transport_failure()
        if isinstance(flight.result, DiscoveryError):
            raise flight.result
        return flight.result

    def close(self):
        with self._lock:
            self._closed = True
            flight = self._active
        if flight is not None:
            self._cancel(flight)


def _fields(value, fields):
    if type(value) is not dict or set(value) != set(fields.split()):
        raise _invalid_response()
    return value


def _integer(value, lower, upper):
    if type(value) is not int or not lower <= value <= upper:
        raise _invalid_response()
    return value


def _sorted_names(values, *, device_name=False):
    if type(values) is not list:
        raise _invalid_response()
    names = tuple(validate_identifier(name, device_name=device_name) for name in values)
    if names != tuple(sorted(set(names))):
        raise _invalid_response()
    return names


def _record(value):
    fields = _fields(value, "name category hardware_model groups registered registration")
    declared = DeclaredDevice(fields["name"], fields["category"], fields["hardware_model"],
                              _sorted_names(fields["groups"]))
    registered, registration = fields["registered"], fields["registration"]
    if type(registered) is not bool or registered != (registration is not None):
        raise _invalid_response()
    view = None
    if registered:
        data = _fields(registration, "base_url session_id device_version api_version openapi expires_in_ms")
        advertisement = Advertisement(declared.name, declared.category, declared.hardware_model,
                                      data["device_version"], data["api_version"], data["session_id"],
                                      data["openapi"], data["base_url"])
        remaining = _integer(data["expires_in_ms"], 0, _MAX_DURATION)
        view = RegistrationView(advertisement.base_url, advertisement.session_id,
                                advertisement.device_version, advertisement.api_version,
                                advertisement.openapi, remaining)
    return DeviceRecord(declared.name, declared.category, declared.hardware_model,
                        declared.groups, registered, view)


def _directory(value, key, decoder):
    fields = _fields(value, f"schema_version {key}")
    _integer(fields["schema_version"], 1, 1)
    entries = fields[key]
    if type(entries) is not list or (key == "devices" and len(entries) > MAX_DEVICES):
        raise _invalid_response()
    result = tuple(decoder(entry) for entry in entries)
    names = tuple(entry.name for entry in result)
    if names != tuple(sorted(set(names))):
        raise _invalid_response()
    return result


def _group(value):
    fields = _fields(value, "name members")
    name = validate_identifier(fields["name"])
    members = _sorted_names(fields["members"], device_name=True)
    if not members or len(members) > MAX_DEVICES:
        raise _invalid_response()
    return GroupRecord(name, members)


def _receipt(value, name, session_id, lease_id=None):
    fields = _fields(value, "name session_id lease_id heartbeat_interval_ms lease_duration_ms "
                     "request_timeout_ms retry_max_ms expires_in_ms")
    validate_identifier(fields["name"], device_name=True)
    owner = Owner(fields["session_id"], fields["lease_id"])
    if (fields["name"] != name or owner.session_id != session_id
            or (lease_id is not None and owner.lease_id != lease_id)):
        raise _invalid_response()
    policy = LeasePolicy(fields["heartbeat_interval_ms"], fields["lease_duration_ms"],
                         fields["request_timeout_ms"], fields["retry_max_ms"])
    remaining = _integer(fields["expires_in_ms"], 0, policy.lease_duration_ms)
    return LeaseReceipt(name, owner.session_id, owner.lease_id, policy.heartbeat_interval_ms,
                        policy.lease_duration_ms, policy.request_timeout_ms,
                        policy.retry_max_ms, remaining)


@dataclass(frozen=True, slots=True)
class Resolution:
    """Fresh directory evidence only; clients must verify direct Device identity."""

    record: DeviceRecord
    valid_until: float

    def is_valid(self, clock_value: float) -> bool:
        return self.record.registration is not None and clock_value < self.valid_until


class RegistryClient:
    def __init__(self, base_url: str, *, transport: Transport | None = None,
                 timeout_ms: int = 2000, clock: Callable[[], float] = time.monotonic):
        self._origin = normalize_origin(base_url)
        self.timeout_ms = _timeout(timeout_ms)
        self.clock = clock
        self._transport = transport if transport is not None else HttpTransport()

    def close(self):
        self._transport.close()

    def _call(self, method, path, *, body=None, expected=200, timeout_ms=None):
        budget = self.timeout_ms if timeout_ms is None else _timeout(timeout_ms)
        raw = None if body is None else json.dumps(asdict(body), allow_nan=False).encode("utf-8")
        try:
            response = self._transport.request(method, self._origin, path, raw, timeout_ms=budget)
        except DiscoveryError as error:
            # An injected transport must not propagate arbitrary exception text.
            if error.code == "INVALID_RESPONSE":
                raise _invalid_response() from None
            raise _transport_failure() from None
        except Exception:
            raise _transport_failure() from None
        if (type(response) is not tuple or len(response) != 2 or type(response[0]) is not int
                or type(response[1]) is not bytes or len(response[1]) > MAX_RESPONSE_BYTES):
            raise _invalid_response()
        status, payload = response
        if status == expected == 204:
            if payload:
                raise _invalid_response()
            return None
        try:
            value = decode_json(payload, max_bytes=MAX_RESPONSE_BYTES)
        except RegistryError:
            raise _invalid_response() from None
        if status != expected:
            detail = _fields(_fields(value, "error")["error"], "code message")
            code, message = detail["code"], detail["message"]
            if (type(code) is not str or type(message) is not str or not message
                    or (status, code) not in _REMOTE_ERRORS):
                raise _invalid_response()
            raise RegistryError(code, _REMOTE_ERRORS[status, code], status)
        return value

    def list(self, *, category=None, hardware_model=None, group=None, registered=None):
        filters = {key: validate_identifier(value) for key, value in (
            ("category", category), ("hardware_model", hardware_model), ("group", group))
            if value is not None}
        if registered is not None:
            if type(registered) is not bool:
                raise invalid_request("Invalid registration-state filter")
            filters["registered"] = "true" if registered else "false"
        path = "/devices" + ("?" + urlencode(filters) if filters else "")
        value = self._call("GET", path)
        try:
            records = _directory(value, "devices", _record)
            sessions, endpoints = set(), set()
            for record in records:
                if ((category is not None and record.category != category)
                        or (hardware_model is not None and record.hardware_model != hardware_model)
                        or (group is not None and group not in record.groups)
                        or (registered is not None and record.registered != registered)):
                    raise _invalid_response()
                if record.registration is not None:
                    registration = record.registration
                    if registration.session_id in sessions or registration.base_url in endpoints:
                        raise _invalid_response()
                    sessions.add(registration.session_id)
                    endpoints.add(registration.base_url)
            return records
        except RegistryError:
            raise _invalid_response() from None

    def get(self, name):
        validate_identifier(name, device_name=True)
        value = self._call("GET", f"/devices/{name}")
        try:
            record = _record(value)
        except RegistryError:
            raise _invalid_response() from None
        if record.name != name:
            raise DiscoveryError("IDENTITY_MISMATCH", "Registry returned a different Device name")
        return record

    def groups(self):
        value = self._call("GET", "/groups")
        try:
            return _directory(value, "groups", _group)
        except RegistryError:
            raise _invalid_response() from None

    def resolve(self, name, *, api_version="1"):
        _version(api_version)
        start = self.clock()
        record = self.get(name)
        registration = record.registration
        if registration is None:
            raise DiscoveryError("UNREGISTERED_DEVICE", "Device has no live registration")
        result = Resolution(record, start + registration.expires_in_ms / 1000)
        if not result.is_valid(self.clock()):
            raise DiscoveryError("EXPIRED_REGISTRATION", "Registration validity has elapsed")
        if registration.api_version != api_version:
            raise DiscoveryError("INCOMPATIBLE_API", "Device API version is not supported")
        return result

    def register(self, advertisement, *, timeout_ms=None):
        if not isinstance(advertisement, Advertisement):
            raise invalid_request("Invalid Device advertisement")
        value = self._call("POST", "/registrations", body=advertisement, timeout_ms=timeout_ms)
        try:
            return _receipt(value, advertisement.name, advertisement.session_id)
        except RegistryError:
            raise _invalid_response() from None

    def renew(self, name, owner, *, timeout_ms=None):
        validate_identifier(name, device_name=True)
        if not isinstance(owner, Owner):
            raise invalid_request("Invalid registration owner")
        value = self._call("POST", f"/registrations/{name}/renew", body=owner, timeout_ms=timeout_ms)
        try:
            return _receipt(value, name, owner.session_id, owner.lease_id)
        except RegistryError:
            raise _invalid_response() from None

    def release(self, name, owner, *, timeout_ms=None):
        validate_identifier(name, device_name=True)
        if not isinstance(owner, Owner):
            raise invalid_request("Invalid registration owner")
        self._call("POST", f"/registrations/{name}/release", body=owner, expected=204,
                   timeout_ms=timeout_ms)
