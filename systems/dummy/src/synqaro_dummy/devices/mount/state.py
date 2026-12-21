"""Concrete mount Device connection, observations and independent acquisition."""

import asyncio
from collections import deque
import logging
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from synqaro_protocol.client import LocalFailure
from synqaro_protocol.clock import SystemClock
from synqaro_protocol.codec import Response
from synqaro_dummy.hardware.fictitious_mount.client import MountClient
from synqaro_dummy.profiles.fictitious_mount import CONTROL_LIMITS, validate_move_status, validate_status

from .observations import MoveEvidence, Observation, PositionValue, Sample, StatusState, StatusValue, position_value
from .publication import MountPublisher, STATE_GROUPS
from .operations import MountOperations


LOGGER = logging.getLogger(__name__)


class Description(BaseModel):
    name: str
    category: Literal["mount"] = "mount"
    hardware_model: Literal["fictitious_mount"] = "fictitious_mount"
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


class Snapshot(BaseModel):
    session_id: str
    configuration_revision: int
    position: Observation[PositionValue]
    status: StatusState


class MountState:
    """Own the mount's sole managed control connection and passive state."""

    def __init__(self, store, entry, *, clock=None, factory=MountClient.connect, broker_connector=None):
        if entry.kind != "simulator" or entry.config.model != "fictitious_mount":
            raise ValueError("The mount Device requires a fictitious_mount simulator target")
        self.store = store
        self.target = entry.config
        self.clock = clock or SystemClock()
        self.factory = factory
        self.session_id = str(uuid4())
        self.samples = {"position": Sample(Observation[PositionValue]),
                        "general": Sample(Observation[StatusValue]),
                        "move": Sample(Observation[MoveEvidence])}
        self.client: MountClient | None = None
        self.boot_id: str | None = None
        self._descriptor = None
        self._generation = 0
        # Capture the monotonic receipt instant in the existing client's
        # evidence callback, not when the request coroutine resumes.
        self._rx_receipts = deque(maxlen=256)
        self._received_monotonic: float | None = None
        self._next_connect_at = None
        self._connect_error = None
        self._io = asyncio.Lock()
        self._tasks = []
        self._closing = False
        self._failed = False
        self.publisher = MountPublisher(self, **({"connector": broker_connector} if broker_connector else {}))
        self.operations = MountOperations(self)

    def _log(self, level, event, **fields):
        LOGGER.log(level, event, extra={"device_fields": {"device_name": self.store.name,
                                                          "session_id": self.session_id, **fields}})

    def _invalidate(self, reason):
        self._generation += 1
        self._descriptor = None
        for sample in self.samples.values():
            sample.invalidate(reason, unavailable=sample.observation.quality == "unavailable")
        self.publisher.health_changed()

    def _observe(self, event):
        if event.kind == "rx":
            self._rx_receipts.append((event, self.clock.monotonic()))
        if event.kind in ("disconnected", "framing", "incompatible_descriptor"):
            reason = "INCOMPATIBLE_DESCRIPTOR" if event.kind == "incompatible_descriptor" else "CONNECTION_LOST"
            self._invalidate(reason)
            self._log(logging.WARNING, "hardware_evidence_invalidated", code=reason)

    def _connected(self):
        return bool(self.client and self.client.ready)

    def _consistent(self):
        return self._connected() and self._descriptor is self.client.descriptor

    def _apply_boot(self, boot_id):
        if self.boot_id is not None and self.boot_id != boot_id:
            self._invalidate("HARDWARE_RESTARTED")
            self._log(logging.WARNING, "hardware_restarted", boot_id=boot_id)
        self.boot_id = boot_id

    def _current(self, name):
        sample = self.samples[name]
        if not self._consistent() and sample.observation.quality in ("valid", "stale"):
            return sample.model(quality="invalid", reason="CONTROL_SESSION_CHANGED")
        timing = self.store.settings.position if name == "position" else self.store.settings.status
        return sample.current(self.clock.monotonic(), timing)

    def _status(self):
        general = self._current("general")
        move = self._current("move")
        tracking, operation_id = self.operations.tracking()
        return StatusState(general=general, move=move, tracking=tracking, operation_id=operation_id)

    def snapshot(self) -> Snapshot:
        return Snapshot(session_id=self.session_id, configuration_revision=self.store.revision,
                        position=self._current("position"), status=self._status())

    def description(self) -> Description:
        return Description(name=self.store.name, session_id=self.session_id)

    def health(self) -> Health:
        connected = self._connected()
        general = self._current("general")
        hardware_health = "unknown"
        if connected and general.quality == "valid":
            hardware_health = {"ok": "healthy", "fault": "fault", "unknown": "unknown"}[general.value.health]
        # Read-path, clock and movement faults do not themselves imply an
        # unavailable control connection. Future commands check their own
        # state-specific preconditions.
        ready = bool(not self._failed and not self._closing and connected and self.client.writes_enabled
                     and general.quality == "valid" and general.value.activity != "unknown"
                     and self._status().tracking != "unknown")
        broker_connected = self.publisher.connected
        process_health = ("unhealthy" if self._failed else "healthy" if
                          broker_connected and connected and general.quality == "valid" else "degraded")
        return Health(device=DeviceHealth(health=process_health, ready=ready),
                      hardware=HardwareHealth(connected=connected, health=hardware_health),
                      nats=BrokerHealth(status="connected" if broker_connected else "disconnected"))

    async def _ensure_client(self) -> MountClient:
        if self._closing:
            raise LocalFailure("CLOSED")
        if self.client is not None:
            # Preserve the managed client's automatic recovery and uncertainty
            # evidence. Replacing it while it recovers would bypass its write
            # restrictions and could create overlapping control connections.
            if not self.client.ready:
                previous = self.samples["general"].observation.reason
                code = previous if previous in ("CONNECTION_LOST", "INCOMPATIBLE_DESCRIPTOR") else "CONTROL_NOT_READY"
                raise LocalFailure(code)
            return self.client
        now = self.clock.monotonic()
        if self._next_connect_at is not None and now < self._next_connect_at:
            raise LocalFailure(self._connect_error)
        try:
            client = await self.factory(self.target.host, self.target.port,
                                        expected_hardware_id=self.target.settings.hardware_id,
                                        clock=self.clock, read_only=False, observe=self._observe)
        except (LocalFailure, OSError) as exc:
            self._next_connect_at = self.clock.monotonic() + CONTROL_LIMITS.reconnect_pause
            self._connect_error = getattr(exc, "code", "COMMUNICATION_FAILURE")
            raise
        self.client = client
        self._next_connect_at = None
        self._connect_error = None
        self._log(logging.INFO, "hardware_connected")
        return client

    async def _request(self, client: MountClient, verb: str, fields: dict | None = None) -> tuple[Response, str]:
        descriptor = client.descriptor
        generation = self._generation
        evidence = client.evidence
        marker = evidence[-1] if evidence else None
        response = await client.request(verb, fields)
        # Reboot deliberately disconnects the verified control session after
        # acceptance. A correlated response already received from that session
        # remains evidence, even if EOF won the coroutine scheduling race.
        changed = generation != self._generation or not client.ready or client.descriptor is not descriptor
        if self._closing or client is not self.client or (changed and verb != "reboot"):
            raise LocalFailure("CONTROL_SESSION_CHANGED", response.request_id)
        evidence = client.evidence
        if marker is not None:
            evidence = next((evidence[index + 1:] for index, item in enumerate(evidence) if item is marker), ())
        # Match this request's actual received frame, not a cache or an
        # unrelated/old response that happened to share a wire request ID.
        received = next((event for event in evidence
                         if event.kind == "rx" and event.request_id == response.request_id
                         and event.verb == verb and event.target == (fields or {}).get("name")), None)
        monotonic = next((at for event, at in reversed(self._rx_receipts) if event is received), None)
        if received is None or monotonic is None:
            raise LocalFailure("RECEIPT_UNVERIFIED", response.request_id)
        self._received_monotonic = monotonic
        return response, received.received_at.replace("+00:00", "Z")

    async def _read_status(self) -> MountClient:
        client = await self._ensure_client()
        if self._descriptor is not client.descriptor:
            self._invalidate("CONTROL_SESSION_CHANGED")
        response, receipt = await self._request(client, "status")
        validate_status(response)
        fields = response.fields
        self._apply_boot(fields["boot_id"])
        self._descriptor = client.descriptor
        value = StatusValue(health=fields["health"], activity=fields["activity"],
                            fault_codes=tuple(fields["fault_codes"]), boot_id=fields["boot_id"],
                            booted_at=fields.get("booted_at"))
        self.samples["general"].set(value, self._received_monotonic, receipt)
        if "POSITION_READ_FAILED" in value.fault_codes:
            # This known invalidation overrides the position TTL immediately.
            self.samples["position"].invalidate("POSITION_READ_FAILED", code="POSITION_READ_FAILED",
                                                unavailable=True)
        self.publisher.health_changed()
        return client

    async def _read_named(self, client: MountClient) -> MoveEvidence:
        response, receipt = await self._request(client, "status", {"name": "move"})
        if response.verb == "error":
            raise LocalFailure(response.fields.get("code", "HARDWARE_ERROR"), response.request_id)
        validate_move_status(response)
        fields = response.fields
        value = MoveEvidence(state=fields["state"], started_at=fields.get("started_at"),
                             finished_at=fields.get("finished_at"), error_code=fields.get("error_code"),
                             received_at=receipt)
        self.samples["move"].set(value, self._received_monotonic, receipt)
        self.publisher.health_changed()
        return value

    def _read_failed(self, name, exc):
        code = getattr(exc, "code", "COMMUNICATION_FAILURE")
        sample = self.samples[name]
        previous = sample.observation
        if not self._consistent() or name == "general":
            self._invalidate(code)
        else:
            sample.invalidate(code, code=code)
        if previous.reason != code:
            self._log(logging.WARNING, "mount_observation_failed", property=name, code=code)
        self.publisher.health_changed()

    async def _status_or_none(self):
        try:
            return await self._read_status()
        except (LocalFailure, OSError) as exc:
            self._read_failed("general", exc)
            return None

    async def _read_position(self, client):
        sample = self.samples["position"]
        try:
            if not self._consistent():
                raise LocalFailure("CONTROL_SESSION_CHANGED")
            response, receipt = await self._request(client, "get", {"name": "position"})
            if response.verb == "error":
                code = response.fields.get("code", "HARDWARE_ERROR")
                if sample.observation.code != code:
                    self._log(logging.WARNING, "mount_observation_failed", property="position", code=code)
                sample.invalidate(code, code=code, unavailable=True, received_at=receipt)
                return
            value, acquired_at = position_value(response)
            sample.set(value, self._received_monotonic, receipt, acquired_at=acquired_at)
        except (LocalFailure, OSError) as exc:
            self._read_failed("position", exc)
        finally:
            self.publisher.health_changed()

    async def _acquire_locked(self, group):
        if group == "status":
            client = await self._status_or_none()
            if client is not None:
                try:
                    await self._read_named(client)
                except (LocalFailure, OSError) as exc:
                    self._read_failed("move", exc)
        elif group == "position":
            if self.operations.position_blocked():
                # Revalidate the boot without reading old-boot position. The
                # operation monitor and acquisition remain independent.
                await self._status_or_none()
                if self.operations.position_blocked():
                    return
            # Bootstrap/revalidate a changed connection once. Do not poll
            # status (or any other group) for each 20 Hz position acquisition.
            client = self.client if self._consistent() else await self._status_or_none()
            if client is not None:
                await self._read_position(client)
        else:
            raise ValueError("Unknown mount observation group")

    async def acquire(self, group: Literal["position", "status"], *, fresh: bool = False) -> Observation | StatusState:
        async with self._io:
            if group == "position":
                if fresh or not self._consistent() or not self.samples["position"].reusable(
                        self.clock.monotonic(), self.store.settings.position):
                    await self._acquire_locked(group)
                return self._current("position")
            if group == "status":
                if fresh or not self._consistent() or not all(
                        self.samples[name].reusable(self.clock.monotonic(), self.store.settings.status)
                        for name in ("general", "move")):
                    await self._acquire_locked(group)
                return self._status()
            raise ValueError("Unknown mount observation group")

    async def acquire_group(self, group: str) -> None:
        async with self._io:
            if not self._closing:
                await self._acquire_locked(group)

    async def _periodic(self, group):
        try:
            next_at = self.clock.monotonic()
            previous_period = getattr(self.store.settings, group).acquisition_period_ms / 1000
            while not self._closing:
                await self.clock.sleep(max(0, next_at - self.clock.monotonic()))
                if self._closing:
                    return
                await self.acquire_group(group)
                period = getattr(self.store.settings, group).acquisition_period_ms / 1000
                now = self.clock.monotonic()
                if period != previous_period:
                    next_at = now + period
                    previous_period = period
                else:
                    next_at += period
                    if next_at < now:
                        next_at += (int((now - next_at) / period) + 1) * period
        except asyncio.CancelledError:
            raise
        except Exception:
            self._failed = True
            self._invalidate("INTERNAL_ACQUISITION_FAILURE")
            LOGGER.exception("mount_acquisition_task_failed", extra={"device_fields": {"group": group}})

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
            LOGGER.exception("mount_operation_monitor_failed")

    async def start(self):
        if not self._tasks and not self._closing:
            self._tasks = [asyncio.create_task(self._periodic(group), name=f"mount-{group}")
                           for group in STATE_GROUPS]
            self._tasks.append(asyncio.create_task(self._monitor_operations(), name="mount-operations"))
            self.publisher.start()
            self._log(logging.INFO, "mount_device_started")

    async def close(self):
        if self._closing:
            return
        self._closing = True
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        try:
            await self.operations.close()
        finally:
            await self._close_resources()

    async def _close_resources(self):
        try:
            await self.publisher.close()
        finally:
            async with self._io:
                if self.client is not None:
                    await self.client.close()
                    self.client = None
                self._invalidate("DEVICE_STOPPED")
            self._log(logging.INFO, "mount_device_stopped")
