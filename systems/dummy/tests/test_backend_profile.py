"""Independent control-profile expectations from backend contract revision 0.2."""

from dataclasses import replace
from pathlib import Path
import subprocess
import sys

import pytest

from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken, Response, encode_response, parse_request, parse_response
from synqaro_protocol.errors import ProtocolError
from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig
from synqaro_dummy.profiles.fictitious_backend import (
    CONTROL_LIMITS, ERROR_CATALOG, SETTINGS, descriptor_fields, validate_descriptor, validate_setting,
)


def test_generated_data_current():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, str(root / "tools/generate_backend_contract.py"), "--check"], check=True)


def test_defaults_and_limits():
    assert {name: spec["default"] for name, spec in SETTINGS.items()} == {
        "bandwidth": 500, "channels": 1024, "integration_time": 1000}
    assert (CONTROL_LIMITS.max_message_bytes, CONTROL_LIMITS.max_pending,
            CONTROL_LIMITS.incomplete_timeout, CONTROL_LIMITS.response_timeout,
            CONTROL_LIMITS.connect_timeout, CONTROL_LIMITS.reconnect_pause) == (4096, 4, 2, 2, 2, 5)
    assert {"ACQUISITION_FAILED", "ACQUISITION_TIMEOUT", "CONFIGURATION_FAILED",
            "STOP_TIMEOUT", "CLOCK_UNTRUSTED"} <= ERROR_CATALOG.keys()


@pytest.mark.parametrize("name,token,unit,expected", [
    ("bandwidth", "100", "MHz", 100), ("bandwidth", "1000", "MHz", 1000),
    ("bandwidth", "00500", "MHz", 500),
    *( ("channels", str(n), None, n) for n in (128, 256, 512, 1024, 2048, 4096)),
    ("integration_time", "100", "ms", 100), ("integration_time", "10000", "ms", 10000),
    ("integration_time", "101", "ms", 101),
])
def test_valid_settings(name, token, unit, expected):
    assert validate_setting(name, NumericToken(token), unit) == expected


@pytest.mark.parametrize("name,value,unit,code,reason", [
    ("bandwidth", NumericToken("99"), "MHz", "OUT_OF_RANGE", None),
    ("bandwidth", NumericToken("1001"), "MHz", "OUT_OF_RANGE", None),
    ("bandwidth", NumericToken("101"), "MHz", "INVALID_PARAMETER", "OFF_GRID"),
    ("bandwidth", NumericToken("500.1"), "MHz", "INVALID_TYPE", None),
    ("bandwidth", NumericToken("0"), "MHz", "OUT_OF_RANGE", None),
    ("bandwidth", NumericToken("9" * 3900), "MHz", "OUT_OF_RANGE", None),
    ("bandwidth", "500", "MHz", "INVALID_TYPE", None),
    ("bandwidth", True, "MHz", "INVALID_TYPE", None),
    ("bandwidth", NumericToken("500"), "GHz", "UNSUPPORTED_UNIT", None),
    ("bandwidth", NumericToken("500"), None, "MISSING_PARAMETER", None),
    ("channels", NumericToken("129"), None, "INVALID_PARAMETER", "UNSUPPORTED_VALUE"),
    ("channels", NumericToken("4097"), None, "OUT_OF_RANGE", None),
    ("channels", NumericToken("128"), "MHz", "UNKNOWN_PARAMETER", None),
    ("integration_time", NumericToken("99"), "ms", "OUT_OF_RANGE", None),
    ("integration_time", NumericToken("10001"), "ms", "OUT_OF_RANGE", None),
    ("integration_time", NumericToken("100.5"), "ms", "INVALID_TYPE", None),
    ("integration_time", NumericToken("1e999999999999999999999999999"), "ms", "INVALID_TYPE", None),
])
def test_rejected_settings(name, value, unit, code, reason):
    with pytest.raises(ProtocolError) as exc:
        validate_setting(name, value, unit)
    assert exc.value.code == code
    if reason:
        assert exc.value.fields["reason"] == reason


@pytest.mark.parametrize("name,value,unit", [
    ("bandwidth", "500.000", "MHz"),
    ("bandwidth", "1e3", "MHz"),
    ("bandwidth", "+500", "MHz"),
    ("bandwidth", "-500", "MHz"),
    ("channels", "128.0", None),
    ("channels", "128e0", None),
    ("integration_time", "100.00", "ms"),
    ("integration_time", "1E2", "ms"),
])
def test_reject_noninteger_wire_tokens(name, value, unit):
    unit_field = f", unit={unit}" if unit is not None else ""
    request = parse_request(f"#set <id=1>: name={name}, value={value}{unit_field}\n".encode("ascii"))
    with pytest.raises(ProtocolError) as exc:
        validate_setting(name, request.fields["value"], request.fields.get("unit"))
    assert exc.value.code == "INVALID_TYPE"
    assert exc.value.fields == {"parameter": "value", "expected": "integer"}


