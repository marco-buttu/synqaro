"""Own one typed Gaia client and one monotonic acquisition scheduler."""

import asyncio
import logging
from uuid import uuid4

from synqaro_dummy.hardware.fictitious_gaia_receiver.client import (
    GaiaReceiverClient, GaiaClientError, GaiaClosedError, GaiaProtocolError,
    GaiaRemoteError, GaiaSocketError, GaiaTimeoutError,
)

from .config import ConfigurationStore
from .observations import (
    BrokerHealth, Description, DeviceHealth, HardwareHealth, Health,
    Observation, Sample, Snapshot, Status, SystemClock, utc,
)


_LOG = logging.getLogger(__name__)
_IDENTIFICATION = {"identity": "GAIA-INSPIRED RECEIVER 1", "board_name": "DUMMY-GAIA-RECEIVER"}
_RECOVERABLE = (GaiaSocketError, GaiaClosedError, GaiaTimeoutError, GaiaProtocolError, GaiaRemoteError)


class GaiaDevice:
    """Model-specific lifecycle. Passive access never triggers an exchange."""

    def __init__(self, store: ConfigurationStore, *, clock=None,
                 client_factory=GaiaReceiverClient.open, broker_connector=None):
        self.store = store
        self.clock = clock if clock is not None else SystemClock()
        self.session_id = str(uuid4())
        self.client_factory = client_factory
        self.broker_connector = broker_connector
        self.publisher = None
        self.client = None
        self._task = None
        self._close_task = None
        self._closing = False
        self._fatal = False
        self._connected = False
        self._reopen = False
        self._wake = asyncio.Event()
        self._identification = {key: Sample(Observation[str]) for key in _IDENTIFICATION}
        self._last_dispatch = {}

    def _log(self, level, event, **fields):
        _LOG.log(level, event, extra={"device_fields": fields})

    def description(self) -> Description:
        return Description(name=self.store.name, session_id=self.session_id)

    def health(self) -> Health:
        ready = self._connected and not self._closing and not self._fatal
        # Publication is intentionally not composed until Task 5.
        return Health(device=DeviceHealth(health="unhealthy" if self._fatal else "degraded", ready=ready),
                      hardware=HardwareHealth(connected=ready, health="unknown"),
                      nats=BrokerHealth(status="disconnected"))

    def snapshot(self) -> Snapshot:
        now = self.clock.monotonic()
        timing = self.store.settings.status
        return Snapshot(session_id=self.session_id, configuration_revision=self.store.revision,
                        status=Status(**{key: sample.current(now, timing)
                                         for key, sample in self._identification.items()}))

    def configuration_changed(self, *, correlation_id: str) -> None:
        self._log(logging.INFO, "configuration_changed", configuration_revision=self.store.revision,
                  correlation_id=correlation_id)
        self._wake.set()

    async def start(self) -> None:
        if self._closing:
            raise RuntimeError("Device is closed")
        if self._task is None:
            self._task = asyncio.create_task(self._poll())
            self._log(logging.INFO, "device_started")

    def _invalidate_identification(self, reason: str) -> None:
        self._connected = False
        for sample in self._identification.values():
            sample.invalidate(reason, unavailable=True)

    def _record_failure(self, exc: GaiaClientError) -> None:
        if isinstance(exc, GaiaSocketError):
            self._reopen = True
            reason = "GAIA_SOCKET_ERROR"
        elif isinstance(exc, GaiaClosedError):
            self._reopen = True
            reason = "GAIA_CLOSED"
        elif isinstance(exc, GaiaTimeoutError):
            reason = "GAIA_TIMEOUT"
        elif isinstance(exc, GaiaProtocolError):
            reason = "GAIA_PROTOCOL_ERROR"
        elif isinstance(exc, GaiaRemoteError):
            reason = "GAIA_REMOTE_REJECTION"
        else:
            raise exc
        self._invalidate_identification(reason)
        details = {"code": reason}
        if exc.request_id is not None:
            details["wire_request_id"] = exc.request_id
        if isinstance(exc, GaiaRemoteError):
            details.update(remote_code=exc.code, remote_symbol=exc.symbol)
        self._log(logging.WARNING, "identity_validation_failed", **details)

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

    async def _identify(self, key: str) -> None:
        self._last_dispatch[key] = self.clock.monotonic()
        result = await getattr(self.client, key)()
        if result != _IDENTIFICATION[key]:
            raise GaiaProtocolError("Unexpected hardware identification")
        if not self._closing:
            self._identification[key].set(value=result, now=self.clock.monotonic(),
                                           received_at=utc(self.clock))

    async def _wait_until(self, deadline: float) -> None:
        delay = deadline - self.clock.monotonic()
        if delay > 0 and not self._closing:
            try:
                await asyncio.wait_for(self._wake.wait(), delay)
            except TimeoutError:
                pass
        self._wake.clear()

    async def _poll(self) -> None:
        retry_at = self.clock.monotonic()
        try:
            while not self._closing:
                if not self._connected:
                    if self.clock.monotonic() < retry_at:
                        await self._wait_until(retry_at)
                        continue
                    try:
                        await self._ensure_client()
                        if self._closing:
                            break
                        for key in _IDENTIFICATION:
                            await self._identify(key)
                            if self._closing:
                                return
                        self._connected = True
                        self._log(logging.INFO, "identity_verified")
                    except _RECOVERABLE as exc:
                        if self._closing:
                            break
                        self._record_failure(exc)
                        retry_at = self.clock.monotonic() + 1
                    continue
                period = self.store.settings.status.acquisition_period_ms / 1000
                key = min(self._last_dispatch, key=self._last_dispatch.get)
                deadline = self._last_dispatch[key] + period
                if self.clock.monotonic() < deadline:
                    await self._wait_until(deadline)
                    continue
                try:
                    await self._identify(key)
                except _RECOVERABLE as exc:
                    if self._closing:
                        break
                    self._record_failure(exc)
                    retry_at = self.clock.monotonic() + 1
                # Yield even when multiple deadlines are already due.
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            raise
        except Exception:
            self._fatal = True
            self._invalidate_identification("INTERNAL_FAILURE")
            self._log(logging.ERROR, "internal_failure")
        finally:
            if self.client is not None:
                await self.client.close()

    async def _finish_close(self) -> None:
        # Close immediately instead of waiting for the exchange timeout.
        if self.client is not None:
            await self.client.close()
        if self._task is not None:
            await asyncio.gather(self._task, return_exceptions=True)
        self._log(logging.INFO, "device_closed")

    async def close(self) -> None:
        if self._close_task is None:
            self._closing = True
            self._invalidate_identification("DEVICE_CLOSED")
            self._wake.set()
            self._close_task = asyncio.create_task(self._finish_close())
        try:
            await asyncio.wait_for(asyncio.shield(self._close_task), 2)
        except TimeoutError:
            self._log(logging.ERROR, "device_cleanup_timeout")
