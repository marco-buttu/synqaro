"""Mount-specific admission, tracking and cancellation without command replay."""

import asyncio
from dataclasses import dataclass
from decimal import Decimal
import json
import logging
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken
from synqaro_protocol.errors import ProtocolError
from synqaro_dummy.profiles.fictitious_mount import target_angle

from .observations import MoveEvidence

ACTIVE = frozenset({"running", "cancelling"})
TERMINAL = frozenset({"succeeded", "failed", "cancelled"})
# Firmware reboot clears attempt history to "unknown" while general
# activity becomes "idle". That verifies inactivity, not a move outcome.
INACTIVE = TERMINAL | {"never_started", "unknown"}
AzimuthTarget = Annotated[float, Field(strict=True, ge=-180, le=180,
    multiple_of=.001, allow_inf_nan=False, json_schema_extra={"x-unit": "deg"})]
ElevationTarget = Annotated[float, Field(strict=True, ge=0, le=90,
    multiple_of=.001, allow_inf_nan=False, json_schema_extra={"x-unit": "deg"})]


class MoveParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    azimuth: AzimuthTarget
    elevation: ElevationTarget


class MoveRequest(MoveParameters):
    operation_id: UUID


class OperationError(BaseModel):
    model_config = ConfigDict(frozen=True)
    category: str
    code: str
    message: str
    timestamp: str
    correlation_id: str
    details: dict | None = None


class Operation(BaseModel):
    model_config = ConfigDict(frozen=True)
    operation_id: UUID
    name: Literal["move"] = "move"
    parameters: MoveParameters
    status: Literal["accepted", "running", "cancelling", "succeeded", "failed", "cancelled", "unknown"] = "accepted"
    accepted_at: str
    started_at: str | None = None
    completed_at: str | None = None
    cancellable: bool = False
    cessation_verified: bool = False
    boot_id: str
    move: MoveEvidence | None = None
    result: MoveEvidence | None = None
    uncertainty: OperationError | None = None
    error: OperationError | None = None


class Rejected(Exception):
    def __init__(self, status, category, code, message, details=None):
        super().__init__(message)
        self.status, self.category, self.code = status, category, code
        self.message, self.details = message, details


