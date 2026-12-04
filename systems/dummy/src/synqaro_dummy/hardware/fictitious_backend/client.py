"""Model-specific control and data communication for the fictitious backend."""

import asyncio
from dataclasses import dataclass

from synqaro_protocol.client import LocalFailure
from synqaro_dummy.profiles.fictitious_backend import create_control_client, validate_status
from .data_client import DataSubscription
from .sqdp import BOOT, SQDPError


@dataclass(frozen=True)
class DataEndpoint:
    host: str
    port: int
    hardware_id: str
    boot_id: str


class BackendClient:
    """Own one managed control client and explicitly requested data subscriptions.

    Use connect() to bootstrap and close() to release all owned resources. Data
    recovery never consults control again; only discovery for a new subscription
    requires fresh control evidence. Closing the library does not stop acquisition.
    """

    def __init__(self, control):
        self._control = control
        self._subscriptions = set()
        self._closing = None

    @classmethod
    async def connect(cls, host, port, *, expected_hardware_id, clock=None,
                      read_only=False, observe=None):
        """Bootstrap once; close any partially established control session on failure."""
        control = create_control_client(host, port, expected_hardware_id=expected_hardware_id,
                                        clock=clock, read_only=read_only, observe=observe)
        try:
            await control.connect()
            return cls(control)
        except BaseException:
            await control.close()
            raise

    @property
    def closed(self):
        return self._closing is not None

    @property
    def ready(self):
        return not self.closed and self._control.ready

    @property
    def writes_enabled(self):
        return not self.closed and self._control.writes_enabled

    def _require_open(self):
        if self.closed:
            raise LocalFailure("CLOSED")

    async def request(self, verb, fields=None):
        """Forward a control request without changing its outcome or retry policy."""
        self._require_open()
        return await self._control.request(verb, fields)

    async def discover_data_endpoint(self) -> DataEndpoint:
        """Read and validate fresh descriptor/status from one live control session."""
        self._require_open()
        control = self._control
        if not control.ready:
            raise LocalFailure("DISCONNECTED")
        # The managed client replaces its bootstrap descriptor on reconnection.
        # Reject discovery spanning different control sessions, even if the new
        # session happens to advertise the same hardware ID.
        bootstrap = control.descriptor
        descriptor = await control.request("get", {"name": "configuration"})
        control.contract.validate_descriptor(descriptor, control.expected_hardware_id)
        self._require_open()
        if not control.ready or control.descriptor is not bootstrap:
            raise LocalFailure("DISCONNECTED")
        general = await control.request("status")
        validate_status(general)
        self._require_open()
        if not control.ready or control.descriptor is not bootstrap:
            raise LocalFailure("DISCONNECTED")
        return DataEndpoint(control.host, int(descriptor.fields["data_port"].text),
                            descriptor.fields["hardware_id"], general.fields["boot_id"])

    async def subscribe(self, *, mode="live", boot_id=None, sequence=None) -> DataSubscription:
        """Create a pull-driven subscription from newly validated control evidence.

        An explicit resume token must include its original boot identity. Never
        reinterpret a cursor from a previous boot as a cursor in the current boot.
        No data socket is opened until the caller requests a receive.
        """
        if mode not in ("live", "earliest", "resume"):
            raise ValueError("Unsupported subscription mode")
        if mode == "resume":
            if (not isinstance(boot_id, str) or BOOT.fullmatch(boot_id) is None
                    or type(sequence) is not int or sequence <= 0):
                raise ValueError("Resume requires a valid boot ID and positive integer sequence")
        elif boot_id is not None or sequence is not None:
            raise ValueError("Boot ID and sequence are only valid for resume")
        endpoint = await self.discover_data_endpoint()
        if mode == "resume" and boot_id != endpoint.boot_id:
            raise SQDPError("BOOT_MISMATCH", boot_id=endpoint.boot_id)
        self._subscriptions = {sub for sub in self._subscriptions if not sub.closed}
        subscription = DataSubscription(endpoint.host, endpoint.port,
                                        expected_hardware_id=endpoint.hardware_id,
                                        expected_boot_id=endpoint.boot_id,
                                        mode=mode, sequence=sequence)
        self._subscriptions.add(subscription)
        return subscription

    async def close(self):
        """Idempotently close subscriptions and the control client, not the hardware."""
        if self._closing is None:
            for subscription in self._subscriptions:
                subscription.close()
            self._subscriptions.clear()
            self._closing = asyncio.create_task(self._control.close())
        await asyncio.shield(self._closing)
