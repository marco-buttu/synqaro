"""Opt-in installed-package smoke test for backend hardware and Device (#48, #49)."""

import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import time

import pytest

from backend_device_installation_probe import exercise_installed_device
from mount_device_installation_probe import exercise_installed_mount


REPO = Path(__file__).resolve().parents[3]
INSTANCE = "backend-install-test"
HOST = "127.0.0.1"
HARDWARE_ID = "installed-backend"


# Run this in the installed interpreter, with isolated imports and no source
# checkout or pytest fixtures. Use the actual client and public CLI only.
CLIENT_PROBE = textwrap.dedent('''\
    import asyncio
    import json
    import math
    from pathlib import Path
    import subprocess
    import sys
    import sysconfig

    import simquaro
    import synqaro_dummy
    from simquaro._ownership import default_root
    from synqaro.control_system import initialize_system
    from synqaro_dummy.hardware.fictitious_backend.client import BackendClient
    from synqaro_dummy.hardware.fictitious_backend.data_client import ReceivedSpectrum
    from synqaro_protocol.codec import NumericToken

    launcher, inventory, instance, hardware_id, control, data, runtime = sys.argv[1:]
    site = Path(sysconfig.get_path("purelib")).resolve()
    assert Path(simquaro.__file__).resolve().is_relative_to(site)
    assert Path(synqaro_dummy.__file__).resolve().is_relative_to(site)
    assert initialize_system() == "dummy"
    assert default_root() == Path(runtime)

    def fault(*arguments):
        result = subprocess.run([launcher, "--config", inventory, "--json", "fault",
                                 *arguments], capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, (result.stdout, result.stderr)
        reply = json.loads(result.stdout)
        assert reply["ok"], reply
        return reply["result"]

    async def run():
        async with asyncio.timeout(25):
            client = await BackendClient.connect("127.0.0.1", int(control),
                                                 expected_hardware_id=hardware_id)
            try:
                endpoint = await client.discover_data_endpoint()
                assert (endpoint.host, endpoint.port, endpoint.hardware_id) == (
                    "127.0.0.1", int(data), hardware_id)
                result = await client.request("set", {"name": "channels", "value": NumericToken("128")})
                assert result.verb == "ok", result
                result = await client.request("set", {"name": "integration_time",
                                                      "value": NumericToken("100"), "unit": "ms"})
                assert result.verb == "ok", result
                subscription = await client.subscribe(mode="earliest")
                async def single(expected):
                    accepted = await client.request("run", {"name": "acquire_single"})
                    assert accepted.verb == "accepted", accepted
                    spectrum = await subscription.receive()
                    assert isinstance(spectrum, ReceivedSpectrum), spectrum
                    assert (spectrum.boot_id, spectrum.sequence, spectrum.spectrum_index) == (
                        endpoint.boot_id, expected, 1)
                    assert spectrum.channels == len(spectrum.values) == 128
                    assert spectrum.bandwidth == 500 and spectrum.integration_time == 100
                    assert all(math.isfinite(value) and value >= 0 for value in spectrum.values)
                    assert subscription.next_sequence == expected + 1
                    while True:
                        status = await client.request("status", {"name": "acquire_single"})
                        assert status.verb == "ok", status
                        if status.fields["state"] == "succeeded":
                            assert status.fields["acquisition_id"] == spectrum.acquisition_id
                            return spectrum
                        assert status.fields["state"] == "running", status
                        await asyncio.sleep(.02)

                first = await single(1)
                rule = fault("schedule", instance, "sqdp_partial_frame", "--when",
                             "sqdp_data_ready", "--times", "1")["rule_id"]
                second = await single(2)
                assert second.acquisition_id != first.acquisition_id
                snapshot = fault("status", instance)
                assert not snapshot["rules"], snapshot
                assert snapshot["last_event"]["event"] == "sqdp_data_ready", snapshot
                assert snapshot["last_event"]["rule_ids"] == [rule], snapshot
                assert snapshot["last_event"]["target"] == "spectrum", snapshot
                general = await client.request("status")
                assert general.verb == "ok" and general.fields["activity"] == "idle", general
                assert general.fields["boot_id"] == endpoint.boot_id
                assert client.ready and not subscription.initial_outcome_uncertain
            finally:
                await client.close()
            assert subscription.closed and client.closed

    asyncio.run(run())
    print("Installed backend acquisition and SQDP recovery passed")
''')


