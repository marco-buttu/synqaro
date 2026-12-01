"""Independent tests for the Device read-side behavior."""

import asyncio
from datetime import datetime, timezone
import json
import subprocess
import socket
import signal
import sys

import httpx
import pytest

from simquaro.config import InstanceConfig
from simquaro.configuration import ConfigStore, InventoryEntry
from simquaro.server import HardwareServer
from synqaro_dummy.devices.receiver.api import create_app
from synqaro_dummy.devices.receiver.config import (
    ConfigurationPatch, ConfigurationStore, RevisionConflict, Settings,
)
from synqaro_dummy.devices.receiver.state import ReceiverState, Sample, Observation, Frequency, hardware_time
from synqaro_dummy.hardware.fictitious_receiver.config import ReceiverConfig
from synqaro_dummy.hardware.fictitious_receiver.model import FictitiousReceiverSimulator


class ManualClock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def utcnow(self):
        return datetime(2026, 12, 1, tzinfo=timezone.utc)

    async def sleep(self, seconds):
        self.now += seconds
        await asyncio.sleep(0)


def initialized(tmp_path):
    store = ConfigurationStore(tmp_path / "pippo.json", "pippo")
    return store


def test_configuration_revision_and_manual_edit(tmp_path):
    store = initialized(tmp_path)
    with store.locked():
        store.initialize(Settings(name="pippo", target="receiver-a"))
        assert store.revision == 1
        with pytest.raises(FileExistsError):
            store.initialize(Settings(name="pippo", target="receiver-a"))
        assert store.patch(ConfigurationPatch(configuration_revision=1)).configuration_revision == 1
        assert store.patch(ConfigurationPatch.model_validate({"configuration_revision": 1,
            "frequency": {"cache_ttl_ms": 0}})).configuration_revision == 2
        with pytest.raises(RevisionConflict):
            store.patch(ConfigurationPatch(configuration_revision=1))
        assert store.settings.frequency.acquisition_period_ms == 1000
    data = json.loads(store.path.read_text())
    store.path.write_text(json.dumps(data))
    with store.locked():
        store.load()
        assert store.revision == 2
    data["frequency"]["cache_ttl_ms"] = 25
    store.path.write_text(json.dumps(data))
    with store.locked():
        store.load()
        assert store.revision == 3
        assert store.settings.frequency.cache_ttl_ms == 25
    data = json.loads(store.path.read_text())
    del data["configuration_hash"]
    store.path.write_text(json.dumps(data))
    with store.locked(), pytest.raises(ValueError, match="metadata"):
        store.load()


def test_configuration_failed_save_does_not_activate(tmp_path, monkeypatch):
    store = initialized(tmp_path)
    with store.locked():
        store.initialize(Settings(name="pippo", target="receiver-a"))
        original = store.path.read_bytes()
        def fail(*args):
            raise OSError("simulated write failure")
        monkeypatch.setattr("synqaro_dummy.devices.receiver.config.os.replace", fail)
        with pytest.raises(OSError):
            store.patch(ConfigurationPatch.model_validate({"configuration_revision": 1,
                                                           "frequency": {"cache_ttl_ms": 0}}))
        assert store.revision == 1
        assert store.settings.frequency.cache_ttl_ms == 500
        assert store.path.read_bytes() == original
        assert not list(tmp_path.glob(".device-*"))


def test_configuration_lock_and_private_fields(tmp_path):
    store = initialized(tmp_path)
    other = initialized(tmp_path)
    with store.locked():
        store.initialize(Settings(name="pippo", target="receiver-a", nats_url="nats://secret@localhost:4222"))
        with pytest.raises(ValueError, match="already in use"):
            with other.locked():
                pass
        assert set(store.public().model_dump()) == {"configuration_revision", "frequency", "status",
            "health_publication_period_ms", "operation_retention_seconds", "operation_retention_count"}
        assert "secret" not in store.public().model_dump_json()


@pytest.mark.parametrize("body", [
    {"configuration_revision": 1, "frequency": {"cache_ttl_ms": -1}},
    {"configuration_revision": 1, "frequency": {"cache_ttl_ms": True}},
    {"configuration_revision": 1, "frequency": {"acquisition_period_ms": 0}},
    {"configuration_revision": 1, "frequency": {"cache_ttl_ms": None}},
    {"configuration_revision": 1, "http_port": 1234},
    {"configuration_revision": 1, "frequency": None},
])
def test_configuration_rejects_invalid_or_private_settings(body):
    with pytest.raises(ValueError):
        ConfigurationPatch.model_validate(body)


