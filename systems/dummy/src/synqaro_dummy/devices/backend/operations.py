"""Backend-specific operations and bounded, in-memory outcome records."""

import asyncio
from dataclasses import dataclass
import logging
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator

from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken
from .state import AcquisitionId, Bandwidth, Channels, Count, IntegrationTime, Observation, property_value
from synqaro_dummy.profiles.fictitious_backend import refresh_usable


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


class EmptyParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")


BootId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Procedure = Literal["acquire_single", "acquire_continuous"]
PROCEDURES = ("acquire_single", "acquire_continuous")
TERMINAL = frozenset({"succeeded", "failed", "cancelled"})


class StopParameters(EmptyParameters):
    boot_id: BootId
    acquisition_id: AcquisitionId


class StopRequest(StartRequest, StopParameters):
    pass


class SetParameters(EmptyParameters):
    value: StrictInt


class AcquisitionEvidence(BaseModel):
    model_config = ConfigDict(frozen=True)
    procedure: Procedure
    acquisition_id: AcquisitionId
    state: Literal["running", "cancelling", "succeeded", "failed", "cancelled"]
    progress: Annotated[float, Field(ge=0, le=100)] | None = None
    spectra_completed: Count | None = None
    started_at: str | None = None
    finished_at: str | None = None
    error_code: str | None = None
    received_at: str | None = None


class RebootResult(BaseModel):
    previous_boot_id: BootId
    boot_id: BootId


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
    name: Literal["set_bandwidth", "set_channels", "set_integration_time",
                  "acquire_single", "acquire_continuous", "stop_acquisition", "reboot"]
    parameters: SetParameters | StopParameters | EmptyParameters
    status: Literal["accepted", "running", "cancelling", "succeeded", "failed", "cancelled", "unknown"] = "accepted"
    accepted_at: str
    started_at: str | None = None
    completed_at: str | None = None
    cancellable: bool = False
    cessation_verified: bool = False
    boot_id: str
    acquisition: AcquisitionEvidence | None = None
    stop_timeout: bool = False
    uncertainty: OperationError | None = None
    result: Observation[Count] | AcquisitionEvidence | RebootResult | None = None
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
    procedure: str | None = None
    previous_id: str | None = None
    acquisition_id: str | None = None
    acknowledged: bool = False
    attribution_blocked: bool = False
    cancel_sent: bool = False
    superseded: "Record | None" = None


UNITS = {"bandwidth": "MHz", "integration_time": "ms"}
SETTING_NAMES = ("bandwidth", "channels", "integration_time", "spectral_resolution")


