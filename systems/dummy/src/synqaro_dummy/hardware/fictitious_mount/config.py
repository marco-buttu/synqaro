"""Instance identity for the fictitious mount simulator."""

from dataclasses import dataclass

from synqaro_dummy.profiles.fictitious_mount import descriptor_fields, valid_identity
from synqaro_protocol.codec import Response, encode_response
from synqaro_protocol.errors import ProtocolError


@dataclass(frozen=True)
class MountConfig:
    hardware_id: str = "example-mount-01"
    firmware_version: str = "0.1.0"
    firmware_build: str = "example-build"

    def __post_init__(self):
        for name in ("hardware_id", "firmware_version", "firmware_build"):
            if not valid_identity(getattr(self, name)):
                raise ValueError(f"{name} must be nonempty printable ASCII")
        try:
            encode_response(Response("ok", 4294967295, descriptor_fields(self)))
        except ProtocolError as error:
            raise ValueError("Mount identity does not fit the control descriptor") from error
