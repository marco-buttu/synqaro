"""Single admitted write, retained outcomes and bounded known-record history."""

import asyncio
import logging
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from synqaro_dummy.hardware.fictitious_gaia_receiver.client import (
    GaiaCancelledError, GaiaClientError,
)

from .observations import ChannelIndex, Code, utc


class CodeWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    operation_id: UUID
    value: Code


class EnabledWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    operation_id: UUID
    value: bool = Field(strict=True)


class CodeParameters(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    channel: ChannelIndex
    value: Code


class EnabledParameters(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    channel: ChannelIndex
    value: bool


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
    name: Literal["set_drain_code", "set_gate_code", "set_enabled"]
    status: Literal["accepted", "running", "succeeded", "failed", "unknown"]
    parameters: CodeParameters | EnabledParameters
    result: CodeParameters | EnabledParameters | None = None
    accepted_at: str
    started_at: str | None = None
    completed_at: str | None = None
    correlation_id: str
    cancellable: Literal[False] = False
    error: OperationError | None = None


class Rejected(Exception):
    """A safe, structured diagnostic for HTTP and retained operation records."""

    def __init__(self, status, category, code, message, details=None):
        super().__init__(message)
        self.status = status
        self.category = category
        self.code = code
        self.message = message
        self.details = details

    def operation_error(self, clock, correlation_id, *, outcome):
        return OperationError(category=self.category, code=self.code, message=self.message,
                              timestamp=utc(clock), correlation_id=correlation_id,
                              details={**(self.details or {}), "write_outcome": outcome})


class OperationRegistry:
    """One active reservation. Only completed known records can be pruned."""

    def __init__(self, device):
        self.device = device
        self.records: dict[UUID, Operation] = {}
        self._known_completed: dict[UUID, float] = {}
        self._active: UUID | None = None
        self._task: asyncio.Task | None = None

    @property
    def active(self) -> bool:
        return self._active is not None

    def prune(self) -> None:
        settings = self.device.store.settings
        now = self.device.clock.monotonic()
        for key, finished in tuple(self._known_completed.items()):
            if (now - finished >= settings.operation_retention_seconds
                    or len(self.records) > settings.operation_retention_count):
                del self._known_completed[key]
                del self.records[key]

    def get(self, operation_id: UUID) -> Operation:
        self.prune()
        try:
            return self.records[operation_id]
        except KeyError:
            raise Rejected(404, "STATE", "OPERATION_NOT_FOUND", "Operation not found") from None

    def cancel(self, operation_id: UUID) -> None:
        self.get(operation_id)
        raise Rejected(409, "STATE", "NOT_CANCELLABLE", "Operation cannot be cancelled")

    def _transition(self, record: Operation, **changes) -> Operation:
        record = record.model_copy(update=changes)
        self.records[record.operation_id] = record
        self.device._log(logging.INFO, "operation_transition",
                         operation_id=str(record.operation_id), correlation_id=record.correlation_id,
                         status=record.status, operation=record.name, channel=record.parameters.channel,
                         **({"code": record.error.code, "details": record.error.details}
                            if record.error is not None else {}))
        self.device.publisher.offer("operations", record)
        return record

    async def start(self, name, channel, body, correlation_id) -> Operation:
        self.prune()
        if body.operation_id in self.records:
            raise Rejected(409, "STATE", "DUPLICATE_OPERATION_ID", "Operation ID already registered")
        self.device.check_write_admission(channel)
        params = (EnabledParameters if name == "set_enabled" else CodeParameters)(
            channel=channel, value=body.value)
        record = Operation(operation_id=body.operation_id, name=name, parameters=params,
                           status="accepted", accepted_at=utc(self.device.clock),
                           correlation_id=correlation_id)
        self._active = record.operation_id
        self._transition(record)
        self._task = asyncio.create_task(self._run(record))
        # Once admitted, a disconnected HTTP caller cannot cancel execution.
        return await asyncio.shield(self._task)

    async def _run(self, record: Operation) -> Operation:
        claimed = False
        channel = record.parameters.channel
        try:
            await self.device.wait_for_exchange()
            # Recheck once, before initiating any hardware effect. In particular
            # do not wait for a failed read to recover the connection.
            self.device.check_write_ready(channel)
            self.device.claim_exchange()
            claimed = True
            record = self._transition(record, status="running", started_at=utc(self.device.clock))
            await self.device.perform_write(record)
            result = self._transition(record, status="succeeded", result=record.parameters,
                                      completed_at=utc(self.device.clock))
        except Rejected as exc:
            result = self._failed(record, exc, "not_sent")
        except (GaiaClientError, GaiaCancelledError) as exc:
            outcome = exc.write_outcome or ("unknown" if claimed else "not_sent")
            diagnostic = self.device.write_failure(record, exc, outcome)
            result = self._failed(record, diagnostic, outcome)
        except asyncio.CancelledError:
            outcome = "unknown" if claimed else "not_sent"
            diagnostic = self.device.write_failure(record, None, outcome)
            result = self._failed(record, diagnostic, outcome)
        except Exception:
            outcome = "unknown" if claimed else "not_sent"
            diagnostic = self.device.write_failure(record, None, outcome)
            result = self._failed(record, diagnostic, outcome)
        # All state changes, terminal evidence and reservation release are
        # synchronous: a new admission cannot observe a half-applied outcome.
        if result.status != "unknown":
            self._known_completed[record.operation_id] = self.device.clock.monotonic()
        self._active = None
        self.prune()
        if claimed:
            self.device.release_exchange()
        else:
            self.device.wake_scheduler()
        return result

    def _failed(self, record, diagnostic, outcome):
        return self._transition(
            record, status="unknown" if outcome == "unknown" else "failed",
            error=diagnostic.operation_error(self.device.clock, record.correlation_id, outcome=outcome),
            completed_at=utc(self.device.clock))

    async def close(self) -> None:
        if self._task is not None:
            await asyncio.shield(self._task)
