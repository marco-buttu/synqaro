"""Independent backend Device read-side checks, without scientific data transport."""

import asyncio
import socket

import httpx
import pytest

from simquaro.config import InstanceConfig
from simquaro.configuration import InventoryEntry
from synqaro_protocol.client import LocalFailure
from synqaro_protocol.codec import NumericToken, Response
from synqaro_dummy.devices.backend.api import create_app
from synqaro_dummy.devices.backend.config import ConfigurationStore, Settings
from synqaro_dummy.devices.backend.state import (
    BackendState, Observation, Bandwidth, Sample, property_value,
)
from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig
from test_backend_data_server import RunningBackend


def store_for(tmp_path):
    return ConfigurationStore(tmp_path / "spectrometer-a.json", "spectrometer-a")


def settings():
    return Settings(name="spectrometer-a", target="backend-a", hardware_model="fictitious_backend")


def entry(port, config):
    return InventoryEntry(InstanceConfig("backend-a", "fictitious_backend", "127.0.0.1", port, config))


def test_cache_age_and_invalidation():
    timing = settings().settings
    sample = Sample(Observation[Bandwidth])
    sample.set(500, 0, "2026-12-05T00:00:00Z")
    assert sample.reusable(.499, timing)
    assert not sample.reusable(.5, timing)
    assert sample.current(2.999, timing).quality == "valid"
    assert sample.current(3, timing).quality == "stale"
    assert sample.current(3, timing).value == 500
    assert sample.current(3, timing).acquired_at is None
    sample.invalidate("CONNECTION_LOST")
    assert sample.current(0, timing).quality == "invalid"
    assert sample.current(0, timing).value is None
    assert not sample.reusable(0, timing)


@pytest.mark.parametrize("name,fields", [
    ("bandwidth", {"value": NumericToken("550"), "unit": "MHz"}),
    ("bandwidth", {"value": NumericToken("500"), "unit": "GHz"}),
    ("channels", {"value": NumericToken("129")}),
    ("channels", {"value": NumericToken("128.0")}),
    ("integration_time", {"value": NumericToken("99"), "unit": "ms"}),
    ("spectral_resolution", {"value": NumericToken("0"), "unit": "MHz"}),
    ("spectra_produced", {"value": NumericToken("-1")}),
    ("spectra_evicted", {"value": NumericToken("1.5")}),
    ("buffer_occupancy", {"value": NumericToken("101")}),
    ("data_clients", {"value": NumericToken("5")}),
    ("acquisition_id", {"value": "not-a-uuid"}),
])
def test_reject_unusable_property_response(name, fields):
    with pytest.raises(LocalFailure):
        property_value(name, Response("ok", 1, {"name": name, **fields}))


def test_backend_read_side_against_real_simulator(tmp_path):
    async def exercise():
        async with RunningBackend() as hardware:
            store = store_for(tmp_path)
            with store.locked():
                store.initialize(settings())
                device = BackendState(store, entry(hardware.control.port, hardware.model.config))
                try:
                    # No lifespan: drive observations explicitly and verify passive HTTP.
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                                 base_url="http://test") as http:
                        initial = (await http.get("/state")).json()
                        assert initial["settings"]["bandwidth"]["quality"] == "unavailable"
                        assert device.client is None
                        assert (await http.get("/health")).json()["hardware"]["connected"] is False
                        await device.acquire_group("settings")
                        await device.acquire_group("status")
                        await device.acquire_group("diagnostics")
                        snapshot = (await http.get("/state")).json()
                        assert {name: observation["value"] for name, observation in snapshot["settings"].items()} == {
                            "bandwidth": 500, "channels": 1024, "integration_time": 1000,
                            "spectral_resolution": 500 / 1024}
                        assert snapshot["status"]["general"]["value"]["boot_id"] == hardware.model.boot_id
                        assert snapshot["status"]["general"]["value"]["activity"] == "idle"
                        assert snapshot["status"]["acquisition_id"]["quality"] == "unavailable"
                        assert snapshot["status"]["acquisition_id"]["reason"] == "NO_ACTIVE_ACQUISITION"
                        assert snapshot["status"]["acquisition_id"]["code"] == "VALUE_UNAVAILABLE"
                        assert {name: observation["value"] for name, observation in snapshot["diagnostics"].items()} == {
                            "spectra_produced": 0, "spectra_evicted": 0, "buffer_occupancy": 0, "data_clients": 0}
                        first = (await http.get("/bandwidth?fresh=true")).json()
                        assert first["quality"] == "valid" and first["value"] == 500
                        assert first["received_at"].endswith("Z") and first["acquired_at"] is None
                        count = len(device.client.evidence)
                        assert (await http.get("/bandwidth")).json() == first
                        await http.get("/state")
                        health = (await http.get("/health")).json()
                        assert health["hardware"] == {"connected": True, "health": "healthy"}
                        assert health["device"]["ready"] is False
                        assert len(device.client.evidence) == count
                        assert (await http.get("/bandwidth?fresh=true")).json()["value"] == 500
                        assert len(device.client.evidence) > count
                        response = await http.get("/data_endpoint")
                        assert response.status_code == 200
                        assert response.json() == {"host": "127.0.0.1", "port": hardware.model.config.data_port,
                            "hardware_id": "backend-a", "boot_id": hardware.model.boot_id,
                            "data_protocol_version": 1}
                        assert (await http.get("/data_clients?fresh=true")).json()["value"] == 0
                        assert (await http.put("/bandwidth", json={"value": 600})).status_code == 422
                        assert (await http.post("/acquire_single", json={})).status_code == 404
                        assert not device.client.read_only
                        schema = (await http.get("/openapi.json")).json()
                        assert "/data_endpoint" in schema["paths"]
                        assert '"x-unit":"MHz"' in (await http.get("/openapi.json")).text
                finally:
                    await device.close()
    asyncio.run(exercise())


def test_unavailable_control_never_fabricates_observations(tmp_path):
    async def exercise():
        # Bound but non-listening socket reserves an isolated, unavailable endpoint.
        with socket.socket() as control, socket.socket() as data:
            control.bind(("127.0.0.1", 0))
            data.bind(("127.0.0.1", 0))
            store = store_for(tmp_path)
            with store.locked():
                store.initialize(settings())
                config = BackendConfig(data_port=data.getsockname()[1])
                device = BackendState(store, entry(control.getsockname()[1], config))
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                                 base_url="http://test") as http:
                        response = await http.get("/bandwidth?fresh=true")
                        assert response.status_code == 200
                        assert response.json()["value"] is None
                        assert response.json()["quality"] == "unavailable"
                        response = await http.get("/data_endpoint")
                        assert response.status_code == 503
                        assert response.json()["error"]["category"] == "COMMUNICATION"
                        assert (await http.get("/health")).json()["hardware"]["connected"] is False
                finally:
                    await device.close()
    asyncio.run(exercise())


def test_known_boot_change_discards_all_previous_values(tmp_path):
    store = store_for(tmp_path)
    with store.locked():
        store.initialize(settings())
        device = BackendState(store, entry(9002, BackendConfig()))
        device._apply_boot("1" * 32)
        device.samples["bandwidth"].set(500, 0, "2026-12-05T00:00:00Z")
        device.samples["spectra_produced"].set(15, 0, "2026-12-05T00:00:00Z")
        device._apply_boot("2" * 32)
        assert device.boot_id == "2" * 32
        assert all(sample.observation.value is None for sample in device.samples.values())
        assert device.samples["bandwidth"].observation.reason == "HARDWARE_RESTARTED"
        assert device.samples["spectra_produced"].observation.quality == "invalid"
