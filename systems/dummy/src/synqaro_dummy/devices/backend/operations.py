"""Backend-specific setting operations and bounded, in-memory outcome records."""

import asyncio
from dataclasses import dataclass
import logging
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StrictInt, field_validator

from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken
from .state import Bandwidth, Channels, Count, IntegrationTime, Observation, property_value


class StartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation_id: UUID


class BandwidthRequest(StartRequest):
    value: Bandwidth


class ChannelsRequest(StartRequest):
    value: Channels

    @field_validator("value", mode="before")
    @classmethod
    def exact_integer(cls, value):
        if type(value) is not int:
            raise ValueError("Expected an exact JSON integer")
        return value


class IntegrationTimeRequest(StartRequest):
    value: IntegrationTime


class SetParameters(BaseModel):
    value: StrictInt


class OperationError(BaseModel):
    category: str
    code: str
    message: str
    timestamp: str
    correlation_id: str
    details: dict | None = None


class Operation(BaseModel):
    model_config = ConfigDict(frozen=True)
    operation_id: UUID
    name: Literal["set_bandwidth", "set_channels", "set_integration_time"]
    parameters: SetParameters
    status: Literal["accepted", "running", "cancelling", "succeeded", "failed", "cancelled", "unknown"] = "accepted"
    accepted_at: str
    started_at: str | None = None
    completed_at: str | None = None
    cancellable: Literal[False] = False
    cessation_verified: bool = False
    boot_id: str
    result: Observation[Count] | None = None
    error: OperationError | None = None


class Rejected(Exception):
    def __init__(self, status, category, code, message, details=None):
        self.status, self.category, self.code = status, category, code
        self.message, self.details = message, details
        super().__init__(message)


@dataclass
class Record:
    operation: Operation
    correlation: str
    descriptor: object
    client: object
    terminated: float | None = None
    task: asyncio.Task | None = None


UNITS = {"bandwidth": "MHz", "integration_time": "ms"}
SETTING_NAMES = ("bandwidth", "channels", "integration_time", "spectral_resolution")


