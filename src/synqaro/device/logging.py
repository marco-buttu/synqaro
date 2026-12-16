"""Structured Device logging using the Python standard library."""

from contextlib import contextmanager
from datetime import datetime, timezone
import json
import logging


class DeviceJsonFormatter(logging.Formatter):
    """Format Device log records with explicit instance and session identity.

    Callers supply diagnostic fields already safe to log in `device_fields`.
    This formatter does not attempt to redact arbitrary message text or fields.
    """

    def __init__(self, device_name, session_id):
        super().__init__()
        self.device_name = device_name
        self.session_id = session_id

    def format(self, record):
        return json.dumps({
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(
                timespec="microseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "device_name": self.device_name,
            "session_id": self.session_id,
            "logger": record.name,
            "message": record.getMessage(),
            **getattr(record, "device_fields", {}),
        }, ensure_ascii=True)


@contextmanager
def device_logging(device_name, session_id, *, level, stream):
    """Scope process-wide root logging to one foreground Device lifetime.

    Supply the output stream explicitly. Restore the previous handlers and
    level even if the Device fails. Only the newly created handler is closed;
    neither the supplied stream nor existing handlers are owned here.
    This scope is not intended for concurrent Devices within one process.
    """
    handler = logging.StreamHandler(stream)
    handler.setFormatter(DeviceJsonFormatter(device_name, session_id))
    root = logging.getLogger()
    original_handlers, original_level = root.handlers[:], root.level
    try:
        root.handlers[:] = [handler]
        root.setLevel(level)
        yield
    finally:
        root.handlers[:] = original_handlers
        root.setLevel(original_level)
        handler.close()
