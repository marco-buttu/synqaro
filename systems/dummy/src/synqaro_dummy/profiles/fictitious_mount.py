"""Fictitious mount descriptor, exact target validation and diagnostic catalog."""

from decimal import Decimal, InvalidOperation
from types import MappingProxyType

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
