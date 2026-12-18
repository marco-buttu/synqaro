"""Typed HTTP read-side interface and configuration changes."""

import asyncio
from contextlib import asynccontextmanager
import logging
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .config import ConfigurationPatch, PublicConfiguration, RevisionConflict
from .operations import Operation, Rejected, ScanRequest, SetRequest, StartRequest, exact_parameters
from .state import Description, Frequency, Health, Observation, Snapshot, utc


class ErrorDetail(BaseModel):
    category: str
    code: str
    message: str
    timestamp: str
    correlation_id: str
    details: dict | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


def create_app(device, *, registration=None):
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
                    # The worker bounds its shutdown wait; keep the event
                    # loop available while it attempts a matching release.
                    await asyncio.to_thread(registration.stop)
            finally:
                await device.close()

    app = FastAPI(title="Fictitious receiver Device", version="0.1.0",
                  description="Simulator-only. Core NATS live publication is best-effort and independent of HTTP operation.",
                  lifespan=lifespan)

    @app.middleware("http")
    async def correlate(request, call_next):
        request.state.correlation_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = request.state.correlation_id
        return response

    def error(request, status, category, code, message, details=None):
        data = ErrorResponse(error=ErrorDetail(category=category, code=code, message=message,
                                               timestamp=utc(device.clock), correlation_id=request.state.correlation_id,
                                               details=details))
        return JSONResponse(status_code=status, content=data.model_dump(mode="json"))

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        # No submitted values or private endpoint strings in error payloads.
        fields = [{"location": [str(part) for part in item["loc"]], "type": item["type"]}
                  for item in exc.errors()]
        return error(request, 422, "VALIDATION", "INVALID_REQUEST", "Request validation failed", {"fields": fields})

    @app.exception_handler(Rejected)
    async def rejected(request, exc):
        return error(request, exc.status, exc.category, exc.code, exc.message, exc.details)

    @app.get("/description", response_model=Description)
    async def description():
        return device.description()

    @app.get("/health", response_model=Health)
    async def health():
        return device.health()

    @app.get("/state", response_model=Snapshot)
    async def state():
        return device.snapshot()

    @app.get("/frequency", response_model=Observation[Frequency])
    async def frequency(fresh: bool = False):
        """Verified frequency in GHz; fresh=true bypasses observation reuse."""
        return await device.acquire("frequency", fresh=fresh)

    errors = {code: {"model": ErrorResponse} for code in (409, 422, 503)}

    async def start_operation(name, body, request):
        fields, rounded = exact_parameters(name, await request.body(), device.target.settings)
        return await device.operations.start(name, body, fields, rounded, request.state.correlation_id)

    @app.put("/frequency", response_model=Operation, responses={**errors, 409: {"model": ErrorResponse | Operation}, 502: {"model": Operation}})
    async def set_frequency(body: SetRequest, request: Request):
        """Verified synchronous tuning. An uncertain outcome is not a success."""
        operation = await start_operation("set_frequency", body, request)
        if operation.status != "succeeded":
            status = 409 if operation.error and operation.error.code in ("BUSY", "HARDWARE_FAULT") else 502
            return JSONResponse(status_code=status, content=operation.model_dump(mode="json"))
        return operation

    @app.post("/calibrate", status_code=202, response_model=Operation, responses=errors)
    async def calibrate(body: StartRequest, request: Request):
        return await start_operation("calibrate", body, request)

    @app.post("/scan", status_code=202, response_model=Operation, responses=errors)
    async def scan(body: ScanRequest, request: Request):
        """Ten monotonic points including endpoints; at least nine grid increments after rounding; 20 s execution budget."""
        return await start_operation("scan", body, request)

    @app.post("/reboot", status_code=202, response_model=Operation, responses=errors)
    async def reboot(body: StartRequest, request: Request):
        """Maintenance reboot of idle simulated hardware, not the Device process."""
        return await start_operation("reboot", body, request)

    @app.get("/operations/{operation_id}", response_model=Operation, responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})
    async def get_operation(operation_id: UUID):
        return device.operations.get(operation_id)

    @app.post("/operations/{operation_id}/cancel", status_code=202, response_model=Operation,
              responses={**errors, 200: {"model": Operation}, 404: {"model": ErrorResponse}})
    async def cancel(operation_id: UUID, request: Request):
        # Retain the cancellation request even if the HTTP caller disconnects.
        task = device.operations._spawn(device.operations.cancel(operation_id, request.state.correlation_id))
        status, operation = await asyncio.shield(task)
        return JSONResponse(status_code=status, content=operation.model_dump(mode="json"))

    @app.get("/configuration", response_model=PublicConfiguration)
    async def configuration():
        return device.store.public()

    @app.patch("/configuration", response_model=PublicConfiguration,
               responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
                          500: {"model": ErrorResponse}})
    async def update_configuration(patch: ConfigurationPatch, request: Request):
        previous = device.store.revision
        try:
            result = device.store.patch(patch)
        except RevisionConflict:
            return error(request, 409, "STATE", "CONFIGURATION_REVISION_MISMATCH",
                         "Configuration changed; no changes were applied",
                         {"requested_revision": patch.configuration_revision,
                          "current_revision": device.store.revision})
        except OSError:
            return error(request, 500, "INTERNAL", "CONFIGURATION_SAVE_FAILED", "Configuration save failed")
        if previous != result.configuration_revision:
            device._log(logging.INFO, "configuration_changed", configuration_revision=result.configuration_revision,
                        correlation_id=request.state.correlation_id)
            device.publisher.configuration_changed(result)
        return result

    return app
