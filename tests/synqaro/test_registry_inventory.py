"""Verify declared Device identities, grouping, and endpoint validation."""
from dataclasses import FrozenInstanceError
import json

import pytest

from synqaro.registry.address import (
    normalize_origin, validate_advertisement_port, validate_openapi_path,
)
from synqaro.registry.errors import RegistryError
from synqaro.registry.inventory import DeclaredDevice, Inventory, load_inventory, parse_inventory


def invalid(call, *args):
    with pytest.raises(RegistryError) as error:
        call(*args)
    assert (error.value.code, error.value.status) == ("INVALID_REQUEST", 422)
    return error.value


def device(name="receiver-1", **fields):
    return {"name": name, "category": "receiver",
            "hardware_model": "fictitious_receiver", "groups": ["l-band", "cryogenic"],
            **fields}


def encoded(devices, **fields):
    return json.dumps({"schema_version": 1, "devices": devices, **fields}).encode()


def test_inventory_is_sorted_immutable_and_read_only(tmp_path):
    raw = encoded([device("receiver-2", groups=["cryogenic"]),
                   device("backend-1", category="backend", hardware_model="fictitious_backend",
                          groups=["l-band"]),
                   device(), device("receiver-inactive", groups=[])])
    path = tmp_path / "registry.json"
    path.write_bytes(raw)
    inventory = load_inventory(path)
    assert tuple(inventory) == ("backend-1", "receiver-1", "receiver-2", "receiver-inactive")
    assert inventory["receiver-1"] == DeclaredDevice(
        "receiver-1", "receiver", "fictitious_receiver", ("cryogenic", "l-band"))
    assert inventory["receiver-inactive"].groups == ()
    assert path.read_bytes() == raw
    with pytest.raises(TypeError):
        inventory["other"] = inventory["receiver-1"]
    with pytest.raises(FrozenInstanceError):
        inventory["receiver-1"].name = "other"


def test_empty_inventory_and_non_builtin_identifiers():
    assert tuple(parse_inventory(encoded([]))) == ()
    result = parse_inventory(encoded([device("custom-0", category="all", hardware_model="model_9",
                                              groups=["all"])]))
    assert result["custom-0"].category == "all"
    assert result["custom-0"].groups == ("all",)


def test_mapping_does_not_retain_mutable_input():
    original = [DeclaredDevice("x", "a", "b", ("z", "a"))]
    inventory = Inventory(original)
    original.clear()
    assert tuple(inventory) == ("x",)
    assert inventory["x"].groups == ("a", "z")


def test_duplicate_nested_json_key():
    invalid(parse_inventory, b'{"schema_version":1,"devices":[{"name":"a","name":"b",'
            b'"category":"c","hardware_model":"d","groups":[]}]}')


def test_schema_version_true_rejected():
    invalid(parse_inventory, encoded([], schema_version=True))


@pytest.mark.parametrize("raw", [
    b'{"schema_version":1,"schema_version":1,"devices":[]}',
    b'{"schema_version":1,"devices":NaN}',
    b'{"schema_version":1,"devices":Infinity}',
    b'{"schema_version":1,"devices":[],"extra":"secret-value"}',
    b'{"schema_version":1,"devices":[],"extra":"\xff"}',
    b'{"schema_version":1,"devices":[]} trailing',
    b'{"schema_version":1,"devices":[[[[[[]]]]]]}',
    b'[]', b'null', b'{}', b'\xef\xbb\xbf{}',
    b'[' * 2000 + b']' * 2000,
])
def test_malformed_inventory_is_rejected_without_echo(raw):
    error = invalid(parse_inventory, raw)
    assert "secret-value" not in str(error)


@pytest.mark.parametrize("version", [0, 2, 1.0, "1", None])
def test_unsupported_schema_versions(version):
    invalid(parse_inventory, encoded([], schema_version=version))


