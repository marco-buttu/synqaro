"""Typed HTTP provisioning, observations and hardware operations."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import logging
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .config import ConfigurationPatch, PublicConfiguration, RevisionConflict
from synqaro_protocol.client import LocalFailure
from .operations import (BandwidthRequest, ChannelsRequest, IntegrationTimeRequest,
                         Operation, Rejected, StartRequest, StopRequest)

from .state import (
    AcquisitionId, Bandwidth, Channels, Count, DataClients, DataEndpointResponse,
    Description, Health, IntegrationTime, Observation, Occupancy, Snapshot, SpectralResolution,
)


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

    app = FastAPI(title="Fictitious backend Device", version="0.1.0",
                  description="Simulator-only. Control-plane observations and operations; Core NATS live publication is best effort.",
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

    @app.get("/description", response_model=Description)
    async def description():
        return device.description()

    @app.get("/health", response_model=Health)
    async def health():
        return device.health()

    @app.get("/state", response_model=Snapshot)
    async def state():
        """Passive state; groups contain individually sampled observations."""
        return device.snapshot()

    @app.get("/bandwidth", response_model=Observation[Bandwidth])
    async def bandwidth(fresh: bool = False):
        return await device.acquire("bandwidth", fresh=fresh)

    @app.get("/channels", response_model=Observation[Channels])
    async def channels(fresh: bool = False):
        return await device.acquire("channels", fresh=fresh)

    @app.get("/integration_time", response_model=Observation[IntegrationTime])
    async def integration_time(fresh: bool = False):
        return await device.acquire("integration_time", fresh=fresh)

    @app.get("/spectral_resolution", response_model=Observation[SpectralResolution])
    async def spectral_resolution(fresh: bool = False):
        return await device.acquire("spectral_resolution", fresh=fresh)

    @app.get("/spectra_produced", response_model=Observation[Count])
    async def spectra_produced(fresh: bool = False):
        return await device.acquire("spectra_produced", fresh=fresh)

    @app.get("/spectra_evicted", response_model=Observation[Count])
    async def spectra_evicted(fresh: bool = False):
        return await device.acquire("spectra_evicted", fresh=fresh)

    @app.get("/buffer_occupancy", response_model=Observation[Occupancy])
    async def buffer_occupancy(fresh: bool = False):
        return await device.acquire("buffer_occupancy", fresh=fresh)

    @app.get("/data_clients", response_model=Observation[DataClients])
    async def data_clients(fresh: bool = False):
        return await device.acquire("data_clients", fresh=fresh)

    @app.get("/acquisition_id", response_model=Observation[AcquisitionId])
    async def acquisition_id(fresh: bool = False):
        return await device.acquire("acquisition_id", fresh=fresh)

    @app.get("/data_endpoint", response_model=DataEndpointResponse,
             responses={503: {"model": ErrorResponse}})
    async def data_endpoint(request: Request):
        """Fresh validated discovery for independent data-only SQDP consumers."""
        try:
            return await device.data_endpoint()
        except (LocalFailure, OSError) as exc:
            code = getattr(exc, "code", "COMMUNICATION_FAILURE")
            category = "PROTOCOL" if code in ("INCOMPATIBLE_DESCRIPTOR", "UNUSABLE_STATUS",
                                              "MALFORMED_RESPONSE") else "COMMUNICATION"
            return error(request, 503, category, code, "Current data endpoint could not be verified")

    # Pydantic alone cannot detect duplicate keys in the original JSON object.
    async def original_parameters(request):
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("Duplicate JSON field")
                result[key] = value
            return result
        try:
            return json.loads(await request.body(), object_pairs_hook=unique)
        except (ValueError, TypeError):
            raise Rejected(422, "VALIDATION", "INVALID_REQUEST", "Invalid original JSON parameters") from None

    async def set_property(name, body, request):
        original = await original_parameters(request)
        if type(original.get("value")) is not int or original["value"] != body.value:
            raise Rejected(422, "VALIDATION", "INVALID_REQUEST", "Expected an exact JSON integer")
        operation = await device.operations.set(name, body, request.state.correlation_id)
        if operation.status != "succeeded":
            status = 409 if operation.error and operation.error.code in ("BUSY", "HARDWARE_FAULT") else 502
            return JSONResponse(status_code=status, content=operation.model_dump(mode="json"))
        return operation

    write_errors = {409: {"model": ErrorResponse | Operation}, 422: {"model": ErrorResponse},
                    503: {"model": ErrorResponse}, 502: {"model": Operation}}

    @app.put("/bandwidth", response_model=Operation, responses=write_errors)
    async def set_bandwidth(body: BandwidthRequest, request: Request):
        """Set and verify bandwidth in MHz while idle; requires a new operation UUID."""
        return await set_property("bandwidth", body, request)

    @app.put("/channels", response_model=Operation, responses=write_errors)
    async def set_channels(body: ChannelsRequest, request: Request):
        """Set and verify an allowed exact channel count while idle."""
        return await set_property("channels", body, request)

    @app.put("/integration_time", response_model=Operation, responses=write_errors)
    async def set_integration_time(body: IntegrationTimeRequest, request: Request):
        """Set and verify integration time in ms while idle."""
        return await set_property("integration_time", body, request)

    async def start_operation(name, body, request):
        await original_parameters(request)
        return await device.operations.start(name, body, request.state.correlation_id)

    admission_errors = {code: {"model": ErrorResponse} for code in (409, 422, 503)}

    @app.post("/acquire_single", status_code=202, response_model=Operation, responses=admission_errors)
    async def acquire_single(body: StartRequest, request: Request):
        """Admit one spectrum acquisition; the retained operation reports its actual outcome."""
        return await start_operation("acquire_single", body, request)

    @app.post("/acquire_continuous", status_code=202, response_model=Operation, responses=admission_errors)
    async def acquire_continuous(body: StartRequest, request: Request):
        """Admit repeated acquisition without a Device-imposed total duration deadline."""
        return await start_operation("acquire_continuous", body, request)

    @app.post("/stop_acquisition", status_code=202, response_model=Operation, responses=admission_errors)
    async def stop_acquisition(body: StopRequest, request: Request):
        """Explicitly stop an untracked acquisition identified by the expected boot and acquisition IDs."""
        return await start_operation("stop_acquisition", body, request)

    @app.post("/reboot", status_code=202, response_model=Operation, responses=admission_errors)
    async def reboot(body: StartRequest, request: Request):
        """Reboot idle hardware or recover from STOP_TIMEOUT; not a Device restart."""
        return await start_operation("reboot", body, request)

    @app.get("/operations/{operation_id}", response_model=Operation,
             responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})
    async def get_operation(operation_id: UUID):
        """Read a retained outcome without hardware I/O."""
        return device.operations.get(operation_id)

    @app.post("/operations/{operation_id}/cancel", status_code=202, response_model=Operation,
              responses={**admission_errors, 200: {"model": Operation}, 404: {"model": ErrorResponse}})
    async def cancel_operation(operation_id: UUID, request: Request):
        """Request cancellation once, using the retained hardware acquisition identity."""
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
            logging.getLogger().setLevel(result.log_level)
            logging.getLogger(__name__).info("configuration_changed", extra={"device_fields": {
                "configuration_revision": result.configuration_revision,
                "correlation_id": request.state.correlation_id}})
            device.publisher.configuration_changed(result)
        return result

    return app
