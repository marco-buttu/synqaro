"""Model-local adapter for the shared best-effort Device publisher."""

from synqaro.device.publication import DevicePublisher

from ..publication import connect_nats
from .config import GROUPS

STATE_GROUPS = GROUPS


class GaiaPublisher(DevicePublisher):
    """Publish the same indexed groups exposed by the passive HTTP snapshot."""

    def __init__(self, device, *, connector=connect_nats):
        def periods():
            policy = device.store.settings
            return {**{group: getattr(policy, group).publication_period_ms / 1000
                       for group in STATE_GROUPS},
                    "health": policy.health_publication_period_ms / 1000}

        def snapshot(group):
            current = device.snapshot().model_dump(mode="json")
            return {group: current[group], "configuration_revision": current["configuration_revision"]}

        super().__init__(
            device_name=device.store.name, category="receiver", session_id=device.session_id,
            utcnow=lambda: device.clock.utcnow(), broker_url=lambda: device.store.settings.nats_url,
            state_groups=STATE_GROUPS, periods=periods, snapshot=snapshot, health=device.health,
            serialize=lambda model: model.model_dump(mode="json"),
            log=lambda level, event: device._log(level, event), connector=connector,
        )
