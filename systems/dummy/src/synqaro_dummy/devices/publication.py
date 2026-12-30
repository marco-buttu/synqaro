"""Connect Dummy's typed Device policy to the reusable publication component."""

from synqaro.device.publication import DevicePublisher, connect_nats as connect_client


async def connect_nats(url, disconnected):
    from nats.aio.client import Client

    return await connect_client(url, disconnected, client_factory=Client)


class DummyPublisher(DevicePublisher):
    """Supply Dummy's passive model snapshots and JSON serialization explicitly."""

    def __init__(self, device, *, category, state_groups, connector=connect_nats):
        def periods():
            policy = device.store.settings
            return {**{kind: getattr(policy, kind).publication_period_ms / 1000 for kind in state_groups},
                    "health": policy.health_publication_period_ms / 1000}

        def snapshot(kind):
            current = device.snapshot()
            # Use the HTTP snapshot serializer for both objects and indexed arrays.
            data = current.model_dump(mode="json", include={kind})[kind]
            return {"data": data, "configuration_revision": current.configuration_revision}

        super().__init__(
            device_name=device.store.name, category=category, session_id=device.session_id,
            utcnow=lambda: device.clock.utcnow(), broker_url=lambda: device.store.settings.nats_url,
            state_groups=state_groups, periods=periods, snapshot=snapshot, health=lambda: device.health(),
            serialize=lambda model: model.model_dump(mode="json"),
            log=lambda level, event: device._log(level, event), connector=connector,
        )