def checked(args, *, env, cwd, timeout=30):
    """Bound commands, including pip descendants, without touching other processes."""
    with subprocess.Popen([str(arg) for arg in args], env=env, cwd=cwd,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, start_new_session=True) as process:
        try:
            output, _ = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            output, _ = process.communicate(timeout=10)
            pytest.fail(f"Command timed out: {args!r}\n{output}")
        assert process.returncode == 0, f"Command failed ({process.returncode}): {args!r}\n{output}"
        return output


def assert_bindable(port):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((HOST, port))
        listener.listen()


def exercise_installed_backend(launcher, python, *, env, work):
    """Use an explicit private inventory; do not replace package defaults."""
    with socket.socket() as control, socket.socket() as data:
        control.bind((HOST, 0))
        data.bind((HOST, 0))
        control_port, data_port = control.getsockname()[1], data.getsockname()[1]
    inventory = work / "backend.json"
    record = {"name": INSTANCE, "model": "fictitious_backend", "kind": "simulator",
              "host": HOST, "port": control_port,
              "backend": {"hardware_id": HARDWARE_ID, "data_port": data_port}}
    inventory.write_text(json.dumps({"version": 1, "instances": [record]}) + "\n")
    inventory.chmod(0o600)
    original = inventory.read_bytes()
    runtime = Path(env["XDG_RUNTIME_DIR"]) / "simquaro"
    # Refuse to start anything if the runtime root falls back to a shared path.
    actual = checked([python, "-I", "-c",
                      "from simquaro._ownership import default_root; print(default_root())"],
                     env=env, cwd=work).strip()
    assert Path(actual) == runtime
    cli = [str(launcher), "--config", str(inventory), "--json"]
    config = json.loads(checked([*cli, "config", "validate"], env=env, cwd=work))
    assert config["ok"], config
    listed = json.loads(checked([*cli, "list"], env=env, cwd=work))["result"]["instances"]
    assert len(listed) == 1 and listed[0]["model"] == "fictitious_backend", listed
    assert listed[0]["backend"]["data_port"] == data_port
    catalog = json.loads(checked([*cli, "fault", "list", INSTANCE], env=env,
                                 cwd=work))["result"]["catalog"]
    assert any(item["name"] == "sqdp_partial_frame" for item in catalog)
    log = work / "worker.log"
    with log.open("w") as output:
        process = subprocess.Popen([*cli, "start", INSTANCE], env=env, cwd=work,
                                   stdout=output, stderr=output, start_new_session=True)
        try:
            deadline = time.monotonic() + 15
            while True:
                lines = log.read_text().splitlines()
                ready = False
                for line in lines:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if event.get("event") == "start":
                        assert event["ok"], lines
                        ready = True
                        break
                if ready:
                    break
                assert process.poll() is None and time.monotonic() < deadline, lines
                time.sleep(.05)
            status = json.loads(checked([*cli, "status", INSTANCE], env=env, cwd=work))
            assert status["result"]["outcome"] == "running", status
            checked([python, "-I", "-c", CLIENT_PROBE, launcher, inventory, INSTANCE,
                     HARDWARE_ID, control_port, data_port, runtime], env=env, cwd=work,
                    timeout=35)
            device_config = exercise_installed_device(launcher, python, inventory, INSTANCE,
                HARDWARE_ID, data_port, env=env, work=work, checked=checked)
            stopped = json.loads(checked([*cli, "stop", INSTANCE], env=env, cwd=work))
            assert stopped["ok"], stopped
            assert process.wait(timeout=10) == 0, log.read_text()
        finally:
            if process.poll() is None:
                # The foreground supervisor owns its worker; ask it to clean up.
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    try:
                        checked([*cli, "stop", INSTANCE], env=env, cwd=work, timeout=15)
                    finally:
                        process.kill()
                        process.wait(timeout=5)
            # Check the public stop operation even if the supervisor exited early.
            status = json.loads(checked([*cli, "status", INSTANCE], env=env, cwd=work))
            if not status["ok"] or status["result"]["outcome"] != "stopped":
                checked([*cli, "stop", INSTANCE], env=env, cwd=work, timeout=15)
    assert_bindable(control_port)
    assert_bindable(data_port)
    assert not (runtime / f"{INSTANCE}.sock").exists()
    assert not (runtime / f"{INSTANCE}.json").exists()
    assert inventory.read_bytes() == original
    return device_config


