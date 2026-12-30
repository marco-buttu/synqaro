"""Model-local adapter for the shared best-effort Device publisher."""

from ..publication import DummyPublisher, connect_nats
from .config import GROUPS

STATE_GROUPS = GROUPS


class GaiaPublisher(DummyPublisher):
    """Publish the same indexed groups exposed by the passive HTTP snapshot."""

    def __init__(self, device, *, connector=connect_nats):
        super().__init__(device, category="receiver", state_groups=STATE_GROUPS, connector=connector)
