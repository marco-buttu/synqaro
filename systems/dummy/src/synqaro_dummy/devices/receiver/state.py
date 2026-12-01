"""Receiver observations acquired through the existing managed protocol client."""

import asyncio
from datetime import datetime
from decimal import Decimal
import logging
import re
from typing import Annotated, Generic, Literal, TypeVar
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from synqaro_protocol.client import LocalFailure
from synqaro_protocol.clock import SystemClock
from synqaro_dummy.hardware.fictitious_receiver.checks import client_factory


Quality = Literal["valid", "stale", "invalid", "unavailable"]
Frequency = Annotated[float, Field(ge=1, le=10, json_schema_extra={"x-unit": "GHz"})]
T = TypeVar("T")
LOGGER = logging.getLogger(__name__)


class Observation(BaseModel, Generic[T]):
    model_config = ConfigDict(frozen=True)
    value: T | None = None
    quality: Quality = "unavailable"
    acquired_at: str | None = None
    received_at: str | None = None
    reason: str | None = "NOT_ACQUIRED"


class StatusValue(BaseModel):
    model_config = ConfigDict(frozen=True)
    calibrated: bool | None
    activity: Literal["idle", "calibrating", "scanning", "unknown"]
    fault_codes: tuple[str, ...]
    boot_id: str


class Snapshot(BaseModel):
    session_id: str
    configuration_revision: int
    frequency: Observation[Frequency]
    status: Observation[StatusValue]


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


class Description(BaseModel):
    name: str
    category: Literal["receiver"] = "receiver"
    hardware_model: Literal["fictitious_receiver"] = "fictitious_receiver"
    device_version: Literal["0.1.0"] = "0.1.0"
    api_version: Literal["1"] = "1"
    session_id: str
    openapi: Literal["/openapi.json"] = "/openapi.json"


def utc(clock):
    return clock.utcnow().isoformat(timespec="microseconds").replace("+00:00", "Z")


