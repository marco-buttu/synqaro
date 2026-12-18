"""Opt-in registry composition for foreground Dummy Devices."""

from dataclasses import dataclass, field
import ipaddress
import logging

from synqaro.registry.address import normalize_origin, validate_advertisement_port
from synqaro.registry.client import HttpTransport, RegistryClient
from synqaro.registry.errors import DiscoveryError, RegistryError, invalid_request
from synqaro.registry.inventory import decode_json
from synqaro.registry.leases import Advertisement
from synqaro.registry.registration import RegistrationWorker


_DESCRIPTION_TIMEOUT_MS = 500
_MAX_DESCRIPTION_BYTES = 16 * 1024


@dataclass(frozen=True, slots=True)
class RegistrationOptions:
    registry_url: str = field(repr=False)
    advertise_url: str = field(repr=False)


def add_registration_arguments(parser):
    parser.add_argument("--registry-url", help="optional Device registry HTTP origin")
    parser.add_argument("--advertise-url", help="public Device HTTP origin (requires --registry-url)")


def registration_options(registry_url, advertise_url, *, listener_port):
    if registry_url is None and advertise_url is None:
        return None
    if registry_url is None or advertise_url is None:
        raise invalid_request("Use --registry-url and --advertise-url together")
    registry = normalize_origin(registry_url)
    advertised = normalize_origin(advertise_url)
    validate_advertisement_port(advertised, listener_port)
    return RegistrationOptions(registry, advertised)


def _listener_origin(host, port):
    """Probe the actual listener, never the externally advertised address."""
    if host == "0.0.0.0":
        host = "127.0.0.1"
    elif ":" in host:
        try:
            address = ipaddress.IPv6Address(host)
        except ValueError:
            raise invalid_request("Invalid HTTP listener address") from None
        if address.is_unspecified:
            host = "::1"
        elif address.ipv4_mapped == ipaddress.IPv4Address("0.0.0.0"):
            host = "::ffff:127.0.0.1"
        host = f"[{host}]"
    return normalize_origin(f"http://{host}:{port}")


def make_registration(device, settings, options):
    """Build a worker that announces only after its own listener responds.

    The readiness probe and registry client share a bounded transport. Both
    run exclusively in the worker; its cleanup closes the transport. No
    Device hardware, NATS or registry request is needed to start the app.
    """
    if options is None:
        return None
    # Recheck the port even for direct callers of the model-specific runner.
    validate_advertisement_port(options.advertise_url, settings.http_port)
    origin = _listener_origin(settings.http_host, settings.http_port)
    expected = device.description().model_dump(mode="json")
    advertisement = Advertisement(**expected, base_url=options.advertise_url)
    transport = HttpTransport()
    client = RegistryClient(options.registry_url, transport=transport)

    def ready():
        try:
            status, body = transport.request("GET", origin, "/description", None,
                                             timeout_ms=_DESCRIPTION_TIMEOUT_MS)
            if status != 200:
                return False
            description = decode_json(body, max_bytes=_MAX_DESCRIPTION_BYTES)
            # Exact identity, session and API description; no /health probe.
            return type(description) is dict and description == expected
        except (DiscoveryError, RegistryError):
            return False

    def on_event(event, reason):
        # The worker emits fixed diagnostic codes, not endpoints or tokens.
        if event == "registered":
            device._log(logging.INFO, "registry_registered")
        elif event == "registration_failed":
            device._log(logging.WARNING, "registry_registration_failed", code=reason)

    return RegistrationWorker(client, advertisement, ready=ready, on_event=on_event)
