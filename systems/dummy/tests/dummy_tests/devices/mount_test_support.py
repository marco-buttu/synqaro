"""Isolated mount hardware and Device contexts for behavior tests."""

from contextlib import asynccontextmanager

import httpx

from simquaro.config import InstanceConfig
from simquaro.configuration import InventoryEntry
from simquaro.server import HardwareServer
from synqaro_dummy.devices.mount.api import create_app
from synqaro_dummy.devices.mount.config import ConfigurationStore, Settings
from synqaro_dummy.devices.mount.state import MountState
from synqaro_dummy.hardware.fictitious_mount.config import MountConfig
from synqaro_dummy.hardware.fictitious_mount.model import FictitiousMountSimulator

from .publication_test_support import Broker

NAME = "antenna-a"
TARGET = "mount-a"


def entry(port, config=None, *, kind="simulator"):
    return InventoryEntry(InstanceConfig(TARGET, "fictitious_mount", "127.0.0.1", port,
                                         config or MountConfig(hardware_id=TARGET)), kind)


def settings(**overrides):
    return Settings(**{"name": NAME, "target": TARGET, "hardware_model": "fictitious_mount", **overrides})


def store_for(tmp_path):
    return ConfigurationStore(tmp_path / "antenna.json", NAME)


@asynccontextmanager
async def mount_hardware(*, clock=None):
    model = FictitiousMountSimulator(MountConfig(hardware_id=TARGET), clock=clock)
    server = HardwareServer(model, "127.0.0.1", 0)
    try:
        await server.start()
        yield model, server
    finally:
        await server.close()
        await model.close()


@asynccontextmanager
async def running_device(tmp_path, hardware_entry, *, broker=None, clock=None, passive=True,
                         **overrides):
    """Use real HTTP routing and control TCP; replace only the NATS transport."""
    broker = broker if broker is not None else Broker()
    store = store_for(tmp_path)
    with store.locked():
        if store.path.exists():
            store.load(expected_target=TARGET)
        else:
            store.initialize(settings(**overrides))
        device = MountState(store, hardware_entry, clock=clock, broker_connector=broker.connect)
        try:
            if not passive:
                await device.start()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                          base_url="http://test") as client:
                yield device, client, broker
        finally:
            await device.close()


def position_requests(device):
    return sum(event.kind == "tx" and event.verb == "get" and event.target == "position"
               for event in device.client.evidence)
