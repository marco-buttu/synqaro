"""Run one provisioned backend Device in the foreground."""

import json
import logging
import sys
from datetime import datetime, timezone

from .state import BackendState


class JsonFormatter(logging.Formatter):
    def __init__(self, device):
        super().__init__()
        self.device = device

    def format(self, record):
        return json.dumps({"timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(
            timespec="microseconds").replace("+00:00", "Z"), "level": record.levelname,
            "device_name": self.device.store.name, "session_id": self.device.session_id,
            "logger": record.name, "message": record.getMessage(),
            **getattr(record, "device_fields", {})}, ensure_ascii=True)


def run(store, entry):
    import uvicorn
    from .api import create_app

    settings = store.settings
    device = BackendState(store, entry)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(device))
    root = logging.getLogger()
    original_handlers, original_level = root.handlers[:], root.level
    try:
        root.handlers[:] = [handler]
        root.setLevel(settings.log_level)
        uvicorn.run(create_app(device), host=settings.http_host, port=settings.http_port,
                    log_config=None, access_log=False)
    finally:
        root.handlers[:] = original_handlers
        root.setLevel(original_level)
        handler.close()
    return 0