def test_monotonic_ttl_and_staleness_are_distinct():
    timing = Settings(name="pippo", target="receiver-a").frequency
    sample = Sample(Observation[Frequency])
    sample.set(value=5, now=0, received_at="2026-12-01T00:00:00Z")
    assert sample.reusable(.49, timing)
    assert not sample.reusable(.50, timing)
    assert sample.current(2.99, timing).quality == "valid"
    assert sample.current(3, timing).quality == "stale"
    assert sample.current(3, timing).value == 5
    sample.invalidate("UNVERIFIED")
    assert sample.current(3, timing).quality == "invalid"
    assert sample.current(3, timing).value is None
    assert hardware_time("2026-12-01T00:00:00.123456789Z") == "2026-12-01T00:00:00.123456789Z"
    assert hardware_time("2026-02-30T00:00:00Z") is None


def test_read_side_http_against_real_simulator(tmp_path):
    async def scenario():
        store = initialized(tmp_path)
        config = ReceiverConfig(initial_frequency=6.123456)
        model = FictitiousReceiverSimulator(config)
        server = HardwareServer(model, "127.0.0.1", 0)
        await server.start()
        with store.locked():
            store.initialize(Settings(name="pippo", target="receiver-a"))
            entry = InventoryEntry(InstanceConfig("receiver-a", "fictitious_receiver", "127.0.0.1", server.port, config))
            device = ReceiverState(store, entry, clock=ManualClock())
            try:
                app = create_app(device)
                # Do not start periodic tasks: independent tests explicitly drive acquisitions.
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
                    assert (await http.get("/state")).json()["frequency"]["quality"] == "unavailable"
                    assert device.client is None
                    assert (await http.get("/health")).json()["hardware"]["connected"] is False
                    await device.acquire("status")
                    assert not device.client.read_only
                    first = (await http.get("/frequency")).json()
                    assert first["value"] == 6.123456
                    assert first["quality"] == "valid"
                    assert first["received_at"].endswith("Z")
                    assert first["acquired_at"].endswith("Z")
                    count = len(device.client.evidence)
                    assert (await http.get("/frequency")).json() == first
                    snapshot = (await http.get("/state")).json()
                    assert snapshot["status"]["value"]["activity"] == "idle"
                    assert (await http.get("/health")).json()["hardware"]["health"] == "healthy"
                    assert (await http.get("/description")).json()["name"] == "pippo"
                    assert len(device.client.evidence) == count
                    assert (await http.get("/frequency?fresh=true")).json()["quality"] == "valid"
                    assert len(device.client.evidence) > count
                    device.clock.now += 3
                    assert (await http.get("/state")).json()["frequency"]["quality"] == "stale"
                    assert (await http.put("/frequency", json={"value": 7})).status_code == 422
                    schema = (await http.get("/openapi.json")).json()
                    assert "GHz" in json.dumps(schema)
                    response = await http.patch("/configuration", json={"configuration_revision": 1,
                                                                        "frequency": {"cache_ttl_ms": 0}})
                    assert response.status_code == 200, response.text
                    assert response.json()["configuration_revision"] == 2
                    response = await http.patch("/configuration", json={"configuration_revision": 1})
                    assert response.status_code == 409
                    assert response.json()["error"]["code"] == "CONFIGURATION_REVISION_MISMATCH"
                    response = await http.patch("/configuration", json={"configuration_revision": 2,
                                                                        "nats_url": "secret-token"})
                    assert response.status_code == 422
                    assert "secret-token" not in response.text
                    assert device.store.revision == 2
                    await server.close()
                    for _ in range(100):
                        if not device.client.ready:
                            break
                        await asyncio.sleep(.01)
                    assert (await http.get("/state")).json()["frequency"]["quality"] == "invalid"
                    assert not (await http.get("/health")).json()["hardware"]["connected"]
            finally:
                await device.close()
                await server.close()
                await model.close()
    asyncio.run(scenario())


def test_refuses_physical_target(tmp_path):
    store = initialized(tmp_path)
    entry = InventoryEntry(InstanceConfig("receiver-a", "fictitious_receiver", "127.0.0.1", 9001), "hardware")
    with pytest.raises(ValueError, match="simulator"):
        ReceiverState(store, entry)


