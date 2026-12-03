"""Backend control-plane model and bounded in-memory spectrum production.

All state changes occur on one event loop. No network operation is awaited by
an acquisition. The SQDP listener reads immutable ring entries.
"""

import asyncio
from collections import deque
from dataclasses import dataclass
from decimal import Decimal
import logging
import math
import random
import secrets
import struct
from uuid import uuid4

from simquaro.model import ModelReply
from synqaro_protocol.clock import SystemClock
from synqaro_protocol.codec import NumericToken, Response
from synqaro_protocol.errors import ProtocolError
from synqaro_dummy.profiles._backend_contract_data import DATA
from synqaro_dummy.profiles.fictitious_backend import SETTINGS, descriptor_fields, validate_setting
from .config import BackendConfig
from .faults import backend_faults
from .data_server import DataServer


LIMITS = DATA["descriptor"]
PROCEDURES = tuple(LIMITS["supported_procedures"])
READONLY = tuple(LIMITS["readonly_properties"])
LOG = logging.getLogger(__name__)
POLL_SECONDS = .01


def number(value):
    return NumericToken(str(value))


@dataclass(frozen=True)
class Spectrum:
    boot_id: str
    acquisition_id: str
    sequence: int
    spectrum_index: int
    started_at: str | None
    finished_at: str | None
    bandwidth: int
    channels: int
    integration_time: int
    payload: bytes


@dataclass
class Attempt:
    name: str
    acquisition_id: str
    settings: dict
    started_at: str | None
    integration_started: float
    state: str = "running"
    completed: int = 0
    progress: int = 0
    finished_at: str | None = None
    failure: str | None = None
    stop_deadline: float | None = None


