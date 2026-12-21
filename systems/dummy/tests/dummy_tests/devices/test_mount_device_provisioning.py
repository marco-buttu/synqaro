"""Mount instance policy, HTTP configuration and concrete CLI dispatch."""

import asyncio
import json
import logging
import subprocess
import sys

import pytest

from simquaro.configuration import ConfigStore
from synqaro_dummy.devices.mount.config import ConfigurationPatch, RevisionConflict
from synqaro_dummy.devices.mount.state import MountState

from .mount_test_support import NAME, TARGET, entry, mount_hardware, running_device, settings, store_for
from .publication_test_support import until


def test_mount_policy_defaults_and_atomic_patch(tmp_path):
    store = store_for(tmp_path)
    with store.locked():
        store.initialize(settings(nats_url="nats://test-private@localhost:4222"))
        public = store.public().model_dump()
        assert public == {
            "configuration_revision": 1,
            "position": dict(acquisition_period_ms=50, publication_period_ms=50,
                             cache_ttl_ms=50, stale_after_ms=250),
            "status": dict(acquisition_period_ms=500, publication_period_ms=500,
                           cache_ttl_ms=250, stale_after_ms=1500),
            "health_publication_period_ms": 1000, "operation_monitor_period_ms": 500,
            "operation_retention_seconds": 86400, "operation_retention_count": 1000,
            "log_level": "INFO",
        }
        assert store.path.stat().st_mode & 0o777 == 0o600
        assert "test-private" not in store.public().model_dump_json()
        assert len(json.loads(store.path.read_text())["configuration_hash"]) == 64
        with pytest.raises(ValueError, match="already in use"):
            with store_for(tmp_path).locked():
                pass
        original = store.path.read_bytes()
        assert store.patch(ConfigurationPatch(configuration_revision=1)).model_dump() == public
        assert store.path.read_bytes() == original
        result = store.patch(ConfigurationPatch.model_validate({
            "configuration_revision": 1, "position": {"cache_ttl_ms": 0},
            "operation_monitor_period_ms": 200, "operation_retention_count": 5,
        }))
        assert result.configuration_revision == 2
        assert result.position.cache_ttl_ms == 0 and result.position.acquisition_period_ms == 50
        assert result.status.cache_ttl_ms == 250 and result.operation_monitor_period_ms == 200
        assert result.operation_retention_count == 5
        with pytest.raises(RevisionConflict):
            store.patch(ConfigurationPatch(configuration_revision=1))
    record = json.loads(store.path.read_text())
    record["position"]["publication_period_ms"] = 100
    store.path.write_text(json.dumps(record))
    with store.locked():
        store.load(expected_target=TARGET)
        assert store.revision == 3 and store.settings.position.publication_period_ms == 100


@pytest.mark.parametrize("body", [
    {"position": None}, {"position": {"acquisition_period_ms": 0}},
    {"position": {"cache_ttl_ms": -1}}, {"position": {"publication_period_ms": True}},
    {"status": {"stale_after_ms": 86_400_001}}, {"position": {"cache_ttl_ms": None}},
    {"operation_retention_count": False}, {"operation_monitor_period_ms": "500"},
    {"nats_url": "nats://private-secret@localhost:4222"}, {"hardware_model": "fictitious_mount"},
    {"target": TARGET}, {"http_port": 9090}, {"log_level": "VERBOSE"},
])
def test_mount_patch_rejects_unwritable_or_invalid_values(body):
    with pytest.raises(ValueError):
        ConfigurationPatch.model_validate({"configuration_revision": 1, **body})


def test_mount_cli_dispatch_and_model_mismatch(tmp_path):
    config = ConfigStore(tmp_path / "inventory.json")
    snapshot = config.initialize()
    inventory = config.save({**snapshot.entries, TARGET: entry(9004)},
                            expected_revision=snapshot.revision)
    # Explicit mount only, no default inventory modification.
    assert TARGET not in snapshot.entries

    def cli(*args):
        return subprocess.run([sys.executable, "-m", "synqaro", "--config", str(inventory.path),
                               "device", *map(str, args)], capture_output=True, text=True, timeout=10)

    store = store_for(tmp_path)
    result = cli("init", NAME, "--target", TARGET, "--http-port", 8083, "--device-config", store.path)
    assert result.returncode == 0, result.stderr
    with store.locked():
        current = store.load(expected_target=TARGET)
        assert current.hardware_model == "fictitious_mount" and current.http_port == 8083
    before = store.path.read_bytes()
    assert cli("init", NAME, "--target", TARGET, "--device-config", store.path).returncode != 0
    assert store.path.read_bytes() == before
    # A retargeted copy cannot silently migrate to another model.
    for other in ("receiver-a", "backend-a", "missing"):
        record = json.loads(before)
        record["target"] = other
        store.path.write_text(json.dumps(record))
        edited = store.path.read_bytes()
        assert cli("run", NAME, "--device-config", store.path).returncode != 0
        assert store.path.read_bytes() == edited
    for category in ("receiver", "backend"):
        path = tmp_path / f"{category}.json"
        result = cli("init", category, "--target", f"{category}-a", "--device-config", path)
        assert result.returncode == 0, result.stderr
        record = json.loads(path.read_text())
        record["target"] = TARGET
        path.write_text(json.dumps(record))
        before_other = path.read_bytes()
        assert cli("run", category, "--device-config", path).returncode != 0
        assert path.read_bytes() == before_other
    # A real-hardware inventory kind is not an authorized mount.
    config.save({**inventory.entries, TARGET: entry(9004, kind="hardware")},
                expected_revision=inventory.revision)
    missing = tmp_path / "other.json"
    assert cli("init", "other", "--target", TARGET, "--device-config", missing).returncode != 0
    assert not missing.exists()
    with pytest.raises(ValueError, match="simulator"):
        MountState(store, entry(9004, kind="hardware"))


