"""Initial typed passive HTTP interface and atomic timing updates."""

import asyncio
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import FastAPI, Path, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from synqaro.device.configuration import decode_configuration

from .config import ConfigurationPatch, PublicConfiguration, RevisionConflict
from .observations import (
    Description, Health, Snapshot, utc, CodeObservation, EnabledObservation,
    CurrentObservation, VoltageObservation, TemperatureObservation,
)
from .operations import CodeWrite, EnabledWrite, Operation, Rejected
from .state import GaiaDevice


Channel = Annotated[str, Path(pattern=r"^(?:[1-9]|10)$")]
Board = Annotated[str, Path(pattern=r"^[12]$")]


class ErrorDetail(BaseModel):
    category: str
    code: str
    message: str
    timestamp: str
    correlation_id: str
    details: dict | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


def create_app(device: GaiaDevice, *, registration=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        try:
            await device.start()
            if registration is not None:
                registration.start()
            yield
        finally:
            # Stop local hardware admission immediately, independently of
            # the worker's bounded lease-release wait in its own thread.
            if registration is None:
                await device.close()
            else:
                registry_stop = asyncio.create_task(asyncio.to_thread(registration.stop))
                try:
                    await device.close()
                finally:
                    await registry_stop

    app = FastAPI(title="Fictitious Gaia receiver Device", version="0.1.0",
                  description="Simulator-only. Core NATS live publication is best-effort and independent of HTTP operation.", lifespan=lifespan)

    @app.middleware("http")
    async def correlate(request, call_next):
        request.state.correlation_id = str(uuid4())
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = request.state.correlation_id
        return response

    def error(request, status, category, code, message, details=None):
        data = ErrorResponse(error=ErrorDetail(
            category=category, code=code, message=message, timestamp=utc(device.clock),
            correlation_id=request.state.correlation_id, details=details))
        return JSONResponse(status_code=status, content=data.model_dump(mode="json"))

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        # Do not reflect untrusted request values or arbitrary extra-field names.
        return error(request, 422, "VALIDATION", "INVALID_REQUEST", "Request validation failed",
                     {"types": [item["type"] for item in exc.errors()]})

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        # FastAPI reports body decoding failures (e.g. malformed UTF-8) as
        # HTTP 400 before model validation. Keep the configuration contract.
        if exc.status_code == 400 and request.method in ("PATCH", "PUT"):
            return error(request, 422, "VALIDATION", "INVALID_REQUEST", "Invalid JSON request body")
        return await http_exception_handler(request, exc)

    @app.exception_handler(Rejected)
    async def rejected(request, exc):
        return error(request, exc.status, exc.category, exc.code, exc.message, exc.details)

    read_errors = {status: {"model": ErrorResponse} for status in (409, 422, 502, 503, 500)}
    write_errors = {409: {"model": ErrorResponse | Operation},
                    422: {"model": ErrorResponse}, 502: {"model": Operation},
                    503: {"model": ErrorResponse}, 500: {"model": Operation | ErrorResponse}}

    async def write(name, channel, body, request):
        try:
            decode_configuration(await request.body())
        except ValueError:
            raise Rejected(422, "VALIDATION", "INVALID_REQUEST", "Invalid JSON request body") from None
        operation = await device.operations.start(name, int(channel), body, request.state.correlation_id)
        if operation.status == "succeeded":
            return operation
        status = (409 if operation.error.code == "HARDWARE_FAULT"
                  else 500 if operation.error.category == "INTERNAL" else 502)
        return JSONResponse(status_code=status, content=operation.model_dump(mode="json"))

    @app.get("/channels/{channel}/drain_code", response_model=CodeObservation, responses=read_errors)
    async def drain_code(channel: Channel, fresh: bool = False):
        return await device.acquire("drain_code", int(channel), fresh=fresh)

    @app.put("/channels/{channel}/drain_code", response_model=Operation, responses=write_errors)
    async def set_drain_code(channel: Channel, body: CodeWrite, request: Request):
        return await write("set_drain_code", channel, body, request)

    @app.get("/channels/{channel}/gate_code", response_model=CodeObservation, responses=read_errors)
    async def gate_code(channel: Channel, fresh: bool = False):
        return await device.acquire("gate_code", int(channel), fresh=fresh)

    @app.put("/channels/{channel}/gate_code", response_model=Operation, responses=write_errors)
    async def set_gate_code(channel: Channel, body: CodeWrite, request: Request):
        return await write("set_gate_code", channel, body, request)

    @app.get("/channels/{channel}/enabled", response_model=EnabledObservation, responses=read_errors)
    async def enabled(channel: Channel, fresh: bool = False):
        return await device.acquire("enabled", int(channel), fresh=fresh)

    @app.put("/channels/{channel}/enabled", response_model=Operation, responses=write_errors)
    async def set_enabled(channel: Channel, body: EnabledWrite, request: Request):
        return await write("set_enabled", channel, body, request)

    @app.get("/channels/{channel}/drain_current", response_model=CurrentObservation, responses=read_errors)
    async def drain_current(channel: Channel, fresh: bool = False):
        return await device.acquire("drain_current", int(channel), fresh=fresh)

    @app.get("/reference_voltage/{index}", response_model=VoltageObservation, responses=read_errors)
    async def reference_voltage(index: Board, fresh: bool = False):
        return await device.acquire("reference_voltage", int(index), fresh=fresh)

    @app.get("/adc_temperature/{index}", response_model=TemperatureObservation, responses=read_errors)
    async def adc_temperature(index: Board, fresh: bool = False):
        return await device.acquire("adc_temperature", int(index), fresh=fresh)

    @app.get("/operations/{operation_id}", response_model=Operation,
             responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})
    async def get_operation(operation_id: UUID):
        return device.operations.get(operation_id)

    @app.post("/operations/{operation_id}/cancel", status_code=409, response_model=ErrorResponse,
              responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})
    async def cancel_operation(operation_id: UUID):
        device.operations.cancel(operation_id)

    @app.get("/description", response_model=Description)
    async def description():
        return device.description()

    @app.get("/health", response_model=Health)
    async def health():
        return device.health()

    @app.get("/state", response_model=Snapshot)
    async def state():
        return device.snapshot()

    @app.get("/configuration", response_model=PublicConfiguration)
    async def configuration():
        return device.store.public()

    @app.patch("/configuration", response_model=PublicConfiguration,
               responses={409: {"model": ErrorResponse}, 422: {"model": ErrorResponse},
                          500: {"model": ErrorResponse}})
    async def update_configuration(patch: ConfigurationPatch, request: Request):
        try:
            decode_configuration(await request.body())
        except ValueError:
            return error(request, 422, "VALIDATION", "INVALID_REQUEST", "Invalid JSON configuration patch")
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
            device.configuration_changed(result, correlation_id=request.state.correlation_id)
        return result

    return app
