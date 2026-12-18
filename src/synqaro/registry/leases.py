"""In-memory Device lease ownership, with no network or hardware dependency."""

from collections.abc import Callable
from dataclasses import dataclass, field
import math
import re
from threading import Lock
import time
from uuid import UUID, uuid4

from .address import normalize_origin, validate_openapi_path
from .errors import RegistryError, invalid_request
from .inventory import DeclaredDevice, Inventory, validate_identifier


_UUID_TEXT = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.ASCII | re.IGNORECASE,
)
_VERSION = re.compile(r"[!-~]{1,64}", re.ASCII)


def _uuid(value: str) -> str:
    if not isinstance(value, str) or not _UUID_TEXT.fullmatch(value):
        raise invalid_request("Invalid session or lease identifier")
    return str(UUID(value))


def _version(value: str) -> str:
    if not isinstance(value, str) or not _VERSION.fullmatch(value):
        raise invalid_request("Invalid Device or API version")
    return value


@dataclass(frozen=True, slots=True)
class Advertisement:
    name: str
    category: str
    hardware_model: str
    device_version: str
    api_version: str
    session_id: str
    openapi: str
    base_url: str = field(repr=False)

    def __post_init__(self):
        validate_identifier(self.name, device_name=True)
        validate_identifier(self.category)
        validate_identifier(self.hardware_model)
        _version(self.device_version)
        _version(self.api_version)
        object.__setattr__(self, "session_id", _uuid(self.session_id))
        object.__setattr__(self, "openapi", validate_openapi_path(self.openapi))
        object.__setattr__(self, "base_url", normalize_origin(self.base_url))


@dataclass(frozen=True, slots=True)
class Owner:
    session_id: str
    lease_id: str = field(repr=False)

    def __post_init__(self):
        object.__setattr__(self, "session_id", _uuid(self.session_id))
        object.__setattr__(self, "lease_id", _uuid(self.lease_id))


@dataclass(frozen=True, slots=True)
class LeasePolicy:
    heartbeat_interval_ms: int = 5000
    lease_duration_ms: int = 15000
    request_timeout_ms: int = 2000
    retry_max_ms: int = 5000

    def __post_init__(self):
        durations = (self.heartbeat_interval_ms, self.lease_duration_ms,
                     self.request_timeout_ms, self.retry_max_ms)
        if (any(type(value) is not int or not 1 <= value <= 300000
                for value in durations)
                or not self.request_timeout_ms < self.heartbeat_interval_ms < self.lease_duration_ms
                or self.retry_max_ms < self.request_timeout_ms):
            raise invalid_request("Invalid registry lease timing policy")


@dataclass(frozen=True, slots=True)
class LeaseReceipt:
    name: str
    session_id: str
    lease_id: str = field(repr=False)
    heartbeat_interval_ms: int
    lease_duration_ms: int
    request_timeout_ms: int
    retry_max_ms: int
    expires_in_ms: int


@dataclass(frozen=True, slots=True)
class RegistrationView:
    base_url: str = field(repr=False)
    session_id: str
    device_version: str
    api_version: str
    openapi: str
    expires_in_ms: int


@dataclass(frozen=True, slots=True)
class DeviceRecord:
    name: str
    category: str
    hardware_model: str
    groups: tuple[str, ...]
    registered: bool
    registration: RegistrationView | None


@dataclass(frozen=True, slots=True)
class GroupRecord:
    name: str
    members: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Lease:
    advertisement: Advertisement
    lease_id: str = field(repr=False)
    deadline: float


