"""Fictitious mount control profile, exact values and recovery evidence."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
import re
from types import MappingProxyType

from synqaro_protocol.client import ClientContract, ClientLimits, LocalFailure, ProtocolClient
from synqaro_protocol.codec import NumericToken
from synqaro_protocol.errors import ERROR_CATALOG as COMMON_ERRORS, ErrorDefinition, ProtocolError
from ._mount_contract_data import DATA

DESCRIPTOR = DATA["descriptor"]
ERROR_CATALOG = MappingProxyType({
    **COMMON_ERRORS,
    **{code: ErrorDefinition(code, entry["description"], (), entry["recovery"])
       for code, entry in DATA["errors"].items()},
})


def valid_identity(value):
    return isinstance(value, str) and bool(value.strip()) and value.isascii() and value.isprintable()


def descriptor_fields(config):
    """Return fresh flat descriptor values, not nested wire JSON."""
    def wire(value):
        if type(value) in (int, float):
            return NumericToken(str(value))
        if isinstance(value, list):
            return [wire(item) for item in value]
        return value

    return {name: wire(value) for name, value in {
        **DESCRIPTOR, "hardware_id": config.hardware_id,
        "firmware_version": config.firmware_version, "firmware_build": config.firmware_build,
    }.items()}


def target_angle(axis, token):
    """Return an exact grid angle, rejecting range/grid violations without rounding."""
    if not isinstance(token, NumericToken):
        raise ProtocolError("INVALID_TYPE", {"parameter": axis, "expected": "number"})
    try:
        value = Decimal(token.text)
    except InvalidOperation:
        raise ProtocolError("INVALID_PARAMETER", {"parameter": axis, "reason": "UNREPRESENTABLE"}) from None
    low, high = DESCRIPTOR[axis + "_min"], DESCRIPTOR[axis + "_max"]
    if not low <= value <= high:
        raise ProtocolError("OUT_OF_RANGE", {"parameter": axis, "min": NumericToken(str(low)),
                                             "max": NumericToken(str(high)), "unit": "deg"})
    if not value:
        return Decimal(0)
    # Exact millidegree representability using the coefficient and exponent,
    # independent of Decimal context precision or huge exponent expansion.
    sign, digits, exponent = value.as_tuple()
    shift = exponent + 3
    if shift < 0:
        places = -shift
        if places > len(digits) or any(digits[-places:]):
            raise ProtocolError("INVALID_PARAMETER", {"parameter": axis, "reason": "OFF_GRID"})
        digits = digits[:-places]
        shift = 0
    coefficient = int("".join(map(str, digits))) * 10 ** shift
    millidegrees = -coefficient if sign else coefficient
    return Decimal(millidegrees).scaleb(-3)


CONTROL_LIMITS = ClientLimits(
    max_message_bytes=DESCRIPTOR["max_message_bytes"],
    incomplete_timeout=DESCRIPTOR["incomplete_message_timeout_ms"] / 1000,
    max_pending=DESCRIPTOR["max_pending_requests"],
)
_INTEGER_FIELDS = {"protocol_version", "max_message_bytes", "incomplete_message_timeout_ms",
                   "max_pending_requests", "move_timeout_ms"}
_ERROR_CODE = re.compile(r"[A-Z][A-Z0-9_]*")
_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?Z")


def _matches_descriptor(name, actual, expected):
    if isinstance(expected, list):
        return (isinstance(actual, list) and len(actual) == len(expected)
                and all(isinstance(item, str) for item in actual)
                and set(actual) == set(expected))
    if type(expected) in (int, float):
        if not isinstance(actual, NumericToken):
            return False
        if name in _INTEGER_FIELDS and re.fullmatch(r"[0-9]+", actual.text) is None:
            return False
        try:
            return Decimal(actual.text) == Decimal(str(expected))
        except InvalidOperation:
            return False
    return type(actual) is type(expected) and actual == expected


def validate_descriptor(response, expected_id):
    """Reject incompatible identities and capabilities; no static-profile fallback."""
    fields = response.fields
    dynamic = {"hardware_id", "firmware_version", "firmware_build"}
    if not (response.verb == "ok" and set(fields) == DESCRIPTOR.keys() | dynamic
            and all(valid_identity(fields.get(name)) for name in dynamic)
            and fields["hardware_id"] == expected_id
            and all(_matches_descriptor(name, fields[name], expected)
                    for name, expected in DESCRIPTOR.items())):
        raise LocalFailure("INCOMPATIBLE_DESCRIPTOR", response.request_id)


def _symbolic_code(value):
    return isinstance(value, str) and _ERROR_CODE.fullmatch(value) is not None


def _timestamp(value):
    if not isinstance(value, str) or _TIMESTAMP.fullmatch(value) is None:
        return False
    try:
        datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return False
    return True


def validate_status(response):
    """Validate general status without translating fault into disconnection."""
    fields = response.fields
    required = {"health", "activity", "fault_codes", "boot_id"}
    faults = fields.get("fault_codes")
    if not (response.verb == "ok" and required <= fields.keys() <= required | {"booted_at"}
            and fields["health"] in ("ok", "fault", "unknown")
            and fields["activity"] in ("idle", "moving", "unknown")
            and valid_identity(fields["boot_id"])  # Opaque identity, not a clock or numeric counter.
            and isinstance(faults, list) and all(_symbolic_code(code) for code in faults)
            and len(set(faults)) == len(faults) and (fields["health"] == "fault") == bool(faults)
            and ("booted_at" not in fields or _timestamp(fields["booted_at"]))):
        raise LocalFailure("UNUSABLE_STATUS", response.request_id)


@dataclass(frozen=True)
class PositionSample:
    """A coherent acquisition in degrees; absent UTC remains absent."""

    azimuth: Decimal
    elevation: Decimal
    sampled_at: str | None


def decode_position(response):
    """Decode a successful position response without rounding or timestamp loss."""
    fields = response.fields
    values = fields.get("value")
    required = {"value", "unit"}
    if not (response.verb == "ok" and required <= fields.keys() <= required | {"sampled_at"}
            and fields["unit"] == DESCRIPTOR["position_unit"]
            and isinstance(values, list) and len(values) == 2
            and ("sampled_at" not in fields or _timestamp(fields["sampled_at"]))):
        raise LocalFailure("UNUSABLE_POSITION", response.request_id)
    try:
        azimuth, elevation = (target_angle(axis, value)
                              for axis, value in zip(("azimuth", "elevation"), values))
    except ProtocolError:
        raise LocalFailure("UNUSABLE_POSITION", response.request_id) from None
    return PositionSample(azimuth, elevation, fields.get("sampled_at"))


def validate_move_status(response):
    """Accept only meaningful fields for the named attempt's current state."""
    fields = response.fields
    state = fields.get("state")
    required = {"name", "state"}
    valid = response.verb == "ok" and fields.get("name") == "move"
    if state in ("never_started", "unknown"):
        valid = valid and set(fields) == required
    elif state in ("running", "cancelling", "succeeded", "failed", "cancelled"):
        optional = {"started_at"}
        if state in ("succeeded", "failed", "cancelled"):
            optional.add("finished_at")
        if state == "failed":
            required.add("error_code")
        valid = (valid and required <= fields.keys() <= required | optional
                 and all(_timestamp(fields[key]) for key in optional if key in fields)
                 and (state != "failed" or _symbolic_code(fields.get("error_code"))))
    else:
        valid = False
    if not valid:
        raise LocalFailure("UNUSABLE_MOVE_STATUS", response.request_id)


def refresh_usable(target, response):
    """Refresh evidence after uncertain execution; never infer the lost outcome."""
    try:
        if target == ("status", "move"):
            validate_move_status(response)
        elif target == ("get", "position"):
            decode_position(response)
        else:
            raise LocalFailure("UNUSABLE_REFRESH", response.request_id)
    except LocalFailure:
        raise LocalFailure("UNUSABLE_REFRESH", response.request_id) from None
    return True


FICTITIOUS_MOUNT_CONTRACT = ClientContract(
    validate_descriptor, validate_status, refresh_usable, ERROR_CATALOG, CONTROL_LIMITS)


def create_control_client(host, port, *, expected_hardware_id, clock=None, read_only=False, observe=None):
    """Construct the managed client; connect explicitly before operating the mount."""
    return ProtocolClient(host, port, contract=FICTITIOUS_MOUNT_CONTRACT,
                          expected_hardware_id=expected_hardware_id, clock=clock,
                          read_only=read_only, observe=observe)
