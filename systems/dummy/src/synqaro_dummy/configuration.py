"""The initial explicit inventory; model and runtime code receive its output."""

from simquaro.config import InstanceConfig, validate_inventory
from synqaro_dummy.hardware.fictitious_receiver.config import ReceiverConfig
from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig


def builtin_inventory() -> dict[str, InstanceConfig]:
    return validate_inventory({
        "receiver-a": InstanceConfig(
            name="receiver-a",
            model="fictitious_receiver",
            host="127.0.0.1",
            port=9001,
            settings=ReceiverConfig(),
        ),
        "backend-a": InstanceConfig(
            name="backend-a",
            model="fictitious_backend",
            host="127.0.0.1",
            port=9002,
            settings=BackendConfig(data_port=9003),
        ),
    })