class BackendOperations:
    """Admit at most one write, retain its outcome, and never replay it.

    This increment implements synchronous setting operations only. The same
    admission and record ownership will also protect asynchronous acquisitions.
    """

    def __init__(self, device):
        self.device = device
        self.records = {}
        self.active = None
        self.admitting = False
        self.tasks = set()

    def utc(self):
        return self.device.clock.utcnow().isoformat(timespec="microseconds").replace("+00:00", "Z")

    def prune(self):
        now = self.device.clock.monotonic()
        policy = self.device.store.settings
        terminated = sorted(((r.terminated, key) for key, r in self.records.items()
                             if r.terminated is not None), key=lambda pair: pair[0])
        excess = max(0, len(terminated) - policy.operation_retention_count)
        for index, (at, key) in enumerate(terminated):
            if index < excess or now - at >= policy.operation_retention_seconds:
                del self.records[key]

    def get(self, operation_id):
        self.prune()
        if operation_id not in self.records:
            raise Rejected(404, "STATE", "OPERATION_NOT_FOUND", "Operation is not retained")
        return self.records[operation_id].operation

    def cancel(self, operation_id):
        self.get(operation_id)
        raise Rejected(409, "STATE", "NOT_CANCELLABLE", "Setting operations cannot be cancelled")

    def _update(self, record, **changes):
        record.operation = record.operation.model_copy(update=changes)
        self.device._log(logging.INFO, "operation_changed", operation_id=str(record.operation.operation_id),
                         correlation_id=record.correlation, status=record.operation.status,
                         boot_id=record.operation.boot_id)

    def _error(self, record, category, code, message, **details):
        return OperationError(category=category, code=code, message=message, timestamp=self.utc(),
                              correlation_id=record.correlation, details=details or None)

    def _finish(self, record, status, *, result=None, error=None):
        self._update(record, status=status, completed_at=self.utc(), cessation_verified=True,
                     result=result, error=error)
        record.terminated = self.device.clock.monotonic()
        record.client = record.descriptor = None
        if self.active is record:
            self.active = None
        self.prune()

    def _unknown(self, record, code, category="COMMUNICATION", **details):
        self._update(record, status="unknown", error=self._error(record, category, code,
                     "The setting outcome cannot be attributed to this request", **details))
        self.device._invalidate("SETTING_OUTCOME_UNKNOWN")

    def _same_session(self, record):
        device = self.device
        return (device._consistent() and device.client is record.client
                and device.client.descriptor is record.descriptor
                and device.boot_id == record.operation.boot_id)

    async def _verified_settings(self, client):
        """Refresh the effective settings without attributing them to any write."""
        for name in SETTING_NAMES:
            await self.device._read_property(client, name)
            if not self.device._consistent() or self.device._current(name).quality != "valid":
                return False
        return True

    async def _reconcile_locked(self):
        """Release an uncertain setting only after verified current idle state.

        Neither a matching value nor a changed boot proves success. The original
        unknown outcome is retained and only the cessation flag is resolved.
        """
        record = self.active
        if record is None or record.operation.status != "unknown":
            return
        client = await self.device._status_or_none()
        if client is None:
            return
        if self.device._current("general").value.activity != "idle":
            return
        if not await self._verified_settings(client):
            return
        # Recheck status and boot after all independent property observations.
        descriptor = client.descriptor
        boot = self.device.boot_id
        current = await self.device._status_or_none()
        if (current is not client or current.descriptor is not descriptor or self.device.boot_id != boot
                or self.device._current("general").value.activity != "idle"
                or not current.writes_enabled
                or not all(self.device._current(name).quality == "valid" for name in SETTING_NAMES)):
            return
        self._finish(record, "unknown", error=record.operation.error)

    async def poll(self):
        if self.active is not None and self.active.operation.status == "unknown":
            async with self.device._io:
                await self._reconcile_locked()

    def _spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        def done(completed):
            self.tasks.discard(completed)
            if not completed.cancelled():
                completed.exception()
        task.add_done_callback(done)
        return task

    async def close(self):
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def set(self, name, request, correlation):
        self.prune()
        oid = request.operation_id
        if oid in self.records:
            raise Rejected(409, "STATE", "DUPLICATE_OPERATION_ID", "Operation ID already registered")
        if self.active is not None or self.admitting:
            raise Rejected(409, "STATE", "BUSY", "Another modifying operation is unresolved")
        if self.device._closing or self.device._failed:
            raise Rejected(503, "STATE", "DEVICE_NOT_READY", "Device cannot admit commands")
        self.admitting = True
        try:
            async with self.device._io:
                client = await self.device._status_or_none()
                if (client is None or not client.writes_enabled or self.device._closing or self.device._failed):
                    raise Rejected(503, "COMMUNICATION", "DEVICE_NOT_READY", "No verified writable control session")
                status = self.device._current("general").value
                if status.activity != "idle":
                    raise Rejected(409, "STATE", "BUSY", "Hardware is not verified idle")
                # Allow the authoritative hardware to decide affected fault
                # restrictions; CLOCK_UNTRUSTED is not a blanket write ban.
                if "STOP_TIMEOUT" in status.fault_codes:
                    raise Rejected(409, "HARDWARE", "STOP_TIMEOUT", "Hardware cessation is not confirmed")
                if not await self._verified_settings(client):
                    raise Rejected(503, "PROTOCOL", "DEVICE_NOT_READY", "Effective settings could not be verified")
                boot, descriptor = self.device.boot_id, client.descriptor
                confirmed = await self.device._status_or_none()
                if (confirmed is not client or confirmed.descriptor is not descriptor
                        or self.device.boot_id != boot or not confirmed.writes_enabled
                        or self.device._closing or self.device._failed):
                    raise Rejected(503, "COMMUNICATION", "DEVICE_NOT_READY", "Control evidence changed during admission")
                status = self.device._current("general").value
                if status.activity != "idle" or "STOP_TIMEOUT" in status.fault_codes:
                    raise Rejected(409, "STATE", "BUSY", "Hardware is not verified idle")
                if not all(self.device._current(n).quality == "valid" for n in SETTING_NAMES):
                    raise Rejected(503, "STATE", "DEVICE_NOT_READY", "Effective settings are not current")
                operation = Operation(operation_id=oid, name="set_" + name,
                    parameters=SetParameters(value=request.value), accepted_at=self.utc(), boot_id=boot)
                record = Record(operation, correlation, descriptor, client)
                self.records[oid] = self.active = record
                self._update(record)
                for prop in SETTING_NAMES:
                    self.device.samples[prop].invalidate("OPERATION_PENDING")
                record.task = self._spawn(self._execute(record, name, request.value))
        finally:
            self.admitting = False
        # The caller may disconnect; an already admitted write is not cancelled.
        await asyncio.shield(record.task)
        return record.operation

    async def _execute(self, record, name, value):
        async with self.device._io:
            try:
                # A periodic read may have acquired the lock after admission.
                # Revalidate immediately before sending, without retrying a write.
                client = await self.device._read_status()
                if (not self._same_session(record) or not client.writes_enabled
                        or self.device._closing or self.device._failed):
                    self._finish(record, "failed", error=self._error(record, "COMMUNICATION",
                        "NOT_SENT", "Control session changed before transmission"))
                    return
                status = self.device._current("general").value
                if status.activity != "idle" or "STOP_TIMEOUT" in status.fault_codes:
                    self._finish(record, "failed", error=self._error(record, "STATE", "BUSY",
                        "Hardware was not idle before transmission"))
                    return
                for prop in SETTING_NAMES:
                    self.device.samples[prop].invalidate("OPERATION_PENDING")
                self._update(record, status="running", started_at=self.utc())
                fields = {"name": name, "value": NumericToken(str(value))}
                if name in UNITS:
                    fields["unit"] = UNITS[name]
                response, _ = await self.device._request(client, "set", fields)
                if response.verb == "error":
                    code = response.fields.get("code", "HARDWARE_ERROR")
                    details = {"request_id": response.request_id}
                    if isinstance(response.fields.get("reason"), str):
                        details["reason"] = response.fields["reason"]
                    self.device.samples["general"].invalidate("HARDWARE_REJECTION", code=code)
                    self._finish(record, "failed", error=self._error(record, "HARDWARE", code,
                        "Hardware rejected or failed the setting operation", **details))
                    return
                if property_value(name, response) != value:
                    raise LocalFailure("UNUSABLE_SETTING_ACK", response.request_id, uncertain=True)
                # A successful reply is verified by hardware. Require a fresh,
                # matching read-back and unchanged boot/session as extra evidence.
                await self.device._read_status()
                if not self._same_session(record):
                    raise LocalFailure("CONTROL_SESSION_CHANGED", response.request_id, uncertain=True)
                await self.device._read_property(client, name)
                observed = self.device._current(name)
                if not self._same_session(record) or observed.quality != "valid" or observed.value != value:
                    raise LocalFailure("SETTING_READBACK_UNVERIFIED", response.request_id, uncertain=True)
                await self.device._read_status()
                if not self._same_session(record):
                    raise LocalFailure("CONTROL_SESSION_CHANGED", response.request_id, uncertain=True)
                result = Observation[Count].model_validate(observed.model_dump())
                self._finish(record, "succeeded", result=result)
            except (LocalFailure, OSError) as exc:
                code = getattr(exc, "code", "COMMUNICATION_FAILURE")
                if record.operation.status == "accepted":
                    self._finish(record, "failed", error=self._error(record, "COMMUNICATION", code,
                        "No setting command was sent"))
                else:
                    self._unknown(record, code,
                        category="PROTOCOL" if code.startswith("UNUSABLE") or code in
                        ("MALFORMED_RESPONSE", "SETTING_READBACK_UNVERIFIED") else "COMMUNICATION",
                        request_id=getattr(exc, "request_id", None))
            except asyncio.CancelledError:
                if record.operation.status == "running":
                    self._unknown(record, "DEVICE_STOPPED")
                raise
            except Exception:
                self.device._failed = True
                if record.operation.status == "running":
                    self._unknown(record, "INTERNAL_OPERATION_FAILURE", category="INTERNAL")
                else:
                    self._finish(record, "failed", error=self._error(record, "INTERNAL",
                        "INTERNAL_OPERATION_FAILURE", "No setting command was sent"))
                logging.getLogger(__name__).exception("setting_operation_failed")
