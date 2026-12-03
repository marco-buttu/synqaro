"""Small hardware-independent contract consumed by simulator infrastructure."""

from dataclasses import dataclass
from typing import Protocol

from synqaro_protocol.clock import Clock
from simquaro.faults import FaultController, FaultEffect
from synqaro_protocol.codec import Request, Response


@dataclass(frozen=True)
class ModelReply:
    response: Response
    delivery_effects: tuple[FaultEffect, ...] = ()
    reboot_requested: bool = False
    delivery_events: tuple[str, ...] = ()


class SimulatorModel(Protocol):
    clock: Clock
    boot_id: str
    faults: FaultController

    async def start(self, host: str, control_port: int) -> None:
        """Initialize model-owned resources before the worker exposes its listeners.

        Use the configured control endpoint; raise on failure. Models without
        additional resources implement a no-op. The worker calls close even
        after partial startup; reboot remains the model's responsibility.
        """
        ...

    def utc_timestamp(self) -> str | None: ...
    async def handle(self, request: Request, *, session_id: str) -> ModelReply: ...
    def snapshot(self) -> dict: ...
    async def reboot(self) -> None: ...
    async def close(self) -> None: ...