def test_cli_provisioning(tmp_path):
    path = tmp_path / "pippo.json"
    command = [sys.executable, "-m", "synqaro", "device", "init", "pippo", "--target", "receiver-a",
               "--device-config", str(path)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert json.loads(path.read_text())["configuration_revision"] == 1
    again = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert again.returncode != 0
    assert json.loads(path.read_text())["configuration_revision"] == 1


def test_foreground_device_process_starts_and_stops_without_hardware(tmp_path):
    async def scenario(hardware_port, broker_port):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        inventory = ConfigStore(tmp_path / "inventory.json")
        snapshot = inventory.initialize()
        entry = InventoryEntry(InstanceConfig("receiver-a", "fictitious_receiver", "127.0.0.1", hardware_port))
        inventory.save({"receiver-a": entry}, expected_revision=snapshot.revision)
        store = initialized(tmp_path)
        with store.locked():
            store.initialize(Settings(name="pippo", target="receiver-a", http_port=port,
                                      nats_url=f"nats://127.0.0.1:{broker_port}"))
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "synqaro", "--config", str(inventory.path), "device", "run", "pippo",
            "--device-config", str(store.path), stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=.5) as http:
                for _ in range(100):
                    if process.returncode is not None:
                        raise AssertionError("Device exited before its API was available")
                    try:
                        response = await http.get("/description")
                        if response.status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(.05)
                else:
                    raise AssertionError("Device API did not start")
                assert response.json()["name"] == "pippo"
                health = (await http.get("/health")).json()
                assert health["device"]["ready"] is False
                assert health["hardware"]["connected"] is False
                assert health["nats"]["status"] == "disconnected"
            process.send_signal(signal.SIGTERM)
            stdout, stderr = await asyncio.wait_for(process.communicate(), 10)
            assert process.returncode in (0, -signal.SIGTERM), (stdout, stderr)
            lines = [json.loads(line) for line in stdout.splitlines()]
            assert any("Application shutdown complete" in line["message"] for line in lines), (stdout, stderr)
            with store.locked():
                store.load()
                assert store.revision == 1
        finally:
            if process.returncode is None:
                process.kill()
                await process.communicate()
    # Keep both ports reserved but not listening throughout the test.
    # Never connect to the user's simulator or broker.
    with socket.socket() as hardware, socket.socket() as broker:
        hardware.bind(("127.0.0.1", 0))
        broker.bind(("127.0.0.1", 0))
        asyncio.run(scenario(hardware.getsockname()[1], broker.getsockname()[1]))


def test_periodic_acquisition_skips_missed_ticks(tmp_path):
    async def scenario():
        store = initialized(tmp_path)
        with store.locked():
            store.initialize(Settings(name="pippo", target="receiver-a"))
            entry = InventoryEntry(InstanceConfig("receiver-a", "fictitious_receiver", "127.0.0.1", 9001))
            clock = ManualClock()
            device = ReceiverState(store, entry, clock=clock)
            starts = []
            async def acquire(group):
                starts.append(clock.monotonic())
                if len(starts) == 1:
                    clock.now += 1.5
                if len(starts) == 3:
                    device._closing = True
            device.acquire = acquire
            await device._periodic("frequency")
            assert starts == [0.0, 2.0, 3.0]
    asyncio.run(scenario())


def test_observations_invalidated_after_hardware_restart(tmp_path):
    async def scenario():
        store = initialized(tmp_path)
        config = ReceiverConfig()
        model = FictitiousReceiverSimulator(config)
        server = HardwareServer(model, "127.0.0.1", 0)
        await server.start()
        with store.locked():
            store.initialize(Settings(name="pippo", target="receiver-a"))
            entry = InventoryEntry(InstanceConfig("receiver-a", "fictitious_receiver", "127.0.0.1", server.port, config))
            device = ReceiverState(store, entry)
            try:
                assert (await device.acquire("status")).quality == "valid"
                assert (await device.acquire("frequency")).quality == "valid"
                boot = device.boot_id
                session = device.session_id
                await server.reboot()
                assert device.snapshot().frequency.value is None
                for _ in range(20):
                    if (await device.acquire("status")).quality == "valid":
                        break
                    await asyncio.sleep(.05)
                assert device.boot_id != boot
                assert device.session_id == session
                assert device.snapshot().frequency.value is None
                assert (await device.acquire("frequency")).quality == "valid"
            finally:
                await device.close()
                await server.close()
                await model.close()
    asyncio.run(scenario())
