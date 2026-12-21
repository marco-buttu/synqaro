"""Mount publication with the existing best-effort Core NATS component."""

from ..publication import DummyPublisher, connect_nats


STATE_GROUPS = ("position", "status")


class MountPublisher(DummyPublisher):
    def __init__(self, device, *, connector=connect_nats):
        super().__init__(device, category="mount", state_groups=STATE_GROUPS, connector=connector)
