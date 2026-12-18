"""Installed Device probe, used by the isolated opt-in backend installation test."""

import json
from pathlib import Path
import signal
import socket
import subprocess
import textwrap
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from tests.installed_registry import foreground, installed_registry


DEVICE_NAME = "spectrometer-install-test"
DEVICE_CONFIG = Path("synqaro/devices") / f"{DEVICE_NAME}.json"

# Execute inside the installed interpreter, after removing the source checkout.
# No direct control client is created while the Device owns the control plane.
DEVICE_PROBE = textwrap.dedent('''\
    import asyncio
    import json
    import math
    from pathlib import Path
    import sys
    import sysconfig
    from urllib.error import HTTPError
    from urllib.request import ProxyHandler, Request, build_opener
    from uuid import uuid4

    from synqaro_dummy.devices.backend import api
    from synqaro_dummy.hardware.fictitious_backend.data_client import DataSubscription, ReceivedSpectrum

    base, name, hardware_id, data_port = sys.argv[1:]
    site = Path(sysconfig.get_path("purelib")).resolve()
    assert Path(api.__file__).resolve().is_relative_to(site)
    opener = build_opener(ProxyHandler({}))

    def http(path, method="GET", body=None, expected=200):
        data = None if body is None else json.dumps(body).encode()
        request = Request(base + path, data=data, method=method,
                          headers={"Content-Type": "application/json"})
        try:
            response = opener.open(request, timeout=3)
        except HTTPError as exc:
            response = exc
        with response:
            result = json.load(response)
            assert response.status == expected, (method, path, response.status, result)
            assert response.headers.get("X-Correlation-ID")
            return result

    async def until(read, predicate, timeout=15):
        async with asyncio.timeout(timeout):
            while True:
                value = read()
                if predicate(value):
                    return value
                await asyncio.sleep(.05)

    def admit(name):
        oid = str(uuid4())
        accepted = http("/" + name, "POST", {"operation_id": oid}, 202)
        assert accepted["status"] == "accepted" and accepted["operation_id"] == oid
        return oid

    async def outcome(oid, expected):
        result = await until(lambda: http("/operations/" + oid),
                             lambda op: op["cessation_verified"])
        assert result["status"] == expected, result
        return result

    async def run():
        description = http("/description")
        assert (description["name"], description["category"], description["hardware_model"]) == (
            name, "backend", "fictitious_backend")
        schema = http("/openapi.json")
        for path, methods in {
            "/description": ("get",), "/health": ("get",), "/state": ("get",),
            "/configuration": ("get", "patch"), "/operations/{operation_id}": ("get",),
            "/operations/{operation_id}/cancel": ("post",), "/bandwidth": ("get", "put"),
            "/channels": ("get", "put"), "/integration_time": ("get", "put"),
            "/spectral_resolution": ("get",), "/spectra_produced": ("get",),
            "/spectra_evicted": ("get",), "/buffer_occupancy": ("get",),
            "/data_clients": ("get",), "/acquisition_id": ("get",),
            "/data_endpoint": ("get",), "/acquire_single": ("post",),
            "/acquire_continuous": ("post",), "/stop_acquisition": ("post",), "/reboot": ("post",),
        }.items():
            assert set(methods) <= schema["paths"][path].keys(), path
        health = await until(lambda: http("/health"), lambda h: h["device"]["ready"])
        assert health["device"]["health"] == "degraded"
        assert health["nats"]["status"] == "disconnected"
        assert health["hardware"] == {"connected": True, "health": "healthy"}
        assert set(http("/state")) == {"session_id", "configuration_revision", "settings", "status", "diagnostics"}
        policy = http("/configuration")
        changed = http("/configuration", "PATCH", {
            "configuration_revision": policy["configuration_revision"],
            "health_publication_period_ms": 750,
        })
        assert changed["configuration_revision"] == policy["configuration_revision"] + 1
        assert changed["health_publication_period_ms"] == 750 and "nats_url" not in changed
        for field, value in (("bandwidth", 600), ("channels", 128), ("integration_time", 200)):
            oid = str(uuid4())
            result = http("/" + field, "PUT", {"operation_id": oid, "value": value})
            assert result["status"] == "succeeded" and result["result"]["value"] == value
            assert http("/operations/" + oid) == result
        endpoint = http("/data_endpoint")
        assert (endpoint["host"], endpoint["port"], endpoint["hardware_id"], endpoint["data_protocol_version"]) == (
            "127.0.0.1", int(data_port), hardware_id, 1)
        assert http("/data_clients?fresh=true")["value"] == 0
        before = http("/spectra_produced?fresh=true")
        assert before["quality"] == "valid"
        subscription = DataSubscription(endpoint["host"], endpoint["port"],
            expected_hardware_id=endpoint["hardware_id"], expected_boot_id=endpoint["boot_id"],
            mode="resume", sequence=before["value"] + 1)
        try:
            oid = admit("acquire_single")
            spectrum = await asyncio.wait_for(subscription.receive(), 10)
            assert isinstance(spectrum, ReceivedSpectrum), spectrum
            result = await outcome(oid, "succeeded")
            assert spectrum.acquisition_id == result["result"]["acquisition_id"] != oid
            assert spectrum.boot_id == result["boot_id"] == endpoint["boot_id"]
            assert spectrum.sequence == before["value"] + 1 and spectrum.spectrum_index == 1
            assert (spectrum.bandwidth, spectrum.channels, spectrum.integration_time) == (600, 128, 200)
            assert len(spectrum.values) == 128 and all(math.isfinite(v) and v >= 0 for v in spectrum.values)
            assert http("/data_clients?fresh=true")["value"] == 1

            oid = admit("acquire_continuous")
            spectrum = await asyncio.wait_for(subscription.receive(), 10)
            running = await until(lambda: http("/operations/" + oid),
                                   lambda op: op["status"] == "running" and op["cancellable"])
            assert spectrum.acquisition_id == running["acquisition"]["acquisition_id"]
            assert spectrum.boot_id == endpoint["boot_id"]
            blocked = http("/channels", "PUT", {"operation_id": str(uuid4()), "value": 256}, 409)
            assert blocked["error"]["code"] == "BUSY"
            cancelled = http("/operations/" + oid + "/cancel", "POST", expected=202)
            assert cancelled["operation_id"] == oid
            stopped = await outcome(oid, "cancelled")
            assert stopped["result"]["acquisition_id"] == spectrum.acquisition_id
            assert http("/operations/" + oid + "/cancel", "POST")["status"] == "cancelled"
        finally:
            subscription.close()
        await until(lambda: http("/data_clients?fresh=true"), lambda value: value["value"] == 0)

        reboot = await outcome(admit("reboot"), "succeeded")
        assert reboot["result"]["previous_boot_id"] == endpoint["boot_id"]
        assert reboot["result"]["boot_id"] != endpoint["boot_id"]
        assert http("/data_endpoint")["boot_id"] == reboot["result"]["boot_id"]
        assert http("/bandwidth?fresh=true")["value"] == 500
        assert http("/channels?fresh=true")["value"] == 1024
        assert http("/integration_time?fresh=true")["value"] == 1000
        assert http("/spectra_produced?fresh=true")["value"] == 0
        assert http("/description")["session_id"] == description["session_id"]
        assert http("/configuration")["health_publication_period_ms"] == 750

    asyncio.run(run())
    print("Installed backend Device HTTP, operation and independent SQDP probe passed")
''')