# Literal fixture, not derived from the generator or encoder under test.
DESCRIPTOR = (
    b'#ok <id=1>: name=configuration, hardware_id="backend-a", hardware_model=fictitious_backend, '
    b'firmware_version="test-release", firmware_build="test-build", protocol_version=1, '
    b'data_protocol_version=1, data_port=9003, spectrum_buffer_capacity=100, max_data_clients=4, '
    b'readonly_properties=[configuration,spectral_resolution,spectra_produced,spectra_evicted,buffer_occupancy,data_clients,acquisition_id], '
    b'readwrite_properties=[bandwidth,channels,integration_time], supported_procedures=[acquire_single,acquire_continuous], '
    b'sampled_at_properties=[], utc_clock_supported=true, bandwidth_unit=MHz, integration_time_unit=ms, '
    b'spectral_resolution_unit=MHz, bandwidth_min=100, bandwidth_max=1000, bandwidth_resolution=100, bandwidth_default=500, '
    b'channels_allowed=[128,256,512,1024,2048,4096], channels_default=1024, integration_time_min=100, '
    b'integration_time_max=10000, integration_time_resolution=1, integration_time_default=1000, '
    b'max_message_bytes=4096, incomplete_message_timeout_ms=2000, max_pending_requests=4, max_read_ms=100, '
    b'max_set_ms=500, acquisition_completion_margin_ms=500, procedure_stop_timeout_ms=5000\n'
)


def test_descriptor_matches_independent_fixture():
    expected = parse_response(DESCRIPTOR)
    validate_descriptor(expected, "backend-a")
    config = BackendConfig("backend-a", "test-release", "test-build", 9003)
    actual = parse_response(encode_response(Response("ok", 1, descriptor_fields(config))))
    assert actual.fields == expected.fields
    # Returned capability lists must not mutate later replies.
    actual_fields = descriptor_fields(config)
    actual_fields["readonly_properties"].clear()
    assert descriptor_fields(config)["readonly_properties"] == expected.fields["readonly_properties"]


@pytest.mark.parametrize("old,new", [
    (b"data_port=9003", b"data_port=0"), (b"data_port=9003", b"data_port=65536"),
    (b"data_port=9003", b'data_port="9003"'), (b"data_protocol_version=1", b"data_protocol_version=2"),
    (b"data_port=9003", b"data_port=9003.0"), (b"data_port=9003", b"data_port=9003e0"),
    (b"data_port=9003", b"data_port=+9003"),
    (b"protocol_version=1,", b"protocol_version=1.0,"),
    (b"max_set_ms=500", b"max_set_ms=5e2"),
    (b"[128,256,512,1024,2048,4096]", b"[128.0,256,512,1024,2048,4096]"),
    (b"[128,256,512,1024,2048,4096]", b"[128e0,256,512,1024,2048,4096]"),
    (b"max_data_clients=4", b"max_data_clients=5"), (b'"backend-a"', b'"other"'),
    (b"[128,256,512,1024,2048,4096]", b"[256,128,512,1024,2048,4096]"),
    (b"[bandwidth,channels,integration_time]", b"[bandwidth,bandwidth,integration_time]"),
    (b", max_set_ms=500", b""), (b"max_set_ms=500", b"max_set_ms=500, extra=1"),
])
def test_incompatible_descriptor(old, new):
    with pytest.raises(LocalFailure, match="INCOMPATIBLE_DESCRIPTOR"):
        validate_descriptor(parse_response(DESCRIPTOR.replace(old, new)), "backend-a")


@pytest.mark.parametrize("port", [0, -1, 65536, True, "9003", 9003.0])
def test_invalid_data_port(port):
    with pytest.raises(ValueError):
        BackendConfig(data_port=port)


@pytest.mark.parametrize("identity", ["", " ", "x\n", "é", "x" * 4096])
def test_invalid_identity(identity):
    with pytest.raises(ValueError):
        BackendConfig(hardware_id=identity)


def test_distinct_control_port():
    config = BackendConfig(data_port=9003)
    config.validate_control_port(9002)
    with pytest.raises(ValueError):
        config.validate_control_port(9003)
