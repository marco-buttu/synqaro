"""Own one typed Gaia client, one exchange arbiter and passive observations."""

import asyncio
import logging
from uuid import uuid4

from synqaro_dummy.hardware.fictitious_gaia_receiver.client import (
    GaiaReceiverClient, GaiaClientError, GaiaClosedError, GaiaProtocolError,
    GaiaRemoteError, GaiaSocketError, GaiaTimeoutError, GaiaCancelledError,
)

from .config import ConfigurationStore
from .observations import (
    BrokerHealth, Description, DeviceHealth, HardwareHealth, Health,
    Observation, Sample, Snapshot, Status, SystemClock, utc,
    CodeObservation, EnabledObservation, CurrentObservation, VoltageObservation, TemperatureObservation,
    IndexedCode, IndexedEnabled, IndexedCurrent, IndexedVoltage, IndexedTemperature,
)
from .operations import Operation, OperationRegistry, Rejected
from .publication import GaiaPublisher


_LOG = logging.getLogger(__name__)
_IDENTIFICATION = {"identity": "GAIA-INSPIRED RECEIVER 1", "board_name": "DUMMY-GAIA-RECEIVER"}
_RECOVERABLE = (GaiaSocketError, GaiaClosedError, GaiaTimeoutError, GaiaProtocolError, GaiaRemoteError)
_GROUPS = {
    "drain_code": (10, "get_drain_code", CodeObservation, IndexedCode),
    "gate_code": (10, "get_gate_code", CodeObservation, IndexedCode),
    "enabled": (10, "is_enabled", EnabledObservation, IndexedEnabled),
    "drain_current": (10, "get_drain_current", CurrentObservation, IndexedCurrent),
    "reference_voltage": (2, "get_reference_voltage", VoltageObservation, IndexedVoltage),
    "adc_temperature": (2, "get_adc_temperature", TemperatureObservation, IndexedTemperature),
}
_CHANNEL_GROUPS = ("drain_code", "gate_code", "enabled", "drain_current")


