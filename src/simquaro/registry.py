"""Explicit registry of hardware models supplied by a control system."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from synqaro_protocol.errors import ErrorDefinition
from simquaro.faults import FaultController, Scenario
from simquaro.model import SimulatorModel


@dataclass(frozen=True)
class ModelDefinition:
    config_type: type
    factory: Callable[..., SimulatorModel]
    fault_factory: Callable[[Scenario], FaultController]
    error_catalog: Mapping[str, ErrorDefinition]
    config_key: str
    client_factory: Callable | None = None
    checks: tuple = ()
    editable_settings: tuple[str, ...] = ()


MODELS: dict[str, ModelDefinition] = {}


def register_model(name: str, definition: ModelDefinition):
    if not isinstance(name, str) or not name or not isinstance(definition, ModelDefinition):
        raise ValueError("Invalid model registration")
    if name in MODELS:
        raise ValueError(f"Duplicate hardware model: {name}")
    MODELS[name] = definition


def get_model(name: str) -> ModelDefinition:
    if not MODELS:
        raise ValueError("No hardware models are registered; install or initialize the required control system")
    if not isinstance(name, str) or name not in MODELS:
        raise ValueError("unsupported model; select a name from the explicit model registry")
    return MODELS[name]