# Run this caller under the installed interpreter with -I, using the same
# installed framework as the directory and the opted-in Device.
DISCOVERY_PROBE = textwrap.dedent('''\
    from contextlib import closing
    from pathlib import Path
    import json
    import sys
    import sysconfig
    import time
    import synqaro.registry.client as discovery

    url, base, name = sys.argv[1:]
    assert Path(discovery.__file__).resolve().is_relative_to(Path(sysconfig.get_path("purelib")).resolve())
    with closing(discovery.RegistryClient(url, timeout_ms=800)) as client, closing(discovery.HttpTransport()) as direct:
        deadline = time.monotonic() + 12
        while not client.get(name).registered:
            assert time.monotonic() < deadline, "Installed Device did not register"
            time.sleep(.05)
        first = client.resolve(name).record
        live = first.registration
        assert live.base_url == base and first.groups == ("installed",)
        assert (first.category, first.hardware_model) == ("backend", "fictitious_backend")
        # Start after receipt and allow for the registry rounding down. A
        # matching live session beyond this bound requires refreshed ownership.
        after_first_lease = time.monotonic() + (live.expires_in_ms + 1) / 1000
        while time.monotonic() < after_first_lease:
            assert client.resolve(name).record.registration.session_id == live.session_id
            time.sleep(.1)
        resolution = client.resolve(name)
        current = resolution.record.registration
        assert (current.session_id, current.base_url) == (live.session_id, base)
        def get(path):
            status, body = direct.request("GET", current.base_url, path, None, timeout_ms=1500)
            assert status == 200, (path, status)
            return json.loads(body)
        assert resolution.is_valid(time.monotonic())
        assert get("/description") == dict(name=name, category="backend", hardware_model="fictitious_backend",
                session_id=live.session_id, device_version=live.device_version, api_version="1", openapi=live.openapi)
        assert "put" in get(live.openapi)["paths"]["/bandwidth"]
        assert get("/health")["hardware"]["connected"]
        assert resolution.is_valid(time.monotonic())
''')