def validate_original_move(raw: bytes, body: MoveRequest) -> tuple[Decimal, Decimal]:
    """Validate original JSON numbers before constructing any hardware command."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON member")
            result[key] = value
        return result

    def reject_constant(_):
        raise ValueError("Non-finite JSON number")

    try:
        data = json.loads(raw, parse_float=NumericToken, parse_int=NumericToken,
                          parse_constant=reject_constant, object_pairs_hook=unique)
        if set(data) != {"operation_id", "azimuth", "elevation"} or UUID(data["operation_id"]) != body.operation_id:
            raise ValueError("Unexpected JSON members")
        return (target_angle("azimuth", data["azimuth"]),
                target_angle("elevation", data["elevation"]))
    except (ValueError, TypeError, AttributeError, ArithmeticError, ProtocolError):
        raise Rejected(422, "VALIDATION", "INVALID_REQUEST", "Invalid original move parameters") from None


@dataclass
class Record:
    operation: Operation
    correlation: str
    client: object
    descriptor: object
    before: MoveEvidence
    acknowledged: bool = False
    attributable: bool = False
    sent: bool = False
    cancel_requested: bool = False
    cancel_correlation: str | None = None
    terminated: float | None = None
    task: asyncio.Task | None = None


class MountOperations:
    """One RAM reservation; all wire decisions serialized by the Device I/O lock."""

    def __init__(self, device):
        self.device = device
        self.records: dict[UUID, Record] = {}
        self.active: Record | None = None
        self.admitting = False
        self.tasks = set()

    def utc(self):
        return self.device.clock.utcnow().isoformat(timespec="microseconds").replace("+00:00", "Z")

    def prune(self):
        now = self.device.clock.monotonic()
        policy = self.device.store.settings
        eligible = sorted((r.terminated, oid) for oid, r in self.records.items() if r.terminated is not None)
        excess = max(0, len(eligible) - policy.operation_retention_count)
        for index, (at, oid) in enumerate(eligible):
            if index < excess or now - at >= policy.operation_retention_seconds:
                del self.records[oid]

    def get(self, operation_id):
        self.prune()
        if operation_id not in self.records:
            raise Rejected(404, "STATE", "OPERATION_NOT_FOUND", "Operation is not retained")
        record = self.records[operation_id]
        operation = record.operation
        # A passive response cannot claim a cancellable target after its
        # verified evidence has gone stale or the connection has changed.
        if operation.cancellable and self.tracking() != ("tracked", operation_id):
            return operation.model_copy(update={"cancellable": False})
        return operation

    def _error(self, record, category, code, message, *, correlation=None, **details):
        return OperationError(category=category, code=code, message=message, timestamp=self.utc(),
                              correlation_id=correlation or record.correlation, details=details or None)

    def _update(self, record, **changes):
        previous = record.operation
        current = record.operation = previous.model_copy(update=changes)

        def meaningful(operation):
            return operation.model_dump(exclude={"move": {"received_at"}})

        if not changes or meaningful(previous) != meaningful(current):
            self.device.publisher.offer("operations", current, correlation_id=record.correlation)
        if not changes or (previous.status, previous.cessation_verified) != (current.status, current.cessation_verified):
            self.device._log(logging.INFO, "operation_changed", operation_id=str(current.operation_id),
                             correlation_id=record.correlation, boot_id=current.boot_id,
                             status=current.status, cessation_verified=current.cessation_verified)
        self.device.publisher.health_changed()

    def _finish(self, record, status, *, result=None, error=None, move=None):
        self._update(record, status=status, completed_at=self.utc(), cancellable=False, cessation_verified=True,
                     result=result, error=error, move=move if move is not None else record.operation.move,
                     started_at=record.operation.started_at or (self.utc() if result is not None else None))
        record.terminated = self.device.clock.monotonic()
        record.client = record.descriptor = None
        if self.active is record:
            self.active = None
        self.prune()
        self.device.publisher.health_changed()

    def _unknown(self, record, code, *, correlation=None, move=None, category="COMMUNICATION"):
        old = record.operation.error
        error = old if old and old.code == code else self._error(
            record, category, code, "The operation outcome cannot currently be attributed to this request",
            correlation=correlation)
        self._update(record, status="unknown", cancellable=False, error=error,
                     uncertainty=record.operation.uncertainty or error, move=move)

    def _observations(self):
        general, named = self.device._current("general"), self.device._current("move")
        if general.quality == named.quality == "valid":
            return general.value, named.value
        return None, None

    def tracking(self):
        general, named = self._observations()
        if general is None:
            return "unknown", None
        if general.activity == "moving" and named.state in ACTIVE:
            record = self.active
            if (record and record.attributable and record.client is self.device.client
                    and general.boot_id == record.operation.boot_id):
                return "tracked", record.operation.operation_id
            return "untracked", None
        if general.activity == "idle" and named.state in INACTIVE:
            return "none", None
        return "unknown", None

    async def _fresh_locked(self):
        await self.device._acquire_locked("status")
        return self._observations()

    def _writable(self):
        return (not self.device._closing and not self.device._failed and self.device._consistent()
                and self.device.client.writes_enabled)

    def _preconditions(self, general, named):
        if general is None or not self._writable() or general.activity == "unknown":
            raise Rejected(503, "COMMUNICATION", "DEVICE_NOT_READY", "Current writable hardware state is not verified")
        if general.activity == "moving" or named.state in ACTIVE:
            raise Rejected(409, "STATE", "BUSY", "A movement is already active")
        if general.health == "unknown" or set(general.fault_codes) - {"POSITION_READ_FAILED", "CLOCK_UNTRUSTED"}:
            raise Rejected(409, "STATE", "HARDWARE_FAULT", "Hardware does not currently permit movement")

    def _spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def start_move(self, body, angles, correlation):
        oid = body.operation_id
        self.prune()
        if oid in self.records:
            raise Rejected(409, "STATE", "DUPLICATE_OPERATION_ID", "Operation ID is already retained")
        if self.admitting:
            raise Rejected(409, "STATE", "BUSY", "A modifying operation is being admitted")
        if self.active and self.active.task is not None and not self.active.task.done():
            raise Rejected(409, "STATE", "BUSY", "Another modifying operation is active")
        self.admitting = True
        try:
            async with self.device._io:
                general, named = await self._fresh_locked()
                self._reconcile(self.active, general, named)
                if self.active is not None:
                    raise Rejected(409, "STATE", "BUSY", "Previous movement cessation is not verified")
                self._preconditions(general, named)
                self.prune()
                if oid in self.records:
                    raise Rejected(409, "STATE", "DUPLICATE_OPERATION_ID", "Operation ID is already retained")
                device = self.device
                operation = Operation(operation_id=oid, parameters=MoveParameters(
                    azimuth=float(angles[0]), elevation=float(angles[1])),
                    accepted_at=self.utc(), boot_id=general.boot_id)
                record = Record(operation, correlation, device.client, device.client.descriptor, named)
                self.records[oid] = self.active = record
                self._update(record)
                record.task = self._spawn(self._run(record, angles))
                return operation
        finally:
            self.admitting = False

    async def _run(self, record, angles):
        try:
            async with self.device._io:
                general, named = await self._fresh_locked()
                try:
                    self._preconditions(general, named)
                    if (general.boot_id != record.operation.boot_id or self.device.client is not record.client
                            or self.device.client.descriptor is not record.descriptor):
                        raise Rejected(503, "COMMUNICATION", "CONTROL_SESSION_CHANGED", "Admission session changed")
                except Rejected as exc:
                    self._finish(record, "failed", error=self._error(record, exc.category, exc.code, exc.message))
                    return
                record.before = named
                fields = {"name": "move", "azimuth": NumericToken(str(angles[0])),
                          "elevation": NumericToken(str(angles[1])), "unit": "deg"}
                record.sent = True
                try:
                    response, _ = await self.device._request(record.client, "run", fields)
                except (LocalFailure, OSError) as exc:
                    self._unknown(record, getattr(exc, "code", "COMMUNICATION_FAILURE"))
                else:
                    if response.verb == "error":
                        self._finish(record, "failed", error=self._error(
                            record, "HARDWARE", response.fields["code"], "Hardware rejected movement"))
                        return
                    if response.verb == "accepted" and not response.fields:
                        record.acknowledged = record.attributable = True
                    else:
                        self._unknown(record, "MALFORMED_ACCEPTANCE")
                general, named = await self._fresh_locked()
                self._reconcile(record, general, named)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.device._failed = True
            self._unknown(record, "INTERNAL_OPERATION_FAILURE", category="INTERNAL")
            logging.getLogger(__name__).exception("mount_move_task_failed")

    @staticmethod
    def _distinguishable(before, current):
        # When acceptance is lost, retained history alone is not execution
        # evidence. A first-ever attempt or a distinct trustworthy start
        # timestamp within the same boot distinguishes the new execution.
        return (current.state in ACTIVE | TERMINAL and
                (before.state == "never_started" or
                 (before.started_at is not None and current.started_at is not None
                  and current.started_at != before.started_at)))

    def _reconcile(self, record, general, named):
        if record is None or record.terminated is not None or not record.sent:
            return
        if general is None or not self._writable():
            self._unknown(record, "CONTROL_EVIDENCE_UNAVAILABLE")
            return
        idle = general.activity == "idle" and named.state in INACTIVE
        if general.boot_id != record.operation.boot_id:
            self._unknown(record, "HARDWARE_RESTARTED", category="STATE")
            # The old boot is gone, but do not release the activity gate
            # until the current hardware is verified inactive.
            if idle:
                self._finish(record, "unknown", error=record.operation.error)
            return
        if not record.attributable:
            record.attributable = self._distinguishable(record.before, named)
        if not record.attributable:
            self._unknown(record, "AMBIGUOUS_MOVE_HISTORY", category="STATE")
            if idle:
                self._finish(record, "unknown", error=record.operation.error)
            return
        if named.state in TERMINAL:
            error = (self._error(record, "HARDWARE", named.error_code, "Hardware movement failed")
                     if named.state == "failed" else None)
            self._finish(record, named.state, result=named, error=error, move=named)
        elif general.activity == "moving" and named.state in ACTIVE:
            status = "cancelling" if record.cancel_requested else named.state
            self._update(record, status=status, move=named, error=None,
                         started_at=record.operation.started_at or self.utc(),
                         cancellable=not record.cancel_requested and named.state == "running")
        else:
            self._unknown(record, "INCONSISTENT_MOVE_EVIDENCE", category="STATE")
            if idle:
                self._finish(record, "unknown", error=record.operation.error)

    async def poll(self):
        self.prune()
        record = self.active
        if record is None or (record.task is not None and not record.task.done()):
            return
        async with self.device._io:
            if self.active is record and not self.device._closing:
                general, named = await self._fresh_locked()
                self._reconcile(record, general, named)

    def _already_cancelled(self, record):
        if record.operation.status == "cancelled":
            return 200, record.operation
        if record.terminated is not None:
            raise Rejected(409, "STATE", "NOT_CANCELLABLE", "Operation has already ended")
        if record.cancel_requested:
            return 202, record.operation
        return None

    async def cancel(self, operation_id, correlation):
        self.get(operation_id)
        record = self.records[operation_id]
        existing = self._already_cancelled(record)
        if existing is not None:
            return existing
        async with self.device._io:
            existing = self._already_cancelled(record)
            if existing is not None:
                return existing
            general, named = await self._fresh_locked()
            self._reconcile(record, general, named)
            existing = self._already_cancelled(record)
            if existing is not None:
                return existing
            if general is None or not self._writable():
                raise Rejected(503, "COMMUNICATION", "DEVICE_NOT_READY", "Current writable hardware state is not verified")
            if (self.active is not record or not record.operation.cancellable
                    or self.tracking() != ("tracked", operation_id)):
                raise Rejected(409, "STATE", "NOT_CANCELLABLE", "No attributable active movement to cancel")
            record.cancel_requested = True
            record.cancel_correlation = correlation
            self._update(record, status="cancelling", cancellable=False)
            record.task = self._spawn(self._cancel_worker(record))
            return 202, record.operation

    async def _cancel_worker(self, record):
        try:
            async with self.device._io:
                general, named = await self._fresh_locked()
                self._reconcile(record, general, named)
                if record.terminated is not None:
                    return
                if (not self._writable() or self.tracking() != ("tracked", record.operation.operation_id)
                        or named.state not in ACTIVE):
                    self._unknown(record, "CANCELLATION_TARGET_UNVERIFIED", correlation=record.cancel_correlation)
                    return
                try:
                    response, _ = await self.device._request(record.client, "cancel", {"name": "move"})
                except (LocalFailure, OSError) as exc:
                    self._unknown(record, getattr(exc, "code", "COMMUNICATION_FAILURE"),
                                  correlation=record.cancel_correlation)
                else:
                    if response.verb == "error":
                        # NOT_RUNNING can mean natural completion won the race.
                        # A rejection is not a terminal move outcome.
                        self._unknown(record, response.fields["code"], correlation=record.cancel_correlation,
                                      category="HARDWARE")
                    elif response.verb != "accepted" or response.fields != {"name": "move"}:
                        self._unknown(record, "MALFORMED_ACCEPTANCE", correlation=record.cancel_correlation)
                general, named = await self._fresh_locked()
                self._reconcile(record, general, named)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.device._failed = True
            self._unknown(record, "INTERNAL_OPERATION_FAILURE", category="INTERNAL")
            logging.getLogger(__name__).exception("mount_cancel_task_failed")

    async def close(self):
        # Closing the Device does not withdraw already transmitted work.
        tasks = tuple(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
