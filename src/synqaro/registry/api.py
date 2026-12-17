"""Typed HTTP adapter for the optional, in-memory Device directory."""

from dataclasses import asdict
import re
from typing import Annotated, Literal

from fastapi import FastAPI, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.exceptions import HTTPException

from .errors import RegistryError, invalid_request
from .inventory import decode_json
from .leases import Advertisement, Owner, Registry


MAX_REQUEST_BYTES = 16 * 1024
_IDENTIFIER_PATTERN = r"^[a-z0-9_-]{1,48}$"
_UUID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
_MUTATION_PATH = re.compile(r"/registrations(?:/[^/]+/(?:renew|release))?")
Identifier = Annotated[str, StringConstraints(pattern=_IDENTIFIER_PATTERN, min_length=1, max_length=48)]
UuidText = Annotated[str, StringConstraints(pattern=_UUID_PATTERN, min_length=36, max_length=36)]
Version = Annotated[str, StringConstraints(pattern=r"^[!-~]{1,64}$", min_length=1, max_length=64)]
Origin = Annotated[str, StringConstraints(min_length=1, max_length=512)]
OpenapiPath = Annotated[str, StringConstraints(pattern=r"^/", min_length=1, max_length=512)]
Duration = Annotated[int, Field(ge=1, le=300000)]
Remaining = Annotated[int, Field(ge=0, le=300000, description=(
    "Remaining registration validity in milliseconds, rounded down. "
    "A registration with zero remaining validity cannot be resolved; this is not hardware health."
))]
DeviceName = Annotated[str, Path(pattern=_IDENTIFIER_PATTERN, min_length=1, max_length=48)]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AdvertisementRequest(_StrictModel):
    name: Identifier
    category: Identifier
    hardware_model: Identifier
    device_version: Version
    api_version: Version
    session_id: UuidText
    openapi: OpenapiPath
    base_url: Origin


class OwnerRequest(_StrictModel):
    session_id: UuidText
    lease_id: UuidText


class LeaseResponse(_StrictModel):
    name: Identifier
    session_id: UuidText
    lease_id: UuidText
    heartbeat_interval_ms: Duration
    lease_duration_ms: Duration
    request_timeout_ms: Duration
    retry_max_ms: Duration
    expires_in_ms: Remaining


class RegistrationResponse(_StrictModel):
    base_url: Origin
    session_id: UuidText
    device_version: Version
    api_version: Version
    openapi: OpenapiPath
    expires_in_ms: Remaining


class DeviceResponse(_StrictModel):
    name: Identifier
    category: Identifier
    hardware_model: Identifier
    groups: tuple[Identifier, ...]
    registered: Annotated[bool, Field(description=(
        "A lease is currently valid; this does not assert reachability, readiness or hardware health."
    ))]
    registration: RegistrationResponse | None


class DeviceListResponse(_StrictModel):
    schema_version: Literal[1]
    devices: tuple[DeviceResponse, ...]


class GroupResponse(_StrictModel):
    name: Identifier
    members: tuple[Identifier, ...]


class GroupListResponse(_StrictModel):
    schema_version: Literal[1]
    groups: tuple[GroupResponse, ...]


class ErrorDetail(_StrictModel):
    code: str
    message: str


class ErrorResponse(_StrictModel):
    error: ErrorDetail


def _error_response(status: int, code: str, message: str, *, headers=None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message}},
                        headers=headers)


