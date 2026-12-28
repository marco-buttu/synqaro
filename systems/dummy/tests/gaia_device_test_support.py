"""Isolated configuration, real UDP peers and Device HTTP lifetimes."""

import asyncio
from datetime import datetime, timedelta, timezone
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


async def offline_broker(url, disconnected):
    """Keep unrelated tests isolated from any running local broker."""
    raise ConnectionError("Test broker unavailable")


@asynccontextmanager
async def device_http(endpoint, *, client_factory=None, clock=None,
                      broker_connector=offline_broker, registration=None, **overrides):
    with TemporaryDirectory() as directory:
        store = ConfigurationStore(Path(directory) / "device.json", "gaia-a")
        with store.locked():
            store.initialize(Settings.model_validate({
                "name": "gaia-a", "udp_host": endpoint[0], "udp_port": endpoint[1],
                **{group: {"acquisition_period_ms": 600000} for group in (
                    "drain_code", "gate_code", "enabled", "drain_current",
                    "reference_voltage", "adc_temperature", "status")},
                **overrides,
            }))
            factory_options = {} if client_factory is None else {"client_factory": client_factory}
            device = GaiaDevice(store, clock=clock, broker_connector=broker_connector, **factory_options)
            app = create_app(device, registration=registration)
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


class ManualClock:
    """Deterministic receipt and retention time; barriers control real UDP."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def utcnow(self):
        return datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=self.now)

    def advance(self, seconds):
        self.now += seconds


def requests(route):
    """Extract literal request commands without using the production codec."""
    return [p.data.decode("ascii").strip().removeprefix("#").rsplit(" ", 1)[0]
            for p in route.received if p.direction == "request"]
