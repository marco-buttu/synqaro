"""Explicitly register the Dummy control system without hardware side effects."""

from pathlib import Path
from simquaro.registry import ModelDefinition, register_model
from simquaro.instances import register_inventory
from synqaro.control_system import register_frontend, register_device_command
from synqaro_dummy.configuration import builtin_inventory
from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig
from synqaro_dummy.hardware.fictitious_backend.faults import backend_faults
from synqaro_dummy.hardware.fictitious_backend.model import FictitiousBackendSimulator
from synqaro_dummy.profiles.fictitious_backend import ERROR_CATALOG as BACKEND_ERRORS
from synqaro_dummy.hardware.fictitious_mount.config import MountConfig
from synqaro_dummy.hardware.fictitious_mount.faults import mount_faults
from synqaro_dummy.hardware.fictitious_mount.model import FictitiousMountSimulator
from synqaro_dummy.profiles.fictitious_mount import ERROR_CATALOG as MOUNT_ERRORS
from synqaro_dummy.hardware.fictitious_receiver.config import ReceiverConfig
from synqaro_dummy.profiles.fictitious_receiver import ERROR_CATALOG
from synqaro_dummy.hardware.fictitious_receiver.faults import receiver_faults
from synqaro_dummy.hardware.fictitious_receiver.model import FictitiousReceiverSimulator
from synqaro_dummy.hardware.fictitious_receiver.checks import CHECKS, client_factory


def _device_command(arguments, *, inventory_path=None):
    from synqaro_dummy.devices.cli import main
    return main(arguments, inventory_path=inventory_path)


def initialize():
    register_model("fictitious_receiver", ModelDefinition(
        ReceiverConfig, FictitiousReceiverSimulator, receiver_faults,
        ERROR_CATALOG, "receiver", client_factory, CHECKS,
        ("hardware_id", "firmware_version", "firmware_build", "initial_frequency",
         "tuning_duration_ms", "stop_duration_ms", "calibrate_preparation_ms",
         "calibrate_measurement_ms", "calibrate_finalization_ms")))

    register_model("fictitious_backend", ModelDefinition(
        BackendConfig, FictitiousBackendSimulator, backend_faults, BACKEND_ERRORS, "backend",
        editable_settings=("hardware_id", "firmware_version", "firmware_build", "data_port")))

    register_model("fictitious_mount", ModelDefinition(
        MountConfig, FictitiousMountSimulator, mount_faults, MOUNT_ERRORS, "mount",
        editable_settings=("hardware_id", "firmware_version", "firmware_build")))

    register_inventory(builtin_inventory)
    register_frontend(Path(__file__).parent / "web" / "static")

    register_device_command(_device_command)
