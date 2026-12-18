"""Provision and run the Dummy receiver Device without an interactive terminal."""

import argparse
from pathlib import Path
import sys

from simquaro.configuration import ConfigStore
from synqaro.device.logging import device_logging
from ..discovery import add_registration_arguments, make_registration, registration_options
from .config import ConfigurationStore, Settings, default_path
from .state import ReceiverState


def _target(inventory_path, name):
    entry = ConfigStore(inventory_path).load().entries.get(name)
    if entry is None or entry.kind != "simulator" or entry.config.model != "fictitious_receiver":
        raise ValueError("Select an existing fictitious_receiver simulator target")
    return entry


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
    store = ConfigurationStore(args.device_config or default_path(args.name), args.name)
    with store.locked():
        if args.command == "init":
            _target(inventory_path, args.target)
            store.initialize(Settings(name=args.name, target=args.target, http_port=args.http_port))
            print(f"Created Device configuration: {store.path}")
            return 0
        settings = store.load()
        entry = _target(inventory_path, settings.target)
        registration = registration_options(args.registry_url, args.advertise_url,
                                            listener_port=settings.http_port)
        return run(store, entry, registration=registration)


def run(store, entry, *, registration=None):
    settings = store.settings
    # Uvicorn is already an explicit managed-environment web dependency.
    import uvicorn
    from .api import create_app
    device = ReceiverState(store, entry)
    with device_logging(store.name, device.session_id, level=settings.log_level, stream=sys.stdout):
        worker = make_registration(device, settings, registration)
        uvicorn.run(create_app(device, registration=worker), host=settings.http_host, port=settings.http_port,
                    log_config=None, access_log=False)
    return 0
