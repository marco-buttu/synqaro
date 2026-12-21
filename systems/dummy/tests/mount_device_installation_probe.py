"""Package-only mount provisioning, operation and cleanup in the installed test home."""

import json
from pathlib import Path
import socket
import textwrap
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from tests.installed_registry import foreground


INSTANCE = "mount-install-test"
DEVICE = "antenna-install-test"
HARDWARE_ID = "installed-mount"
HOST = "127.0.0.1"

# The interpreter is the new installed venv, not the checkout or the test
# interpreter; the source directories have already been removed.
PROBE = textwrap.dedent('''\
    import json
    from pathlib import Path
    import sys
    import sysconfig
    import time
    from urllib.request import ProxyHandler, Request, build_opener
    from uuid import UUID, uuid4

    import simquaro
    import synqaro
    import synqaro_dummy
    from synqaro_dummy.devices.mount import api
    from synqaro_dummy.hardware.fictitious_mount import client

    base, name = sys.argv[1:]
    site = Path(sysconfig.get_path("purelib")).resolve()
    for module in (simquaro, synqaro, synqaro_dummy, api, client):
        assert Path(module.__file__).resolve().is_relative_to(site), module.__file__
    opener = build_opener(ProxyHandler({}))

    def http(path, method="GET", body=None, expected=200):
        request = Request(base + path, method=method,
                          data=None if body is None else json.dumps(body).encode(),
                          headers={"Content-Type": "application/json"})
        with opener.open(request, timeout=3) as response:
            result = json.load(response)
            assert response.status == expected, (path, result)
            UUID(response.headers["X-Correlation-ID"])
            return result

    def until(read, predicate):
        deadline = time.monotonic() + 15
        while True:
            observation = read()
            if predicate(observation):
                return observation
            assert time.monotonic() < deadline, observation
            time.sleep(.05)

    description = http("/description")
    assert (description["name"], description["category"], description["hardware_model"]) == (
        name, "mount", "fictitious_mount")
    UUID(description["session_id"])
    assert description["openapi"] == "/openapi.json"
    schema = http(description["openapi"])
    for path, methods in {
        "/description": ("get",), "/health": ("get",), "/state": ("get",),
        "/position": ("get",), "/configuration": ("get", "patch"), "/move": ("post",),
        "/stop_move": ("post",), "/reboot": ("post",),
        "/operations/{operation_id}": ("get",), "/operations/{operation_id}/cancel": ("post",),
    }.items():
        assert set(methods) <= schema["paths"][path].keys()
    health = until(lambda: http("/health"), lambda h: h["device"]["ready"])
    assert health["hardware"] == {"connected": True, "health": "healthy"}
    assert health["nats"]["status"] == "disconnected"
    policy = http("/configuration")
    assert policy["configuration_revision"] == 2 and "nats_url" not in policy
    position = http("/position?fresh=true")
    assert position["quality"] == "valid" and position["value"] == {"azimuth": 0, "elevation": 45}
    assert position["received_at"] and position["acquired_at"]
    state = http("/state")
    assert state["status"]["general"]["value"]["activity"] == "idle"
    boot = state["status"]["general"]["value"]["boot_id"]
    oid = str(uuid4())
    admitted = http("/move", "POST", {"operation_id": oid, "azimuth": 1, "elevation": 45}, 202)
    assert admitted["operation_id"] == oid and admitted["status"] == "accepted"
    operation = until(lambda: http("/operations/" + oid),
                      lambda op: op["status"] not in ("accepted", "running", "cancelling"))
    assert operation["status"] == "succeeded" and operation["cessation_verified"]
    assert operation["boot_id"] == boot
    final = http("/position?fresh=true")
    assert final["quality"] == "valid" and final["value"] == {"azimuth": 1, "elevation": 45}
    assert final["received_at"] != position["received_at"]
    assert http("/description") == description
    print("Installed mount Device HTTP and simulator operation passed")
''')


def free_port(port):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((HOST, port))
        listener.listen()


