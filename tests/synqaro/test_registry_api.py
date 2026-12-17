"""Exercise the actual HTTP registry contract and its strict input boundary."""

import json

from fastapi.testclient import TestClient
import pytest

from synqaro.registry.api import create_app
from synqaro.registry.inventory import parse_inventory
from synqaro.registry.leases import Registry

SESSION = "811a8295-ad76-40e5-9d66-553867304ec0"
OTHER_SESSION = "5c063445-69c6-438b-9ccb-18a99c9814a4"
PATHS = {"/devices", "/devices/{name}", "/groups", "/registrations",
         "/registrations/{name}/renew", "/registrations/{name}/release"}


def inventory_bytes():
    return json.dumps({"schema_version": 1, "devices": [
        {"name": "receiver-2", "category": "receiver", "hardware_model": "fictitious_receiver",
         "groups": ["cryogenic"]},
        {"name": "receiver-inactive", "category": "receiver", "hardware_model": "fictitious_receiver",
         "groups": ["l-band"]},
        {"name": "backend-1", "category": "backend", "hardware_model": "fictitious_backend",
         "groups": ["l-band"]},
        {"name": "receiver-1", "category": "receiver", "hardware_model": "fictitious_receiver",
         "groups": ["l-band", "cryogenic"]},
    ]}).encode()


def advertisement(**changes):
    return {"name": "receiver-1", "category": "receiver", "hardware_model": "fictitious_receiver",
            "device_version": "0.1.0", "api_version": "1", "session_id": SESSION,
            "openapi": "/openapi.json", "base_url": "http://device-one:8081"} | changes


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def service():
    clock = Clock()
    registry = Registry(parse_inventory(inventory_bytes()), clock=clock)
    with TestClient(create_app(registry), follow_redirects=False) as http:
        yield http, clock


def error(response, status, code):
    assert response.status_code == status, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    assert "secret-value" not in response.text
    return body


def acquire(http, **changes):
    response = http.post("/registrations", json=advertisement(**changes))
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json()


def ownership(receipt):
    return {"session_id": receipt["session_id"], "lease_id": receipt["lease_id"]}


def test_inventory_directory_types_sorting_and_inactive_members(service):
    http, _ = service
    listing = http.get("/devices")
    assert listing.status_code == 200
    assert listing.headers["cache-control"] == "no-store"
    assert set(listing.json()) == {"schema_version", "devices"}
    assert listing.json()["schema_version"] == 1
    records = listing.json()["devices"]
    assert [item["name"] for item in records] == [
        "backend-1", "receiver-1", "receiver-2", "receiver-inactive"]
    assert all(item["registered"] is False and item["registration"] is None for item in records)
    one = http.get("/devices/receiver-1")
    assert one.status_code == 200
    assert one.json() == {"name": "receiver-1", "category": "receiver",
                          "hardware_model": "fictitious_receiver",
                          "groups": ["cryogenic", "l-band"], "registered": False,
                          "registration": None}
    assert one.headers["cache-control"] == "no-store"
    groups = http.get("/groups")
    assert groups.headers["cache-control"] == "no-store"
    assert groups.json() == {"schema_version": 1, "groups": [
        {"name": "cryogenic", "members": ["receiver-1", "receiver-2"]},
        {"name": "l-band", "members": ["backend-1", "receiver-1", "receiver-inactive"]}]}
    error(http.get("/devices/absent"), 404, "UNKNOWN_DEVICE")


def test_register_renew_release_and_fresh_discovery(service):
    http, clock = service
    first = acquire(http, base_url="HTTP://Device-One:8081/")
    assert first == {"name": "receiver-1", "session_id": SESSION, "lease_id": first["lease_id"],
                     "heartbeat_interval_ms": 5000, "lease_duration_ms": 15000,
                     "request_timeout_ms": 2000, "retry_max_ms": 5000, "expires_in_ms": 15000}
    clock.now = 5.0
    assert acquire(http)["lease_id"] == first["lease_id"]
    active = http.get("/devices/receiver-1").json()
    assert active == {"name": "receiver-1", "category": "receiver",
                      "hardware_model": "fictitious_receiver", "groups": ["cryogenic", "l-band"],
                      "registered": True, "registration": {
                          "base_url": "http://device-one:8081", "session_id": SESSION,
                          "device_version": "0.1.0", "api_version": "1",
                          "openapi": "/openapi.json", "expires_in_ms": 15000}}
    assert first["lease_id"] not in json.dumps(http.get("/devices").json())
    clock.now = 19.0
    renewed = http.post("/registrations/receiver-1/renew", json=ownership(first))
    assert renewed.status_code == 200
    assert renewed.json() == first
    assert renewed.headers["cache-control"] == "no-store"
    released = http.post("/registrations/receiver-1/release", json=ownership(first))
    assert released.status_code == 204 and released.content == b""
    assert released.headers["cache-control"] == "no-store"
    assert http.get("/devices/receiver-1").json()["registration"] is None


