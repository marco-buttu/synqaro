"""Receiver publication policy using shared best-effort Core NATS infrastructure."""

from ..publication import DummyPublisher, connect_nats


STATE_GROUPS = ("frequency", "status")


class ReceiverPublisher(DummyPublisher):
    def __init__(self, device, *, connector=connect_nats):
        super().__init__(device, category="receiver", state_groups=STATE_GROUPS, connector=connector)
