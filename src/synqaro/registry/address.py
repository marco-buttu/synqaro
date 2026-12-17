"""Validate public HTTP origins without DNS resolution or network probes."""

import ipaddress
import re
from urllib.parse import unquote_to_bytes

from .errors import invalid_request


# Full matches reject whitespace, userinfo, path segments, and even empty
# query/fragment delimiters before any URL normalization takes place.
_ORIGIN = re.compile(r"http://(\[[0-9a-f:.]+\]|[a-z0-9.-]+):([0-9]{1,5})/?",
                     re.ASCII | re.IGNORECASE)
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.ASCII)
_NUMERIC_LABEL = re.compile(r"(?:[0-9]+|0x[0-9a-f]+)", re.ASCII)
_PATH = re.compile(r"/(?:[a-zA-Z0-9._~!$&'()*+,;=:@/-]|%[0-9a-fA-F]{2})*", re.ASCII)
_ESCAPED = re.compile(r"%([0-9a-fA-F]{2})", re.ASCII)


def normalize_origin(value: str) -> str:
    if not isinstance(value, str) or len(value) > 512:
        raise invalid_request("Invalid public HTTP origin")
    match = _ORIGIN.fullmatch(value)
    if match is None:
        raise invalid_request("Invalid public HTTP origin")
    host, raw_port = match.groups()
    port = int(raw_port)
    if not 1 <= port <= 65535:
        raise invalid_request("Invalid HTTP port")
    host = host.lower()
    if host.startswith("["):
        try:
            address = ipaddress.IPv6Address(host[1:-1])
        except ValueError:
            raise invalid_request("Invalid IPv6 host") from None
        if address.is_unspecified or (
                address.ipv4_mapped is not None and address.ipv4_mapped.is_unspecified):
            raise invalid_request("Unspecified public HTTP host")
        host = f"[{address.compressed}]"
    else:
        try:
            address = ipaddress.IPv4Address(host)
        except ValueError:
            # Do not let short, octal, hexadecimal or integer address
            # representations pass as DNS names and bypass endpoint ownership.
            hostname = host.removesuffix(".")
            labels = hostname.split(".")
            if (len(hostname) > 253 or not all(_DNS_LABEL.fullmatch(label) for label in labels)
                    or _NUMERIC_LABEL.fullmatch(labels[-1])):
                raise invalid_request("Invalid public HTTP host") from None
        else:
            if address.is_unspecified:
                raise invalid_request("Unspecified public HTTP host")
            host = str(address)
    return f"http://{host}:{port}"


def validate_advertisement_port(origin: str, listener_port: int) -> None:
    normalized = normalize_origin(origin)
    if (type(listener_port) is not int or not 1 <= listener_port <= 65535
            or int(normalized.rsplit(":", 1)[1]) != listener_port):
        raise invalid_request("Advertised HTTP port must match the listener")


def validate_openapi_path(value: str) -> str:
    if (not isinstance(value, str) or len(value) > 512
            or not _PATH.fullmatch(value) or value.startswith("//")):
        raise invalid_request("Invalid same-origin OpenAPI reference")
    # An escaped path delimiter, escaped percent (double decoding), or an
    # ambiguous control/space is not allowed. Non-ASCII octets are outside the
    # prototype's printable-ASCII reference grammar.
    for match in _ESCAPED.finditer(value):
        octet = int(match.group(1), 16)
        if not 33 <= octet <= 126 or chr(octet) in "/\\%?#":
            raise invalid_request("Invalid same-origin OpenAPI reference")
    decoded = unquote_to_bytes(value).decode("ascii")
    if any(segment in (".", "..") for segment in decoded.split("/")):
        raise invalid_request("Invalid same-origin OpenAPI reference")
    return value
