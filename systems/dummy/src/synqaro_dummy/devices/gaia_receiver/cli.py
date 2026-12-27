"""Provision and run the standalone Gaia receiver Device."""

import argparse
from pathlib import Path
import sys

from synqaro.device.logging import device_logging
from synqaro.registry.errors import DiscoveryError, RegistryError
from ..discovery import add_registration_arguments, make_registration, registration_options
from .config import ConfigurationStore, Settings, default_path
from .state import GaiaDevice


def main(arguments=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m synqaro_dummy.devices.gaia_receiver", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create a private configuration", allow_abbrev=False)
    start = commands.add_parser("run", help="run the foreground Device", allow_abbrev=False)
    for command in (init, start):
        command.add_argument("name")
        command.add_argument("--device-config", type=Path)
    init.add_argument("--udp-host", required=True)
    init.add_argument("--udp-port", required=True, type=int)
    init.add_argument("--http-port", type=int, default=8080)
    add_registration_arguments(start)
    args = parser.parse_args(arguments)
    try:
        store = ConfigurationStore(args.device_config or default_path(args.name), args.name)
        with store.locked():
            if args.command == "init":
                store.initialize(Settings(name=args.name, udp_host=args.udp_host,
                                          udp_port=args.udp_port, http_port=args.http_port))
                return 0
            settings = store.load()
            registration = registration_options(args.registry_url, args.advertise_url,
                                                listener_port=settings.http_port)
            return run(store, registration=registration)
    except (ValueError, OSError, DiscoveryError, RegistryError):
        print("Device configuration or startup failed", file=sys.stderr)
        return 1


def run(store: ConfigurationStore, *, registration=None) -> int:
    import uvicorn
    from .api import create_app

    settings = store.settings
    device = GaiaDevice(store)
    with device_logging(store.name, device.session_id, level=settings.log_level, stream=sys.stdout):
        worker = make_registration(device, settings, registration)
        uvicorn.run(create_app(device, registration=worker), host=settings.http_host, port=settings.http_port,
                    log_config=None, access_log=False, timeout_graceful_shutdown=2)
    return 0
