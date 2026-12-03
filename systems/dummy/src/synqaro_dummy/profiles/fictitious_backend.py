"""Fictitious backend control descriptor, settings and diagnostic catalog."""

from dataclasses import replace
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import partial
import re
from types import MappingProxyType

from synqaro_protocol.client import ClientContract, ClientLimits, LocalFailure, ProtocolClient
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


_BOOT_ID = re.compile(r"[0-9a-f]{32}")
_ACQUISITION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_ERROR_CODE = re.compile(r"[A-Z][A-Z0-9_]*")
_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?Z")


def _match(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _timestamp(value):
    if not _match(_TIMESTAMP, value):
        return False
    try:
        datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return False
    return True


def validate_status(response):
    """Validate a general status snapshot, without equating health with readiness."""
    fields = response.fields
    faults = fields.get("fault_codes")
    required = {"health", "activity", "fault_codes", "boot_id"}
    valid = (response.verb == "ok" and required <= fields.keys() <= required | {"booted_at"}
             and fields.get("health") in ("ok", "fault", "unknown")
             and fields.get("activity") in ("idle", "acquiring_single", "acquiring_continuous", "unknown")
             and _match(_BOOT_ID, fields.get("boot_id"))
             and isinstance(faults, list) and all(_match(_ERROR_CODE, code) for code in faults)
             and len(set(faults)) == len(faults)
             and (fields["health"] == "fault") == bool(faults)
             and ("booted_at" not in fields or _timestamp(fields["booted_at"])))
    if not valid:
        raise LocalFailure("UNUSABLE_STATUS", response.request_id)


def _valid_progress(value):
    if not isinstance(value, NumericToken):
        return False
    try:
        number = Decimal(value.text)
        return number.is_finite() and 0 <= number <= 100
    except InvalidOperation:
        return False


def _valid_procedure_status(name, fields):
    state = fields.get("state")
    if state in ("unknown", "never_started"):
        return set(fields) == {"name", "state"}
    if state not in ("running", "cancelling", "failed", "cancelled", "succeeded"):
        return False
    if name == "acquire_continuous" and state == "succeeded":
        return False
    progress_field = "progress" if name == "acquire_single" else "spectra_completed"
    required = {"name", "state", "acquisition_id", progress_field}
    if state == "failed":
        required.add("error_code")
    optional = {"started_at"}
    if state in ("failed", "cancelled", "succeeded"):
        optional.add("finished_at")
    if not (required <= fields.keys() <= required | optional
            and _match(_ACQUISITION_ID, fields.get("acquisition_id"))
            and all(_timestamp(fields[key]) for key in optional if key in fields)
            and (state != "failed" or _match(_ERROR_CODE, fields.get("error_code")))):
        return False
    if name == "acquire_single":
        value = fields[progress_field]
        return _valid_progress(value) and (state != "succeeded" or Decimal(value.text) == 100)
    return _unsigned_integer(fields[progress_field]) is not None


def refresh_usable(target, response):
    """Require fresh valid setting or procedure evidence after an uncertain command.

    Evidence describes current hardware state, not the outcome of a lost reply.
    """
    verb, name = target
    fields = response.fields
    valid = response.verb == "ok" and fields.get("name") == name
    if valid and verb == "get" and name in SETTINGS:
        required = {"name", "value"} | ({"unit"} if SETTINGS[name]["unit"] is not None else set())
        valid = set(fields) == required
        if valid:
            try:
                validate_setting(name, fields["value"], fields.get("unit"))
            except ProtocolError:
                valid = False
    elif valid and verb == "status" and name in _DESCRIPTOR["supported_procedures"]:
        valid = _valid_procedure_status(name, fields)
    else:
        valid = False
    if not valid:
        raise LocalFailure("UNUSABLE_REFRESH", response.request_id)
    return True


FICTITIOUS_BACKEND_CONTRACT = ClientContract(
    validate_descriptor, validate_status, refresh_usable, ERROR_CATALOG, CONTROL_LIMITS)


def create_control_client(host, port, *, expected_hardware_id, clock=None, read_only=False, observe=None):
    """Create the managed control client; no connection or acquisition is started here."""
    def validate_endpoint(response, expected_id):
        validate_descriptor(response, expected_id)
        if _unsigned_integer(response.fields["data_port"]) == port:
            raise LocalFailure("INCOMPATIBLE_DESCRIPTOR", response.request_id)

    contract = replace(FICTITIOUS_BACKEND_CONTRACT, validate_descriptor=validate_endpoint)
    return ProtocolClient(host, port, contract=contract, expected_hardware_id=expected_hardware_id,
                          clock=clock, read_only=read_only, observe=observe)
