"""Receiver-specific operation admission, tracking, and evidence-based completion."""

import asyncio
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
import logging
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken, Request, encode_request
from synqaro_protocol.errors import ProtocolError
from synqaro_dummy.hardware.fictitious_receiver.validation import parse_frequency
from synqaro_dummy.profiles.fictitious_receiver import ERROR_CATALOG
from .state import Frequency, Observation, utc

Lifecycle = Literal['accepted', 'running', 'cancelling', 'succeeded', 'failed', 'cancelled', 'unknown']
Command = Literal['set_frequency', 'calibrate', 'scan', 'reboot']
TERMINAL = frozenset({'succeeded', 'failed', 'cancelled'})
InputFrequency = Annotated[float, Field(strict=True, ge=1, le=10,
    description='Original numeric GHz input; rounded to nearest 0.000001 GHz, ties toward higher frequency.',
    json_schema_extra={'x-unit': 'GHz'})]


class EmptyParameters(BaseModel):
    model_config = ConfigDict(extra='forbid')


class SetParameters(EmptyParameters):
    value: InputFrequency


class ScanParameters(EmptyParameters):
    start: InputFrequency
    stop: InputFrequency
    dwell_ms: Annotated[int, Field(strict=True, ge=1, le=1000, json_schema_extra={'x-unit': 'ms'})]


class StartRequest(EmptyParameters):
    operation_id: UUID


class SetRequest(StartRequest, SetParameters):
    pass


class ScanRequest(StartRequest, ScanParameters):
    pass


class RebootResult(BaseModel):
    previous_boot_id: str
    boot_id: str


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
    name: Command
    parameters: SetParameters | ScanParameters | EmptyParameters
    status: Lifecycle = 'accepted'
    accepted_at: str
    started_at: str | None = None
    completed_at: str | None = None
    cancellable: bool | None = False
    cessation_verified: bool = False
    result: Observation[Frequency] | RebootResult | None = None
    error: OperationError | None = None


class Rejected(Exception):
    def __init__(self, status, category, code, message=None, details=None):
        self.status, self.category, self.code = status, category, code
        self.message = message or (ERROR_CATALOG[code].message if code in ERROR_CATALOG else code)
        self.details = details
        super().__init__(self.message)


def exact_parameters(name, raw, config):
    """Validate the original JSON number, not a binary-float approximation."""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON field')
            result[key] = value
        return result
    try:
        data = json.loads(raw, parse_float=Decimal, object_pairs_hook=unique)
        fields, rounded = {}, {}
        for key in {'set_frequency': ('value',), 'scan': ('start', 'stop')}.get(name, ()):
            value = data[key]
            if type(value) not in (int, Decimal) or not Decimal(value).is_finite():
                raise ValueError('Expected finite JSON number')
            token = NumericToken(str(value))
            rounded[key] = parse_frequency(token, config)
            fields[key] = token
        if name == 'scan':
            if (abs(rounded['stop'] - rounded['start']) <
                    Decimal(str(config.frequency_resolution)) * (config.scan_points - 1)):
                raise Rejected(422, 'VALIDATION', 'INVALID_PARAMETER', 'Scan requires ten distinct rounded points',
                               {'reason': 'INSUFFICIENT_DISTINCT_POINTS'})
            dwell = data['dwell_ms']
            if (type(dwell) is not int or not 1 <= dwell <= config.scan_max_dwell_ms
                    or config.scan_points * (config.max_tuning_ms + dwell) > config.scan_timeout_ms):
                raise ValueError('Invalid dwell or execution budget')
            fields['dwell_ms'] = NumericToken(str(dwell))
        if fields:
            fields['unit'] = 'GHz'
            # Validate the complete worst-case wire frame before admission.
            encode_request(Request('set' if name == 'set_frequency' else 'run', 4294967295, {},
                                   {'name': 'frequency' if name == 'set_frequency' else name, **fields}))
        return fields, rounded
    except ProtocolError as exc:
        raise Rejected(422, 'VALIDATION', exc.code) from None
    except (ValueError, KeyError, TypeError, InvalidOperation, OverflowError):
        raise Rejected(422, 'VALIDATION', 'INVALID_REQUEST', 'Invalid original JSON parameters') from None


@dataclass
class Record:
    operation: Operation
    correlation: str
    boot: str | None = None
    acknowledged: bool = False
    cancel_accepted: bool = False
    cancel_uncertain: bool = False
    terminated: float | None = None
    uncertainty_at: float | None = None
    task: asyncio.Task | None = None


