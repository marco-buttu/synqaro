"""Select a concrete Dummy Device using the configured inventory target."""

import argparse
from pathlib import Path

from simquaro.configuration import ConfigStore
from synqaro.device.configuration import decode_configuration, default_path, read_private_configuration
from .discovery import add_registration_arguments, registration_options


def _configured_target(path):
    """Read only the routing hint; the selected store validates under its lock."""
    raw = read_private_configuration(path)
    try:
        data = decode_configuration(raw)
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
    add_registration_arguments(run_command)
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
    elif entry.config.model == "fictitious_mount":
        from .mount.config import ConfigurationStore, Settings
        from .mount.cli import run
        model_fields = {"hardware_model": "fictitious_mount"}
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
        settings = store.load(expected_target=target)
        registration = registration_options(args.registry_url, args.advertise_url,
                                            listener_port=settings.http_port)
        return run(store, entry, registration=registration)
