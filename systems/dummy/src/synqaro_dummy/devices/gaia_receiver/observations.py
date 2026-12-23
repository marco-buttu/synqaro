"""Typed passive observations and local monotonic freshness."""

from datetime import datetime, timezone
import time
from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from .config import Timing


T = TypeVar("T")
Quality = Literal["valid", "stale", "invalid", "unavailable"]


class Observation(BaseModel, Generic[T]):
    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")
    value: T | None = None
    quality: Quality = "unavailable"
    acquired_at: Literal[None] = None
    received_at: str | None = None
    reason: str | None = "NOT_ACQUIRED"


Code = Annotated[int, Field(strict=True, ge=0, le=1023)]
ChannelIndex = Annotated[int, Field(ge=1, le=10)]
BoardIndex = Annotated[int, Field(ge=1, le=2)]


class CodeObservation(Observation[Code]):
    pass


class EnabledObservation(Observation[bool]):
    pass


class CurrentObservation(Observation[Literal[0, 25]]):
    value: Literal[0, 25] | None = Field(default=None, json_schema_extra={"x-unit": "mA"})


class VoltageObservation(Observation[Literal[2.5, 5.0]]):
    value: Literal[2.5, 5.0] | None = Field(default=None, json_schema_extra={"x-unit": "V"})


class TemperatureObservation(Observation[Literal[32, 34]]):
    value: Literal[32, 34] | None = Field(default=None, json_schema_extra={"x-unit": "Cel"})


class IndexedCode(CodeObservation):
    index: ChannelIndex


class IndexedEnabled(EnabledObservation):
    index: ChannelIndex


class IndexedCurrent(CurrentObservation):
    index: ChannelIndex


class IndexedVoltage(VoltageObservation):
    index: BoardIndex


class IndexedTemperature(TemperatureObservation):
    index: BoardIndex


class Sample(Generic[T]):
    """One authoritative value; passive views never refresh timestamps."""

    def __init__(self, model: type[Observation[T]]):
        self.model = model
        self.observation = model()
        self.receipt: float | None = None

    def set(self, *, value: T, now: float, received_at: str) -> None:
        self.observation = self.model(value=value, quality="valid",
                                      received_at=received_at, reason=None)
        self.receipt = now

    def invalidate(self, reason: str, *, unavailable: bool = False) -> None:
        quality = "unavailable" if unavailable or self.receipt is None else "invalid"
        self.observation = self.observation.model_copy(update={
            "value": None, "quality": quality, "reason": reason})

    def current(self, now: float, timing: Timing) -> Observation[T]:
        result = self.observation
        if result.quality == "valid" and now - self.receipt >= timing.stale_after_ms / 1000:
            return result.model_copy(update={"quality": "stale", "reason": "STALE"})
        return result

    def reusable(self, now: float, timing: Timing) -> bool:
        return (self.current(now, timing).quality == "valid" and timing.cache_ttl_ms > 0
                and now - self.receipt < timing.cache_ttl_ms / 1000)


class Description(BaseModel):
    name: str
    category: Literal["receiver"] = "receiver"
    hardware_model: Literal["fictitious_gaia_receiver"] = "fictitious_gaia_receiver"
    device_version: Literal["0.1.0"] = "0.1.0"
    api_version: Literal["1"] = "1"
    session_id: str
    openapi: Literal["/openapi.json"] = "/openapi.json"


class DeviceHealth(BaseModel):
    health: Literal["healthy", "degraded", "unhealthy"]
    ready: bool


class HardwareHealth(BaseModel):
    connected: bool
    health: Literal["unknown", "fault"]


class BrokerHealth(BaseModel):
    status: Literal["connected", "disconnected"]


class Health(BaseModel):
    device: DeviceHealth
    hardware: HardwareHealth
    nats: BrokerHealth


class Status(BaseModel):
    identity: Observation[str]
    board_name: Observation[str]
    current_fault_channels: tuple[int, ...] = ()
    last_known_fault_channels: tuple[int, ...] = ()
    write_inhibited_channels: tuple[int, ...] = ()
    unresolved_operation_ids: dict[int, str] = Field(default_factory=dict)


class Snapshot(BaseModel):
    session_id: str
    configuration_revision: int
    status: Status
    drain_code: tuple[IndexedCode, ...]
    gate_code: tuple[IndexedCode, ...]
    enabled: tuple[IndexedEnabled, ...]
    drain_current: tuple[IndexedCurrent, ...]
    reference_voltage: tuple[IndexedVoltage, ...]
    adc_temperature: tuple[IndexedTemperature, ...]


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def utcnow(self) -> datetime:
        return datetime.now(timezone.utc)


def utc(clock) -> str:
    return clock.utcnow().isoformat(timespec="microseconds").replace("+00:00", "Z")
