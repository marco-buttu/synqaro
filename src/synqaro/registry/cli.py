"""Standalone registry CLI; import optional HTTP packages only when running."""

from pathlib import Path
import re

from .errors import RegistryError
from .inventory import load_inventory
from .leases import LeasePolicy, Registry


def add_registry_parser(commands):
    registry = commands.add_parser("registry", help="run the standalone Device registry",
                                   allow_abbrev=False)
    subcommands = registry.add_subparsers(dest="registry_command", required=True)
    run = subcommands.add_parser("run", help="serve the registry in the foreground",
                                 allow_abbrev=False)
    run.add_argument("--inventory", type=Path, required=True, help="declared Device inventory JSON")
    run.add_argument("--host", default="127.0.0.1", help="listener host (default: 127.0.0.1)")
    run.add_argument("--port", type=int, default=8090, help="listener port (default: 8090)")
    run.add_argument("--heartbeat-ms", type=int, default=5000, help="heartbeat interval in ms")
    run.add_argument("--lease-ms", type=int, default=15000, help="lease duration in ms")
    run.add_argument("--request-timeout-ms", type=int, default=2000, help="request timeout budget in ms")
    run.add_argument("--retry-max-ms", type=int, default=5000, help="maximum retry interval in ms")


def _error(emit, code, message, *, actions=None):
    emit("registry.error", error={"code": code, "message": message,
                                 "actions": actions or [["synqaro", "registry", "run", "--help"]]})


def run_registry(args, *, emit):
    if not 1 <= args.port <= 65535 or not re.fullmatch(r"[a-zA-Z0-9.:-]{1,253}", args.host):
        _error(emit, "INVALID_USAGE", "Invalid registry listener host or port")
        return 2
    try:
        policy = LeasePolicy(heartbeat_interval_ms=args.heartbeat_ms,
                             lease_duration_ms=args.lease_ms,
                             request_timeout_ms=args.request_timeout_ms,
                             retry_max_ms=args.retry_max_ms)
    except RegistryError as error:
        _error(emit, error.code, error.message)
        return 2
    try:
        inventory = load_inventory(args.inventory)
    except RegistryError as error:
        _error(emit, error.code, error.message)
        return 1
    return launch_registry(Registry(inventory, policy), host=args.host, port=args.port, emit=emit)


def launch_registry(registry, *, host, port, emit):
    try:
        import uvicorn
        from .api import create_app
    except ImportError:
        _error(emit, "WEB_EXTRA_REQUIRED", "The registry needs the optional web packages in this Python environment.",
               actions=["From the repository: bash install.sh --dev for development, "
                        "or bash install.sh for the user-local application.",
                        ["synqaro", "registry", "run", "--help"]])
        return 1

    uvicorn.run(create_app(registry), host=host, port=port, workers=1, reload=False,
                proxy_headers=False, access_log=False)
    return 0
