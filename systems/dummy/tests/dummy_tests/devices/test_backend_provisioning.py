"""Backend-specific configuration and real Dummy Device CLI lifecycle checks."""

import json
import logging
import signal
import socket
import subprocess
import sys
import time
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient

from simquaro.config import InstanceConfig
from simquaro.configuration import ConfigStore, InventoryEntry
from synqaro_dummy.devices.backend.api import create_app
from synqaro_dummy.devices.backend.config import ConfigurationPatch, ConfigurationStore, RevisionConflict, Settings
from synqaro_dummy.devices.backend.state import BackendState
from synqaro_dummy.devices.receiver.config import ConfigurationStore as ReceiverStore
from synqaro_dummy.devices.receiver.config import Settings as ReceiverSettings
from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig


def backend_entry(control_port=9002, data_port=9003, *, kind="simulator"):
    return InventoryEntry(InstanceConfig("backend-a", "fictitious_backend", "127.0.0.1", control_port,
        BackendConfig(data_port=data_port)), kind)


def store_for(tmp_path):
    return ConfigurationStore(tmp_path / "spectrometer-a.json", "spectrometer-a")


def settings(**overrides):
    return Settings(**{"name": "spectrometer-a", "target": "backend-a", "hardware_model": "fictitious_backend",
                       **overrides})


def inventory_for(tmp_path, entry):
    store = ConfigStore(tmp_path / "inventory.json")
    snapshot = store.initialize()
    return store.save({**snapshot.entries, "backend-a": entry}, expected_revision=snapshot.revision).path


def cli(inventory, *args):
    return [sys.executable, "-m", "synqaro", "--config", str(inventory), "device", *map(str, args)]


def invoke(inventory, *args):
    return subprocess.run(cli(inventory, *args), capture_output=True, text=True, timeout=10)


def test_defaults_and_public_configuration(tmp_path):
    store = store_for(tmp_path)
    with store.locked():
        store.initialize(settings(nats_url="nats://private-secret@127.0.0.1:4222"))
        public = store.public().model_dump()
        normal = {"acquisition_period_ms": 1000, "publication_period_ms": 1000,
                  "cache_ttl_ms": 500, "stale_after_ms": 3000}
        assert public == {"configuration_revision": 1, "settings": normal, "diagnostics": normal,
                          "status": {"acquisition_period_ms": 500, "publication_period_ms": 500,
                                     "cache_ttl_ms": 250, "stale_after_ms": 1500},
                          "health_publication_period_ms": 1000, "operation_monitor_period_ms": 500,
                          "operation_retention_seconds": 86400, "operation_retention_count": 1000,
                          "log_level": "INFO"}
        record = json.loads(store.path.read_text())
        assert record["hardware_model"] == "fictitious_backend"
        assert len(record["configuration_hash"]) == 64
        assert not {"bandwidth", "channels", "integration_time"} & record.keys()
        assert "private-secret" not in store.public().model_dump_json()
        assert store.path.stat().st_mode & 0o777 == 0o600
        with pytest.raises(FileExistsError):
            store.initialize(settings())
        with pytest.raises(ValueError, match="already in use"):
            with store_for(tmp_path).locked():
                pass


def test_revision_hash_and_manual_edit(tmp_path):
    store = store_for(tmp_path)
    with store.locked():
        store.initialize(settings())
        assert store.patch(ConfigurationPatch(configuration_revision=1)).configuration_revision == 1
        patch = ConfigurationPatch.model_validate({"configuration_revision": 1,
            "status": {"cache_ttl_ms": 0}, "operation_monitor_period_ms": 200,
            "operation_retention_seconds": 600, "operation_retention_count": 25, "log_level": "WARNING"})
        result = store.patch(patch)
        assert result.configuration_revision == 2
        assert result.status.cache_ttl_ms == 0 and result.status.acquisition_period_ms == 500
        assert result.settings.cache_ttl_ms == 500
        assert result.operation_monitor_period_ms == 200
        assert result.operation_retention_seconds == 600 and result.operation_retention_count == 25
        assert result.log_level == "WARNING"
        with pytest.raises(RevisionConflict):
            store.patch(patch)
    data = json.loads(store.path.read_text())
    store.path.write_text(json.dumps(data))
    with store.locked():
        store.load()
        assert store.revision == 2
    data["diagnostics"]["publication_period_ms"] = 5000
    store.path.write_text(json.dumps(data))
    with store.locked():
        store.load()
        assert store.revision == 3 and store.settings.diagnostics.publication_period_ms == 5000
    data = json.loads(store.path.read_text())
    del data["configuration_hash"]
    store.path.write_text(json.dumps(data))
    with store.locked(), pytest.raises(ValueError, match="metadata"):
        store.load()


