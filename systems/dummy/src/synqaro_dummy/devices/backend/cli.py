"""Run one provisioned backend Device in the foreground."""

import sys

from synqaro.device.logging import device_logging
from ..discovery import make_registration

from .state import BackendState


def run(store, entry, *, registration=None):
    import uvicorn
    from .api import create_app

    settings = store.settings
    device = BackendState(store, entry)
    with device_logging(store.name, device.session_id, level=settings.log_level, stream=sys.stdout):
        worker = make_registration(device, settings, registration)
        uvicorn.run(create_app(device, registration=worker), host=settings.http_host, port=settings.http_port,
                    log_config=None, access_log=False)
    return 0
