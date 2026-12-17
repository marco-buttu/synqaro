"""Verify registry ownership, expiry, selection, and process-session isolation."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import json
from threading import Barrier
from uuid import UUID

import pytest

from synqaro.registry.errors import RegistryError
from synqaro.registry.inventory import parse_inventory
from synqaro.registry.leases import Advertisement, LeasePolicy, Owner, Registry


SESSION_1 = "811a8295-ad76-40e5-9d66-553867304ec0"
SESSION_2 = "5c063445-69c6-438b-9ccb-18a99c9814a4"
SESSION_3 = "c052271b-82ed-4dd9-9a2c-50451972d407"


class Clock:
    def __init__(self):
        self.now = 0.0
        self.reads = 0

    def __call__(self):
        self.reads += 1
        return self.now


def make_inventory():
    return parse_inventory(json.dumps({
        "schema_version": 1,
        "devices": [
            {"name": "receiver-2", "category": "receiver", "hardware_model": "fictitious_receiver",
             "groups": ["cryogenic"]},
            {"name": "receiver-inactive", "category": "receiver", "hardware_model": "fictitious_receiver",
             "groups": ["l-band"]},
            {"name": "backend-1", "category": "backend", "hardware_model": "fictitious_backend",
             "groups": ["l-band"]},
            {"name": "receiver-1", "category": "receiver", "hardware_model": "fictitious_receiver",
             "groups": ["l-band", "cryogenic"]},
        ],
    }).encode())


def advertisement(**fields):
    data = {"name": "receiver-1", "category": "receiver", "hardware_model": "fictitious_receiver",
            "device_version": "0.1.0", "api_version": "1", "session_id": SESSION_1,
            "openapi": "/openapi.json", "base_url": "http://device-one:8081"}
    return Advertisement(**(data | fields))


@pytest.fixture
def directory():
    clock = Clock()
    return Registry(make_inventory(), clock=clock), clock


def owner(receipt):
    return Owner(receipt.session_id, receipt.lease_id)


def rejected(code, status, fn, *args, **kwargs):
    with pytest.raises(RegistryError) as error:
        fn(*args, **kwargs)
    assert (error.value.code, error.value.status) == (code, status)
    return error.value


def test_configured_members_are_visible_without_any_registration(directory):
    registry, _ = directory
    assert [r.name for r in registry.list()] == [
        "backend-1", "receiver-1", "receiver-2", "receiver-inactive"]
    assert all(not r.registered and r.registration is None for r in registry.list())
    assert [(g.name, g.members) for g in registry.groups()] == [
        ("cryogenic", ("receiver-1", "receiver-2")),
        ("l-band", ("backend-1", "receiver-1", "receiver-inactive")),
    ]


def test_discovery_filters_combine_by_and_and_groups_match_exactly(directory):
    registry, _ = directory
    registry.register(advertisement())
    assert [r.name for r in registry.list(category="receiver", group="l-band",
        hardware_model="fictitious_receiver", registered=True)] == ["receiver-1"]
    assert [r.name for r in registry.list(category="receiver", group="l-band",
        registered=False)] == ["receiver-inactive"]
    assert registry.list(group="l") == ()
    assert registry.list(category="backend", registered=True) == ()


def test_exact_active_advertisement_retry_renews_same_token(directory):
    registry, clock = directory
    first = registry.register(advertisement(base_url="HTTP://Device-One:8081/"))
    assert (first.name, first.session_id, first.heartbeat_interval_ms, first.lease_duration_ms,
            first.request_timeout_ms, first.retry_max_ms, first.expires_in_ms) == (
                "receiver-1", SESSION_1, 5000, 15000, 2000, 5000, 15000)
    assert str(UUID(first.lease_id)) == first.lease_id
    assert first.lease_id != SESSION_1
    clock.now = 5.0
    again = registry.register(advertisement())
    assert again.lease_id == first.lease_id
    record = registry.get("receiver-1")
    assert asdict(record) == {
        "name": "receiver-1", "category": "receiver", "hardware_model": "fictitious_receiver",
        "groups": ("cryogenic", "l-band"), "registered": True,
        "registration": {"base_url": "http://device-one:8081", "session_id": SESSION_1,
                         "device_version": "0.1.0", "api_version": "1", "openapi": "/openapi.json",
                         "expires_in_ms": 15000},
    }
    assert first.lease_id not in repr(record)
    assert first.lease_id not in repr(first)
    assert first.lease_id not in repr(owner(first))


def test_unknown_and_mismatched_identities_cannot_register(directory):
    registry, _ = directory
    rejected("UNKNOWN_DEVICE", 404, registry.get, "absent")
    rejected("UNKNOWN_DEVICE", 404, registry.register, advertisement(name="absent"))
    rejected("IDENTITY_MISMATCH", 409, registry.register, advertisement(category="backend"))
    rejected("IDENTITY_MISMATCH", 409, registry.register, advertisement(hardware_model="wrong"))
    assert not registry.list(registered=True)


@pytest.mark.parametrize("changed", [
    {"session_id": SESSION_2}, {"base_url": "http://other:8081"},
    {"api_version": "2"}, {"device_version": "0.2.0"}, {"openapi": "/other.json"},
])
def test_different_live_advertisement_does_not_replace_or_extend(directory, changed):
    registry, clock = directory
    first = registry.register(advertisement())
    clock.now = 5.0
    rejected("REGISTRATION_CONFLICT", 409, registry.register, advertisement(**changed))
    assert registry.get("receiver-1").registration.expires_in_ms == 10000
    assert registry.renew("receiver-1", owner(first)).lease_id == first.lease_id


def test_normalized_origin_cannot_be_shared(directory):
    registry, _ = directory
    first = registry.register(advertisement(base_url="http://[2001:db8::1]:8081"))
    second = advertisement(name="receiver-2", session_id=SESSION_2,
                           base_url="HTTP://[2001:0DB8:0:0::1]:08081/")
    rejected("ENDPOINT_CONFLICT", 409, registry.register, second)
    registry.release("receiver-1", owner(first))
    assert registry.register(second).session_id == SESSION_2


def test_session_cannot_be_shared_by_different_names(directory):
    registry, _ = directory
    registry.register(advertisement())
    rejected("SESSION_CONFLICT", 409, registry.register,
             advertisement(name="receiver-2", base_url="http://other:8081"))


def test_expiry_at_exact_deadline(directory):
    registry, clock = directory
    receipt = registry.register(advertisement())
    clock.now = 14.9995
    record = registry.get("receiver-1")
    assert record.registered and record.registration.expires_in_ms == 0
    clock.now = 15.0
    assert registry.get("receiver-1").registration is None
    assert registry.list(registered=True) == ()
    rejected("LEASE_NOT_FOUND", 404, registry.renew, "receiver-1", owner(receipt))
    rejected("LEASE_NOT_FOUND", 404, registry.release, "receiver-1", owner(receipt))
    replacement = registry.register(advertisement())
    assert replacement.lease_id != receipt.lease_id
    rejected("LEASE_CONFLICT", 409, registry.release, "receiver-1", owner(receipt))
    assert registry.get("receiver-1").registered


def test_expiry_releases_endpoint_and_session_on_admission(directory):
    registry, clock = directory
    registry.register(advertisement())
    clock.now = 16.0
    accepted = registry.register(advertisement(name="receiver-2"))
    assert accepted.name == "receiver-2"
    assert registry.get("receiver-1").registration is None


def test_renew_and_release_are_fenced_and_do_not_change_description(directory):
    registry, clock = directory
    first = registry.register(advertisement())
    clock.now = 14.0
    rejected("LEASE_CONFLICT", 409, registry.renew, "receiver-1",
             Owner(SESSION_2, first.lease_id))
    rejected("LEASE_CONFLICT", 409, registry.release, "receiver-1",
             Owner(SESSION_1, SESSION_3))
    assert registry.get("receiver-1").registration.expires_in_ms == 1000
    renewed = registry.renew("receiver-1", owner(first))
    assert renewed.lease_id == first.lease_id
    assert renewed.expires_in_ms == 15000
    clock.now = 15.0
    assert registry.get("receiver-1").registration.base_url == "http://device-one:8081"
    registry.release("receiver-1", owner(renewed))
    assert not registry.get("receiver-1").registered
    new = registry.register(advertisement(session_id=SESSION_2, base_url="http://moved:8081"))
    assert new.lease_id != first.lease_id
    rejected("LEASE_CONFLICT", 409, registry.renew, "receiver-1", owner(first))
    assert registry.get("receiver-1").registration.base_url == "http://moved:8081"


def test_stale_lease_cannot_mutate_after_restart(directory):
    old, clock = directory
    first = old.register(advertisement())
    new = Registry(make_inventory(), clock=clock)
    assert not new.get("receiver-1").registered
    rejected("LEASE_NOT_FOUND", 404, new.renew, "receiver-1", owner(first))
    recovered = new.register(advertisement())
    assert recovered.session_id == first.session_id and recovered.lease_id != first.lease_id
    rejected("LEASE_CONFLICT", 409, new.renew, "receiver-1", owner(first))
    rejected("LEASE_CONFLICT", 409, new.release, "receiver-1", owner(first))
    assert new.get("receiver-1").registered


@pytest.mark.parametrize("case", ["name", "endpoint", "session"])
def test_concurrent_registration_has_one_owner(directory, case):
    registry, _ = directory
    first = advertisement()
    other = {
        "name": advertisement(session_id=SESSION_2, base_url="http://other:8081"),
        "endpoint": advertisement(name="receiver-2", session_id=SESSION_2),
        "session": advertisement(name="receiver-2", base_url="http://other:8081"),
    }[case]
    barrier = Barrier(2)
    def attempt(item):
        barrier.wait(timeout=3)
        try:
            return registry.register(item)
        except RegistryError as error:
            return error.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, (first, other)))
    codes = {"name": "REGISTRATION_CONFLICT", "endpoint": "ENDPOINT_CONFLICT",
             "session": "SESSION_CONFLICT"}
    assert results.count(codes[case]) == 1
    assert len(registry.list(registered=True)) == 1


def test_each_operation_uses_one_monotonic_read(directory):
    registry, clock = directory
    start = clock.reads
    receipt = registry.register(advertisement())
    assert clock.reads == start + 1
    registry.list()
    assert clock.reads == start + 2
    registry.groups()
    assert clock.reads == start + 3
    registry.get("receiver-1")
    assert clock.reads == start + 4
    registry.renew("receiver-1", owner(receipt))
    assert clock.reads == start + 5
    registry.release("receiver-1", owner(receipt))
    assert clock.reads == start + 6


@pytest.mark.parametrize("fields", [
    {"heartbeat_interval_ms": True}, {"lease_duration_ms": 0},
    {"request_timeout_ms": 5000}, {"heartbeat_interval_ms": 15000},
    {"retry_max_ms": 1000}, {"lease_duration_ms": 300001},
    {"lease_duration_ms": 15000.0},
])
def test_invalid_timing_policies(fields):
    rejected("INVALID_REQUEST", 422, LeasePolicy, **fields)


def test_custom_lease_policy_and_conservative_remaining_time():
    clock = Clock()
    policy = LeasePolicy(heartbeat_interval_ms=100, lease_duration_ms=250,
                         request_timeout_ms=50, retry_max_ms=100)
    registry = Registry(make_inventory(), policy, clock=clock)
    receipt = registry.register(advertisement())
    assert receipt.expires_in_ms == 250 and receipt.heartbeat_interval_ms == 100
    clock.now = 0.1015
    assert registry.get("receiver-1").registration.expires_in_ms == 148
    clock.now = 0.25
    assert registry.get("receiver-1").registration is None


@pytest.mark.parametrize("fields", [
    {"session_id": "secret-value"}, {"session_id": 1}, {"name": "all"},
    {"device_version": "a" * 65}, {"api_version": True}, {"api_version": "a b"},
    {"device_version": "a\n"}, {"openapi": "//host/x"}, {"base_url": "http://*:80"},
])
def test_invalid_advertisements(fields):
    error = rejected("INVALID_REQUEST", 422, advertisement, **fields)
    assert "secret-value" not in str(error)


def test_pure_mutation_and_filter_arguments_are_validated(directory):
    registry, _ = directory
    rejected("INVALID_REQUEST", 422, registry.register, {})
    rejected("INVALID_REQUEST", 422, registry.get, "all")
    rejected("INVALID_REQUEST", 422, registry.list, registered=1)
    rejected("INVALID_REQUEST", 422, registry.list, group="")
    rejected("INVALID_REQUEST", 422, registry.renew, "receiver-1", {})
    rejected("INVALID_REQUEST", 422, registry.release, "receiver-1", {})
    rejected("INVALID_REQUEST", 422, Owner, SESSION_1, "not-a-uuid")
    rejected("UNKNOWN_DEVICE", 404, registry.renew, "absent", Owner(SESSION_1, SESSION_2))
