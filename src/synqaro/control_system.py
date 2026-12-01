"""Explicit association with one trusted, installed control system."""

import importlib
import json
import os
from pathlib import Path
import re
import sys


class SystemError(ValueError):
    code = "CONTROL_SYSTEM_ERROR"


_loaded = None
_frontend = None
_device_command = None


def association_path():
    # The override is useful for checkout-based development and tests. It is
    # an explicit association, not a search for arbitrary installed packages.
    environment = Path(sys.prefix).resolve()
    override = os.environ.get("SYNQARO_SYSTEM_FILE")
    if not (environment.parent / ".synqaro-installation").exists() and override:
        return Path(override).expanduser().absolute()
    return environment / "synqaro-system.json"


def validate_association(data):
    if (type(data) is not dict or set(data) != {"name", "distribution", "initializer"}
            or any(type(value) is not str for value in data.values())
            or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", data["name"])
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", data["distribution"])
            or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*:[A-Za-z_][A-Za-z0-9_]*", data["initializer"])
            or re.sub(r"[-_.]+", "-", data["distribution"]).lower() == "synqaro"):
        raise SystemError("Invalid control-system association metadata")
    return data


def read_association(path=None):
    path = association_path() if path is None else Path(path)
    try:
        with path.open("rb") as stream:
            raw = stream.read(16385)
        if len(raw) > 16384:
            raise SystemError("Control-system association exceeds its size limit")
        return validate_association(json.loads(raw))
    except FileNotFoundError:
        if path.is_symlink():
            raise SystemError(f"Broken control-system association: {path}") from None
        return None
    except (OSError, ValueError) as exc:
        raise SystemError(f"Cannot read control-system association {path}: {exc}") from exc


def register_frontend(directory):
    global _frontend
    if _frontend is not None:
        raise SystemError("A frontend is already registered")
    directory = Path(directory).resolve(strict=True)
    if not directory.is_dir() or not (directory / "index.html").is_file():
        raise SystemError("The registered frontend has no index.html")
    _frontend = directory


def frontend_directory():
    return _frontend


def register_device_command(handler):
    """Register the installed system's Device CLI, not a Device runtime."""
    global _device_command
    if _device_command is not None or not callable(handler):
        raise SystemError("Invalid or duplicate Device command registration")
    _device_command = handler


def device_command(arguments, *, inventory_path=None):
    if _device_command is None:
        raise SystemError("The installed control system does not provide Device commands")
    return _device_command(arguments, inventory_path=inventory_path)


def initialize_system(path=None):
    """Load the selected initializer once per process; roll back failed registration."""
    global _loaded, _frontend, _device_command
    from simquaro import instances, registry

    path = association_path() if path is None else Path(path).absolute()
    if _loaded is not None:
        if _loaded[0] != path:
            raise SystemError("Cannot change the associated system in a running process")
        return _loaded[1]
    data = read_association(path)
    if data is None:
        return None
    before_models = dict(registry.MODELS)
    before_inventory = instances._default_inventory
    before_frontend = _frontend
    before_device_command = _device_command
    try:
        module, function = data["initializer"].split(":")
        initializer = getattr(importlib.import_module(module), function)
        if not callable(initializer):
            raise TypeError("Initializer is not callable")
        initializer()
        # Validate package-supplied defaults before accepting the registration.
        instances.builtin_inventory()
    except (Exception, SystemExit) as exc:
        registry.MODELS.clear()
        registry.MODELS.update(before_models)
        instances._default_inventory = before_inventory
        _frontend = before_frontend
        _device_command = before_device_command
        raise SystemError(f"Cannot initialize control system {data['name']!r}: {exc}") from exc
    _loaded = (path, data["name"])
    return data["name"]
