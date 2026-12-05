"""Provision and run the Dummy receiver Device without an interactive terminal."""

import argparse
import json
import logging
from pathlib import Path
import sys

from simquaro.configuration import ConfigStore
from .config import ConfigurationStore, Settings, default_path
from .state import ReceiverState


class JsonFormatter(logging.Formatter):
    def __init__(self, device):
        super().__init__()
        self.device = device

    def format(self, record):
        from datetime import datetime, timezone
        return json.dumps({"timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(
            timespec="microseconds").replace("+00:00", "Z"), "level": record.levelname,
            "device_name": self.device.store.name, "session_id": self.device.session_id,
            "logger": record.name, "message": record.getMessage(),
            **getattr(record, "device_fields", {})}, ensure_ascii=True)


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
        return run(store, entry)


def run(store, entry):
    settings = store.settings
    # Uvicorn is already an explicit managed-environment web dependency.
    import uvicorn
    from .api import create_app
    device = ReceiverState(store, entry)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(device))
    root = logging.getLogger()
    original_handlers, original_level = root.handlers[:], root.level
    try:
        root.handlers[:] = [handler]
        root.setLevel(settings.log_level)
        uvicorn.run(create_app(device), host=settings.http_host, port=settings.http_port,
                    log_config=None, access_log=False)
    finally:
        root.handlers[:] = original_handlers
        root.setLevel(original_level)
    return 0