class Registry:
    """A single-process directory. Every operation has one locked clock instant."""

    def __init__(self, inventory: Inventory, policy: LeasePolicy = LeasePolicy(),
                 *, clock: Callable[[], float] = time.monotonic):
        if not isinstance(inventory, Inventory) or not isinstance(policy, LeasePolicy):
            raise invalid_request("Invalid registry inventory or timing policy")
        self._inventory = inventory
        self._policy = policy
        self._clock = clock
        self._lock = Lock()
        self._leases: dict[str, _Lease] = {}
        # Groups are derived from the immutable declaration, not registrations.
        memberships: dict[str, list[str]] = {}
        for device in inventory.values():
            for group in device.groups:
                memberships.setdefault(group, []).append(device.name)
        self._groups = tuple(GroupRecord(group, tuple(memberships[group]))
                             for group in sorted(memberships))

    def _expire(self) -> float:
        """Called only under the directory lock at the operation boundary."""
        now = self._clock()
        for name in tuple(self._leases):
            if now >= self._leases[name].deadline:
                del self._leases[name]
        return now

    def _declared(self, name: str) -> DeclaredDevice:
        validate_identifier(name, device_name=True)
        try:
            return self._inventory[name]
        except KeyError:
            raise RegistryError("UNKNOWN_DEVICE", "Device is not declared", 404) from None

    def _renew(self, advertisement: Advertisement, lease_id: str, now: float) -> LeaseReceipt:
        policy = self._policy
        self._leases[advertisement.name] = _Lease(
            advertisement, lease_id, now + policy.lease_duration_ms / 1000)
        return LeaseReceipt(advertisement.name, advertisement.session_id, lease_id,
                            policy.heartbeat_interval_ms, policy.lease_duration_ms,
                            policy.request_timeout_ms, policy.retry_max_ms,
                            policy.lease_duration_ms)

    def register(self, advertisement: Advertisement) -> LeaseReceipt:
        with self._lock:
            now = self._expire()
            if not isinstance(advertisement, Advertisement):
                raise invalid_request("Invalid Device advertisement")
            declared = self._declared(advertisement.name)
            if (advertisement.category, advertisement.hardware_model) != (
                    declared.category, declared.hardware_model):
                raise RegistryError("IDENTITY_MISMATCH",
                                    "Device category or model does not match inventory", 409)
            current = self._leases.get(advertisement.name)
            if current is not None:
                if current.advertisement == advertisement:
                    return self._renew(advertisement, current.lease_id, now)
                raise RegistryError("REGISTRATION_CONFLICT",
                                    "Device name has a different live registration", 409)
            for lease in self._leases.values():
                if lease.advertisement.base_url == advertisement.base_url:
                    raise RegistryError("ENDPOINT_CONFLICT",
                                        "Public endpoint is already registered", 409)
                if lease.advertisement.session_id == advertisement.session_id:
                    raise RegistryError("SESSION_CONFLICT",
                                        "Process session is already registered", 409)
            lease_id = str(uuid4())
            return self._renew(advertisement, lease_id, now)

    def _owned(self, name: str, owner: Owner) -> _Lease:
        self._declared(name)
        if not isinstance(owner, Owner):
            raise invalid_request("Invalid registration owner")
        current = self._leases.get(name)
        if current is None:
            raise RegistryError("LEASE_NOT_FOUND", "No live lease for Device", 404)
        if (current.advertisement.session_id != owner.session_id
                or current.lease_id != owner.lease_id):
            raise RegistryError("LEASE_CONFLICT", "Lease owner does not match", 409)
        return current

    def renew(self, name: str, owner: Owner) -> LeaseReceipt:
        with self._lock:
            now = self._expire()
            current = self._owned(name, owner)
            return self._renew(current.advertisement, current.lease_id, now)

    def release(self, name: str, owner: Owner) -> None:
        with self._lock:
            self._expire()
            self._owned(name, owner)
            del self._leases[name]

    def _record(self, declared: DeclaredDevice, now: float) -> DeviceRecord:
        lease = self._leases.get(declared.name)
        registration = None
        if lease is not None:
            a = lease.advertisement
            remaining_ms = min(self._policy.lease_duration_ms,
                               max(0, math.floor((lease.deadline - now) * 1000)))
            registration = RegistrationView(a.base_url, a.session_id, a.device_version,
                                            a.api_version, a.openapi, remaining_ms)
        return DeviceRecord(declared.name, declared.category, declared.hardware_model,
                            declared.groups, registration is not None, registration)

    def get(self, name: str) -> DeviceRecord:
        with self._lock:
            now = self._expire()
            return self._record(self._declared(name), now)

    def list(self, *, category: str | None = None, hardware_model: str | None = None,
             group: str | None = None, registered: bool | None = None) -> tuple[DeviceRecord, ...]:
        with self._lock:
            now = self._expire()
            for value in (category, hardware_model, group):
                if value is not None:
                    validate_identifier(value)
            if registered is not None and type(registered) is not bool:
                raise invalid_request("Invalid registration-state filter")
            return tuple(self._record(device, now) for device in self._inventory.values()
                         if (category is None or device.category == category)
                         and (hardware_model is None or device.hardware_model == hardware_model)
                         and (group is None or group in device.groups)
                         and (registered is None or (device.name in self._leases) == registered))

    def groups(self) -> tuple[GroupRecord, ...]:
        with self._lock:
            self._expire()
            return self._groups
