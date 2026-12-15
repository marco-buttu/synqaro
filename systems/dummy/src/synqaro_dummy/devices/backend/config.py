"""Backend Device policy and explicit, atomic instance-file provisioning."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class RevisionConflict(ValueError):
    pass


def default_path(name):
    if not re.fullmatch(r"[a-z0-9_-]{1,48}", name) or name == "all":
        raise ValueError("Invalid Device name")
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    base = xdg if xdg.is_absolute() else Path.home() / ".config"
    return base / "synqaro" / "devices" / f"{name}.json"


def settings_hash(settings):
    data = json.dumps(settings.model_dump(mode="json"), sort_keys=True,
                      separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _safe_file(fd):
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Device configuration must be a private regular file owned by this user (mode 0600)")


class ConfigurationStore:
    """One writer holds a local file lock for provisioning or Device lifetime."""

    def __init__(self, path, name):
        default_path(name)  # Validate independently of the selected path.
        self.path = Path(path).expanduser().absolute()
        self.name = name
        self.settings = None
        self.revision = None
        self._locked = False

    @contextmanager
    def locked(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.path.parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("Use a private Device configuration directory")
        fd = os.open(str(self.path) + ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            _safe_file(fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("Device configuration is already in use") from None
            self._locked = True
            yield self
        finally:
            self._locked = False
            os.close(fd)

    def _write(self, settings, revision, *, create=False):
        if not self._locked:
            raise RuntimeError("Configuration lock is required")
        record = {**settings.model_dump(mode="json"), "configuration_revision": revision,
                  "configuration_hash": settings_hash(settings)}
        fd, temporary = tempfile.mkstemp(prefix=".device-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(record, stream, indent=2, sort_keys=True, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            if create:
                # Atomic, exclusive creation: never overwrite an existing file.
                os.link(temporary, self.path)
            else:
                os.replace(temporary, self.path)
            self.settings, self.revision = settings, revision
        finally:
            Path(temporary).unlink(missing_ok=True)

    def initialize(self, settings):
        if settings.name != self.name:
            raise ValueError("Device name does not match configuration")
        self._write(settings, 1, create=True)

    def load(self, *, expected_target=None):
        if not self._locked:
            raise RuntimeError("Configuration lock is required")
        fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            _safe_file(stream.fileno())
            raw = stream.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError("Device configuration exceeds 1 MiB")
        data = json.loads(raw, object_pairs_hook=_unique)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        revision = data.pop("configuration_revision", None)
        fingerprint = data.pop("configuration_hash", None)
        if (type(revision) is not int or revision < 1 or not isinstance(fingerprint, str)
                or re.fullmatch(r"[0-9a-f]{64}", fingerprint) is None):
            raise ValueError("Invalid or missing configuration revision/hash metadata")
        try:
            settings = Settings.model_validate(data)
        except ValueError:
            # Pydantic errors may contain private endpoint strings.
            raise ValueError("Invalid Device configuration fields") from None
        if settings.name != self.name:
            raise ValueError("Device name does not match configuration")
        if expected_target is not None and settings.target != expected_target:
            raise ValueError("Device target changed during selection; retry")
        if fingerprint != settings_hash(settings):
            self._write(settings, revision + 1)
        else:
            self.settings, self.revision = settings, revision
        return self.settings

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
        if patch.configuration_revision != self.revision:
            raise RevisionConflict("Configuration revision mismatch")
        updates = patch.model_dump(exclude_unset=True, exclude={"configuration_revision"})
        data = self.settings.model_dump()
        for key, value in updates.items():
            if key in ("settings", "status", "diagnostics"):
                data[key].update(value)
            else:
                data[key] = value
        settings = Settings.model_validate(data)
        if settings != self.settings:
            self._write(settings, self.revision + 1)
        return self.public()