class FictitiousBackendSimulator:
    def __init__(self, config: BackendConfig, *, faults=None, clock=None):
        if not isinstance(config, BackendConfig):
            raise ValueError("Expected a validated BackendConfig")
        self.config = config
        self.faults = faults if faults is not None else backend_faults()
        self.clock = clock if clock is not None else SystemClock()
        self._rng = random.Random()
        self._task = None
        self._incidents = deque(maxlen=32)
        self._data_server = None
        self._reset(restarted=False)

    def _reset(self, *, restarted):
        self.boot_id = secrets.token_hex(16)
        self._last_utc = None
        self._clock_bad = False
        self._clock_epoch = 0
        self.booted_at = self.utc_timestamp()
        self._settings = {name: spec["default"] for name, spec in SETTINGS.items()}
        self._ring = deque(maxlen=LIMITS["spectrum_buffer_capacity"])
        self._produced = self._evicted = 0
        self._attempts = {}
        self._missing_state = "unknown" if restarted else "never_started"
        self._active = None
        self._task = None
        self._closed = self._reboot_pending = self._stop_timeout = False
        self._known_faults = set()
        self._diagnose()

    def utc_timestamp(self):
        if self.faults.is_active("clock_untrusted"):
            if not self._clock_bad:
                self._clock_epoch += 1
            self._clock_bad = True
            return None
        current = self.clock.utcnow()
        if self._last_utc is not None and current < self._last_utc:
            if not self._clock_bad:
                self._clock_epoch += 1
            self._clock_bad = True
            return None
        self._last_utc = current
        self._clock_bad = False
        return current.isoformat(timespec="microseconds").replace("+00:00", "Z")

    def _incident(self, code):
        entry = {"code": code, "boot_id": self.boot_id, "monotonic": self.clock.monotonic()}
        self._incidents.append(entry)
        LOG.info("backend incident %s", entry)

    def _diagnose(self):
        self.utc_timestamp()
        codes = {code for cause, code in (("acquisition_failure", "ACQUISITION_FAILED"),
                                         ("configuration_failure", "CONFIGURATION_FAILED"))
                 if self.faults.is_active(cause)}
        if self._clock_bad:
            codes.add("CLOCK_UNTRUSTED")
        if self._stop_timeout:
            codes.add("STOP_TIMEOUT")
        for code in sorted(codes - self._known_faults):
            self._incident(code)
        self._known_faults = codes

    @property
    def spectra(self):
        """Immutable snapshot of retained entries, independent of consumers."""
        return tuple(self._ring)

    @property
    def next_sequence(self):
        return self._produced + 1

    async def start_data(self, host, control_port):
        """Bind the model-owned data endpoint before reporting service readiness."""
        self.config.validate_control_port(control_port)
        if self._closed or self._reboot_pending:
            raise RuntimeError("Cannot start SQDP on a closing backend")
        if self._data_server is None:
            server = DataServer(self, host, self.config.data_port)
            await server.start()
            self._data_server = server
        elif self._data_server.host != host:
            raise ValueError("SQDP is already bound to a different host")
        return self._data_server

    def _general(self):
        self._diagnose()
        activity = "idle" if self._active is None else {
            "acquire_single": "acquiring_single", "acquire_continuous": "acquiring_continuous"
        }[self._active.name]
        result = {"health": "fault" if self._known_faults else "ok",
                  "activity": "unknown" if self._stop_timeout else activity,
                  "fault_codes": sorted(self._known_faults), "boot_id": self.boot_id}
        if self.booted_at is not None:
            result["booted_at"] = self.booted_at
        return result

    def _status(self, name):
        attempt = self._attempts.get(name)
        if attempt is None:
            return {"name": name, "state": self._missing_state}
        result = {"name": name, "state": attempt.state, "acquisition_id": attempt.acquisition_id}
        if attempt.started_at is not None:
            result["started_at"] = attempt.started_at
        if attempt.finished_at is not None:
            result["finished_at"] = attempt.finished_at
        if attempt.state == "failed":
            result["error_code"] = attempt.failure
        if name == "acquire_single":
            progress = attempt.progress
            if attempt.state == "running":
                progress = self._progress(attempt)
            result["progress"] = number(progress)
        else:
            result["spectra_completed"] = number(attempt.completed)
        return result

    def _progress(self, attempt):
        elapsed = self.clock.monotonic() - attempt.integration_started
        return min(100, max(0, int(elapsed * 100000 / attempt.settings["integration_time"])))

    def _read(self, name):
        if name == "configuration":
            return descriptor_fields(self.config)
        if name == "acquisition_id":
            if self._active is None:
                raise ProtocolError("VALUE_UNAVAILABLE", {"reason": "NO_ACTIVE_ACQUISITION"})
            return {"name": name, "value": self._active.acquisition_id}
        if name in SETTINGS:
            value, unit = self._settings[name], SETTINGS[name]["unit"]
        elif name == "spectral_resolution":
            value, unit = Decimal(self._settings["bandwidth"]) / self._settings["channels"], "MHz"
        else:
            value, unit = {"spectra_produced": self._produced, "spectra_evicted": self._evicted,
                           "buffer_occupancy": len(self._ring),
                           "data_clients": self._data_server.data_clients if self._data_server else 0}[name], None
        result = {"name": name, "value": number(value)}
        if unit is not None:
            result["unit"] = unit
        return result

    def _busy(self):
        return self._active is not None or self._reboot_pending or self._closed

    def _start(self, name):
        attempt = Attempt(name, str(uuid4()), dict(self._settings), self.utc_timestamp(), self.clock.monotonic())
        self._attempts[name] = self._active = attempt
        # Capture activation identities before the task can be scheduled.
        clock_token = self.faults.activation_token("clock_untrusted")
        failure_token = self.faults.activation_token("acquisition_failure")
        self._task = asyncio.create_task(self._acquire(attempt, clock_token, failure_token, self._clock_epoch))

    def _request_stop(self, attempt, failure=None):
        if failure is not None and attempt.failure is None:
            attempt.failure = failure
            self._incident(failure)
        if attempt.stop_deadline is None:
            attempt.progress = self._progress(attempt)
            attempt.state = "cancelling"
            attempt.stop_deadline = self.clock.monotonic() + LIMITS["procedure_stop_timeout_ms"] / 1000

    def _finish(self, attempt, state):
        attempt.state = state
        attempt.finished_at = self.utc_timestamp()
        if state == "succeeded":
            attempt.progress = 100
        self._active = None
        self._stop_timeout = False
        self._diagnose()

    def _make_spectrum(self, attempt, started, finished):
        channels = attempt.settings["channels"]
        # A nominal noise floor and a Gaussian-shaped artificial spectral line.
        values = [1 + .1 * self._rng.random() + 4 * math.exp(-.5 * ((i - channels * .65) / (channels * .025)) ** 2)
                  for i in range(channels)]
        return Spectrum(self.boot_id, attempt.acquisition_id, self._produced + 1, attempt.completed + 1,
                        started, finished, attempt.settings["bandwidth"], channels,
                        attempt.settings["integration_time"], struct.pack(f">{channels}f", *values))

    def _commit(self, attempt, spectrum):
        if len(self._ring) == self._ring.maxlen:
            self._evicted += 1
        self._ring.append(spectrum)
        self._produced += 1
        attempt.completed += 1
        if self._data_server is not None:
            self._data_server.notify_spectrum()

    async def _acquire(self, attempt, clock_token, failure_token, clock_epoch):
        started = attempt.started_at
        trusted = started is not None
        duration = attempt.settings["integration_time"] / 1000
        margin = LIMITS["acquisition_completion_margin_ms"] / 1000
        try:
            while True:
                now = self.clock.monotonic()
                timestamp = self.utc_timestamp()
                if (timestamp is None or clock_epoch != self._clock_epoch
                        or clock_token is not self.faults.activation_token("clock_untrusted")):
                    trusted = False
                failed = (self.faults.is_active("acquisition_failure") or
                          failure_token is not self.faults.activation_token("acquisition_failure"))
                if failed:
                    self._request_stop(attempt, "ACQUISITION_FAILED")
                if attempt.stop_deadline is not None:
                    if not self.faults.is_active("stop_unconfirmed"):
                        self._finish(attempt, "failed" if attempt.failure else "cancelled")
                        return
                    if now >= attempt.stop_deadline:
                        self._stop_timeout = True
                        self._diagnose()
                elif now > attempt.integration_started + duration + margin:
                    self._request_stop(attempt, "ACQUISITION_TIMEOUT")
                    continue
                elif now >= attempt.integration_started + duration and not self.faults.is_active("acquisition_stall"):
                    spectrum = self._make_spectrum(attempt, started if trusted else None, timestamp if trusted else None)
                    # Generation time counts against the per-spectrum completion budget.
                    if self.clock.monotonic() > attempt.integration_started + duration + margin:
                        self._request_stop(attempt, "ACQUISITION_TIMEOUT")
                        continue
                    self._commit(attempt, spectrum)
                    if attempt.name == "acquire_single":
                        self._finish(attempt, "succeeded")
                        return
                    attempt.integration_started = self.clock.monotonic()
                    started = self.utc_timestamp()
                    trusted = started is not None
                    clock_token = self.faults.activation_token("clock_untrusted")
                    clock_epoch = self._clock_epoch
                await self.clock.sleep(POLL_SECONDS)
        except asyncio.CancelledError:
            # Only explicit simulator shutdown/reboot cancels the owning task.
            raise
        except Exception:
            LOG.exception("Spectrum generation failed")
            self._request_stop(attempt, "ACQUISITION_FAILED")
            while self.faults.is_active("stop_unconfirmed"):
                if self.clock.monotonic() >= attempt.stop_deadline:
                    self._stop_timeout = True
                    self._diagnose()
                await self.clock.sleep(POLL_SECONDS)
            self._finish(attempt, "failed")

    @staticmethod
    def _allowed(request, fields):
        for key in request.metadata:
            if key not in ("id", "client_id"):
                raise ProtocolError("UNKNOWN_PARAMETER", {"parameter": key})
        for key in request.fields:
            if key not in fields:
                raise ProtocolError("UNKNOWN_PARAMETER", {"parameter": key})

    @staticmethod
    def _required(request, name):
        if name not in request.fields:
            raise ProtocolError("MISSING_PARAMETER", {"parameter": name})
        return request.fields[name]

    def _name(self, request, procedure=False):
        name = self._required(request, "name")
        if not isinstance(name, str):
            raise ProtocolError("INVALID_TYPE", {"parameter": "name", "expected": "string"})
        if name not in (PROCEDURES if procedure else (*SETTINGS, *READONLY)):
            raise ProtocolError("UNKNOWN_PROCEDURE" if procedure else "UNKNOWN_PROPERTY",
                                {"name": name} if procedure else {"parameter": "name", "value": name})
        return name

    async def handle(self, request, *, session_id):
        self._diagnose()
        try:
            verb = request.verb
            if verb == "get":
                self._allowed(request, {"name"})
                values = self._read(self._name(request))
            elif verb == "status":
                self._allowed(request, {"name"})
                values = self._status(self._name(request, True)) if "name" in request.fields else self._general()
            elif verb == "set":
                self._allowed(request, {"name", "value", "unit"})
                name = self._name(request)
                if name in READONLY:
                    raise ProtocolError("READ_ONLY_PROPERTY", {"name": name})
                target = validate_setting(name, self._required(request, "value"), request.fields.get("unit"))
                if self._busy():
                    raise ProtocolError("BUSY", {})
                if self.faults.is_active("configuration_failure"):
                    self._incident("CONFIGURATION_FAILED")
                    raise ProtocolError("CONFIGURATION_FAILED", {})
                # Immediate atomic application is the nominal simulator setting behavior.
                self._settings[name] = target
                values = self._read(name)
            elif verb == "run":
                self._allowed(request, {"name"})
                name = self._name(request, True)
                if self._busy():
                    raise ProtocolError("BUSY", {})
                if any(self.faults.is_active(cause) for cause in ("acquisition_failure", "configuration_failure")):
                    raise ProtocolError("HARDWARE_FAULT", {})
                self._start(name)
                return ModelReply(Response("accepted", request.request_id, {}))
            elif verb == "cancel":
                self._allowed(request, {"name"})
                name = self._name(request, True)
                if self._active is None or self._active.name != name:
                    raise ProtocolError("NOT_RUNNING", {"name": name})
                self._request_stop(self._active)
                return ModelReply(Response("accepted", request.request_id, {}))
            elif verb == "reboot":
                self._allowed(request, set())
                if self._closed or self._reboot_pending or (self._active is not None and not self._stop_timeout):
                    raise ProtocolError("BUSY", {})
                self._reboot_pending = True
                return ModelReply(Response("accepted", request.request_id, {}), reboot_requested=True)
            else:
                raise ProtocolError("UNKNOWN_VERB", {"verb": verb})
            return ModelReply(Response("ok", request.request_id, values))
        except ProtocolError as error:
            context = {key: value[:128] if isinstance(value, str) else value for key, value in error.fields.items()}
            return ModelReply(Response("error", request.request_id, {"code": error.code, **context}))

    def snapshot(self):
        def json_fields(fields):
            return {key: str(value) if isinstance(value, NumericToken) else value for key, value in fields.items()}
        return {"actual": {"settings": dict(self._settings), "spectra_produced": self._produced,
                           "spectra_evicted": self._evicted, "buffer_occupancy": len(self._ring),
                           "stop_deadline": self._active.stop_deadline if self._active else None,
                           "reboot_pending": self._reboot_pending},
                "reported": {"general": self._general(),
                             "procedures": {name: json_fields(self._status(name)) for name in PROCEDURES}},
                "incidents": list(self._incidents)}

    async def close(self):
        self._closed = True
        server, self._data_server = self._data_server, None
        if server is not None:
            await server.close()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def reboot(self):
        server = self._data_server
        await self.close()
        self._reset(restarted=True)
        if server is not None:
            # The control server reopens only after this method returns.
            await server.start()
            self._data_server = server
