"""Instance settings for the fictitious backend simulator."""

from dataclasses import dataclass

from synqaro_dummy.profiles._backend_contract_data import DATA
from synqaro_dummy.profiles.fictitious_backend import _identity, descriptor_fields
from synqaro_protocol.codec import Response, encode_response
from synqaro_protocol.errors import ProtocolError


@dataclass(frozen=True)
class BackendConfig:
    """Instance identity and separate data port; operating defaults come from the contract."""

    hardware_id: str = "example-backend-01"
    firmware_version: str = "0.1.0"
    firmware_build: str = "example-build"
    data_port: int = 9003

    def __post_init__(self):
        for name in ("hardware_id", "firmware_version", "firmware_build"):
            if not _identity(getattr(self, name)):
                raise ValueError(f"{name} must be nonempty printable ASCII")
        minimum, maximum = DATA["data_port_bounds"]
        if type(self.data_port) is not int or not minimum <= self.data_port <= maximum:
            raise ValueError(f"data_port must be an integer from {minimum} through {maximum}")
        # Reject identities that cannot fit the complete bootstrap descriptor.
        try:
            encode_response(Response("ok", 4294967295, descriptor_fields(self)))
        except ProtocolError as error:
            raise ValueError("Backend identity does not fit the control descriptor") from error

    def validate_control_port(self, control_port):
        if self.data_port == control_port:
            raise ValueError("data_port must differ from the control port")