class BackendOperations:
    """Admit at most one write, retain its outcome, and never replay it.

    Setting and asynchronous commands share this model-specific reservation.
    No generic Device runtime or command queue is introduced.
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

    def _update(self, record, **changes):
        previous = record.operation
        record.operation = previous.model_copy(update=changes)
        current = record.operation
        # A new receipt alone is not a meaningful operation transition. Progress,
        # identity, state, result and error changes remain publishable.
        def meaningful(operation):
            return operation.model_copy(update={"acquisition": operation.acquisition.model_copy(
                update={"received_at": None}) if operation.acquisition else None})
        if not changes or meaningful(previous) != meaningful(current):
            self.device.publisher.offer("operations", current, correlation_id=record.correlation)
        self.device.publisher.health_changed()
        old_id = previous.acquisition.acquisition_id if previous.acquisition else None
        new_id = current.acquisition.acquisition_id if current.acquisition else None
        # Routine progress and receipt timestamps are not INFO-level transitions.
        if changes and (previous.status, old_id, previous.stop_timeout, previous.cessation_verified,
                        previous.error.code if previous.error else None) == (
                        current.status, new_id, current.stop_timeout, current.cessation_verified,
                        current.error.code if current.error else None):
            return
        self.device._log(logging.INFO, "operation_changed", operation_id=str(current.operation_id),
                         correlation_id=record.correlation, status=current.status,
                         boot_id=current.boot_id, acquisition_id=new_id)

    def _error(self, record, category, code, message, **details):
        return OperationError(category=category, code=code, message=message, timestamp=self.utc(),
                              correlation_id=record.correlation, details=details or None)

    def _finish(self, record, status, *, result=None, error=None):
        self._update(record, status=status, completed_at=self.utc(), cessation_verified=True,
                     result=result, error=error, cancellable=False)
        record.terminated = self.device.clock.monotonic()
        record.client = record.descriptor = None
        if self.active is record:
            self.active = record.superseded
        record.superseded = None
        self.prune()
        self.device.publisher.health_changed()

    def _unknown(self, record, code, category="COMMUNICATION", **details):
        previous = record.operation.error
        error = previous if previous is not None and previous.code == code and previous.category == category else self._error(
            record, category, code, "The operation outcome cannot currently be attributed to this request", **details)
        self._update(record, status="unknown", cancellable=False, error=error,
                     uncertainty=record.operation.uncertainty or error)
        self.device._invalidate("OPERATION_OUTCOME_UNKNOWN")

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
        self.prune()
        record = self.active
        if record is None or (record.task and not record.task.done()):
            return
        async with self.device._io:
            if self.active is not record:
                return
            if record.operation.name.startswith("set_"):
                await self._reconcile_locked()
            else:
                await self._poll_async_locked(record)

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

    async def _named(self, client, procedure):
        response, receipt = await self.device._request(client, "status", {"name": procedure})
        refresh_usable(("status", procedure), response)
        fields = response.fields
        if fields["state"] in ("unknown", "never_started"):
            return None
        return AcquisitionEvidence(procedure=procedure, acquisition_id=fields["acquisition_id"],
            state=fields["state"], progress=float(fields["progress"].text) if "progress" in fields else None,
            spectra_completed=int(fields["spectra_completed"].text) if "spectra_completed" in fields else None,
            started_at=fields.get("started_at"), finished_at=fields.get("finished_at"),
            error_code=fields.get("error_code"), received_at=receipt)

    async def _confirm(self, client, descriptor, boot):
        current = await self.device._read_status()
        if current is not client or current.descriptor is not descriptor or self.device.boot_id != boot:
            raise LocalFailure("CONTROL_SESSION_CHANGED")
        return self.device._current("general").value

    async def _identity(self, client):
        await self.device._read_property(client, "acquisition_id")
        sample = self.device._current("acquisition_id")
        if sample.quality != "valid":
            return None
        return sample.value

    async def start(self, name, request, correlation):
        """Reserve asynchronous work before effects; do not queue or replay it."""
        self.prune()
        oid = request.operation_id
        if oid in self.records:
            raise Rejected(409, "STATE", "DUPLICATE_OPERATION_ID", "Operation ID already registered")
        previous = self.active
        if self.admitting or (previous is not None and (name != "reboot" or
                previous.operation.name == "reboot" or (previous.task and not previous.task.done()))):
            raise Rejected(409, "STATE", "BUSY", "Another modifying operation is unresolved")
        if self.device._closing or self.device._failed:
            raise Rejected(503, "STATE", "DEVICE_NOT_READY", "Device cannot admit commands")
        self.admitting = True
        try:
            async with self.device._io:
                if self.active is not previous:
                    raise Rejected(409, "STATE", "BUSY", "Operation reservation changed; retry admission")
                client = await self.device._status_or_none()
                if client is None or not client.writes_enabled or self.device._closing or self.device._failed:
                    raise Rejected(503, "COMMUNICATION", "DEVICE_NOT_READY", "No verified writable control session")
                status = self.device._current("general").value
                boot, descriptor = self.device.boot_id, client.descriptor
                procedure, old_id, expected_id = None, None, None
                if name == "reboot":
                    if (status.activity != "idle" or previous is not None) and "STOP_TIMEOUT" not in status.fault_codes:
                        raise Rejected(409, "STATE", "BUSY", "Reboot requires idle hardware or STOP_TIMEOUT")
                elif name == "stop_acquisition":
                    if request.boot_id != boot or request.operation_id == UUID(request.acquisition_id):
                        raise Rejected(409, "STATE", "ACQUISITION_MISMATCH", "Expected boot or operation identity does not match")
                    procedure = {"acquiring_single": "acquire_single", "acquiring_continuous": "acquire_continuous"}.get(status.activity)
                    if procedure is None or "STOP_TIMEOUT" in status.fault_codes:
                        raise Rejected(409, "STATE", "NOT_RUNNING", "No eligible active acquisition")
                    expected_id = request.acquisition_id
                    if await self._identity(client) != expected_id:
                        raise Rejected(409, "STATE", "ACQUISITION_MISMATCH", "Current acquisition identity differs")
                    observed = await self._named(client, procedure)
                    if observed is None or observed.acquisition_id != expected_id or observed.state != "running":
                        raise Rejected(409, "STATE", "NOT_RUNNING", "Acquisition is not verified running")
                    if any(r.operation.boot_id == boot and r.acquisition_id == expected_id for r in self.records.values()):
                        raise Rejected(409, "STATE", "TRACKED_ACQUISITION", "Use the retained operation cancellation route")
                else:
                    if status.activity != "idle" or "STOP_TIMEOUT" in status.fault_codes:
                        raise Rejected(409, "STATE", "BUSY", "Hardware is not verified idle")
                    if not await self._verified_settings(client):
                        raise Rejected(503, "STATE", "DEVICE_NOT_READY", "Effective settings could not be verified")
                    procedure = name
                    observed = await self._named(client, procedure)
                    if observed is not None and observed.state not in TERMINAL:
                        raise Rejected(409, "STATE", "BUSY", "Previous acquisition is unresolved")
                    old_id = observed.acquisition_id if observed else None
                status = await self._confirm(client, descriptor, boot)
                if not client.writes_enabled or self.device._closing or self.device._failed:
                    raise Rejected(503, "STATE", "DEVICE_NOT_READY", "Control session is not writable")
                if name == "reboot":
                    eligible = (status.activity == "idle" and previous is None) or "STOP_TIMEOUT" in status.fault_codes
                elif name == "stop_acquisition":
                    eligible = status.activity == procedure.replace("acquire_", "acquiring_") and "STOP_TIMEOUT" not in status.fault_codes
                else:
                    eligible = status.activity == "idle" and "STOP_TIMEOUT" not in status.fault_codes and all(
                        self.device._current(n).quality == "valid" for n in SETTING_NAMES)
                if not eligible:
                    raise Rejected(409, "STATE", "BUSY", "Hardware evidence changed during admission")
                parameters = StopParameters(boot_id=request.boot_id, acquisition_id=request.acquisition_id) if name == "stop_acquisition" else EmptyParameters()
                op = Operation(operation_id=oid, name=name, parameters=parameters,
                               accepted_at=self.utc(), boot_id=boot)
                record = Record(op, correlation, descriptor, client, procedure=procedure,
                                previous_id=old_id, acquisition_id=expected_id, superseded=previous)
                self.records[oid] = self.active = record
                self._update(record)
                self.device.samples["acquisition_id"].invalidate("OPERATION_PENDING")
                record.task = self._spawn(self._execute_async(record))
                return op
        except (LocalFailure, OSError) as exc:
            self.device._invalidate("ADMISSION_UNVERIFIED")
            raise Rejected(503, "COMMUNICATION", getattr(exc, "code", "COMMUNICATION_FAILURE"),
                           "Current command preconditions could not be verified") from None
        finally:
            self.admitting = False

    async def _execute_async(self, record):
        async with self.device._io:
            name = record.operation.name
            try:
                client = await self.device._read_status()
                if not self._same_session(record) or not client.writes_enabled or self.device._closing or self.device._failed:
                    raise Rejected(503, "STATE", "NOT_SENT", "Session changed before transmission")
                status = self.device._current("general").value
                if name == "reboot":
                    if (status.activity != "idle" or record.superseded is not None) and "STOP_TIMEOUT" not in status.fault_codes:
                        raise Rejected(409, "STATE", "BUSY", "Reboot preconditions changed")
                    verb, fields = "reboot", {}
                elif name == "stop_acquisition":
                    observed = await self._named(client, record.procedure)
                    if (observed is not None and observed.acquisition_id == record.acquisition_id
                            and observed.state in TERMINAL):
                        await self._poll_async_locked(record)
                        return
                    try:
                        await self._check_cancel_target(record, client, observed)
                    except Rejected:
                        # Natural completion can occur between named status and
                        # the separately observed active identity.
                        await self._poll_async_locked(record)
                        if record.operation.cessation_verified:
                            return
                        raise
                    verb, fields = "cancel", {"name": record.procedure}
                else:
                    observed = await self._named(client, record.procedure)
                    if status.activity != "idle" or "STOP_TIMEOUT" in status.fault_codes or (
                            observed is not None and (observed.state not in TERMINAL or observed.acquisition_id != record.previous_id)) or (
                            observed is None and record.previous_id is not None):
                        raise Rejected(409, "STATE", "BUSY", "Acquisition preconditions changed")
                    status = await self._confirm(client, record.descriptor, record.operation.boot_id)
                    if status.activity != "idle" or "STOP_TIMEOUT" in status.fault_codes or not client.writes_enabled:
                        raise Rejected(409, "STATE", "BUSY", "Hardware is no longer verified idle")
                    verb, fields = "run", {"name": record.procedure}
                self._update(record, status="running", started_at=self.utc())
                self.device.samples["general"].invalidate("OPERATION_PENDING")
                self.device.samples["acquisition_id"].invalidate("OPERATION_PENDING")
                if verb == "reboot":
                    self.device._invalidate("REBOOT_PENDING")
                if verb == "cancel":
                    record.cancel_sent = True
                response, _ = await self.device._request(client, verb, fields)
                if response.verb == "error":
                    code = response.fields.get("code", "HARDWARE_ERROR")
                    if verb == "cancel" and code == "NOT_RUNNING":
                        await self._poll_async_locked(record)
                        return
                    self._finish(record, "failed", error=self._error(record, "HARDWARE", code,
                        "Hardware rejected the command", request_id=response.request_id))
                    return
                if response.verb != "accepted" or response.fields:
                    raise LocalFailure("UNUSABLE_ACCEPTANCE", response.request_id, uncertain=True)
                record.acknowledged = True
                if verb == "cancel":
                    self._update(record, status="cancelling")
                if verb != "reboot":
                    await self._poll_async_locked(record)
            except Rejected as exc:
                self._finish(record, "failed", error=self._error(record, exc.category, exc.code, exc.message))
            except (LocalFailure, OSError) as exc:
                code = getattr(exc, "code", "COMMUNICATION_FAILURE")
                if record.operation.status == "accepted":
                    self._finish(record, "failed", error=self._error(record, "COMMUNICATION", code, "No command was sent"))
                else:
                    self._unknown(record, code, request_id=getattr(exc, "request_id", None))
            except asyncio.CancelledError:
                if record.operation.status != "accepted" and not record.operation.cessation_verified:
                    self._unknown(record, "DEVICE_STOPPED")
                raise
            except Exception:
                self.device._failed = True
                self._unknown(record, "INTERNAL_OPERATION_FAILURE", category="INTERNAL")
                logging.getLogger(__name__).exception("async_operation_failed")

    async def _poll_async_locked(self, record):
        try:
            client = await self.device._read_status()
            general = self.device._current("general").value
            boot, descriptor = self.device.boot_id, client.descriptor
            op = record.operation
            if op.name == "reboot":
                if boot == op.boot_id:
                    return  # Even an idle old boot cannot prove an uncertain reboot did not execute.
                if record.superseded is not None:
                    prior, record.superseded = record.superseded, None
                    self._finish(prior, "unknown", error=self._error(prior, "COMMUNICATION", "HARDWARE_RESTARTED",
                        "Prior execution ceased on reboot; its outcome is not established"))
                if general.activity != "idle" or not await self._verified_settings(client):
                    return
                general = await self._confirm(client, descriptor, boot)
                if general.activity != "idle" or not client.writes_enabled or not all(
                        self.device._current(n).quality == "valid" for n in SETTING_NAMES):
                    return
                if record.acknowledged:
                    self._finish(record, "succeeded", result=RebootResult(previous_boot_id=op.boot_id, boot_id=boot))
                else:
                    self._finish(record, "unknown", error=op.error or self._error(record, "COMMUNICATION", "REBOOT_UNATTRIBUTED",
                        "Boot changed without attributable acknowledgement"))
                return
            if boot != op.boot_id:
                self._finish(record, "unknown", error=self._error(record, "COMMUNICATION", "HARDWARE_RESTARTED",
                    "The previous boot ceased; the operation outcome is not established"))
                return
            observed = await self._named(client, record.procedure)
            general = await self._confirm(client, descriptor, boot)
            expected_activity = record.procedure.replace("acquire_", "acquiring_")
            if record.acquisition_id is None and record.acknowledged and not record.attribution_blocked:
                if (self._same_session(record) and observed is not None
                        and observed.acquisition_id != record.previous_id
                        and (general.activity in ("idle", expected_activity) or "STOP_TIMEOUT" in general.fault_codes)):
                    # Acknowledgement plus a new named attempt in the original
                    # validated boot/session under exclusive control establishes association.
                    record.acquisition_id = observed.acquisition_id
                else:
                    # Inconsistent history cannot later be turned into success
                    # merely by seeing a different UUID.
                    record.attribution_blocked = True
            if record.acquisition_id is not None and (observed is None or observed.acquisition_id != record.acquisition_id):
                record.attribution_blocked = True
            if record.attribution_blocked or observed is None or observed.acquisition_id != record.acquisition_id:
                if record.operation.status != "unknown":
                    self._unknown(record, "ACQUISITION_UNATTRIBUTED", category="STATE")
                # No automatic adoption of unknown executions. Require fresh
                # verified idle and recovered settings before releasing ownership.
                if general.activity == "idle" and "STOP_TIMEOUT" not in general.fault_codes:
                    await self._reconcile_locked()
                return
            timed_out = "STOP_TIMEOUT" in general.fault_codes
            self._update(record, acquisition=observed, stop_timeout=op.stop_timeout or timed_out)
            if observed.state in TERMINAL:
                if general.activity != "idle" or timed_out:
                    self._unknown(record, "INCONSISTENT_ACTIVITY", category="STATE")
                    return
                error = self._error(record, "HARDWARE", observed.error_code,
                    "Hardware reported acquisition failure") if observed.error_code else None
                # A maintenance stop describes cessation, not a new acquisition.
                # Natural completion and failure are preserved in the result.
                if op.name == "stop_acquisition":
                    self._finish(record, "succeeded", result=observed)
                else:
                    self._finish(record, observed.state, result=observed, error=error)
            elif observed.state in ("running", "cancelling"):
                if general.activity == "idle":
                    return  # The next named read can resolve a completion race.
                if not timed_out and general.activity != record.procedure.replace("acquire_", "acquiring_"):
                    self._unknown(record, "INCONSISTENT_ACTIVITY", category="STATE")
                    return
                if timed_out or observed.state == "cancelling":
                    timeout_error = record.operation.error
                    if timed_out and (timeout_error is None or timeout_error.code != "STOP_TIMEOUT"):
                        timeout_error = self._error(record, "HARDWARE", "STOP_TIMEOUT", "Hardware cessation is not confirmed")
                    self._update(record, status="cancelling", cancellable=False,
                                 error=timeout_error if timed_out else None)
                elif record.cancel_sent:
                    self._update(record, status="unknown", cancellable=False,
                        error=record.operation.error or self._error(record, "STATE", "STOP_UNCONFIRMED", "Stop outcome is not confirmed"))
                else:
                    self._update(record, status="running", cancellable=op.name in PROCEDURES, error=None)
        except (LocalFailure, OSError) as exc:
            self._unknown(record, getattr(exc, "code", "COMMUNICATION_FAILURE"),
                          request_id=getattr(exc, "request_id", None))

    async def _check_cancel_target(self, record, client, observed):
        if (observed is None or observed.acquisition_id != record.acquisition_id or observed.state != "running"
                or not client.writes_enabled or self.device.boot_id != record.operation.boot_id):
            raise Rejected(409, "STATE", "NOT_CANCELLABLE", "Acquisition is not verified running")
        descriptor = client.descriptor
        if await self._identity(client) != record.acquisition_id:
            raise Rejected(409, "STATE", "ACQUISITION_MISMATCH", "Current acquisition identity differs")
        status = await self._confirm(client, descriptor, record.operation.boot_id)
        if status.activity != record.procedure.replace("acquire_", "acquiring_") or not client.writes_enabled:
            raise Rejected(409, "STATE", "NOT_CANCELLABLE", "Acquisition is no longer verified running")

    async def cancel(self, oid, correlation):
        self.get(oid)
        record = self.records[oid]
        if record.operation.status == "cancelled":
            return 200, record.operation
        if record.operation.name not in PROCEDURES or record.operation.cessation_verified or self.active is not record:
            raise Rejected(409, "STATE", "NOT_CANCELLABLE", "Operation cannot be cancelled")
        async with self.device._io:
            if self.active is not record:
                if record.operation.status == "cancelled":
                    return 200, record.operation
                raise Rejected(409, "STATE", "NOT_CANCELLABLE", "Operation is no longer active")
            if record.operation.status == "cancelling":
                return 202, record.operation
            if record.cancel_sent:
                # A repeated uncertain cancellation is not a new acceptance.
                raise Rejected(503, "COMMUNICATION", "CANCELLATION_OUTCOME_UNKNOWN", "Previous cancellation is unresolved")
            if record.acquisition_id is None or record.attribution_blocked:
                raise Rejected(409, "STATE", "NOT_CANCELLABLE", "Acquisition identity is not established")
            try:
                client = await self.device._read_status()
                if self.device.boot_id != record.operation.boot_id:
                    await self._poll_async_locked(record)
                    raise Rejected(409, "STATE", "NOT_CANCELLABLE", "Hardware boot changed")
                observed = await self._named(client, record.procedure)
                if observed is not None and observed.acquisition_id == record.acquisition_id and observed.state != "running":
                    await self._poll_async_locked(record)
                    if record.operation.status == "cancelled":
                        return 200, record.operation
                    if record.operation.status == "cancelling":
                        return 202, record.operation
                    raise Rejected(409, "STATE", "NOT_CANCELLABLE", "Acquisition is no longer running")
                await self._check_cancel_target(record, client, observed)
                record.cancel_sent = True  # Never repeat even if the reply is lost.
                response, _ = await self.device._request(client, "cancel", {"name": record.procedure})
                if response.verb == "error":
                    code = response.fields.get("code", "HARDWARE_ERROR")
                    record.cancel_sent = False  # An explicit rejection is not an accepted stop.
                    await self._poll_async_locked(record)
                    if record.operation.status == "cancelled":
                        return 200, record.operation
                    raise Rejected(409, "HARDWARE", code, "Hardware rejected cancellation")
                if response.verb != "accepted" or response.fields:
                    raise LocalFailure("UNUSABLE_ACCEPTANCE", response.request_id, uncertain=True)
                self._update(record, status="cancelling", cancellable=False)
                self.device._log(logging.INFO, "cancellation_accepted", operation_id=str(oid), correlation_id=correlation)
                return 202, record.operation
            except (LocalFailure, OSError) as exc:
                self._unknown(record, getattr(exc, "code", "COMMUNICATION_FAILURE"),
                              request_id=getattr(exc, "request_id", None))
                raise Rejected(503, "COMMUNICATION", "CANCELLATION_OUTCOME_UNKNOWN", "Cancellation evidence is unavailable") from None
