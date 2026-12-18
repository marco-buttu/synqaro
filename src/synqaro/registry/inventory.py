"""Strict, read-only version-1 Device inventory."""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re
from types import MappingProxyType

from .errors import RegistryError, invalid_request


MAX_INVENTORY_BYTES = 1024 * 1024
MAX_DEVICES = 10_000
_IDENTIFIER = re.compile(r"[a-z0-9_-]{1,48}", re.ASCII)
_ROOT_FIELDS = {"schema_version", "devices"}
_DEVICE_FIELDS = {"name", "category", "hardware_model", "groups"}


def validate_identifier(value: str, *, device_name: bool = False) -> str:
    if (not isinstance(value, str) or not _IDENTIFIER.fullmatch(value)
            or (device_name and value == "all")):
        raise invalid_request("Invalid Device or group identifier")
    return value


@dataclass(frozen=True, slots=True)
class DeclaredDevice:
    name: str
    category: str
    hardware_model: str
    groups: tuple[str, ...]

    def __post_init__(self):
        validate_identifier(self.name, device_name=True)
        validate_identifier(self.category)
        validate_identifier(self.hardware_model)
        if not isinstance(self.groups, tuple):
            raise invalid_request("Device groups must be a sequence of identifiers")
        for group in self.groups:
            validate_identifier(group)
        if len(set(self.groups)) != len(self.groups):
            raise invalid_request("Duplicate group membership")
        object.__setattr__(self, "groups", tuple(sorted(self.groups)))


@dataclass(frozen=True, slots=True, init=False)
class Inventory(Mapping[str, DeclaredDevice]):
    """Immutable lookup; iteration is in logical-name order."""

    _devices: Mapping[str, DeclaredDevice] = field(repr=False)

    def __init__(self, devices: Iterable[DeclaredDevice]):
        try:
            source = iter(devices)
        except TypeError:
            raise invalid_request("Invalid declared Device collection") from None
        entries: dict[str, DeclaredDevice] = {}
        for device in source:
            if not isinstance(device, DeclaredDevice):
                raise invalid_request("Invalid declared Device")
            if device.name in entries:
                raise invalid_request("Duplicate Device name")
            if len(entries) >= MAX_DEVICES:
                raise invalid_request("Too many declared Devices")
            entries[device.name] = device
        object.__setattr__(self, "_devices", MappingProxyType(dict(sorted(entries.items()))))

    def __getitem__(self, name: str) -> DeclaredDevice:
        return self._devices[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._devices)

    def __len__(self) -> int:
        return len(self._devices)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise invalid_request("Duplicate JSON object key")
        result[key] = value
    return result


def _nonfinite(_value):
    raise invalid_request("Non-finite JSON number")


def _finite_float(value: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise invalid_request("Non-finite JSON number")
    return result


def decode_json(raw: bytes, *, max_bytes: int):
    """Bounded UTF-8 JSON decoding shared by the directory wire adapters."""
    if not isinstance(raw, bytes) or len(raw) > max_bytes:
        raise invalid_request("Invalid JSON size or encoding")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                          parse_constant=_nonfinite, parse_float=_finite_float)
    except RegistryError:
        raise
    except (UnicodeError, ValueError, RecursionError):
        raise invalid_request("Invalid JSON") from None


def parse_inventory(raw: bytes) -> Inventory:
    data = decode_json(raw, max_bytes=MAX_INVENTORY_BYTES)
    if not isinstance(data, dict) or set(data) != _ROOT_FIELDS:
        raise invalid_request("Invalid inventory fields")
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise invalid_request("Unsupported inventory schema version")
    devices = data["devices"]
    if not isinstance(devices, list) or len(devices) > MAX_DEVICES:
        raise invalid_request("Invalid inventory Device list")
    declarations = []
    for item in devices:
        if not isinstance(item, dict) or set(item) != _DEVICE_FIELDS:
            raise invalid_request("Invalid declared Device fields")
        if not isinstance(item["groups"], list):
            raise invalid_request("Invalid Device group list")
        declarations.append(DeclaredDevice(item["name"], item["category"],
                                           item["hardware_model"], tuple(item["groups"])))
    return Inventory(declarations)


def load_inventory(path: Path) -> Inventory:
    try:
        with Path(path).open("rb") as source:
            raw = source.read(MAX_INVENTORY_BYTES + 1)
    except (OSError, TypeError, ValueError):
        raise invalid_request("Cannot read registry inventory") from None
    return parse_inventory(raw)