def test_filters_and_expiry_are_live_without_endpoint_probes(service):
    http, clock = service
    # An unreachable DNS name is still admissible: the service is a directory.
    acquire(http, base_url="http://nonexistent-registry-test.invalid:8081")
    result = http.get("/devices", params={"category": "receiver", "group": "l-band",
                                        "hardware_model": "fictitious_receiver", "registered": "true"})
    assert [item["name"] for item in result.json()["devices"]] == ["receiver-1"]
    inactive = http.get("/devices", params={"group": "cryogenic", "registered": "false"})
    assert [item["name"] for item in inactive.json()["devices"]] == ["receiver-2"]
    assert http.get("/devices?group=not-present").json() == {"schema_version": 1, "devices": []}
    clock.now = 15.0
    assert http.get("/devices?registered=true").json()["devices"] == []
    assert http.get("/devices/receiver-1").json()["registration"] is None


def test_domain_conflicts_and_stale_owners_are_structured(service):
    http, clock = service
    first = acquire(http)
    for changes, status, code in [
        ({"name": "absent"}, 404, "UNKNOWN_DEVICE"),
        ({"category": "wrong"}, 409, "IDENTITY_MISMATCH"),
        ({"hardware_model": "wrong"}, 409, "IDENTITY_MISMATCH"),
        ({"session_id": OTHER_SESSION}, 409, "REGISTRATION_CONFLICT"),
        ({"name": "receiver-2", "session_id": OTHER_SESSION}, 409, "ENDPOINT_CONFLICT"),
        ({"name": "receiver-2", "base_url": "http://other:8081"}, 409, "SESSION_CONFLICT"),
    ]:
        error(http.post("/registrations", json=advertisement(**changes)), status, code)
    for action in ("renew", "release"):
        error(http.post(f"/registrations/receiver-1/{action}",
                        json={"session_id": OTHER_SESSION, "lease_id": first["lease_id"]}),
              409, "LEASE_CONFLICT")
    clock.now = 15.0
    error(http.post("/registrations/receiver-1/renew", json=ownership(first)), 404, "LEASE_NOT_FOUND")
    second = acquire(http)
    assert second["lease_id"] != first["lease_id"]
    error(http.post("/registrations/receiver-1/release", json=ownership(first)), 409, "LEASE_CONFLICT")
    assert http.get("/devices/receiver-1").json()["registered"] is True


@pytest.mark.parametrize("query", [
    "registered=True", "registered=1", "registered=yes", "registered=",
    "registered=true&registered=false", "group=x&group=x", "category=Receiver",
    "hardware_model=", "group=a.b", "unknown=secret-value",
    "category=receiver&%63ategory=receiver", "group=%FF",
])
def test_bad_or_duplicate_filters(query, service):
    http, _ = service
    error(http.get("/devices?" + query), 422, "INVALID_REQUEST")


@pytest.mark.parametrize("path", ["/groups?x=secret-value", "/devices/receiver-1?registered=true",
                                 "/devices/all", "/devices/bad.name"])
def test_invalid_name_and_unexpected_queries(path, service):
    http, _ = service
    error(http.get(path), 422, "INVALID_REQUEST")


@pytest.mark.parametrize("changes", [
    {"groups": ["l-band"]}, {"secret-value": 1}, {"name": 1}, {"category": True},
    {"api_version": 1}, {"device_version": "v" * 65}, {"name": "all"},
    {"session_id": "secret-value"}, {"openapi": "//other/x"},
    {"base_url": "http://secret-value:pass@host:80"}, {"base_url": "http://*:8081"},
])
def test_strict_advertisement_fields(changes, service):
    http, _ = service
    error(http.post("/registrations", json=advertisement(**changes)), 422, "INVALID_REQUEST")
    assert http.get("/devices?registered=true").json()["devices"] == []


@pytest.mark.parametrize("action", ["renew", "release"])
def test_owner_is_strict_and_remains_unchanged(action, service):
    http, _ = service
    first = acquire(http)
    path = f"/registrations/receiver-1/{action}"
    for bad in [{}, {"session_id": True, "lease_id": first["lease_id"]},
                ownership(first) | {"extra": "secret-value"},
                ownership(first) | {"lease_id": "secret-value"}]:
        error(http.post(path, json=bad), 422, "INVALID_REQUEST")
    assert http.get("/devices/receiver-1").json()["registered"] is True


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b"null", b'{"x":NaN}',
                                    b'{"x":1e999}', b'{"x":"\xff"}',
                                    b'{"x":{"dup":1,"dup":2}}'])
def test_malformed_json(raw, service):
    http, _ = service
    error(http.post("/registrations", content=raw, headers={"Content-Type": "application/json"}),
          422, "INVALID_REQUEST")


