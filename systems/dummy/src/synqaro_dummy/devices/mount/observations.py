"""Typed coherent mount observations and local monotonic freshness."""

from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from synqaro_dummy.profiles.fictitious_mount import decode_position


Quality = Literal["valid", "stale", "invalid", "unavailable"]
Azimuth = Annotated[float, Field(strict=True, ge=-180, le=180, allow_inf_nan=False,
    description="Azimuth in degrees, positive clockwise from north; no wrap",
    json_schema_extra={"x-unit": "deg"})]
Elevation = Annotated[float, Field(strict=True, ge=0, le=90, allow_inf_nan=False,
    description="Elevation in degrees above the horizon",
    json_schema_extra={"x-unit": "deg"})]
T = TypeVar("T")


class PositionValue(BaseModel):
    model_config = ConfigDict(frozen=True)
    azimuth: Azimuth
    elevation: Elevation


class Observation(BaseModel, Generic[T]):
    model_config = ConfigDict(frozen=True)
    value: T | None = None
    quality: Quality = "unavailable"
    acquired_at: str | None = None
    received_at: str | None = None
    reason: str | None = "NOT_ACQUIRED"
    code: str | None = None


class StatusValue(BaseModel):
    model_config = ConfigDict(frozen=True)
    health: Literal["ok", "fault", "unknown"]
    activity: Literal["idle", "moving", "unknown"]
    fault_codes: tuple[str, ...]
    boot_id: str
    booted_at: str | None = None


class MoveEvidence(BaseModel):
    model_config = ConfigDict(frozen=True)
    state: Literal["never_started", "unknown", "running", "cancelling", "succeeded", "failed", "cancelled"]
    started_at: str | None = None
    finished_at: str | None = None
    error_code: str | None = None
    received_at: str


class StatusState(BaseModel):
    general: Observation[StatusValue]
    move: Observation[MoveEvidence]
    tracking: Literal["none", "tracked", "untracked", "unknown"]
    operation_id: UUID | None = None


class Sample:
    """Local receipt age never replaces a hardware or Device UTC timestamp."""

    def __init__(self, model):
        self.model = model
        self.observation = model()
        self.receipt = None

    def set(self, value, now: float, received_at: str, *, acquired_at: str | None = None):
        self.observation = self.model(value=value, quality="valid", acquired_at=acquired_at,
                                      received_at=received_at, reason=None)
        self.receipt = now

    def invalidate(self, reason: str, *, code: str | None = None, unavailable: bool = False,
                   received_at: str | None = None):
        self.observation = self.model(quality="unavailable" if unavailable else "invalid",
                                      reason=reason, code=code, received_at=received_at)
        self.receipt = None

    def current(self, now: float, timing) -> Observation:
        observation = self.observation
        if observation.quality == "valid" and now - self.receipt >= timing.stale_after_ms / 1000:
            return observation.model_copy(update={"quality": "stale", "reason": "STALE"})
        return observation

    def reusable(self, now: float, timing) -> bool:
        return (self.current(now, timing).quality == "valid" and timing.cache_ttl_ms > 0
                and now - self.receipt < timing.cache_ttl_ms / 1000)


def position_value(response) -> tuple[PositionValue, str | None]:
    sample = decode_position(response)
    # The validated millidegree grid is safely representable as ordinary JSON
    # numbers at these bounds. Preserve the original hardware time string.
    value = PositionValue(azimuth=float(sample.azimuth), elevation=float(sample.elevation))
    return value, sample.sampled_at
