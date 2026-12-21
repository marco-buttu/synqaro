"""Typed Mount Device HTTP interface and public policy."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from synqaro.device.configuration import decode_configuration
from .config import ConfigurationPatch, PublicConfiguration, RevisionConflict
from .observations import Observation, PositionValue
from .operations import (MoveRequest, Operation, Rejected, StartRequest, StopRequest,
                         validate_original_control, validate_original_move)
from .state import Description, Health, MountState, Snapshot


class ErrorDetail(BaseModel):
    category: str
    code: str
    message: str
    timestamp: str
    correlation_id: str
    details: dict | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


def create_app(device: MountState, *, registration=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        try:
            await device.start()
            if registration is not None:
                registration.start()
            yield
        finally:
            try:
                if registration is not None:
                    await asyncio.to_thread(registration.stop)
            finally:
                await device.close()

    app = FastAPI(title="Fictitious mount Device", version="0.1.0",
                  description="Simulator-only. Coherent position, tracked motion, explicit stop and firmware reboot.",
                  lifespan=lifespan)

    @app.middleware("http")
    async def correlate(request, call_next):
        request.state.correlation_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = request.state.correlation_id
        return response

    def error(request, status, category, code, message, details=None):
        data = ErrorResponse(error=ErrorDetail(category=category, code=code, message=message,
            timestamp=datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z"),
            correlation_id=request.state.correlation_id, details=details))
        return JSONResponse(status_code=status, content=data.model_dump(mode="json"))

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        fields = [{"location": [str(part) for part in item["loc"]], "type": item["type"]}
                  for item in exc.errors()]
        return error(request, 422, "VALIDATION", "INVALID_REQUEST", "Request validation failed", {"fields": fields})

    @app.exception_handler(Rejected)
    async def rejected(request, exc):
        return error(request, exc.status, exc.category, exc.code, exc.message, exc.details)

    @app.post("/move", status_code=202, response_model=Operation,
              responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
                         503: {"model": ErrorResponse}})
    async def move(body: MoveRequest, request: Request):
        """Admit one two-axis movement, without waiting for hardware completion."""
        angles = validate_original_move(await request.body(), body)
        return await device.operations.start_move(body, angles, request.state.correlation_id)

    @app.post("/stop_move", status_code=202, response_model=Operation,
              responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
                         503: {"model": ErrorResponse}})
    async def stop_move(body: StopRequest, request: Request):
        """Stop the verified current untracked movement in the expected boot."""
        validate_original_control(await request.body(), body)
        return await device.operations.start_stop(body, request.state.correlation_id)

    @app.post("/reboot", status_code=202, response_model=Operation,
              responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
                         503: {"model": ErrorResponse}})
    async def reboot(body: StartRequest, request: Request):
        """Admit an explicit firmware reboot without replay."""
        validate_original_control(await request.body(), body)
        return await device.operations.start_reboot(body, request.state.correlation_id)

    @app.get("/operations/{operation_id}", response_model=Operation,
             responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})
    async def get_operation(operation_id: UUID):
        return device.operations.get(operation_id)

    @app.post("/operations/{operation_id}/cancel", status_code=202, response_model=Operation,
              responses={200: {"model": Operation}, 404: {"model": ErrorResponse},
                         409: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
                         503: {"model": ErrorResponse}})
    async def cancel(operation_id: UUID, request: Request):
        status, operation = await device.operations.cancel(operation_id, request.state.correlation_id)
        return JSONResponse(status_code=status, content=operation.model_dump(mode="json"))

    @app.get("/description", response_model=Description)
    async def description():
        return device.description()

    @app.get("/health", response_model=Health)
    async def health():
        """Passive process, hardware and broker health."""
        return device.health()

    @app.get("/state", response_model=Snapshot)
    async def state():
        """Passive snapshot; position and status are separately acquired."""
        return device.snapshot()

    @app.get("/position", response_model=Observation[PositionValue])
    async def position(fresh: bool = False):
        """Read one coherent azimuth/elevation observation in degrees; fresh bypasses the cache."""
        return await device.acquire("position", fresh=fresh)

    @app.get("/configuration", response_model=PublicConfiguration)
    async def configuration():
        return device.store.public()

    @app.patch("/configuration", response_model=PublicConfiguration,
               responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
                          500: {"model": ErrorResponse}})
    async def update_configuration(patch: ConfigurationPatch, request: Request):
        previous = device.store.revision
        try:
            # FastAPI's parsed model cannot detect duplicate original members.
            decode_configuration(await request.body())
            result = device.store.patch(patch)
        except RevisionConflict:
            return error(request, 409, "STATE", "CONFIGURATION_REVISION_MISMATCH",
                         "Configuration changed; no changes were applied",
                         {"requested_revision": patch.configuration_revision,
                          "current_revision": device.store.revision})
        except ValueError:
            return error(request, 422, "VALIDATION", "INVALID_REQUEST", "Invalid configuration parameters")
        except OSError:
            return error(request, 500, "INTERNAL", "CONFIGURATION_SAVE_FAILED", "Configuration save failed")
        if previous != result.configuration_revision:
            logging.getLogger().setLevel(result.log_level)
            device._log(logging.INFO, "configuration_changed", configuration_revision=result.configuration_revision,
                        correlation_id=request.state.correlation_id)
            device.publisher.configuration_changed(result)
        return result

    return app
