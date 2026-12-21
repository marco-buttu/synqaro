"""Time-based two-axis mount with coherent observations and finite procedure state."""

import asyncio
from collections import deque
from dataclasses import dataclass
from decimal import Decimal, ROUND_FLOOR
import logging
import secrets

from simquaro.model import ModelReply
from synqaro_protocol.clock import SystemClock
from synqaro_protocol.codec import NumericToken, Response
from synqaro_protocol.errors import ProtocolError
from synqaro_dummy.profiles.fictitious_mount import DESCRIPTOR, descriptor_fields, target_angle
from .config import MountConfig
from .faults import mount_faults

LOG = logging.getLogger(__name__)
POLL_SECONDS = 0.01
SPEEDS = tuple(Decimal(DESCRIPTOR[axis + "_speed"]) for axis in ("azimuth", "elevation"))
MOVE_TIMEOUT = Decimal(DESCRIPTOR["move_timeout_ms"]) / 1000


@dataclass
class Attempt:
    start: tuple[Decimal, Decimal]
    target: tuple[Decimal, Decimal]
    monotonic_start: Decimal
    started_at: str | None
    failure_token: object | None
    state: str = "running"
    finished_at: str | None = None
    failure: str | None = None


class FictitiousMountSimulator:
    def __init__(self, config: MountConfig, *, faults=None, clock=None):
        if not isinstance(config, MountConfig):
            raise ValueError("Expected a validated MountConfig")
        self.config = config
        self.faults = faults if faults is not None else mount_faults()
        self.clock = clock if clock is not None else SystemClock()
        self._position = (Decimal(0), Decimal(45))
        self._incidents = deque(maxlen=32)
        self._task = None
        self._known_faults = set()
        self._reset(restarted=False)

    def _reset(self, *, restarted):
        self.boot_id = secrets.token_hex(16)
        self._last_utc = None
        self._clock_bad = False
        self.booted_at = self.utc_timestamp()
        self._attempt = self._active = None
        self._missing_state = "unknown" if restarted else "never_started"
        self._closed = self._reboot_pending = False
        self._diagnose()

    async def start(self, host: str, control_port: int) -> None:
        """No additional model-owned listeners or I/O resources."""

    def utc_timestamp(self):
        if self.faults.is_active("clock_untrusted"):
            self._clock_bad = True
            return None
        current = self.clock.utcnow()
        if self._last_utc is not None and current < self._last_utc:
            self._clock_bad = True
            return None
        self._last_utc = current
        self._clock_bad = False
        return current.isoformat(timespec="microseconds").replace("+00:00", "Z")

    def _incident(self, code):
        entry = {"code": code, "boot_id": self.boot_id, "monotonic": self.clock.monotonic()}
        self._incidents.append(entry)
        LOG.info("mount incident %s", entry)

    def _diagnose(self):
        self.utc_timestamp()
        codes = {code for cause, code in (("movement_failure", "MOVE_FAILED"),
                                         ("position_read_failure", "POSITION_READ_FAILED"))
                 if self.faults.is_active(cause)}
        if self._clock_bad:
            codes.add("CLOCK_UNTRUSTED")
        for code in sorted(codes - self._known_faults):
            self._incident(code)
        self._known_faults = codes

    def _finish(self, state, failure=None):
        attempt = self._active
        attempt.state = state
        attempt.finished_at = self.utc_timestamp()
        attempt.failure = failure
        self._active = None
        if failure is not None and failure not in self._known_faults:
            self._incident(failure)

    def _update(self):
        """Project both axes at one monotonic instant, not one step per read."""
        self._diagnose()
        attempt = self._active
        if attempt is None:
            return
        elapsed = max(Decimal(0), Decimal(str(self.clock.monotonic())) - attempt.monotonic_start)
        travel_time = min(elapsed, MOVE_TIMEOUT)
        coordinates = []
        for start, target, speed in zip(attempt.start, attempt.target, SPEEDS):
            travel = min(abs(target - start), travel_time * speed)
            coordinates.append(start + travel if target >= start else start - travel)
        self._position = tuple(coordinates)
        failed = (self.faults.is_active("movement_failure")
                  or attempt.failure_token is not self.faults.activation_token("movement_failure"))
        if failed:
            self._finish("failed", "MOVE_FAILED")
        elif elapsed >= MOVE_TIMEOUT:
            # A completion first verified at or after the deadline is late,
            # even if the target was already reached.
            self._finish("failed", "MOVE_TIMEOUT")
        elif self._position == attempt.target and not self.faults.is_active("completion_unconfirmed"):
            self._finish("succeeded")

    async def _monitor(self):
        # The model owns motion progression even when no client is connected.
        while self._active is not None:
            self._update()
            if self._active is not None:
                await self.clock.sleep(POLL_SECONDS)

    def _begin_move(self, target):
        self._attempt = self._active = Attempt(
            self._position, target, Decimal(str(self.clock.monotonic())), self.utc_timestamp(),
            self.faults.activation_token("movement_failure"))
        self._update()
        if self._active is not None and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._monitor())

    def _general(self):
        result = {"health": "fault" if self._known_faults else "ok",
                  "activity": "unknown" if self._reboot_pending else ("moving" if self._active else "idle"),
                  "fault_codes": sorted(self._known_faults), "boot_id": self.boot_id}
        if self.booted_at is not None:
            result["booted_at"] = self.booted_at
        return result

    def _status(self):
        attempt = self._attempt
        if attempt is None:
            return {"name": "move", "state": self._missing_state}
        result = {"name": "move", "state": attempt.state}
        if attempt.started_at is not None:
            result["started_at"] = attempt.started_at
        if attempt.finished_at is not None:
            result["finished_at"] = attempt.finished_at
        if attempt.state == "failed":
            result["error_code"] = attempt.failure
        return result

    @staticmethod
    def _reported_angle(value):
        # A half-millidegree tie rounds towards positive infinity, including
        # negative values. Do not use the rounded reading for completion.
        millidegrees = (value * 1000 + Decimal("0.5")).to_integral_value(rounding=ROUND_FLOOR)
        return NumericToken(str(Decimal(int(millidegrees)).scaleb(-3)))

    def _read(self, name):
        if name == "configuration":
            return descriptor_fields(self.config)
        if self.faults.is_active("position_read_failure"):
            raise ProtocolError("POSITION_READ_FAILED", {})
        result = {"value": [self._reported_angle(value) for value in self._position], "unit": "deg"}
        timestamp = self.utc_timestamp()
        if timestamp is not None:
            result["sampled_at"] = timestamp
        return result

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
        if name not in (("move",) if procedure else DESCRIPTOR["readonly_properties"]):
            raise ProtocolError("UNKNOWN_PROCEDURE" if procedure else "UNKNOWN_PROPERTY",
                                {"name": name} if procedure else {"parameter": "name", "value": name})
        return name

    async def handle(self, request, *, session_id):
        # No await occurs between validation and mutation: concurrent requests
        # cannot partially admit two moves or observe a half-applied target.
        self._update()
        try:
            verb = request.verb
            if verb == "get":
                self._allowed(request, {"name"})
                result = self._read(self._name(request))
            elif verb == "status":
                self._allowed(request, {"name"})
                if "name" in request.fields:
                    self._name(request, True)
                    result = self._status()
                else:
                    result = self._general()
            elif verb == "set":
                self._allowed(request, {"name", "value", "unit"})
                name = self._name(request)
                raise ProtocolError("READ_ONLY_PROPERTY", {"name": name})
            elif verb == "run":
                self._allowed(request, {"name", "azimuth", "elevation", "unit"})
                self._name(request, True)
                unit = self._required(request, "unit")
                if unit != "deg":
                    raise ProtocolError("UNSUPPORTED_UNIT", {"parameter": "unit", "expected": "deg"})
                target = tuple(target_angle(axis, self._required(request, axis))
                               for axis in ("azimuth", "elevation"))
                if self._active is not None or self._closed or self._reboot_pending:
                    raise ProtocolError("BUSY", {})
                if self.faults.is_active("movement_failure"):
                    raise ProtocolError("HARDWARE_FAULT", {})
                self._begin_move(target)
                return ModelReply(Response("accepted", request.request_id, {}))
            elif verb == "cancel":
                self._allowed(request, {"name"})
                name = self._name(request, True)
                if self._active is None:
                    raise ProtocolError("NOT_RUNNING", {"name": name})
                # The simulator has no inertia: cancellation stops both axes
                # atomically at the position computed above.
                self._finish("cancelled")
                return ModelReply(Response("accepted", request.request_id, {"name": name}))
            elif verb == "reboot":
                self._allowed(request, set())
                if self._closed or self._reboot_pending:
                    raise ProtocolError("BUSY", {})
                self._reboot_pending = True
                self._attempt = self._active = None
                self._missing_state = "unknown"
                return ModelReply(Response("accepted", request.request_id, {}), reboot_requested=True)
            else:
                raise ProtocolError("UNKNOWN_VERB", {"verb": verb})
            return ModelReply(Response("ok", request.request_id, result))
        except ProtocolError as error:
            context = {key: value[:128] if isinstance(value, str) else value for key, value in error.fields.items()}
            return ModelReply(Response("error", request.request_id, {"code": error.code, **context}))

    def snapshot(self):
        self._update()
        return {"actual": {"position": [str(value) for value in self._position],
                           "reboot_pending": self._reboot_pending},
                "reported": {"general": self._general(), "procedures": {"move": self._status()}},
                "incidents": list(self._incidents)}

    async def close(self):
        self._update()
        self._closed = True
        self._active = None
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    async def reboot(self):
        await self.close()
        self._reset(restarted=True)
