"""Select a concrete Dummy Device using the configured inventory target."""

import argparse
import json
import os
from pathlib import Path
import stat

from simquaro.configuration import ConfigStore
from .receiver.config import default_path


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _configured_target(path):
    """Read only the routing hint; the selected store validates under its lock."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Device configuration must be a private regular file owned by this user (mode 0600)")
        raw = stream.read(1_048_577)
    if len(raw) > 1_048_576:
        raise ValueError("Device configuration exceeds 1 MiB")
    try:
        data = json.loads(raw, object_pairs_hook=_unique)
    except (ValueError, UnicodeError):
        raise ValueError("Invalid Device configuration JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("target"), str):
        raise ValueError("Device configuration requires a target")
    return data["target"]


def main(arguments=None, *, inventory_path=None):
    parser = argparse.ArgumentParser(prog="synqaro device", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create a new Device configuration", allow_abbrev=False)
    init.add_argument("name")
    init.add_argument("--target", required=True)
    init.add_argument("--http-port", type=int, default=8080)
    init.add_argument("--device-config", type=Path)
    run_command = commands.add_parser("run", help="run one Device in the foreground", allow_abbrev=False)
    run_command.add_argument("name")
    run_command.add_argument("--device-config", type=Path)
    args = parser.parse_args(arguments)
    default = default_path(args.name)
    path = Path(args.device_config or default).expanduser().absolute()
    target = args.target if args.command == "init" else _configured_target(path)
    entry = ConfigStore(inventory_path).load().entries.get(target)
    if entry is None or entry.kind != "simulator":
        raise ValueError("Select an existing simulator target")
    if entry.config.model == "fictitious_receiver":
        from .receiver.config import ConfigurationStore, Settings
        from .receiver.cli import run
        model_fields = {}
    elif entry.config.model == "fictitious_backend":
        from .backend.config import ConfigurationStore, Settings
        from .backend.cli import run
        model_fields = {"hardware_model": "fictitious_backend"}
    else:
        raise ValueError("No Dummy Device implementation for the selected simulator model")
    store = ConfigurationStore(path, args.name)
    with store.locked():
        if args.command == "init":
            store.initialize(Settings(name=args.name, target=target, http_port=args.http_port, **model_fields))
            print(f"Created Device configuration: {store.path}")
            return 0
        # Recheck the routing hint under the lifetime lock before any revision
        # update. Model-specific validation rejects mismatched configuration
        # shapes; in particular a backend file is not a receiver configuration.
        store.load(expected_target=target)
        return run(store, entry)
