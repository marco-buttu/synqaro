"""Initial typed passive HTTP interface and atomic timing updates."""

from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from synqaro.device.configuration import decode_configuration

from .config import ConfigurationPatch, PublicConfiguration, RevisionConflict
from .observations import Description, Health, Snapshot, utc
from .state import GaiaDevice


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
    if registration is not None:
        raise ValueError("Registry registration is not available in this development build")

    @asynccontextmanager
    async def lifespan(app):
        try:
            await device.start()
            yield
        finally:
            await device.close()

    app = FastAPI(title="Fictitious Gaia receiver Device", version="0.1.0",
                  description="Simulator-only development interface.", lifespan=lifespan)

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
        if exc.status_code == 400 and request.method == "PATCH" and request.url.path == "/configuration":
            return error(request, 422, "VALIDATION", "INVALID_REQUEST", "Invalid JSON configuration patch")
        return await http_exception_handler(request, exc)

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
            device.configuration_changed(correlation_id=request.state.correlation_id)
        return result

    return app
