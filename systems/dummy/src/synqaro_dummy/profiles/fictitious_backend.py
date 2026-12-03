"""Fictitious backend control descriptor, settings and diagnostic catalog."""

from decimal import Decimal, InvalidOperation
from functools import partial
import re
from types import MappingProxyType

from synqaro_protocol.client import ClientLimits, LocalFailure
from synqaro_protocol.codec import NumericToken
from synqaro_protocol.errors import ERROR_CATALOG as COMMON_ERRORS, ErrorDefinition, ProtocolError
from synqaro_protocol.errors import render_error as _render_error
from ._backend_contract_data import DATA

_DESCRIPTOR = DATA["descriptor"]
SETTINGS = DATA["settings"]
ERROR_CATALOG = MappingProxyType({
    **COMMON_ERRORS,
    **{code: ErrorDefinition(code, entry["description"], (), entry["recovery"])
       for code, entry in DATA["errors"].items()},
})
render_error = partial(_render_error, catalog=ERROR_CATALOG)
CONTROL_LIMITS = ClientLimits(
    max_message_bytes=_DESCRIPTOR["max_message_bytes"],
    incomplete_timeout=_DESCRIPTOR["incomplete_message_timeout_ms"] / 1000,
    max_pending=_DESCRIPTOR["max_pending_requests"],
)


def _unsigned_integer(value):
    """Validate wire syntax before exact numeric conversion; this profile allows no sign."""
    if not isinstance(value, NumericToken) or re.fullmatch(r"[0-9]+", value.text) is None:
        return None
    try:
        return Decimal(value.text)
    except InvalidOperation:
        return None


def validate_setting(name, value, unit=None):
    """Validate a decoded set value without effects or implicit conversion."""
    spec = SETTINGS[name]
    expected_unit = spec["unit"]
    if expected_unit is None and unit is not None:
        raise ProtocolError("UNKNOWN_PARAMETER", {"parameter": "unit"})
    if expected_unit is not None:
        if unit is None:
            raise ProtocolError("MISSING_PARAMETER", {"parameter": "unit"})
        if unit != expected_unit:
            raise ProtocolError("UNSUPPORTED_UNIT", {"parameter": "unit", "expected": expected_unit})
    number = _unsigned_integer(value)
    if number is None:
        raise ProtocolError("INVALID_TYPE", {"parameter": "value", "expected": "integer"})
    if not spec["minimum"] <= number <= spec["maximum"]:
        context = {"parameter": "value", "min": NumericToken(str(spec["minimum"])),
                   "max": NumericToken(str(spec["maximum"]))}
        if expected_unit is not None:
            context["unit"] = expected_unit
        raise ProtocolError("OUT_OF_RANGE", context)
    integer = int(number)
    if "enum" in spec and integer not in spec["enum"]:
        raise ProtocolError("INVALID_PARAMETER", {"parameter": "value", "reason": "UNSUPPORTED_VALUE"})
    if "resolution" in spec and (integer - spec["minimum"]) % spec["resolution"]:
        raise ProtocolError("INVALID_PARAMETER", {"parameter": "value", "reason": "OFF_GRID"})
    return integer


def _identity(value):
    return isinstance(value, str) and bool(value.strip()) and value.isascii() and value.isprintable()


def _matches(value, expected):
    if type(expected) is int:
        number = _unsigned_integer(value)
        return number is not None and number == expected
    return type(value) is type(expected) and value == expected


def descriptor_fields(config):
    """Return fresh flat descriptor values using shared codec types."""
    def wire(value):
        if type(value) is int:
            return NumericToken(str(value))
        if isinstance(value, list):
            return [wire(item) for item in value]
        return value
    return {name: wire(value) for name, value in {
        **_DESCRIPTOR, "hardware_id": config.hardware_id,
        "firmware_version": config.firmware_version, "firmware_build": config.firmware_build,
        "data_port": config.data_port,
    }.items()}


def validate_descriptor(response, expected_id):
    """Validate the exact supported descriptor; no firmware certification or fallback."""
    fields = response.fields
    dynamic = {"hardware_id", "firmware_version", "firmware_build", "data_port"}
    valid = response.verb == "ok" and set(fields) == set(_DESCRIPTOR) | dynamic
    for name, expected in _DESCRIPTOR.items():
        actual = fields.get(name)
        if isinstance(expected, list):
            if not isinstance(actual, list) or len(actual) != len(expected):
                valid = False
            elif name == "channels_allowed":
                valid &= all(_matches(a, e) for a, e in zip(actual, expected))
            else:
                valid &= all(sum(_matches(a, e) for a in actual) == 1 for e in expected)
        else:
            valid &= _matches(actual, expected)
    port = _unsigned_integer(fields.get("data_port"))
    valid &= (port is not None
              and DATA["data_port_bounds"][0] <= port <= DATA["data_port_bounds"][1])
    valid &= (_identity(fields.get("hardware_id")) and fields.get("hardware_id") == expected_id
              and _identity(fields.get("firmware_version")) and _identity(fields.get("firmware_build")))
    if not valid:
        raise LocalFailure("INCOMPATIBLE_DESCRIPTOR", response.request_id)