class ReceiverOperations:
    """One active hardware-modifying execution; never queue or replay a command."""

    def __init__(self, device):
        self.device = device
        self.records = {}
        self.active = None
        self.admitting = False
        self.tasks = set()

    def _prune(self):
        now = self.device.clock.monotonic()
        settings = self.device.store.settings
        terminated = sorted(((r.terminated, k) for k, r in self.records.items() if r.terminated is not None),
                            key=lambda item: item[0])
        excess = max(0, len(terminated) - settings.operation_retention_count)
        for index, (at, key) in enumerate(terminated):
            if index < excess or now - at >= settings.operation_retention_seconds:
                del self.records[key]

    def get(self, operation_id):
        self._prune()
        if operation_id not in self.records:
            raise Rejected(404, 'STATE', 'OPERATION_NOT_FOUND', 'Operation is not retained')
        return self.records[operation_id].operation

    def _update(self, record, **changes):
        previous = record.operation
        record.operation = previous.model_copy(update=changes)
        if previous != record.operation:
            self.device._log(logging.INFO, 'operation_changed', operation_id=str(previous.operation_id),
                             correlation_id=record.correlation, status=record.operation.status)
            self.device.publisher.offer("operations", record.operation)
            self.device.publisher.health_changed()

    def _error(self, record, category, code, **details):
        return OperationError(category=category, code=code,
            message=ERROR_CATALOG[code].message if code in ERROR_CATALOG else code,
            timestamp=utc(self.device.clock), correlation_id=record.correlation, details=details or None)

    def _finish(self, record, status, *, error=None, result=None):
        self._update(record, status=status, error=error, result=result, cancellable=False,
                     completed_at=utc(self.device.clock), cessation_verified=True)
        record.terminated = self.device.clock.monotonic()
        if self.active is record:
            self.active = None
        self._prune()
        self.device.publisher.health_changed()

    def _unknown(self, record, code, *, category='COMMUNICATION', **details):
        if record.uncertainty_at is None:
            record.uncertainty_at = self.device.clock.monotonic()
        self._update(record, status='unknown', cancellable=False,
                     error=self._error(record, category, code, **details))
        self.device._invalidate_connection(code)
        self.device.publisher.health_changed()

    def hardware_restarted(self, boot):
        record = self.active
        if record is None or record.boot is None or record.boot == boot:
            return
        if record.operation.name == 'reboot' and record.acknowledged:
            # Acknowledgment plus compatible rediscovery is checked in poll().
            return
        self._unknown(record, 'HARDWARE_RESTARTED')
        # A changed boot proves old execution ceased, not its outcome.
        self._finish(record, 'unknown', error=record.operation.error)

    def _spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        def done(completed):
            self.tasks.discard(completed)
            if not completed.cancelled():
                completed.exception()  # The initiating HTTP request may have disconnected.
        task.add_done_callback(done)
        return task

    async def start(self, name, request, fields, rounded, correlation):
        self._prune()
        oid = request.operation_id
        if oid in self.records:
            raise Rejected(409, 'STATE', 'DUPLICATE_OPERATION_ID', 'Operation ID already registered')
        if self.active is not None or self.admitting:
            raise Rejected(409, 'STATE', 'BUSY')
        if self.device._closing or self.device._failed:
            raise Rejected(503, 'STATE', 'DEVICE_NOT_READY')
        self.admitting = True
        try:
            async with self.device._io:
                await self.device._read('status')
                status = self.device.snapshot().status
                client = self.device.client
                if (self.device._closing or self.device._failed or status.quality != 'valid'
                        or not client or not client.writes_enabled):
                    raise Rejected(503, 'COMMUNICATION', 'DEVICE_NOT_READY', 'No verified writable hardware session')
                if status.value.activity != 'idle':
                    raise Rejected(409, 'STATE', 'BUSY')
                faults = status.value.fault_codes
                if name != 'reboot' and ('SYNTHESIZER_FAILURE' in faults or
                        name == 'calibrate' and 'CALIBRATION_REFERENCE_UNAVAILABLE' in faults):
                    raise Rejected(409, 'HARDWARE', 'HARDWARE_FAULT')
                # No await between registration and ownership reservation.
                op = Operation(operation_id=oid, name=name, parameters=request.model_dump(mode='json', exclude={'operation_id'}),
                               accepted_at=utc(self.device.clock))
                record = Record(op, correlation, boot=self.device.boot_id)
                self.records[oid] = self.active = record
                self.device._log(logging.INFO, 'operation_changed', operation_id=str(oid),
                                 correlation_id=correlation, status='accepted')
                self.device.publisher.offer("operations", op)
                self.device.frequency.invalidate('OPERATION_PENDING')
                self.device.status.invalidate('OPERATION_PENDING')
                self.device.publisher.health_changed()
                record.task = self._spawn(self._execute(record, fields, rounded))
        finally:
            self.admitting = False
        if name == 'set_frequency':
            await asyncio.shield(record.task)
            return record.operation
        return op

    async def _execute(self, record, fields, rounded):
        name = record.operation.name
        async with self.device._io:
            try:
                if self.active is not record:
                    return
                client = self.device.client
                if not client or not client.writes_enabled or self.device.boot_id != record.boot:
                    self._finish(record, 'failed', error=self._error(record, 'STATE', 'DEVICE_NOT_READY'))
                    return
                self.device.frequency.invalidate('OPERATION_PENDING')
                self.device.status.invalidate('OPERATION_PENDING')
                self._update(record, status='running', started_at=utc(self.device.clock))
                if name == 'set_frequency':
                    verb, wire = 'set', {'name': 'frequency', **fields}
                elif name == 'reboot':
                    verb, wire = 'reboot', {}
                else:
                    verb, wire = 'run', {'name': name, **fields}
                response = await client.request(verb, wire)
                if response.verb == 'error':
                    code = response.fields.get('code', 'HARDWARE_ERROR')
                    self._finish(record, 'failed', error=self._error(record, 'HARDWARE', code, wire_request_id=response.request_id))
                    await self.device._read('status')
                    return
                if name == 'set_frequency':
                    client.contract.refresh_usable(('get', 'frequency'), response)
                    if Decimal(response.fields['value'].text) != rounded['value']:
                        raise LocalFailure('UNUSABLE_REFRESH', response.request_id, uncertain=True)
                    result = Observation[Frequency](value=float(rounded['value']), quality='valid',
                        received_at=self.device._receipt(client, response), reason='ACQUISITION_TIME_UNKNOWN')
                    if client.ready and self.device.boot_id == record.boot:
                        self.device.frequency.set(value=result.value, now=self.device.clock.monotonic(),
                            received_at=result.received_at, reason=result.reason)
                    # A historical verified set result survives later connection loss;
                    # a current observation may not be restored after invalidation.
                    self._finish(record, 'succeeded', result=result)
                    await self.device._read('status')
                elif response.verb == 'accepted':
                    record.acknowledged = True
                    self._update(record, cancellable=None if name == 'calibrate' else name == 'scan')
                else:
                    raise LocalFailure('MALFORMED_RESPONSE', response.request_id, uncertain=True)
            except (LocalFailure, OSError) as exc:
                if self.active is record:
                    self._unknown(record, getattr(exc, 'code', 'COMMUNICATION_FAILURE'),
                                  wire_request_id=getattr(exc, 'request_id', None))
            except Exception:
                if self.active is record:
                    self._unknown(record, 'INTERNAL_OPERATION_FAILURE', category='INTERNAL')
                self.device._failed = True
                self.device._log(logging.ERROR, 'operation_task_failed', operation_id=str(record.operation.operation_id))

    async def poll(self):
        self._prune()
        record = self.active
        if record is None or record.task and not record.task.done():
            return
        async with self.device._io:
            if self.active is not record:
                return
            await self.device._read('status')
            if self.active is not record:
                return
            status = self.device.snapshot().status
            if status.quality != 'valid' or not self.device.client or not self.device.client.ready:
                if record.operation.status != 'unknown':
                    self._unknown(record, status.reason or 'STATUS_UNAVAILABLE')
                return
            op = record.operation
            if op.name == 'reboot':
                if self.device.boot_id != record.boot:
                    if record.acknowledged:
                        self._finish(record, 'succeeded', result=RebootResult(previous_boot_id=record.boot,
                                                                            boot_id=self.device.boot_id))
                    else:
                        self._finish(record, 'unknown', error=op.error)
                return
            if op.name == 'set_frequency':
                # A verified read after the bounded tuning interval is evidence
                # of cessation, never evidence of the lost command's success.
                if (op.status == 'unknown' and status.value.activity == 'idle'
                        and record.uncertainty_at is not None
                        and self.device.clock.monotonic() - record.uncertainty_at >= self.device.target.settings.max_tuning_ms / 1000):
                    await self.device._read('frequency')
                    observation = self.device.snapshot().frequency
                    if self.active is record and (observation.quality == 'valid' or
                            observation.reason in ('UNVERIFIED', 'FREQUENCY_READ_FAILED')):
                        self._finish(record, 'unknown', error=op.error)
                return
            if not record.acknowledged:
                # Without an attributable start acknowledgement, a retained
                # procedure result may belong to a previous execution.
                if status.value.activity == 'idle' and self.device.client.writes_enabled:
                    self._finish(record, 'unknown', error=op.error)
                return
            try:
                response = await self.device.client.request('status', {'name': op.name})
                self.device.client.contract.refresh_usable(('status', op.name), response)
                if not self.device.client.ready or self.device.client.general.fields['boot_id'] != record.boot:
                    return
                state = response.fields['state']
                if state in TERMINAL and status.value.activity == 'idle':
                    error = self._error(record, 'HARDWARE', response.fields.get('error_code', 'HARDWARE_ERROR')) if state == 'failed' else None
                    self._finish(record, state, error=error)
                elif state in ('running', 'cancelling'):
                    if state == 'cancelling' and 'STOP_TIMEOUT' in status.value.fault_codes:
                        self._update(record, status='cancelling', cancellable=False,
                                     error=self._error(record, 'HARDWARE', 'STOP_TIMEOUT'))
                    else:
                        self._update(record, status=state, cancellable=(None if op.name == 'calibrate' and state == 'running'
                            and not record.cancel_uncertain else state == 'running' and not record.cancel_uncertain))
                elif state in ('unknown', 'never_started'):
                    self._unknown(record, 'UNUSABLE_STATUS')
                    if status.value.activity == 'idle':
                        self._finish(record, 'unknown', error=record.operation.error)
            except (LocalFailure, OSError) as exc:
                self._unknown(record, getattr(exc, 'code', 'COMMUNICATION_FAILURE'),
                                  wire_request_id=getattr(exc, 'request_id', None))

    async def cancel(self, oid, correlation):
        self.get(oid)
        record = self.records[oid]
        op = record.operation
        if op.status == 'cancelled':
            return 200, op
        if op.cessation_verified:
            raise Rejected(409, 'STATE', 'NOT_CANCELLABLE')
        if op.status == 'cancelling' or record.cancel_accepted and op.status not in TERMINAL:
            return 202, op
        if self.active is not record or op.name not in ('calibrate', 'scan') or op.status != 'running' or not record.acknowledged or record.cancel_uncertain:
            raise Rejected(409, 'STATE', 'NOT_CANCELLABLE')
        # Recheck under the hardware lock; concurrent cancel requests cannot resend.
        async with self.device._io:
            op = record.operation
            if op.status == 'cancelled':
                return 200, op
            if op.cessation_verified:
                raise Rejected(409, 'STATE', 'NOT_CANCELLABLE')
            if op.status == 'cancelling' or record.cancel_accepted and op.status not in TERMINAL:
                return 202, op
            if self.active is not record or op.status != 'running' or record.cancel_uncertain:
                raise Rejected(409, 'STATE', 'NOT_CANCELLABLE')
            try:
                client = self.device.client
                if (not client or not client.writes_enabled
                        or client.general.fields['boot_id'] != record.boot):
                    raise Rejected(503, 'COMMUNICATION', 'DEVICE_NOT_READY')
                response = await client.request('cancel', {'name': op.name})
                if response.verb == 'error':
                    raise Rejected(409, 'HARDWARE', response.fields.get('code', 'NOT_CANCELLABLE'))
                if response.verb != 'accepted' or response.fields.get('name') != op.name:
                    raise LocalFailure('MALFORMED_RESPONSE', response.request_id, uncertain=True)
                record.cancel_accepted = True
                self._update(record, status='cancelling', cancellable=False)
                self.device._log(logging.INFO, 'cancellation_accepted', operation_id=str(oid), correlation_id=correlation)
                return 202, record.operation
            except (LocalFailure, OSError) as exc:
                record.cancel_uncertain = True
                self._unknown(record, getattr(exc, 'code', 'COMMUNICATION_FAILURE'),
                                  wire_request_id=getattr(exc, 'request_id', None))
                raise Rejected(503, 'COMMUNICATION', 'CANCELLATION_OUTCOME_UNKNOWN') from None

    async def close(self):
        # Do not convert process shutdown into an implicit hardware cancellation.
        if self.tasks:
            await asyncio.gather(*tuple(self.tasks), return_exceptions=True)
