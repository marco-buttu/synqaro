"""Structured directory errors; messages contain no submitted values."""


class RegistryError(ValueError):
    def __init__(self, code: str, message: str, status: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class DiscoveryError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def invalid_request(message: str) -> RegistryError:
    return RegistryError("INVALID_REQUEST", message, 422)