def exercise_installed_mount(launcher, python, *, env, work, checked):
    launcher = Path(launcher)
    synqaro = launcher.with_name("synqaro")
    inventory = work / "mount.json"
    runtime = Path(env["XDG_RUNTIME_DIR"]) / "simquaro"
    actual = checked([python, "-I", "-c", "from simquaro._ownership import default_root; print(default_root())"],
                     env=env, cwd=work).strip()
    assert Path(actual) == runtime
    with socket.socket() as control, socket.socket() as http, socket.socket() as broker:
        for sock in (control, http, broker):
            sock.bind((HOST, 0))
        control_port, http_port, broker_port = [sock.getsockname()[1] for sock in (control, http, broker)]
        inventory.write_text(json.dumps({"version": 1, "instances": [{
            "name": INSTANCE, "model": "fictitious_mount", "kind": "simulator",
            "host": HOST, "port": control_port, "mount": {"hardware_id": HARDWARE_ID},
        }]}) + "\n")
        inventory.chmod(0o600)
        original = inventory.read_bytes()
        sim = [str(launcher), "--config", str(inventory), "--json"]
        device_cli = [str(synqaro), "--config", str(inventory), "device"]
        assert json.loads(checked([*sim, "config", "validate"], env=env, cwd=work))["ok"]
        device_config = Path(env["XDG_CONFIG_HOME"]) / "synqaro/devices" / f"{DEVICE}.json"
        checked([*device_cli, "init", DEVICE, "--target", INSTANCE, "--http-port", http_port],
                env=env, cwd=work)
        config = json.loads(device_config.read_text())
        assert (config["target"], config["hardware_model"], config["name"]) == (INSTANCE, "fictitious_mount", DEVICE)
        config["nats_url"] = f"nats://{HOST}:{broker_port}"
        device_config.write_text(json.dumps(config) + "\n")
        assert device_config.stat().st_mode & 0o777 == 0o600
        assert config["configuration_revision"] == 1
        control.close()
        http.close()
        base = f"http://{HOST}:{http_port}"
        try:
            with foreground([*sim, "start", INSTANCE], env=env, work=work,
                            log_name="mount-simulator.log") as simulator:
                deadline = time.monotonic() + 15
                while True:
                    assert simulator.poll() is None and time.monotonic() < deadline, (work / "mount-simulator.log").read_text()
                    for line in (work / "mount-simulator.log").read_text().splitlines():
                        try:
                            event = json.loads(line)
                        except ValueError:
                            continue
                        if event.get("event") == "start":
                            assert event["ok"], event
                            break
                    else:
                        time.sleep(.05)
                        continue
                    break
                with foreground([*device_cli, "run", DEVICE], env=env, work=work,
                                log_name="mount-device.log") as process:
                    opener = build_opener(ProxyHandler({}))
                    deadline = time.monotonic() + 15
                    while True:
                        assert process.poll() is None and time.monotonic() < deadline, (work / "mount-device.log").read_text()
                        try:
                            with opener.open(base + "/description", timeout=.5) as response:
                                if response.status == 200:
                                    break
                        except (URLError, TimeoutError):
                            pass
                        time.sleep(.05)
                    # The deliberate offline URL edit is reconciled exactly
                    # once on startup. Preserve the normalized configuration,
                    # not the pre-start file with its stale hash.
                    normalized = json.loads(device_config.read_text())
                    assert normalized["configuration_revision"] == 2
                    assert normalized["configuration_hash"] != config["configuration_hash"]
                    for key in config.keys() - {"configuration_revision", "configuration_hash"}:
                        assert normalized[key] == config[key], key
                    saved = device_config.read_bytes()
                    checked([python, "-I", "-c", PROBE, base, DEVICE], env=env, cwd=work, timeout=35)
                assert "mount_device_stopped" in (work / "mount-device.log").read_text()
                free_port(http_port)
                assert json.loads(checked([*sim, "status", INSTANCE], env=env, cwd=work))["result"]["outcome"] == "running"
                assert simulator.poll() is None
                assert json.loads(checked([*sim, "stop", INSTANCE], env=env, cwd=work))["ok"]
                assert simulator.wait(timeout=10) == 0
        finally:
            # Verify/stop only the private inventory's simulator if the
            # foreground supervisor exited early or a probe assertion failed.
            state = json.loads(checked([*sim, "status", INSTANCE], env=env, cwd=work))
            if state["ok"] and state["result"]["outcome"] != "stopped":
                checked([*sim, "stop", INSTANCE], env=env, cwd=work)
        free_port(control_port)
        assert not (runtime / f"{INSTANCE}.sock").exists()
        assert not (runtime / f"{INSTANCE}.json").exists()
        assert inventory.read_bytes() == original
        assert device_config.read_bytes() == saved
        return device_config