def hardware_time(value):
    # Preserve the original fractional spelling; datetime is only a calendar check.
    if not isinstance(value, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?Z", value):
        return None
    try:
        datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    return value


class Sample:
    def __init__(self, model):
        self.model = model
        self.observation = model()
        self.receipt = None

    def set(self, *, value, now, received_at, acquired_at=None, reason=None):
        self.observation = self.model(value=value, quality="valid", acquired_at=acquired_at,
                                      received_at=received_at, reason=reason)
        self.receipt = now

    def invalidate(self, reason, *, unavailable=False):
        quality = "unavailable" if unavailable or self.receipt is None else "invalid"
        self.observation = self.observation.model_copy(update={"value": None, "quality": quality,
                                                               "reason": reason})

    def current(self, now, timing):
        result = self.observation
        if result.quality == "valid" and now - self.receipt >= timing.stale_after_ms / 1000:
            return result.model_copy(update={"quality": "stale", "reason": "STALE"})
        return result

    def reusable(self, now, timing):
        return (self.current(now, timing).quality == "valid" and timing.cache_ttl_ms > 0
                and now - self.receipt < timing.cache_ttl_ms / 1000)


class ReceiverState:
    """A single-process receiver owner; no hardware I/O in passive endpoints."""

    def __init__(self, store, entry, *, clock=None, factory=client_factory, broker_connector=None):
        if entry.kind != "simulator" or entry.config.model != "fictitious_receiver":
            raise ValueError("The receiver Device requires a fictitious_receiver simulator target")
        self.store = store
        self.target = entry.config
        self.clock = clock or SystemClock()
        self.factory = factory
        self.session_id = str(uuid4())
        self.frequency = Sample(Observation[Frequency])
        self.status = Sample(Observation[StatusValue])
        self.client = None
        self.boot_id = None
        self.hardware_health = "unknown"
        self._io = asyncio.Lock()
        self._tasks = []
        self._closing = False
        self._failed = False
        from .operations import ReceiverOperations
        self.operations = ReceiverOperations(self)
        from .publication import ReceiverPublisher
        self.publisher = ReceiverPublisher(self, **({"connector": broker_connector} if broker_connector else {}))

    def snapshot(self):
        now = self.clock.monotonic()
        settings = self.store.settings
        return Snapshot(session_id=self.session_id, configuration_revision=self.store.revision,
                        frequency=self.frequency.current(now, settings.frequency),
                        status=self.status.current(now, settings.status))

    def health(self):
        connected = bool(self.client and self.client.ready)
        known = self.snapshot().status.quality == "valid"
        broker_connected = self.publisher.connected
        software_health = ("unhealthy" if self._failed else
                           "healthy" if broker_connected and connected and known else "degraded")
        return Health(device=DeviceHealth(health=software_health,
                                          ready=bool(not self._failed and not self._closing and connected and known
                                                     and self.client.writes_enabled
                                                     and not (self.operations.active and
                                                         self.operations.active.operation.status == "unknown"))),
                      hardware=HardwareHealth(connected=connected,
                                              health=self.hardware_health if connected and known else "unknown"),
                      nats=BrokerHealth(status="connected" if broker_connected else "disconnected"))

    def description(self):
        return Description(name=self.store.name, session_id=self.session_id)

    def _log(self, level, event, **fields):
        LOGGER.log(level, event, extra={"device_fields": {"device_name": self.store.name,
                                                          "session_id": self.session_id, **fields}})

    def _invalidate_connection(self, reason):
        self.frequency.invalidate(reason)
        self.status.invalidate(reason)
        self.hardware_health = "unknown"

    async def _ensure_client(self):
        if self.client is not None and self.client.ready:
            return self.client
        if self.client is not None:
            await self.client.close()
        self.client = self.factory(self.target.host, self.target.port, self.target.settings, read_only=False)
        self.client.observe = self._observe
        try:
            await self.client.connect()
        except (LocalFailure, OSError):
            await self.client.close()
            self.client = None
            raise
        self._apply_boot(self.client.general.fields["boot_id"])
        self._log(logging.INFO, "hardware_connected", boot_id=self.boot_id)
        return self.client

    def _observe(self, event):
        if event.kind in ("disconnected", "framing"):
            self._invalidate_connection("CONNECTION_LOST")
            self._log(logging.WARNING, "hardware_connection_lost")
            record = self.operations.active
            if record is not None and record.operation.status in ("running", "cancelling"):
                self.operations._unknown(record, "CONNECTION_LOST")
            self.publisher.health_changed()

    def _apply_boot(self, boot_id):
        if self.boot_id is not None and boot_id != self.boot_id:
            self._invalidate_connection("HARDWARE_RESTARTED")
            self._log(logging.WARNING, "hardware_restarted", boot_id=boot_id)
            self.operations.hardware_restarted(boot_id)
        self.boot_id = boot_id

    def _receipt(self, client, response):
        for event in reversed(client.evidence):
            if event.kind == "rx" and event.request_id == response.request_id:
                return event.received_at.replace("+00:00", "Z")
        # This should not happen with the bounded, serialized read path. Do not
        # substitute a later wall-clock value for an unknown receipt timestamp.
        return None

    async def _read(self, group):
        sample = getattr(self, group)
        try:
            client = await self._ensure_client()
            response = await client.request("status" if group == "status" else "get",
                                            {} if group == "status" else {"name": "frequency"})
            # A reconnect may have occurred while the hardware reply was pending.
            if not client.ready:
                raise LocalFailure("DISCONNECTED")
            self._apply_boot(client.general.fields["boot_id"])
            received_at = self._receipt(client, response)
            if response.verb == "error":
                reason = response.fields.get("reason", response.fields.get("code", "HARDWARE_ERROR"))
                sample.invalidate(reason, unavailable=reason in ("CALIBRATING", "TUNING"))
                return
            if group == "frequency":
                client.contract.refresh_usable(("get", "frequency"), response)
                acquired_at = hardware_time(response.fields.get("sampled_at"))
                sample.set(value=float(Decimal(response.fields["value"].text)), now=self.clock.monotonic(),
                           received_at=received_at, acquired_at=acquired_at,
                           reason=None if acquired_at else "ACQUISITION_TIME_UNKNOWN")
            else:
                client.contract.validate_status(response)
                fields = response.fields
                self._apply_boot(fields["boot_id"])
                client.general = response
                previous = sample.observation.value
                value = StatusValue(calibrated=fields.get("calibrated"), activity=fields["activity"],
                                    fault_codes=tuple(fields["fault_codes"]), boot_id=fields["boot_id"])
                sample.set(value=value, now=self.clock.monotonic(), received_at=received_at)
                self.hardware_health = {"ok": "healthy", "fault": "fault", "unknown": "unknown"}[fields["health"]]
                if value.activity == "calibrating":
                    self.frequency.invalidate("CALIBRATING", unavailable=True)
                elif value.activity != "idle":
                    # An autonomous scan can change frequency between samples.
                    self.frequency.invalidate("AUTONOMOUS_ACTIVITY")
                elif "FREQUENCY_READ_FAILED" in value.fault_codes or "SYNTHESIZER_FAILURE" in value.fault_codes:
                    self.frequency.invalidate("FREQUENCY_READ_FAILED" if "FREQUENCY_READ_FAILED" in value.fault_codes
                                              else "SYNTHESIZER_FAILURE")
                if previous != value:
                    self._log(logging.INFO, "hardware_status_changed", activity=value.activity,
                              calibrated=value.calibrated, fault_codes=value.fault_codes)
        except (LocalFailure, OSError) as exc:
            reason = getattr(exc, "code", "COMMUNICATION_FAILURE")
            if self.client is None or not self.client.ready:
                self._invalidate_connection(reason)
            else:
                sample.invalidate(reason)
            self._log(logging.WARNING, "acquisition_failed", group=group, code=reason)
        finally:
            self.publisher.health_changed()

    async def acquire(self, group, *, fresh=True):
        async with self._io:
            if group == "frequency" and not fresh:
                status = self.snapshot().status
                if (self.operations.active is None and status.quality == "valid" and status.value.activity == "idle"
                        and self.client and self.client.ready
                        and self.frequency.reusable(self.clock.monotonic(), self.store.settings.frequency)):
                    return self.snapshot().frequency
            await self._read(group)
            return getattr(self.snapshot(), group)

    async def _periodic(self, group):
        try:
            next_at = self.clock.monotonic()
            while not self._closing:
                await self.clock.sleep(max(0, next_at - self.clock.monotonic()))
                if self._closing:
                    return
                await self.acquire(group)
                period = getattr(self.store.settings, group).acquisition_period_ms / 1000
                next_at += period
                now = self.clock.monotonic()
                if next_at < now:
                    # Advance to the next scheduled instant, never queue missed ticks.
                    next_at += (int((now - next_at) / period) + 1) * period
        except asyncio.CancelledError:
            raise
        except Exception:
            self._failed = True
            self._invalidate_connection("INTERNAL_ACQUISITION_FAILURE")
            self._log(logging.ERROR, "acquisition_task_failed", group=group)
            self.publisher.health_changed()

    async def _track_operations(self):
        try:
            while not self._closing:
                await self.clock.sleep(.2)
                await self.operations.poll()
        except asyncio.CancelledError:
            raise
        except Exception:
            self._failed = True
            self._log(logging.ERROR, "operation_tracking_failed")
            self.publisher.health_changed()

    async def start(self):
        if self._tasks:
            raise RuntimeError("Device already started")
        self._tasks = [asyncio.create_task(self._periodic(group), name=f"receiver-{group}")
                       for group in ("status", "frequency")]
        self._tasks.append(asyncio.create_task(self._track_operations(), name="receiver-operations"))
        self.publisher.start()

    async def close(self):
        self._closing = True
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        await self.operations.close()
        await self.publisher.close()
        if self.client is not None:
            await self.client.close()
            self.client = None
