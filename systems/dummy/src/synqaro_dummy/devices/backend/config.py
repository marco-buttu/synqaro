"""Backend Device policy and explicit, atomic instance-file provisioning."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


from synqaro.device.configuration import (
    ConfigurationStore as PrivateConfigurationStore, RevisionConflict, configuration_hash, default_path,
)


Name = Annotated[str, Field(pattern=r"^[a-z0-9_-]{1,48}$")]
Period = Annotated[int, Field(strict=True, gt=0, le=86_400_000)]
TTL = Annotated[int, Field(strict=True, ge=0, le=86_400_000)]
Port = Annotated[int, Field(strict=True, ge=1, le=65535)]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Timing(StrictModel):
    acquisition_period_ms: Period = 1000
    publication_period_ms: Period = 1000
    cache_ttl_ms: TTL = 500
    stale_after_ms: Period = 3000


class TimingPatch(StrictModel):
    acquisition_period_ms: Period | None = None
    publication_period_ms: Period | None = None
    cache_ttl_ms: TTL | None = None
    stale_after_ms: Period | None = None

    @model_validator(mode="after")
    def reject_null(self):
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Explicit null is not a configuration value")
        return self


class Settings(StrictModel):
    hardware_model: Literal["fictitious_backend"]
    name: Name
    target: Name
    http_host: str = "127.0.0.1"
    http_port: Port = 8080
    nats_url: str = "nats://127.0.0.1:4222"
    settings: Timing = Field(default_factory=Timing)
    status: Timing = Field(default_factory=lambda: Timing(
        acquisition_period_ms=500, publication_period_ms=500, cache_ttl_ms=250, stale_after_ms=1500))
    diagnostics: Timing = Field(default_factory=Timing)
    health_publication_period_ms: Period = 1000
    operation_monitor_period_ms: Period = 500
    operation_retention_seconds: Annotated[int, Field(gt=0, le=31_536_000)] = 86400
    operation_retention_count: Annotated[int, Field(gt=0, le=1_000_000)] = 1000
    log_level: LogLevel = "INFO"

    @model_validator(mode="after")
    def validate_endpoints(self):
        if not self.http_host or not self.http_host.isascii() or any(
                not c.isprintable() or c.isspace() for c in self.http_host):
            raise ValueError("Invalid HTTP host")
        if not self.nats_url.startswith("nats://") or any(c.isspace() for c in self.nats_url):
            raise ValueError("Invalid NATS URL")
        if self.name == "all":
            raise ValueError("The name all is reserved")
        return self


class PublicConfiguration(StrictModel):
    configuration_revision: int
    settings: Timing
    status: Timing
    diagnostics: Timing
    health_publication_period_ms: Period
    operation_monitor_period_ms: Period
    operation_retention_seconds: int
    operation_retention_count: int
    log_level: LogLevel


class ConfigurationPatch(StrictModel):
    configuration_revision: Annotated[int, Field(strict=True, gt=0)]
    settings: TimingPatch | None = None
    status: TimingPatch | None = None
    diagnostics: TimingPatch | None = None
    health_publication_period_ms: Period | None = None
    operation_monitor_period_ms: Period | None = None
    operation_retention_seconds: Annotated[int, Field(strict=True, gt=0, le=31_536_000)] | None = None
    operation_retention_count: Annotated[int, Field(strict=True, gt=0, le=1_000_000)] | None = None
    log_level: LogLevel | None = None

    @model_validator(mode="after")
    def reject_null(self):
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("Explicit null is not a configuration value")
        return self


def settings_hash(settings):
    return configuration_hash(settings.model_dump(mode="json"))


class ConfigurationStore(PrivateConfigurationStore[Settings]):
    """Model-specific configuration policy using the shared private store."""

    def __init__(self, path, name):
        super().__init__(path, name, validate=Settings.model_validate,
                         serialize=lambda settings: settings.model_dump(mode="json"),
                         name_of=lambda settings: settings.name)

    def load(self, *, expected_target=None):
        def check(settings):
            if expected_target is not None and settings.target != expected_target:
                raise ValueError("Device target changed during selection; retry")

        return super().load(check=check)

    def public(self):
        s = self.settings
        return PublicConfiguration(configuration_revision=self.revision, settings=s.settings,
                                   status=s.status, diagnostics=s.diagnostics,
                                   health_publication_period_ms=s.health_publication_period_ms,
                                   operation_monitor_period_ms=s.operation_monitor_period_ms,
                                   operation_retention_seconds=s.operation_retention_seconds,
                                   operation_retention_count=s.operation_retention_count,
                                   log_level=s.log_level)

    def patch(self, patch):
        def candidate(current):
            updates = patch.model_dump(exclude_unset=True, exclude={"configuration_revision"})
            data = current.model_dump()
            for key, value in updates.items():
                if key in ("settings", "status", "diagnostics"):
                    data[key].update(value)
                else:
                    data[key] = value
            return data

        self.update(patch.configuration_revision, candidate)
        return self.public()
