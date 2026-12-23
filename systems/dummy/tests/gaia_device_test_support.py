"""Isolated configuration, real UDP peers and Device HTTP lifetimes."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from gaia_test_support import UdpRoute
from synqaro_dummy.devices.gaia_receiver.api import create_app
from synqaro_dummy.devices.gaia_receiver.config import ConfigurationStore, Settings
from synqaro_dummy.devices.gaia_receiver.state import GaiaDevice
from synqaro_dummy.hardware.fictitious_gaia_receiver.model import GaiaReceiverModel
from synqaro_dummy.hardware.fictitious_gaia_receiver.server import GaiaReceiverServer


@asynccontextmanager
async def device_http(endpoint, *, client_factory=None, **overrides):
    with TemporaryDirectory() as directory:
        store = ConfigurationStore(Path(directory) / "device.json", "gaia-a")
        with store.locked():
            store.initialize(Settings.model_validate({
                "name": "gaia-a", "udp_host": endpoint[0], "udp_port": endpoint[1],
                "status": {"acquisition_period_ms": 60000}, **overrides,
            }))
            factory_options = {} if client_factory is None else {"client_factory": client_factory}
            device = GaiaDevice(store, **factory_options)
            app = create_app(device)
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test"
                ) as http:
                    yield device, http


@asynccontextmanager
async def routed_simulator():
    simulator = GaiaReceiverServer(GaiaReceiverModel(), port=0)
    await simulator.start()
    try:
        async with UdpRoute(simulator.endpoint) as route:
            yield simulator, route
    finally:
        await simulator.close()


async def wait_ready(http, *, timeout=3):
    async with asyncio.timeout(timeout):
        while True:
            response = await http.get("/health")
            response.raise_for_status()
            if response.json()["device"]["ready"]:
                return response.json()
            await asyncio.sleep(0.01)
