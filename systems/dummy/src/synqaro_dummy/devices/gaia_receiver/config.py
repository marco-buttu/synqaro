"""Private configuration and hot timing policy for the Gaia receiver Device."""

import ipaddress
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from synqaro.device.configuration import (
    ConfigurationStore as PrivateConfigurationStore, RevisionConflict, default_path,
)


Name = Annotated[str, Field(pattern=r"^[a-z0-9_-]{1,48}$")]
Period = Annotated[int, Field(strict=True, gt=0, le=86_400_000)]
TTL = Annotated[int, Field(strict=True, ge=0, le=86_400_000)]
Port = Annotated[int, Field(strict=True, ge=1, le=65535)]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
GROUPS = ("drain_code", "gate_code", "enabled", "drain_current",
          "reference_voltage", "adc_temperature", "status")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Timing(StrictModel):
    acquisition_period_ms: Period = 5000
    publication_period_ms: Period = 1000
    cache_ttl_ms: TTL = 500
    stale_after_ms: Period = 15000


class NonNullPatch(StrictModel):
    @model_validator(mode="after")
    def reject_null(self):
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Explicit null is not a configuration value")
        return self


class TimingPatch(NonNullPatch):
    acquisition_period_ms: Period | None = None
    publication_period_ms: Period | None = None
    cache_ttl_ms: TTL | None = None
    stale_after_ms: Period | None = None


def _check_loopback(host: str) -> None:
    try:
        address = ipaddress.IPv4Address(host)
    except ipaddress.AddressValueError:
        raise ValueError("Endpoint must be an explicit IPv4 loopback address") from None
    if not address.is_loopback or address == ipaddress.IPv4Address("127.255.255.255"):
        raise ValueError("Endpoint must be an explicit IPv4 loopback unicast address")


class Settings(StrictModel):
    name: Name
    hardware_model: Literal["fictitious_gaia_receiver"] = "fictitious_gaia_receiver"
    udp_host: str
    udp_port: Port
    udp_timeout_ms: Annotated[int, Field(strict=True, gt=0, le=60000)] = 500
    http_host: str = "127.0.0.1"
    http_port: Port = 8080
    nats_url: str = "nats://127.0.0.1:4222"
    drain_code: Timing = Field(default_factory=Timing)
    gate_code: Timing = Field(default_factory=Timing)
    enabled: Timing = Field(default_factory=Timing)
    drain_current: Timing = Field(default_factory=Timing)
    reference_voltage: Timing = Field(default_factory=Timing)
    adc_temperature: Timing = Field(default_factory=Timing)
    status: Timing = Field(default_factory=Timing)
    health_publication_period_ms: Period = 1000
    operation_retention_seconds: Annotated[int, Field(gt=0, le=31_536_000)] = 86400
    operation_retention_count: Annotated[int, Field(gt=0, le=1_000_000)] = 1000
    log_level: LogLevel = "INFO"

    @model_validator(mode="after")
    def validate_endpoints(self):
        for host in (self.udp_host, self.http_host):
            _check_loopback(host)
        if not self.nats_url.startswith("nats://") or any(
                c.isspace() or not c.isprintable() for c in self.nats_url):
            raise ValueError("Invalid NATS URL")
        if self.name == "all":
            raise ValueError("The name all is reserved")
        return self


class PublicConfiguration(StrictModel):
    configuration_revision: int
    drain_code: Timing
    gate_code: Timing
    enabled: Timing
    drain_current: Timing
    reference_voltage: Timing
    adc_temperature: Timing
    status: Timing
    health_publication_period_ms: Period
    operation_retention_seconds: int
    operation_retention_count: int


class ConfigurationPatch(NonNullPatch):
    configuration_revision: Annotated[int, Field(strict=True, gt=0)]
    drain_code: TimingPatch | None = None
    gate_code: TimingPatch | None = None
    enabled: TimingPatch | None = None
    drain_current: TimingPatch | None = None
    reference_voltage: TimingPatch | None = None
    adc_temperature: TimingPatch | None = None
    status: TimingPatch | None = None
    health_publication_period_ms: Period | None = None


class ConfigurationStore(PrivateConfigurationStore[Settings]):
    """Use the common atomic persistence and lifetime lock."""

    def __init__(self, path: Path, name: str):
        super().__init__(path, name, validate=Settings.model_validate,
                         serialize=lambda settings: settings.model_dump(mode="json"),
                         name_of=lambda settings: settings.name)

    def public(self) -> PublicConfiguration:
        settings = self.settings
        return PublicConfiguration(
            configuration_revision=self.revision,
            **{group: getattr(settings, group) for group in GROUPS},
            health_publication_period_ms=settings.health_publication_period_ms,
            operation_retention_seconds=settings.operation_retention_seconds,
            operation_retention_count=settings.operation_retention_count,
        )

    def patch(self, patch: ConfigurationPatch) -> PublicConfiguration:
        def candidate(current):
            updates = patch.model_dump(exclude_unset=True, exclude={"configuration_revision"})
            data = current.model_dump()
            for key, value in updates.items():
                if key in GROUPS:
                    data[key].update(value)
                else:
                    data[key] = value
            return data

        self.update(patch.configuration_revision, candidate)
        return self.public()
