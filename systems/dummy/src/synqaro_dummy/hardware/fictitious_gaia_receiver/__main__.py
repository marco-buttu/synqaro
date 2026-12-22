"""Run the standalone fictitious Gaia-inspired receiver on a trusted endpoint."""

import argparse
import asyncio

from .model import GaiaReceiverModel
from .server import GaiaReceiverServer


async def _serve(host: str, port: int) -> None:
    server = GaiaReceiverServer(GaiaReceiverModel(), host, port)
    try:
        await server.start()
        address, bound_port = server.endpoint
        print(f"Listening on {address}:{bound_port}", flush=True)
        await asyncio.Event().wait()
    finally:
        await server.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the fictitious Gaia-inspired UDP receiver in the foreground.",
        epilog="Use trusted loopback/test endpoints only; not compatible with physical Gaia boards.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="IPv4 bind address")
    parser.add_argument("--port", type=int, default=12400, help="UDP port (0 for an isolated test)")
    args = parser.parse_args()
    try:
        asyncio.run(_serve(args.host, args.port))
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