class GaiaDevice:
    """Model-specific lifecycle and exchange ownership, local to one event loop."""

    def __init__(self, store: ConfigurationStore, *, clock=None,
                 client_factory=GaiaReceiverClient.open, broker_connector=None):
        self.store = store
        self.clock = clock if clock is not None else SystemClock()
        self.session_id = str(uuid4())
        self.client_factory = client_factory
        self.client = None
        self._task = None
        self._close_task = None
        self._publisher_close_task = None
        self._closing = False
        self._fatal = False
        self._connected = False
        self._reopen = False
        self._wake = asyncio.Event()
        self._idle = asyncio.Event()
        self._idle.set()
        self._identification = {key: Sample(Observation[str]) for key in _IDENTIFICATION}
        self._samples = {(group, index): Sample(model)
                         for group, (count, _, model, _) in _GROUPS.items()
                         for index in range(1, count + 1)}
        self._items = [("status", key) for key in _IDENTIFICATION] + list(self._samples)
        self._initial_fraction = {item: (i + 1) / len(self._samples)
                                  for i, item in enumerate(self._samples)}
        self._epoch = None
        self._cursor = 0
        self._periodic_priority = True
        self._last_dispatch = {}
        self._retry_at = self.clock.monotonic()
        self._current_faults: set[int] = set()
        self._last_known_faults: set[int] = set()
        self._unresolved: dict[int, str] = {}
        self.operations = OperationRegistry(self)
        self.publisher = GaiaPublisher(self, **({"connector": broker_connector} if broker_connector is not None else {}))

    def _log(self, level, event, **fields):
        _LOG.log(level, event, extra={"device_fields": fields})

    def description(self) -> Description:
        return Description(name=self.store.name, session_id=self.session_id)

    @property
    def ready(self) -> bool:
        return self._connected and not self._closing and not self._fatal

    def health(self) -> Health:
        broker_connected = self.publisher.connected
        degraded = (not self.ready or not broker_connected or self._current_faults
                    or self._last_known_faults or self._unresolved)
        software_health = "unhealthy" if self._fatal else "degraded" if degraded else "healthy"
        return Health(device=DeviceHealth(health=software_health, ready=self.ready),
                      hardware=HardwareHealth(connected=self.ready,
                                              health="fault" if self._current_faults else "unknown"),
                      nats=BrokerHealth(status="connected" if broker_connected else "disconnected"))

    def snapshot(self) -> Snapshot:
        now = self.clock.monotonic()
        settings = self.store.settings
        inhibited = self._current_faults | self._last_known_faults | self._unresolved.keys()
        status = Status(**{key: sample.current(now, settings.status)
                           for key, sample in self._identification.items()},
                        current_fault_channels=tuple(sorted(self._current_faults)),
                        last_known_fault_channels=tuple(sorted(self._last_known_faults)),
                        write_inhibited_channels=tuple(sorted(inhibited)),
                        unresolved_operation_ids=dict(self._unresolved))
        groups = {
            group: tuple(indexed(index=index, **self._samples[group, index].current(
                now, getattr(settings, group)).model_dump())
                         for index in range(1, count + 1))
            for group, (count, _, _, indexed) in _GROUPS.items()
        }
        return Snapshot(session_id=self.session_id, configuration_revision=self.store.revision,
                        status=status, **groups)

    def wake_scheduler(self) -> None:
        self._wake.set()

    def configuration_changed(self, result, *, correlation_id: str) -> None:
        self._log(logging.INFO, "configuration_changed", configuration_revision=self.store.revision,
                  correlation_id=correlation_id)
        self.publisher.configuration_changed(result)
        self.wake_scheduler()

    async def start(self) -> None:
        if self._closing:
            raise RuntimeError("Device is closed")
        if self._task is None:
            self._task = asyncio.create_task(self._poll())
            self.publisher.start()
            self._log(logging.INFO, "device_started")

    def _lose_connection(self, reason: str) -> None:
        self._connected = False
        self._retry_at = self.clock.monotonic() + 1
        self._last_known_faults.update(self._current_faults)
        self._current_faults.clear()
        for sample in (*self._identification.values(), *self._samples.values()):
            sample.invalidate(reason, unavailable=True)
        self.publisher.health_changed()

    def _internal_failure(self) -> None:
        self._fatal = True
        self._lose_connection("INTERNAL_FAILURE")
        self._log(logging.ERROR, "internal_failure")
        self.wake_scheduler()

    def _fault(self, channel: int) -> None:
        self._current_faults.add(channel)
        self._last_known_faults.discard(channel)
        for group in _CHANNEL_GROUPS:
            self._samples[group, channel].invalidate("HARDWARE_FAULT", unavailable=True)

    def _diagnostic(self, exc: GaiaClientError, *, channel_exchange: bool) -> Rejected:
        details = {}
        if exc.request_id is not None:
            details["wire_request_id"] = exc.request_id
        if isinstance(exc, GaiaRemoteError):
            details.update(remote_code=exc.code, remote_symbol=exc.symbol)
            if exc.code == 1100 and channel_exchange:
                return Rejected(502, "HARDWARE", "HARDWARE_FAULT", "Receiver channel fault", details)
            return Rejected(502, "PROTOCOL", "GAIA_REMOTE_REJECTION", "Receiver rejected exchange", details)
        if isinstance(exc, GaiaSocketError):
            self._reopen = True
            code = "GAIA_SOCKET_ERROR"
        elif isinstance(exc, GaiaClosedError):
            self._reopen = True
            code = "GAIA_CLOSED"
        elif isinstance(exc, GaiaTimeoutError):
            code = "GAIA_TIMEOUT"
        elif isinstance(exc, GaiaProtocolError):
            return Rejected(502, "PROTOCOL", "GAIA_PROTOCOL_ERROR", "Invalid receiver response", details)
        else:
            return Rejected(500, "INTERNAL", "INTERNAL_FAILURE", "Unexpected Device failure", details)
        return Rejected(502, "COMMUNICATION", code, "Receiver communication failed", details)

    def _exchange_failure(self, exc: GaiaClientError, item, *, write=False) -> Rejected:
        group, index = item
        diagnostic = self._diagnostic(exc, channel_exchange=group in _CHANNEL_GROUPS)
        if diagnostic.category == "INTERNAL":
            self._internal_failure()
        elif isinstance(exc, GaiaRemoteError) and group != "status":
            if exc.code == 1100 and group in _CHANNEL_GROUPS:
                self._fault(index)
            elif not write:
                self._samples[item].invalidate(diagnostic.code, unavailable=True)
        else:
            self._lose_connection(diagnostic.code)
        self._log(logging.WARNING, "exchange_failed", code=diagnostic.code,
                  group=group, index=index, details=diagnostic.details)
        return diagnostic

    async def _ensure_client(self) -> None:
        if self.client is not None and self._reopen:
            try:
                await self.client.reopen()
            except GaiaClosedError:
                await self.client.close()
                self.client = None
        if self.client is None:
            settings = self.store.settings
            self.client = await self.client_factory(
                settings.udp_host, settings.udp_port, timeout=settings.udp_timeout_ms / 1000)
        self._reopen = False

    def _deadline(self, item) -> float:
        group, _ = item
        period = getattr(self.store.settings, group).acquisition_period_ms / 1000
        if item in self._last_dispatch:
            return self._last_dispatch[item] + period
        if self._epoch is None:
            return float("inf")
        return self._epoch + period * self._initial_fraction[item]

    def _due(self):
        now = self.clock.monotonic()
        for offset in range(len(self._items)):
            position = (self._cursor + offset) % len(self._items)
            item = self._items[position]
            if self._deadline(item) <= now:
                return position, item
        return None

    def claim_exchange(self) -> None:
        if not self._idle.is_set():
            raise RuntimeError("Exchange ownership invariant violated")
        self._idle.clear()

    def release_exchange(self, *, periodic: bool = False) -> None:
        # After HTTP work, at least one due poll has priority. After a
        # periodic exchange, yield one opportunity for unreserved HTTP
        # work; an already-admitted write always wins the next boundary.
        self._periodic_priority = not periodic
        self._idle.set()
        self.wake_scheduler()
        # Observe complete exchange/operation state, never await a broker.
        self.publisher.health_changed()

    async def wait_for_exchange(self) -> None:
        await self._idle.wait()

    @staticmethod
    def _busy_error():
        return Rejected(409, "STATE", "BUSY", "Device exchange is busy")

    def _require_ready(self) -> None:
        if not self.ready:
            raise Rejected(503, "COMMUNICATION", "DEVICE_NOT_READY", "Receiver is not ready")

    def check_write_ready(self, channel: int) -> None:
        self._require_ready()
        if channel in self._unresolved:
            raise Rejected(409, "STATE", "WRITE_OUTCOME_UNKNOWN", "Channel has an unresolved write",
                           {"operation_id": self._unresolved[channel]})
        if channel in self._current_faults or channel in self._last_known_faults:
            raise Rejected(409, "HARDWARE", "HARDWARE_FAULT", "Channel fault inhibits writes")

    def check_write_admission(self, channel: int) -> None:
        self.check_write_ready(channel)
        if self.operations.active:
            raise self._busy_error()
        # An already-dispatched read permits one write reservation; an idle
        # due periodic item takes priority over a new unreserved HTTP exchange.
        if self._idle.is_set() and self._periodic_priority and self._due() is not None:
            self.wake_scheduler()
            raise self._busy_error()

    async def _read(self, item) -> Observation:
        group, index = item
        self._last_dispatch[item] = self.clock.monotonic()
        try:
            if group == "status":
                value = await getattr(self.client, index)()
                if value != _IDENTIFICATION[index]:
                    raise GaiaProtocolError("Unexpected hardware identification")
                sample = self._identification[index]
            else:
                value = await getattr(self.client, _GROUPS[group][1])(index)
                sample = self._samples[item]
            if self._closing:
                raise GaiaClosedError("Device closed")
            sample.set(value=value, now=self.clock.monotonic(), received_at=utc(self.clock))
            if group in _CHANNEL_GROUPS:
                self._current_faults.discard(index)
                self._last_known_faults.discard(index)
            return sample.current(self.clock.monotonic(), getattr(self.store.settings, group))
        except GaiaClientError as exc:
            raise self._exchange_failure(exc, item) from None
        except asyncio.CancelledError:
            self._lose_connection("GAIA_CLOSED")
            raise
        except Exception:
            self._internal_failure()
            raise Rejected(500, "INTERNAL", "INTERNAL_FAILURE", "Unexpected Device failure") from None

    async def acquire(self, group: str, index: int, *, fresh: bool = False) -> Observation:
        item = group, index
        if item not in self._samples or type(index) is not int:
            raise Rejected(422, "VALIDATION", "INVALID_REQUEST", "Invalid property index")
        self._require_ready()
        sample = self._samples[item]
        timing = getattr(self.store.settings, group)
        now = self.clock.monotonic()
        if not fresh and (group not in _CHANNEL_GROUPS or index not in self._unresolved):
            if sample.reusable(now, timing):
                return sample.current(now, timing)
        if (not self._idle.is_set() or self.operations.active
                or (self._periodic_priority and self._due() is not None)):
            self.wake_scheduler()
            raise self._busy_error()
        self.claim_exchange()
        try:
            return await self._read(item)
        finally:
            self.release_exchange()

    def _invalidate_write(self, record: Operation, reason: str) -> None:
        channel = record.parameters.channel
        group = record.name.removeprefix("set_")
        affected = (group, "drain_current") if group == "enabled" else (group,)
        for key in affected:
            self._samples[key, channel].invalidate(reason)

    async def perform_write(self, record: Operation) -> None:
        channel, value = record.parameters.channel, record.parameters.value
        if record.name == "set_enabled":
            ack = await (self.client.enable(channel) if value else self.client.disable(channel))
        else:
            ack = await getattr(self.client, record.name)(channel, value)
        if type(ack) is not int or ack != channel:
            raise GaiaProtocolError("Unexpected write acknowledgement", write_outcome="unknown")
        self._invalidate_write(record, "WRITE_ACKNOWLEDGED")

    def write_failure(self, record: Operation, exc, outcome) -> Rejected:
        channel = record.parameters.channel
        if outcome == "unknown":
            self._unresolved[channel] = str(record.operation_id)
            self._invalidate_write(record, "WRITE_OUTCOME_UNKNOWN")
        if isinstance(exc, GaiaClientError):
            return self._exchange_failure(exc, (record.name.removeprefix("set_"), channel), write=True)
        if isinstance(exc, GaiaCancelledError):
            self._lose_connection("GAIA_CLOSED")
            return Rejected(502, "COMMUNICATION", "GAIA_CLOSED", "Exchange interrupted",
                            {"wire_request_id": exc.request_id} if exc.request_id is not None else None)
        self._internal_failure()
        return Rejected(500, "INTERNAL", "INTERNAL_FAILURE", "Unexpected Device failure")

    async def _wait_until(self, deadline: float | None = None) -> None:
        if deadline is None:
            await self._wake.wait()
        else:
            delay = deadline - self.clock.monotonic()
            if delay > 0 and not self._closing:
                try:
                    await asyncio.wait_for(self._wake.wait(), delay)
                except TimeoutError:
                    pass
        self._wake.clear()

    async def _poll(self) -> None:
        try:
            while not self._closing and not self._fatal:
                if not self._idle.is_set() or self.operations.active:
                    await self._wait_until()
                    continue
                if not self._connected:
                    if self.clock.monotonic() < self._retry_at:
                        await self._wait_until(self._retry_at)
                        continue
                    self.claim_exchange()
                    try:
                        await self._ensure_client()
                        if self._closing:
                            break
                        for key in _IDENTIFICATION:
                            await self._read(("status", key))
                            if self._closing:
                                return
                        self._connected = True
                        if self._epoch is None:
                            self._epoch = self.clock.monotonic()
                        self._log(logging.INFO, "identity_verified")
                    except _RECOVERABLE as exc:
                        if not self._closing:
                            self._exchange_failure(exc, ("status", "identity"))
                    except Rejected:
                        pass  # _read already committed the failure.
                    finally:
                        self.release_exchange()
                    continue
                due = self._due()
                if due is None:
                    await self._wait_until(min(self._deadline(item) for item in self._items))
                    continue
                position, item = due
                self._cursor = (position + 1) % len(self._items)
                self.claim_exchange()
                try:
                    await self._read(item)
                except Rejected:
                    pass
                finally:
                    self.release_exchange(periodic=True)
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            raise
        except Exception:
            self._internal_failure()
        finally:
            if self.client is not None:
                await self.client.close()

    async def _finish_close(self) -> None:
        # Do not await an exchange deadline before closing the client. Any
        # reserved write must recheck closing and record known no-send.
        if self.client is not None:
            await self.client.close()
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)
        await self.operations.close()
        await self._idle.wait()
        self._log(logging.INFO, "device_closed")

    async def close(self) -> None:
        if self._close_task is None:
            self._closing = True
            self._lose_connection("DEVICE_CLOSED")
            self.wake_scheduler()
            self._close_task = asyncio.create_task(self._finish_close())
            # The shared publisher has its own bounded client cleanup.
            # Stop it independently of the 2 s local exchange/accounting
            # budget; publication during shutdown is best-effort.
            self._publisher_close_task = asyncio.create_task(self.publisher.close())
        try:
            await asyncio.wait_for(asyncio.shield(self._close_task), 2)
        except TimeoutError:
            self._log(logging.ERROR, "device_cleanup_timeout")
        await asyncio.shield(self._publisher_close_task)