def test_save_failure_keeps_previous_configuration(tmp_path, monkeypatch):
    store = store_for(tmp_path)
    with store.locked():
        store.initialize(settings())
        original = store.path.read_bytes()
        def fail(*args):
            raise OSError("simulated pre-commit failure")
        monkeypatch.setattr("synqaro_dummy.devices.backend.config.os.replace", fail)
        patch = ConfigurationPatch.model_validate({"configuration_revision": 1, "status": {"cache_ttl_ms": 0}})
        with pytest.raises(OSError):
            store.patch(patch)
        assert store.revision == 1 and store.settings.status.cache_ttl_ms == 250
        assert store.path.read_bytes() == original
        assert not list(tmp_path.glob(".device-*"))


@pytest.mark.parametrize("body", [
    {"settings": {"cache_ttl_ms": True}},
    {"status": {"acquisition_period_ms": 0}},
    {"diagnostics": {"stale_after_ms": None}},
    {"status": None},
    {"operation_monitor_period_ms": -1},
    {"operation_retention_seconds": 0},
    {"operation_retention_count": True},
    {"log_level": "TRACE"},
    {"log_level": None},
    {"http_port": 9000},
    {"nats_url": "private-secret"},
    {"target": "other"},
    {"hardware_model": "fictitious_receiver"},
    {"bandwidth": 100},
])
def test_patch_rejects_invalid_or_restart_only_policy(body):
    with pytest.raises(ValueError):
        ConfigurationPatch.model_validate({"configuration_revision": 1, **body})


def test_http_configuration_and_not_ready_lifecycle(tmp_path):
    store = store_for(tmp_path)
    original_level = logging.getLogger().level
    try:
        with store.locked(), socket.socket() as control, socket.socket() as data, socket.socket() as broker:
            control.bind(("127.0.0.1", 0))
            data.bind(("127.0.0.1", 0))
            broker.bind(("127.0.0.1", 0))
            store.initialize(settings(nats_url=f"nats://127.0.0.1:{broker.getsockname()[1]}"))
            device = BackendState(store, backend_entry(control.getsockname()[1], data.getsockname()[1]))
            with TestClient(create_app(device)) as http:
                description = http.get("/description").json()
                assert description["category"] == "backend" and description["hardware_model"] == "fictitious_backend"
                UUID(description["session_id"])
                health = http.get("/health").json()
                assert health == {"device": {"health": "degraded", "ready": False},
                                  "hardware": {"connected": False, "health": "unknown"},
                                  "nats": {"status": "disconnected"}}
                response = http.patch("/configuration", json={"configuration_revision": 1, "log_level": "ERROR"})
                assert response.status_code == 200 and response.json()["configuration_revision"] == 2
                assert logging.getLogger().level == logging.ERROR
                response = http.patch("/configuration", json={"configuration_revision": 1})
                assert response.status_code == 409 and response.json()["error"]["code"] == "CONFIGURATION_REVISION_MISMATCH"
                assert response.headers["X-Correlation-ID"] == response.json()["error"]["correlation_id"]
                response = http.patch("/configuration", json={"configuration_revision": 2, "nats_url": "private-secret"})
                assert response.status_code == 422 and "private-secret" not in response.text
                assert http.get("/configuration").json()["configuration_revision"] == 2
                assert http.get("/openapi.json").status_code == 200
            assert device._closing
    finally:
        logging.getLogger().setLevel(original_level)


