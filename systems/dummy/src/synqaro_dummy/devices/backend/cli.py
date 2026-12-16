"""Run one provisioned backend Device in the foreground."""

import sys

from synqaro.device.logging import device_logging

from .state import BackendState


def run(store, entry):
    import uvicorn
    from .api import create_app

    settings = store.settings
    device = BackendState(store, entry)
    with device_logging(store.name, device.session_id, level=settings.log_level, stream=sys.stdout):
        uvicorn.run(create_app(device), host=settings.http_host, port=settings.http_port,
                    log_config=None, access_log=False)
    return 0
