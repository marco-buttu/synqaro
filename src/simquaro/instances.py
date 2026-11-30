"""Default inventory supplied by the associated control system."""

from simquaro.config import InstanceConfig, validate_inventory

_default_inventory = None


def register_inventory(factory):
    global _default_inventory
    if _default_inventory is not None:
        raise ValueError("Default inventory is already registered")
    if not callable(factory):
        raise ValueError("Default inventory must be a callable")
    _default_inventory = factory


def builtin_inventory() -> dict[str, InstanceConfig]:
    return validate_inventory(_default_inventory()) if _default_inventory else {}


def load_inventory() -> dict[str, InstanceConfig]:
    from simquaro.configuration import ConfigStore
    return {name: entry.config for name, entry in ConfigStore().load().entries.items()}
