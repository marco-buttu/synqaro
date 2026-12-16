"""Backend publication policy using shared best-effort Core NATS infrastructure."""

from ..publication import DummyPublisher, connect_nats


STATE_GROUPS = ("settings", "status", "diagnostics")


class BackendPublisher(DummyPublisher):
    def __init__(self, device, *, connector=connect_nats):
        super().__init__(device, category="backend", state_groups=STATE_GROUPS, connector=connector)

    def start(self):
        # Preserve the backend's existing rejection of repeated/closed starts.
        if self._task is not None or self._closing:
            raise RuntimeError("Publisher cannot be started twice")
        super().start()
