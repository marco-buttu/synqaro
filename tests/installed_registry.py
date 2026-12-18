"""Run installed foreground CLIs in the caller's temporary installation."""

from contextlib import contextmanager
import json
import signal
import socket
import subprocess
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener


@contextmanager
def foreground(args, *, env, work, log_name):
    log = work / log_name
    with log.open("w") as output:
        process = subprocess.Popen(args, cwd=work, env=env, stdout=output, stderr=output)
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                    raise
            assert process.returncode in (0, -signal.SIGTERM), log.read_text()


@contextmanager
def installed_registry(launcher, inventory, *, work, env):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    args = [launcher, "registry", "run", "--inventory", inventory, "--port", str(port),
            "--heartbeat-ms", "300", "--lease-ms", "2400", "--request-timeout-ms", "150",
            "--retry-max-ms", "500"]
    with foreground(args, work=work, env=env, log_name="registry.log") as process:
        opener = build_opener(ProxyHandler({}))
        deadline = time.monotonic() + 12
        while process.poll() is None and time.monotonic() < deadline:
            try:
                with opener.open(origin + "/devices", timeout=.5) as response:
                    json.load(response)
                break
            except (URLError, TimeoutError):
                time.sleep(.05)
        else:
            raise AssertionError((work / "registry.log").read_text())
        yield origin
