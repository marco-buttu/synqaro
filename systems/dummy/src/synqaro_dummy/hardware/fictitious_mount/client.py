"""Managed communication client for the fictitious mount hardware."""

import asyncio

from synqaro_protocol.client import LocalFailure
from synqaro_dummy.profiles.fictitious_mount import (
    create_control_client, decode_position, validate_descriptor,
    validate_move_status, validate_status,
)


class MountClient:
    """Own one managed control connection, not the simulated hardware lifecycle.

    Use connect() to bootstrap against an independently supplied identity.
    Requests return hardware error responses unchanged. Malformed successful
    observations raise LocalFailure; no target, timestamp or outcome is guessed.
    Transport uncertainty/recovery remains the shared client's responsibility.
    """

    def __init__(self, control):
        self._control = control
        self._closing = None

    @classmethod
    async def connect(cls, host, port, *, expected_hardware_id, clock=None,
                      read_only=False, observe=None):
        control = create_control_client(host, port, expected_hardware_id=expected_hardware_id,
                                        clock=clock, read_only=read_only, observe=observe)
        try:
            await control.connect()
            return cls(control)
        except BaseException:
            await control.close()
            raise

    @property
    def ready(self):
        return self._closing is None and self._control.ready

    @property
    def writes_enabled(self):
        return self._closing is None and self._control.writes_enabled

    @property
    def descriptor(self):
        return self._control.descriptor

    @property
    def general(self):
        """The last bootstrap or recovery status, not a live status guarantee."""
        return self._control.general

    @property
    def evidence(self):
        return tuple(self._control.evidence)

    @property
    def uncertainties(self):
        return tuple(self._control.uncertainties)

    @property
    def refreshed(self):
        return dict(self._control.refreshed)

    async def request(self, verb, fields=None):
        """Validate ordinary successful reads; retain acceptance and hardware errors."""
        if self._closing is not None:
            raise LocalFailure("CLOSED")
        fields = dict(fields or {})
        response = await self._control.request(verb, fields)
        if response.verb == "ok":
            name = fields.get("name")
            if (verb, name) == ("get", "position"):
                decode_position(response)
            elif (verb, name) == ("get", "configuration"):
                validate_descriptor(response, self._control.expected_hardware_id)
            elif verb == "status" and "name" not in fields:
                validate_status(response)
            elif (verb, name) == ("status", "move"):
                validate_move_status(response)
        return response

    async def close(self):
        """Release communication resources, without cancelling hardware motion."""
        if self._closing is None:
            self._closing = asyncio.create_task(self._control.close())
        await asyncio.shield(self._closing)
