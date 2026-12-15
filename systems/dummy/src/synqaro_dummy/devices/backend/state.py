"""Backend Device control-plane observations and passive state."""

import asyncio
from decimal import Decimal
import logging
import re
from typing import Annotated, Generic, Literal, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from synqaro_protocol.client import LocalFailure
from synqaro_protocol.clock import SystemClock
from synqaro_protocol.codec import NumericToken
from synqaro_dummy.hardware.fictitious_backend.client import BackendClient
from synqaro_dummy.profiles.fictitious_backend import create_control_client, refresh_usable, validate_status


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


Quality = Literal["valid", "stale", "invalid", "unavailable"]
Bandwidth = Annotated[int, Field(strict=True, ge=100, le=1000, multiple_of=100,
                                 json_schema_extra={"x-unit": "MHz"})]
Channels = Literal[128, 256, 512, 1024, 2048, 4096]
IntegrationTime = Annotated[int, Field(strict=True, ge=100, le=10000,
                                       json_schema_extra={"x-unit": "ms"})]
SpectralResolution = Annotated[float, Field(gt=0, le=7.8125,
    description="Nominal channel width, not measured resolving power", json_schema_extra={"x-unit": "MHz"})]
Count = Annotated[int, Field(strict=True, ge=0)]
Occupancy = Annotated[int, Field(strict=True, ge=0, le=100)]
DataClients = Annotated[int, Field(strict=True, ge=0, le=4)]
AcquisitionId = Annotated[str, Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")]
T = TypeVar("T")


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
    activity: Literal["idle", "acquiring_single", "acquiring_continuous", "unknown"]
    fault_codes: tuple[str, ...]
    boot_id: str
    booted_at: str | None = None


class SettingsState(BaseModel):
    bandwidth: Observation[Bandwidth]
    channels: Observation[Channels]
    integration_time: Observation[IntegrationTime]
    spectral_resolution: Observation[SpectralResolution]


class StatusState(BaseModel):
    general: Observation[StatusValue]
    acquisition_id: Observation[AcquisitionId]


class DiagnosticsState(BaseModel):
    spectra_produced: Observation[Count]
    spectra_evicted: Observation[Count]
    buffer_occupancy: Observation[Occupancy]
    data_clients: Observation[DataClients]


class Snapshot(BaseModel):
    session_id: str
    configuration_revision: int
    settings: SettingsState
    status: StatusState
    diagnostics: DiagnosticsState


class DataEndpointResponse(BaseModel):
    host: str
    port: Annotated[int, Field(ge=1, le=65535)]
    hardware_id: str
    boot_id: str
    data_protocol_version: Literal[1] = 1


GROUPS = {
    "settings": ("bandwidth", "channels", "integration_time", "spectral_resolution"),
    "status": ("general", "acquisition_id"),
    "diagnostics": ("spectra_produced", "spectra_evicted", "buffer_occupancy", "data_clients"),
}
PROPERTY_GROUP = {name: group for group, names in GROUPS.items() for name in names}
OBSERVATION_TYPES = {
    "bandwidth": Observation[Bandwidth], "channels": Observation[Channels],
    "integration_time": Observation[IntegrationTime], "spectral_resolution": Observation[SpectralResolution],
    "general": Observation[StatusValue], "acquisition_id": Observation[AcquisitionId],
    "spectra_produced": Observation[Count], "spectra_evicted": Observation[Count],
    "buffer_occupancy": Observation[Occupancy], "data_clients": Observation[DataClients],
}


class Sample:
    """Keep local reuse age separate from public acquisition and receipt evidence."""

    def __init__(self, model):
        self.model = model
        self.observation = model()
        self.receipt = None

    def set(self, value, now, received_at):
        self.observation = self.model(value=value, quality="valid", acquired_at=None,
                                      received_at=received_at, reason=None)
        self.receipt = now

    def invalidate(self, reason, *, code=None, unavailable=False, received_at=None):
        quality = "unavailable" if unavailable or self.observation.quality == "unavailable" else "invalid"
        self.observation = self.model(quality=quality, reason=reason, code=code,
                                      received_at=received_at)
        self.receipt = None

    def current(self, now, timing):
        observation = self.observation
        if observation.quality == "valid" and now - self.receipt >= timing.stale_after_ms / 1000:
            return observation.model_copy(update={"quality": "stale", "reason": "STALE"})
        return observation

    def reusable(self, now, timing):
        return (self.current(now, timing).quality == "valid" and timing.cache_ttl_ms > 0
                and now - self.receipt < timing.cache_ttl_ms / 1000)


def property_value(name, response):
    """Validate the model-specific wire response before conversion or caching."""
    fields = response.fields
    unit = {"bandwidth": "MHz", "integration_time": "ms", "spectral_resolution": "MHz"}.get(name)
    required = {"name", "value"} | ({"unit"} if unit else set())
    if response.verb != "ok" or set(fields) != required or fields.get("name") != name or fields.get("unit") != unit:
        raise LocalFailure("UNUSABLE_PROPERTY", response.request_id)
    value = fields["value"]
    if name in ("bandwidth", "channels", "integration_time"):
        refresh_usable(("get", name), response)
        return int(value.text)
    if name == "acquisition_id":
        if not isinstance(value, str) or re.fullmatch(
                r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", value) is None:
            raise LocalFailure("UNUSABLE_PROPERTY", response.request_id)
        return value
    if not isinstance(value, NumericToken):
        raise LocalFailure("UNUSABLE_PROPERTY", response.request_id)
    if name == "spectral_resolution":
        number = Decimal(value.text)
        if not number.is_finite() or not Decimal("0.0244140625") <= number <= Decimal("7.8125"):
            raise LocalFailure("UNUSABLE_PROPERTY", response.request_id)
        return float(number)
    if re.fullmatch(r"[0-9]+", value.text) is None:
        raise LocalFailure("UNUSABLE_PROPERTY", response.request_id)
    number = int(value.text)
    if ((name == "buffer_occupancy" and number > 100) or
            (name == "data_clients" and number > 4)):
        raise LocalFailure("UNUSABLE_PROPERTY", response.request_id)
    return number


class BackendState:
    """Own one managed control connection and independently sampled observations."""

    def __init__(self, store, entry, *, clock=None, factory=create_control_client, broker_connector=None):
        if entry.kind != "simulator" or entry.config.model != "fictitious_backend":
            raise ValueError("The backend Device requires a fictitious_backend simulator target")
        self.store = store
        self.target = entry.config
        self.clock = clock or SystemClock()
        self.factory = factory
        self.session_id = str(uuid4())
        self.samples = {name: Sample(model) for name, model in OBSERVATION_TYPES.items()}
        self.client = None
        self.boot_id = None
        self._descriptor = None
        self._io = asyncio.Lock()
        self._tasks = []
        self._closing = False
        self._failed = False
        from .operations import BackendOperations
        self.operations = BackendOperations(self)
        from .publication import BackendPublisher
        self.publisher = BackendPublisher(self, **({"connector": broker_connector} if broker_connector else {}))

    def _log(self, level, event, **fields):
        LOGGER.log(level, event, extra={"device_fields": {"device_name": self.store.name,
                                                          "session_id": self.session_id, **fields}})

    def _invalidate(self, reason):
        for sample in self.samples.values():
            sample.invalidate(reason)
        self._descriptor = None
        self.publisher.health_changed()

    def _observe(self, event):
        if event.kind in ("disconnected", "framing"):
            self._invalidate("CONNECTION_LOST")
            self._log(logging.WARNING, "hardware_connection_lost", code=event.message)

    def _connected(self):
        return bool(self.client and self.client.ready)

    def _consistent(self):
        return self._connected() and self._descriptor is self.client.descriptor

    def _apply_boot(self, boot_id):
        if self.boot_id is not None and boot_id != self.boot_id:
            self._invalidate("HARDWARE_RESTARTED")
            self._log(logging.WARNING, "hardware_restarted", boot_id=boot_id)
        self.boot_id = boot_id

    def _current(self, name):
        sample = self.samples[name]
        if not self._consistent() and sample.observation.quality in ("valid", "stale"):
            # A disconnected or replaced session cannot provide reusable evidence.
            return sample.observation.model_copy(update={"value": None, "quality": "invalid",
                "reason": "CONNECTION_LOST", "acquired_at": None, "received_at": None})
        return sample.current(self.clock.monotonic(), getattr(self.store.settings, PROPERTY_GROUP[name]))

    def snapshot(self):
        return Snapshot(session_id=self.session_id, configuration_revision=self.store.revision,
                        settings=SettingsState(**{n: self._current(n) for n in GROUPS["settings"]}),
                        status=StatusState(**{n: self._current(n) for n in GROUPS["status"]}),
                        diagnostics=DiagnosticsState(**{n: self._current(n) for n in GROUPS["diagnostics"]}))

    def description(self):
        return Description(name=self.store.name, session_id=self.session_id)

    def health(self):
        connected = self._connected()
        general = self._current("general")
        hardware_health = "unknown"
        if connected and general.quality == "valid":
            hardware_health = {"ok": "healthy", "fault": "fault", "unknown": "unknown"}[general.value.health]
        # NATS is not a precondition for hardware commands. Readiness requires
        # verified control evidence; individual commands enforce their own state restrictions.
        active = self.operations.active
        ready = bool(not self._failed and not self._closing and connected and self.client.writes_enabled
                     and general.quality == "valid" and general.value.activity != "unknown"
                     and "STOP_TIMEOUT" not in general.value.fault_codes
                     and all(self._current(n).quality == "valid" for n in GROUPS["settings"])
                     and not (active and (active.operation.status == "unknown" or active.operation.name == "reboot")))
        broker_connected = self.publisher.connected
        process_health = ("unhealthy" if self._failed else
                          "healthy" if broker_connected and connected and general.quality == "valid" else "degraded")
        return Health(device=DeviceHealth(health=process_health, ready=ready),
                      hardware=HardwareHealth(connected=connected, health=hardware_health),
                      nats=BrokerHealth(status="connected" if broker_connected else "disconnected"))

    async def _ensure_client(self):
        if self._closing:
            raise LocalFailure("CLOSED")
        if self._connected():
            return self.client
        if self.client is not None:
            await self.client.close()
        self._invalidate("CONNECTION_LOST")
        self.client = self.factory(self.target.host, self.target.port,
                                   expected_hardware_id=self.target.settings.hardware_id,
                                   clock=self.clock, read_only=False, observe=self._observe)
        try:
            await self.client.connect()
        except BaseException:
            await self.client.close()
            self.client = None
            raise
        self._log(logging.INFO, "hardware_connected")
        return self.client

    async def _request(self, client, verb, fields=None):
        descriptor = client.descriptor
        # Only use evidence received during this request. Request IDs can be
        # reused after a reconnect; a duplicate response is not a new sample.
        marker = client.evidence[-1] if client.evidence else None
        response = await client.request(verb, fields)
        if not client.ready or client.descriptor is not descriptor:
            raise LocalFailure("DISCONNECTED", response.request_id)
        evidence = list(client.evidence)
        if marker is not None:
            evidence = next((evidence[i + 1:] for i, event in enumerate(evidence)
                             if event is marker), [])
        receipt = next((event.received_at.replace("+00:00", "Z") for event in evidence
                        if event.kind == "rx" and event.request_id == response.request_id), None)
        return response, receipt

    async def _read_status(self):
        client = await self._ensure_client()
        if self._descriptor is not client.descriptor:
            self._invalidate("CONTROL_SESSION_CHANGED")
        response, receipt = await self._request(client, "status")
        validate_status(response)
        fields = response.fields
        previous = self.samples["general"].observation.value
        self._apply_boot(fields["boot_id"])
        self._descriptor = client.descriptor
        client.general = response
        value = StatusValue(health=fields["health"], activity=fields["activity"],
                            fault_codes=tuple(fields["fault_codes"]), boot_id=fields["boot_id"],
                            booted_at=fields.get("booted_at"))
        self.samples["general"].set(value, self.clock.monotonic(), receipt)
        identity = self.samples["acquisition_id"]
        if value.activity == "idle":
            # Do not replace actual property-error evidence with an inference.
            if not (previous and previous.activity == "idle" and previous.boot_id == value.boot_id
                    and identity.observation.code == "VALUE_UNAVAILABLE"
                    and identity.observation.reason == "NO_ACTIVE_ACQUISITION"):
                identity.invalidate("IDLE_STATUS", unavailable=True)
        elif previous is None or previous.activity != value.activity or previous.boot_id != value.boot_id:
            identity.invalidate("ACTIVITY_CHANGED")
        self.publisher.health_changed()
        return client

    async def _read_property(self, client, name):
        sample = self.samples[name]
        try:
            if not self._consistent():
                raise LocalFailure("DISCONNECTED")
            response, receipt = await self._request(client, "get", {"name": name})
            if response.verb == "error":
                code = response.fields.get("code", "HARDWARE_ERROR")
                reason = response.fields.get("reason", code)
                sample.invalidate(reason, code=code, unavailable=code == "VALUE_UNAVAILABLE", received_at=receipt)
                return
            value = property_value(name, response)
            sample.set(value, self.clock.monotonic(), receipt)
        except (LocalFailure, OSError) as exc:
            reason = getattr(exc, "code", "COMMUNICATION_FAILURE")
            if not self._consistent():
                self._invalidate(reason)
            else:
                sample.invalidate(reason, code=reason)
            self._log(logging.WARNING, "property_read_failed", property=name, code=reason)
        finally:
            self.publisher.health_changed()

    async def _status_or_none(self):
        try:
            return await self._read_status()
        except (LocalFailure, OSError) as exc:
            reason = getattr(exc, "code", "COMMUNICATION_FAILURE")
            self._invalidate(reason)
            self._log(logging.WARNING, "status_read_failed", code=reason)
            return None

    async def acquire(self, name, *, fresh=False):
        async with self._io:
            timing = getattr(self.store.settings, PROPERTY_GROUP[name])
            if (not fresh and self._consistent() and self._current("general").quality == "valid"
                    and self.samples[name].reusable(self.clock.monotonic(), timing)):
                return self._current(name)
            client = await self._status_or_none()
            if client is not None and name != "general":
                await self._read_property(client, name)
            return self._current(name)

    async def acquire_group(self, group):
        async with self._io:
            client = await self._status_or_none()
            if client is None:
                return
            for name in GROUPS[group]:
                if name != "general":
                    await self._read_property(client, name)
                    if not self._consistent():
                        return

    async def data_endpoint(self):
        async with self._io:
            try:
                client = await self._read_status()
                # Reuse the library's fresh descriptor/status validation on the
                # same control connection. This creates no SQDP subscription.
                endpoint = await BackendClient(client).discover_data_endpoint()
                self._apply_boot(endpoint.boot_id)
                return DataEndpointResponse(host=endpoint.host, port=endpoint.port,
                    hardware_id=endpoint.hardware_id, boot_id=endpoint.boot_id)
            except (LocalFailure, OSError):
                self._invalidate("DATA_ENDPOINT_UNVERIFIED")
                raise

    async def _periodic(self, group):
        try:
            next_at = self.clock.monotonic()
            while not self._closing:
                await self.clock.sleep(max(0, next_at - self.clock.monotonic()))
                if self._closing:
                    return
                await self.acquire_group(group)
                period = getattr(self.store.settings, group).acquisition_period_ms / 1000
                next_at += period
                now = self.clock.monotonic()
                if next_at < now:
                    next_at += (int((now - next_at) / period) + 1) * period
        except asyncio.CancelledError:
            raise
        except Exception:
            self._failed = True
            self._invalidate("INTERNAL_ACQUISITION_FAILURE")
            LOGGER.exception("acquisition_task_failed", extra={"device_fields": {"group": group}})

    async def _monitor_operations(self):
        try:
            while not self._closing:
                await self.clock.sleep(self.store.settings.operation_monitor_period_ms / 1000)
                if not self._closing:
                    await self.operations.poll()
        except asyncio.CancelledError:
            raise
        except Exception:
            self._failed = True
            self._invalidate("INTERNAL_OPERATION_MONITOR_FAILURE")
            LOGGER.exception("operation_monitor_failed")

    async def start(self):
        if not self._tasks and not self._closing:
            self._tasks = [asyncio.create_task(self._periodic(group)) for group in GROUPS]
            self._tasks.append(asyncio.create_task(self._monitor_operations()))
            self.publisher.start()
            LOGGER.info("backend_device_started")

    async def close(self):
        if not self._closing:
            self._closing = True
            await self.publisher.close()
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            await self.operations.close()
            async with self._io:
                if self.client is not None:
                    await self.client.close()
                    self.client = None
                self._invalidate("DEVICE_STOPPED")
            LOGGER.info("backend_device_stopped")
