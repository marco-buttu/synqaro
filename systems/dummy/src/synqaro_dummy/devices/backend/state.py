"""Backend Device process identity and lifecycle; hardware state follows in phase 3."""

import logging
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel


LOGGER = logging.getLogger(__name__)


class Description(BaseModel):
    name: str
    category: Literal["backend"] = "backend"
    hardware_model: Literal["fictitious_backend"] = "fictitious_backend"
    device_version: Literal["0.1.0"] = "0.1.0"
    api_version: Literal["1"] = "1"
    session_id: str
    openapi: Literal["/openapi.json"] = "/openapi.json"


class DeviceHealth(BaseModel):
    health: Literal["healthy", "degraded", "unhealthy"]
    ready: bool


class HardwareHealth(BaseModel):
    connected: bool
    health: Literal["healthy", "fault", "unknown"]


class BrokerHealth(BaseModel):
    status: Literal["connected", "disconnected"]


class Health(BaseModel):
    device: DeviceHealth
    hardware: HardwareHealth
    nats: BrokerHealth


class BackendState:
    """One independent process. Do not claim hardware readiness before integration."""

    def __init__(self, store, entry):
        if entry.kind != "simulator" or entry.config.model != "fictitious_backend":
            raise ValueError("The backend Device requires a fictitious_backend simulator target")
        self.store = store
        self.target = entry.config
        self.session_id = str(uuid4())
        self._closing = False

    async def start(self):
        LOGGER.info("backend_device_started")

    async def close(self):
        if not self._closing:
            self._closing = True
            LOGGER.info("backend_device_stopped")

    def description(self):
        return Description(name=self.store.name, session_id=self.session_id)

    def health(self):
        # No control connection or NATS publisher exists in this phase.
        return Health(device=DeviceHealth(health="degraded", ready=False),
                      hardware=HardwareHealth(connected=False, health="unknown"),
                      nats=BrokerHealth(status="disconnected"))