def test_http_configuration_transactions_and_notification(tmp_path, monkeypatch):
    async def exercise():
        async with mount_hardware() as (model, server), running_device(
                tmp_path, entry(server.port, model.config), nats_url="nats://private-secret@localhost:4222",
        ) as (device, http, broker):
            device.publisher.start()
            await until(lambda: broker.connections and broker.connections[0].on(f"health.mount.{NAME}"))
            connection = broker.connections[0]
            subject = f"configuration.mount.{NAME}"
            initial = (await http.get("/configuration")).json()
            original = device.store.path.read_bytes()
            assert "private-secret" not in json.dumps(initial)
            assert (await http.patch("/configuration", json={"configuration_revision": 1})).json() == initial
            invalid = await http.patch("/configuration", json={"configuration_revision": 1, "nats_url": "private-secret"})
            assert invalid.status_code == 422 and "private-secret" not in invalid.text
            assert invalid.json()["error"]["code"] == "INVALID_REQUEST"
            duplicate = await http.patch("/configuration", content=b'{"configuration_revision":1,"configuration_revision":1}',
                                         headers={"Content-Type": "application/json"})
            assert duplicate.status_code == 422
            stale = await http.patch("/configuration", json={"configuration_revision": 2})
            assert stale.status_code == 409
            with monkeypatch.context() as patch:
                def fail(*args):
                    raise OSError("private disk failure")
                patch.setattr("synqaro.device.configuration.os.replace", fail)
                failure = await http.patch("/configuration", json={"configuration_revision": 1,
                                                                    "position": {"publication_period_ms": 75}})
            assert failure.status_code == 500
            assert failure.json()["error"]["code"] == "CONFIGURATION_SAVE_FAILED"
            assert failure.headers["X-Correlation-ID"] == failure.json()["error"]["correlation_id"]
            assert device.store.path.read_bytes() == original
            assert (await http.get("/configuration")).json() == initial
            assert not connection.on(subject)
            replies = await asyncio.gather(*(http.patch("/configuration", json={
                "configuration_revision": 1, "position": {"publication_period_ms": period},
            }) for period in (75, 100)))
            assert sorted(reply.status_code for reply in replies) == [200, 409]
            effective = next(reply.json() for reply in replies if reply.status_code == 200)
            assert effective["configuration_revision"] == 2
            await until(lambda: connection.on(subject))
            assert len(connection.on(subject)) == 1
            message = connection.on(subject)[0]
            assert {key: message[key] for key in effective} == effective
            assert "private-secret" not in json.dumps(connection.messages)
            assert (await http.get("/state")).json()["configuration_revision"] == 2
    original_level = logging.getLogger().level
    try:
        asyncio.run(exercise())
    finally:
        logging.getLogger().setLevel(original_level)


def test_mount_foreground_dispatch_and_shutdown(tmp_path):
    import socket
    import signal
    import httpx

    async def exercise():
        async with mount_hardware() as (model, server):
            config = ConfigStore(tmp_path / "inventory.json")
            snapshot = config.initialize()
            inventory = config.save({**snapshot.entries, TARGET: entry(server.port, model.config)},
                                    expected_revision=snapshot.revision).path
            with socket.socket() as listener, socket.socket() as unavailable_broker:
                listener.bind(("127.0.0.1", 0))
                port = listener.getsockname()[1]
                listener.close()
                unavailable_broker.bind(("127.0.0.1", 0))
                store = store_for(tmp_path)
                with store.locked():
                    store.initialize(settings(http_port=port,
                        nats_url=f"nats://127.0.0.1:{unavailable_broker.getsockname()[1]}"))
                boot = model.boot_id
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "synqaro", "--config", str(inventory), "device", "run",
                    NAME, "--device-config", str(store.path),
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                )
                try:
                    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=.5,
                                                 trust_env=False) as http:
                        async with asyncio.timeout(10):
                            while True:
                                assert process.returncode is None
                                try:
                                    response = await http.get("/health")
                                    if response.status_code == 200 and response.json()["device"]["ready"]:
                                        break
                                except httpx.HTTPError:
                                    pass
                                await asyncio.sleep(.05)
                        assert response.json()["nats"]["status"] == "disconnected"
                        assert (await http.get("/description")).json()["category"] == "mount"
                        assert (await http.get("/position?fresh=true")).json()["value"] == {
                            "azimuth": 0, "elevation": 45}
                        with pytest.raises(ValueError, match="already in use"):
                            with store_for(tmp_path).locked():
                                pass
                    process.send_signal(signal.SIGTERM)
                    stdout, stderr = await asyncio.wait_for(process.communicate(), 10)
                    assert process.returncode in (0, -signal.SIGTERM), (stdout, stderr)
                    assert model.boot_id == boot and server.listening
                    with store.locked():
                        assert store.load().hardware_model == "fictitious_mount"
                finally:
                    if process.returncode is None:
                        process.kill()
                        await process.communicate()

    asyncio.run(exercise())