def test_cli_dispatch_and_reject_cross_model_files(tmp_path):
    inventory = inventory_for(tmp_path, backend_entry())
    backend = store_for(tmp_path)
    receiver = ReceiverStore(tmp_path / "receiver.json", "receiver")
    response = invoke(inventory, "init", backend.name, "--target", "backend-a", "--device-config", backend.path)
    assert response.returncode == 0, response.stderr
    response = invoke(inventory, "init", receiver.name, "--target", "receiver-a", "--device-config", receiver.path)
    assert response.returncode == 0, response.stderr
    assert json.loads(backend.path.read_text())["hardware_model"] == "fictitious_backend"
    with receiver.locked():
        assert receiver.load() == ReceiverSettings(name="receiver", target="receiver-a")
        assert receiver.revision == 1
    before = backend.path.read_bytes()
    assert invoke(inventory, "init", backend.name, "--target", "backend-a", "--device-config", backend.path).returncode != 0
    assert backend.path.read_bytes() == before
    # Cross-model retargeting must fail before revision/hash rewriting.
    for store, wrong_target in ((backend, "receiver-a"), (receiver, "backend-a")):
        record = json.loads(store.path.read_text())
        record["target"] = wrong_target
        store.path.write_text(json.dumps(record))
        edited = store.path.read_bytes()
        response = invoke(inventory, "run", store.name, "--device-config", store.path)
        assert response.returncode != 0
        assert store.path.read_bytes() == edited


def test_target_revalidation_before_save(tmp_path):
    store = store_for(tmp_path)
    with store.locked():
        store.initialize(settings())
    data = json.loads(store.path.read_text())
    data["target"] = "another-backend"
    store.path.write_text(json.dumps(data))
    before = store.path.read_bytes()
    with store.locked(), pytest.raises(ValueError, match="target changed"):
        store.load(expected_target="backend-a")
    assert store.path.read_bytes() == before


def test_cli_rejects_physical_and_missing_targets(tmp_path):
    inventory = inventory_for(tmp_path, backend_entry(kind="hardware"))
    store = store_for(tmp_path)
    for target in ("backend-a", "missing"):
        result = invoke(inventory, "init", store.name, "--target", target, "--device-config", store.path)
        assert result.returncode != 0
        assert not store.path.exists()
    with store.locked():
        store.initialize(settings())
    result = invoke(inventory, "run", store.name, "--device-config", store.path)
    assert result.returncode != 0
    with pytest.raises(ValueError, match="simulator"):
        BackendState(store, backend_entry(kind="hardware"))


def test_backend_foreground_process_restarts_with_new_session(tmp_path):
    # Reserve unavailable control and broker ports without accepting connections.
    # The Device must never open a scientific data connection.
    with socket.socket() as control, socket.socket() as data, socket.socket() as broker:
        for sock in (control, data, broker):
            sock.bind(("127.0.0.1", 0))
        data.listen()
        data.setblocking(False)
        inventory = inventory_for(tmp_path, backend_entry(control.getsockname()[1], data.getsockname()[1]))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        store = store_for(tmp_path)
        with store.locked():
            store.initialize(settings(http_port=port, nats_url=f"nats://127.0.0.1:{broker.getsockname()[1]}"))
        sessions = []
        for stop_signal in (signal.SIGTERM, signal.SIGINT):
            process = subprocess.Popen(cli(inventory, "run", store.name, "--device-config", store.path),
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=.5, trust_env=False) as http:
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline and process.poll() is None:
                        try:
                            response = http.get("/description")
                            if response.status_code == 200:
                                break
                        except httpx.HTTPError:
                            pass
                        time.sleep(.05)
                    else:
                        raise AssertionError("Backend Device API did not start")
                    description = response.json()
                    assert description["name"] == store.name and description["category"] == "backend"
                    sessions.append(UUID(description["session_id"]))
                    assert http.get("/health").json()["device"]["ready"] is False
                    with pytest.raises(ValueError, match="already in use"):
                        with store_for(tmp_path).locked():
                            pass
                process.send_signal(stop_signal)
                stdout, stderr = process.communicate(timeout=10)
                assert process.returncode in (0, -stop_signal), (stdout, stderr)
                logs = [json.loads(line) for line in stdout.splitlines()]
                assert any(log["message"] == "backend_device_started" for log in logs)
                assert any(log["message"] == "backend_device_stopped" for log in logs)
                with store.locked():
                    store.load()
                    assert store.revision == 1
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
        assert sessions[0] != sessions[1]
        with pytest.raises(BlockingIOError):
            data.accept()