def test_duplicate_complete_advertisement_and_owner_are_rejected(service):
    http, _ = service
    duplicate = json.dumps(advertisement()).removesuffix("}") + ', "name":"receiver-1"}'
    error(http.post("/registrations", content=duplicate,
                    headers={"Content-Type": "application/json"}), 422, "INVALID_REQUEST")
    first = acquire(http)
    duplicate = json.dumps(ownership(first)).removesuffix("}") + f', "lease_id":"{first["lease_id"]}"}}'
    error(http.post("/registrations/receiver-1/release", content=duplicate,
                    headers={"Content-Type": "application/json"}), 422, "INVALID_REQUEST")
    assert http.get("/devices/receiver-1").json()["registered"]


def test_body_limits_use_received_bytes_not_only_content_length(service):
    http, _ = service
    raw = json.dumps(advertisement()).encode()
    exact = raw + b" " * (16384 - len(raw))
    assert http.post("/registrations", content=exact,
                     headers={"Content-Type": "application/json"}).status_code == 200
    for body, headers in [
        (exact + b" ", {"Content-Type": "application/json"}),
        (iter([raw, b" " * 16384]), {"Content-Type": "application/json"}),
        (iter([raw, b" " * 16384]), {"Content-Type": "application/json", "Content-Length": "1"}),
    ]:
        error(http.post("/registrations", content=body, headers=headers), 422, "INVALID_REQUEST")


def test_post_media_type_and_query_are_strict(service):
    http, _ = service
    valid = json.dumps(advertisement()).encode()
    error(http.post("/registrations", content=valid, headers={"Content-Type": "text/plain"}),
          422, "INVALID_REQUEST")
    error(http.post("/registrations?x=secret-value", json=advertisement()), 422, "INVALID_REQUEST")
    assert http.get("/devices?registered=true").json()["devices"] == []


def test_no_slash_redirect_or_hidden_command_endpoints(service):
    http, _ = service
    for path in ("/devices/", "/devices/receiver-1/", "/groups/", "/health", "/operations"):
        response = http.get(path)
        assert response.status_code == 404
        assert response.headers["cache-control"] == "no-store"
        assert "location" not in response.headers
    assert http.post("/registrations/", json=advertisement()).status_code == 404
    assert http.post("/devices", json={}).status_code == 405
    schema = http.get("/openapi.json").json()
    assert set(schema["paths"]) == PATHS
    assert set(schema["paths"]["/registrations"]) == {"post"}
    assert set(schema["paths"]["/devices"]) == {"get"}
    assert set(schema["paths"]["/groups"]) == {"get"}
    assert set(schema["paths"]["/devices/{name}"]) == {"get"}
    assert set(schema["paths"]["/registrations/{name}/renew"]) == {"post"}
    assert set(schema["paths"]["/registrations/{name}/release"]) == {"post"}


def test_openapi_describes_requests_responses_and_errors(service):
    http, _ = service
    schema = http.get("/openapi.json").json()
    models = schema["components"]["schemas"]

    def dereference(model):
        return models[model["$ref"].rsplit("/", 1)[-1]] if "$ref" in model else model

    post = schema["paths"]["/registrations"]["post"]
    request = dereference(post["requestBody"]["content"]["application/json"]["schema"])
    assert post["requestBody"]["required"] is True
    assert set(request["required"]) == set(advertisement())
    assert request["additionalProperties"] is False
    assert request["properties"]["base_url"]["maxLength"] == 512
    assert request["properties"]["api_version"]["maxLength"] == 64
    receipt = dereference(post["responses"]["200"]["content"]["application/json"]["schema"])
    assert set(receipt["required"]) == {
        "name", "session_id", "lease_id", "heartbeat_interval_ms", "lease_duration_ms",
        "request_timeout_ms", "retry_max_ms", "expires_in_ms"}
    assert receipt["properties"]["expires_in_ms"]["type"] == "integer"
    for status in ("404", "409", "422"):
        response = dereference(post["responses"][status]["content"]["application/json"]["schema"])
        assert set(response["required"]) == {"error"}
    listing = schema["paths"]["/devices"]["get"]
    assert {parameter["name"] for parameter in listing["parameters"]} == {
        "category", "hardware_model", "group", "registered"}
    assert "content" not in schema["paths"]["/registrations/{name}/release"]["post"]["responses"]["204"]


def test_unexpected_failure_has_sanitized_uncacheable_response(monkeypatch):
    registry = Registry(parse_inventory(inventory_bytes()))

    def fail(**kwargs):
        raise RuntimeError("secret-value")

    monkeypatch.setattr(registry, "list", fail)
    with TestClient(create_app(registry), raise_server_exceptions=False) as http:
        error(http.get("/devices"), 500, "INTERNAL_ERROR")