class _Boundary:
    """Bound and strictly decode JSON before FastAPI's typed body parsing.

    Use the ASGI receive/send interface instead of Starlette's private body
    cache. Only the three mutation routes consume a request body.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def no_store(message):
            if message["type"] == "http.response.start":
                headers = [(key, value) for key, value in message.get("headers", [])
                           if key.lower() != b"cache-control"]
                message = {**message, "headers": headers + [(b"cache-control", b"no-store")]}
            await send(message)

        if scope["method"] != "POST" or not _MUTATION_PATH.fullmatch(scope["path"]):
            await self.app(scope, receive, no_store)
            return

        try:
            types = [value for key, value in scope["headers"] if key.lower() == b"content-type"]
            if len(types) != 1 or types[0].split(b";", 1)[0].strip().lower() != b"application/json":
                raise invalid_request("Registry mutations require application/json")
            body = bytearray()
            while True:
                event = await receive()
                if event["type"] != "http.request":
                    raise invalid_request("Incomplete registry request body")
                chunk = event.get("body", b"")
                if len(chunk) > MAX_REQUEST_BYTES - len(body):
                    raise invalid_request("Registry request exceeds size limit")
                body.extend(chunk)
                if not event.get("more_body", False):
                    break
            payload = bytes(body)
            # Reject malformed UTF-8, duplicate keys and non-finite numbers.
            # The typed route then validates exact field names and field types.
            decode_json(payload, max_bytes=MAX_REQUEST_BYTES)
        except RegistryError as error:
            response = _error_response(error.status, error.code, error.message)
            await response(scope, receive, no_store)
            return

        delivered = False

        async def validated_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": payload, "more_body": False}
            return await receive()

        await self.app(scope, validated_receive, no_store)


def _queries(request: Request, *, allowed=()):
    names = [name for name, _ in request.query_params.multi_items()]
    if len(names) != len(set(names)) or any(name not in allowed for name in names):
        raise invalid_request("Invalid or repeated query parameter")


_CACHE_HEADERS = {"Cache-Control": {"description": "Live directory response; do not cache.",
                                    "schema": {"type": "string", "enum": ["no-store"]}}}


def _responses(success: int, *errors: int):
    return {success: {"headers": _CACHE_HEADERS},
            **{code: {"model": ErrorResponse, "headers": _CACHE_HEADERS} for code in (*errors, 500)}}


def create_app(registry: Registry) -> FastAPI:
    app = FastAPI(title="Synqaro Device registry", version="1",
                  description="Declared Devices and current registrations. No hardware control or health aggregation.",
                  redirect_slashes=False, docs_url=None, redoc_url=None)
    app.add_middleware(_Boundary)

    @app.exception_handler(Exception)
    async def unexpected_failure(_request, _error):
        # Starlette handles unexpected errors outside the boundary middleware.
        return _error_response(500, "INTERNAL_ERROR", "Registry request failed",
                               headers={"Cache-Control": "no-store"})

    @app.exception_handler(RegistryError)
    async def rejected(_request, error):
        return _error_response(error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    async def malformed(_request, _error):
        return _error_response(422, "INVALID_REQUEST", "Invalid registry request")

    @app.exception_handler(HTTPException)
    async def http_error(_request, error):
        # Never forward arbitrary detail or user input from framework errors.
        status = error.status_code
        if status == 400:
            return _error_response(422, "INVALID_REQUEST", "Invalid registry request")
        code, message = {
            404: ("NOT_FOUND", "Registry route not found"),
            405: ("METHOD_NOT_ALLOWED", "Registry method not allowed"),
        }.get(status, ("HTTP_ERROR", "Registry HTTP request failed"))
        return _error_response(status, code, message, headers=error.headers)

    @app.get("/devices", response_model=DeviceListResponse, responses=_responses(200, 422))
    async def list_devices(
        request: Request,
        category: Annotated[Identifier | None, Query()] = None,
        hardware_model: Annotated[Identifier | None, Query()] = None,
        group: Annotated[Identifier | None, Query()] = None,
        registered: Annotated[Literal["true", "false"] | None, Query()] = None,
    ):
        """List configured Devices with optional exact filters combined by AND."""
        _queries(request, allowed=("category", "hardware_model", "group", "registered"))
        records = registry.list(category=category, hardware_model=hardware_model, group=group,
                                registered=None if registered is None else registered == "true")
        return {"schema_version": 1, "devices": tuple(asdict(record) for record in records)}

    @app.get("/devices/{name}", response_model=DeviceResponse, responses=_responses(200, 404, 422))
    async def get_device(request: Request, name: DeviceName):
        """Get a configured Device, even if it has never registered."""
        _queries(request)
        return asdict(registry.get(name))

    @app.get("/groups", response_model=GroupListResponse, responses=_responses(200, 422))
    async def list_groups(request: Request):
        """List declared groups and member names, not executable group operations."""
        _queries(request)
        return {"schema_version": 1, "groups": tuple(asdict(group) for group in registry.groups())}

    @app.post("/registrations", response_model=LeaseResponse, responses=_responses(200, 404, 409, 422))
    async def register(request: Request, body: AdvertisementRequest):
        """Acquire a lease, or renew an identical live advertisement."""
        _queries(request)
        return asdict(registry.register(Advertisement(**body.model_dump())))

    @app.post("/registrations/{name}/renew", response_model=LeaseResponse,
              responses=_responses(200, 404, 409, 422))
    async def renew(request: Request, name: DeviceName, body: OwnerRequest):
        """Renew only the matching current lease owner."""
        _queries(request)
        return asdict(registry.renew(name, Owner(**body.model_dump())))

    @app.post("/registrations/{name}/release", status_code=204, response_class=Response,
              responses=_responses(204, 404, 409, 422))
    async def release(request: Request, name: DeviceName, body: OwnerRequest):
        """Release only the matching current lease; do not control the Device."""
        _queries(request)
        registry.release(name, Owner(**body.model_dump()))
        return Response(status_code=204)

    return app