def exercise_installed_device(launcher, python, inventory, instance, hardware_id, data_port,
                              *, env, work, checked):
    """Use an isolated HTTP port and a deliberately unavailable broker."""
    synqaro = Path(launcher).with_name("synqaro")
    device_config = Path(env["XDG_CONFIG_HOME"]) / DEVICE_CONFIG
    cli = [str(synqaro), "--config", str(inventory), "device"]
    with socket.socket() as broker, socket.socket() as http:
        broker.bind(("127.0.0.1", 0))  # Reserved but not listening; no user's broker.
        http.bind(("127.0.0.1", 0))
        port = http.getsockname()[1]
        checked([*cli, "init", DEVICE_NAME, "--target", instance, "--http-port", port],
                env=env, cwd=work)
        config = json.loads(device_config.read_text())
        config["nats_url"] = f"nats://127.0.0.1:{broker.getsockname()[1]}"
        device_config.write_text(json.dumps(config) + "\n")  # Intentional offline edit; revision rechecked on run.
        assert device_config.stat().st_mode & 0o777 == 0o600
        http.close()
        base = f"http://127.0.0.1:{port}"
        log = work / "device.log"
        with log.open("w") as output:
            process = subprocess.Popen([*cli, "run", DEVICE_NAME], env=env, cwd=work,
                                       stdout=output, stderr=output)
            try:
                opener = build_opener(ProxyHandler({}))
                deadline = time.monotonic() + 15
                while True:
                    assert process.poll() is None and time.monotonic() < deadline, log.read_text()
                    try:
                        with opener.open(base + "/description", timeout=.5) as response:
                            if response.status == 200:
                                break
                    except (URLError, TimeoutError):
                        pass
                    time.sleep(.05)
                checked([python, "-I", "-c", DEVICE_PROBE, base, DEVICE_NAME, hardware_id, data_port],
                        env=env, cwd=work, timeout=75)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                        raise
            assert process.returncode in (0, -signal.SIGTERM), log.read_text()
            assert "backend_device_stopped" in log.read_text()
        with socket.socket() as released:
            released.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            released.bind(("127.0.0.1", port))
            released.listen()
        # Reopen the standalone instance with the same private configuration.
        before = device_config.read_bytes()
        declared = work / "declared-devices.json"
        declared.write_text(json.dumps({"schema_version": 1, "devices": [
            {"name": DEVICE_NAME, "category": "backend", "hardware_model": "fictitious_backend",
             "groups": ["installed"]}]}))
        with installed_registry(synqaro, declared, work=work, env=env) as url:
            with foreground([*cli, "run", DEVICE_NAME, "--registry-url", url, "--advertise-url", base],
                            env=env, work=work, log_name="registered-device.log"):
                checked([python, "-I", "-c", DISCOVERY_PROBE, url, base, DEVICE_NAME],
                        env=env, cwd=work, timeout=20)
        assert device_config.read_bytes() == before
    assert json.loads(device_config.read_text())["health_publication_period_ms"] == 750
    return device_config
