"""Verify isolated foreground registry startup and CLI validation."""

import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import pytest

from synqaro.cli import main
from synqaro.registry import cli as registry_cli


ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def inventory(tmp_path):
    path = tmp_path / "declared.json"
    path.write_text(json.dumps({"schema_version": 1, "devices": [
        {"name": "servo-1", "category": "servo", "hardware_model": "custom",
         "groups": ["axes"]}]}))
    return path


def environment(tmp_path):
    broken = tmp_path / "invalid-system.json"
    broken.write_text("not a valid system association")
    return {**os.environ, "PYTHONPATH": str(ROOT / "src"), "HOME": str(tmp_path),
            "XDG_CONFIG_HOME": str(tmp_path / "config"), "SYNQARO_SYSTEM_FILE": str(broken)}


def cli_without_optional_packages(tmp_path, *args):
    return subprocess.run([sys.executable, "-S", "-m", "synqaro", *args],
                          env=environment(tmp_path), cwd=tmp_path, capture_output=True,
                          text=True, timeout=10)


def test_registry_help_without_optional_packages(tmp_path):
    for args in (("registry", "--help"), ("registry", "run", "--help")):
        result = cli_without_optional_packages(tmp_path, *args)
        assert result.returncode == 0, result.stderr
        assert "registry" in result.stdout
    help_text = cli_without_optional_packages(tmp_path, "registry", "run", "--help").stdout
    for option in ("--inventory", "--host", "--port", "--heartbeat-ms", "--lease-ms",
                   "--request-timeout-ms", "--retry-max-ms"):
        assert option in help_text


def test_missing_web_extra_has_actionable_error(tmp_path, inventory):
    result = cli_without_optional_packages(tmp_path, "--json", "registry", "run",
                                           "--inventory", str(inventory))
    assert result.returncode == 1, result.stderr
    error = json.loads(result.stdout)["error"]
    assert error["code"] == "WEB_EXTRA_REQUIRED"
    assert "web" in error["message"].lower()
    assert "install.sh" in str(error["actions"])


@pytest.mark.parametrize("flags", [
    ["--port", "0"], ["--port", "65536"], ["--host", ""], ["--host", "http://host"],
    ["--heartbeat-ms", "16000"], ["--lease-ms", "0"], ["--request-timeout-ms", "5000"],
    ["--retry-max-ms", "1"], ["--lease-ms", "300001"],
])
def test_invalid_options_are_rejected_before_startup(flags, inventory, monkeypatch, capsys):
    def forbidden(*args, **kwargs):
        pytest.fail("Invalid registry configuration must not start a server")

    monkeypatch.setattr(registry_cli, "launch_registry", forbidden)
    assert main(["--json", "registry", "run", "--inventory", str(inventory), *flags]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is False
    assert result["error"]["code"] in ("INVALID_USAGE", "INVALID_REQUEST")


def test_invalid_inventory_is_rejected_before_loading_web(tmp_path, inventory):
    for path in (tmp_path / "missing.json", inventory):
        if path == inventory:
            path.write_text("invalid JSON secret-value")
        result = cli_without_optional_packages(tmp_path, "--json", "registry", "run",
                                               "--inventory", str(path))
        assert result.returncode == 1
        assert json.loads(result.stdout)["error"]["code"] == "INVALID_REQUEST"
        assert "secret-value" not in result.stdout + result.stderr
    result = cli_without_optional_packages(tmp_path, "--json", "registry", "run")
    assert result.returncode == 2


def test_shared_simulator_inventory_option_is_not_registry_inventory(tmp_path, inventory):
    result = cli_without_optional_packages(tmp_path, "--json", "--config", str(inventory),
                                           "registry", "run", "--inventory", str(inventory))
    assert result.returncode == 2
    assert json.loads(result.stdout)["error"]["code"] == "INVALID_USAGE"


def test_valid_launch_uses_one_worker_no_reload_and_no_proxy_headers(inventory, monkeypatch):
    import uvicorn
    from fastapi.testclient import TestClient

    seen = []

    def run(app, **options):
        seen.append(options)
        with TestClient(app) as http:
            assert http.get("/devices/servo-1").json()["registered"] is False
            record = http.post("/registrations", json={
                "name": "servo-1", "category": "servo", "hardware_model": "custom",
                "device_version": "1", "api_version": "1",
                "session_id": "811a8295-ad76-40e5-9d66-553867304ec0",
                "base_url": "http://device:8091", "openapi": "/openapi.json",
            })
            assert record.status_code == 200
            assert record.json()["heartbeat_interval_ms"] == 250
            assert record.json()["lease_duration_ms"] == 1000
            assert record.json()["request_timeout_ms"] == 100
            assert record.json()["retry_max_ms"] == 250

    monkeypatch.setattr(uvicorn, "run", run)
    assert main(["registry", "run", "--inventory", str(inventory),
                 "--heartbeat-ms", "250", "--lease-ms", "1000",
                 "--request-timeout-ms", "100", "--retry-max-ms", "250"]) == 0
    assert len(seen) == 1
    assert {k: seen[0][k] for k in ("host", "port", "workers", "reload", "proxy_headers", "access_log")} == {
        "host": "127.0.0.1", "port": 8090, "workers": 1, "reload": False,
        "proxy_headers": False, "access_log": False}


def test_foreground_cli_serves_real_http_without_system_association(tmp_path, inventory):
    before = inventory.read_bytes()
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-m", "synqaro", "registry", "run", "--inventory", str(inventory),
         "--host", "127.0.0.1", "--port", str(port)],
        env=environment(tmp_path), cwd=tmp_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 10
        result = None
        while time.monotonic() < deadline and process.poll() is None:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
            try:
                connection.request("GET", "/devices")
                response = connection.getresponse()
                result = (response.status, json.loads(response.read()))
                break
            except (OSError, http.client.HTTPException):
                time.sleep(0.05)
            finally:
                connection.close()
        assert result == (200, {"schema_version": 1, "devices": [
            {"name": "servo-1", "category": "servo", "hardware_model": "custom",
             "groups": ["axes"], "registered": False, "registration": None}]})
        assert inventory.read_bytes() == before
        assert not (tmp_path / "config").exists()
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate(timeout=10)
            pytest.fail(f"Registry did not stop promptly: {stdout}\n{stderr}")