@pytest.mark.parametrize("devices", [
    None, {}, [None], [device(), device()], [device(name="all")],
    [device(name="UPPER")], [device(name="a.b")], [device(name="a" * 49)],
    [device(name="é")], [device(name=True)], [device(category="")],
    [device(hardware_model="a/b")], [device(groups=["a", "a"])],
    [device(groups=["a", 1])], [device(groups="a")],
    [device(groups=None)], [device(groups=["a b"])], [device(secret="secret-value")],
    [{"name": "a", "category": "b", "hardware_model": "c"}],
])
def test_invalid_device_metadata(devices):
    error = invalid(parse_inventory, encoded(devices))
    assert "secret-value" not in str(error)


def test_bounds_and_file_failure(tmp_path):
    invalid(parse_inventory, b" " * (1024 * 1024 + 1))
    path = tmp_path / "oversize.json"
    path.write_bytes(b" " * (1024 * 1024 + 1))
    invalid(load_inventory, path)
    invalid(load_inventory, tmp_path / "missing.json")
    invalid(parse_inventory, encoded([device(f"d{i}", category="c", hardware_model="m", groups=[])
                                      for i in range(10001)]))


@pytest.mark.parametrize("origin,expected", [
    ("HTTP://Example.COM:080/", "http://example.com:80"),
    ("http://127.0.0.1:8081/", "http://127.0.0.1:8081"),
    ("http://[2001:0DB8:0:0::1]:8080/", "http://[2001:db8::1]:8080"),
    ("http://[::1]:65535", "http://[::1]:65535"),
    ("http://receiver-1:1", "http://receiver-1:1"),
])
def test_canonical_public_origins(origin, expected):
    assert normalize_origin(origin) == expected


@pytest.mark.parametrize("origin", [
    None, 1, "", "http://", "http://localhost", "https://host:80",
    "http://host:0", "http://host:65536", "http://host:+80",
    "http://host:80/path", "http://host:80//", "http://host:80?",
    "http://host:80#", "http://secret-value:pass@host:80",
    " http://host:80", "http://h\nost:80", "http://host:80\t",
    "http://0.0.0.0:80", "http://[::]:80", "http://*:80",
    "http://[::ffff:0.0.0.0]:80", "http://[fe80::1%25eth0]:80",
    "http://2001:db8::1:80", "http://[host]:80", "http://[::1]extra:80",
    "http://127.1:80", "http://0177.0.0.1:80", "http://0x7f000001:80",
    "http://2130706433:80", "http://foo..bar:80", "http://-foo:80",
    "http://foo_:80", "http://höst:80", "http://host%2ecom:80",
    "http://host\\evil:80", "http://host:80/" + "x" * 512,
])
def test_invalid_public_origin(origin):
    error = invalid(normalize_origin, origin)
    assert "secret-value" not in str(error)


def test_advertisement_port_must_match_actual_listener():
    validate_advertisement_port("http://different-host:8080", 8080)
    invalid(validate_advertisement_port, "http://different-host:8080", 8081)
    invalid(validate_advertisement_port, "http://different-host:1", True)


@pytest.mark.parametrize("path", ["/openapi.json", "/v1/schema.json", "/api/schema%2D1.json"])
def test_same_origin_openapi_path(path):
    assert validate_openapi_path(path) == path


@pytest.mark.parametrize("path", [
    "", "openapi.json", "http://host:80/a", "//other/a", "/\\other/a",
    "/../schema", "/a/./schema", "/a/%2e%2e/schema", "/%2fother",
    "/a%5cother", "/a%252fother", "/a%00", "/a%20b", "/a%ZZ",
    "/a?x=1", "/a#fragment", "/a\n", "/a b", "/" + "a" * 512,
])
def test_openapi_reference_cannot_escape_origin_or_be_ambiguous(path):
    invalid(validate_openapi_path, path)


def test_direct_inventory_construction_rejects_malformed_input():
    invalid(Inventory, None)
    invalid(Inventory, [object()])
    invalid(Inventory, [DeclaredDevice("x", "a", "b", ()),
                        DeclaredDevice("x", "a", "b", ())])
    invalid(DeclaredDevice, "x", "a", "b", ["z"])


def test_shared_json_decoder_rejects_overflowing_number():
    from synqaro.registry.inventory import decode_json

    with pytest.raises(RegistryError) as error:
        decode_json(b'{"value": 1e999}', max_bytes=100)
    assert error.value.code == "INVALID_REQUEST"