@pytest.mark.skipif(sys.platform != "linux", reason="Linux shell installer and worker")
@pytest.mark.skipif(os.environ.get("SYNQARO_REAL_INSTALL_TEST") != "1",
                    reason="enable explicitly for real pip/venv installation")
def test_installed_backend_end_to_end():
    # A short path is required for Unix control sockets. All installation,
    # configuration and runtime paths belong to this temporary home.
    with tempfile.TemporaryDirectory(prefix="sq-install-", dir="/tmp") as directory:
        root = Path(directory)
        home, work, runtime, source = (root / name for name in ("home", "work", "run", "source"))
        for path in (home, work, runtime, source):
            path.mkdir(mode=0o700)
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "SYNQARO_SYSTEM_FILE", "VIRTUAL_ENV"):
            env.pop(key, None)
        env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
                   XDG_DATA_HOME=str(home / ".local/share"), XDG_RUNTIME_DIR=str(runtime),
                   XDG_CACHE_HOME=str(home / ".cache"), PIP_CACHE_DIR=str(home / ".cache/pip"),
                   PIP_CONFIG_FILE=os.devnull, PYTHONNOUSERSITE="1")
        for name in ("install.sh", "uninstall.sh", "pyproject.toml"):
            shutil.copy2(REPO / name, source)
        ignore = shutil.ignore_patterns("__pycache__", "*.egg-info", "build", "dist")
        shutil.copytree(REPO / "src", source / "src", ignore=ignore)
        dummy = source / "systems/dummy"
        dummy.mkdir(parents=True)
        shutil.copy2(REPO / "systems/dummy/pyproject.toml", dummy)
        shutil.copytree(REPO / "systems/dummy/src", dummy / "src", ignore=ignore)
        launcher = home / ".local/bin/simquaro"
        synqaro = home / ".local/bin/synqaro"
        prefix = home / ".local/share/synqaro"
        checked(["bash", source / "install.sh", "--python", sys.executable],
                env=env, cwd=work, timeout=240)
        checked([synqaro, "install", dummy], env=env, cwd=work, timeout=240)
        python = prefix / "current/bin/python"
        checked([python, "-I", "-m", "pip", "check"], env=env, cwd=work)
        assert json.loads((prefix / "current/synqaro-system.json").read_text())["name"] == "dummy"
        default_inventory = home / ".config/simquaro/instances.json"
        saved_defaults = default_inventory.read_bytes()
        # Preserve the uninstaller outside the copied checkout. The installed
        # launchers and modules must no longer need either package's source tree.
        shutil.copy2(source / "uninstall.sh", work)
        shutil.rmtree(source)
        help_text = checked([synqaro, "device", "run", "--help"], env=env, cwd=work)
        for option in ("--device-config", "--registry-url", "--advertise-url"):
            assert option in help_text
        device_config = exercise_installed_backend(launcher, python, env=env, work=work)
        saved_device = device_config.read_bytes()
        mount_config = exercise_installed_mount(launcher, python, env=env, work=work, checked=checked)
        saved_mount = mount_config.read_bytes()
        checked(["bash", work / "uninstall.sh"], env=env, cwd=work, timeout=30)
        assert not prefix.exists() and not launcher.is_symlink() and not synqaro.is_symlink()
        assert default_inventory.read_bytes() == saved_defaults
        assert device_config.read_bytes() == saved_device
        assert mount_config.read_bytes() == saved_mount
