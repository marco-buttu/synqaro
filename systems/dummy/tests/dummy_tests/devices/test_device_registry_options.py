"""Verify opt-in deployment options and Device registration lifecycle."""

from contextlib import contextmanager
import importlib
import json
import logging
import signal
import socket
import subprocess
import sys
import time
from dataclasses import asdict
from threading import Event
from uuid import uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from dummy_tests.devices.test_device_interface_conformance import CASES
from simquaro.config import InstanceConfig
from simquaro.configuration import ConfigStore, InventoryEntry
from synqaro.registry.errors import DiscoveryError
from synqaro.registry.inventory import DeclaredDevice, Inventory
from synqaro.registry.leases import Advertisement, LeasePolicy, Owner, Registry
from synqaro_dummy.devices import cli, discovery
from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig
from synqaro_dummy.hardware.fictitious_receiver.config import ReceiverConfig


NAME = "device-a"
TARGET = "target-a"
PORT = 8088
REGISTRY = "HTTP://Directory.Example:8090/"
ADVERTISE = "HTTP://Device.Example:8088/"
OPTIONS = ["--registry-url", REGISTRY, "--advertise-url", ADVERTISE]
CLI_CASES = [(case, False) for case in CASES] + [(CASES[0], True)]


def module(case, name):
    return importlib.import_module(f"synqaro_dummy.devices.{case.category}.{name}")


def provision(tmp_path, case, *, control_port=9000, data_port=9001, **overrides):
    settings = case.config.Settings(**{"name": NAME, "target": TARGET, "http_port": PORT,
                                       **case.model_fields, **overrides})
    store = case.config.ConfigurationStore(tmp_path / "device.json", NAME)
    with store.locked():
        store.initialize(settings)
    hardware = ReceiverConfig() if case.category == "receiver" else BackendConfig(data_port=data_port)
    entry = InventoryEntry(InstanceConfig(TARGET, case.model, "127.0.0.1", control_port, hardware), "simulator")
    simulation = ConfigStore(tmp_path / "inventory.json")
    snapshot = simulation.initialize()
    simulation.save({**snapshot.entries, TARGET: entry}, expected_revision=snapshot.revision)
    return store, entry, simulation.path


@pytest.mark.parametrize("case,legacy", CLI_CASES, ids=["receiver", "backend", "legacy-receiver"])
@pytest.mark.parametrize("flags", [[], OPTIONS])
def test_run_passes_optional_normalized_settings_without_persisting(tmp_path, case, legacy, flags, monkeypatch):
    store, entry, path = provision(tmp_path, case, http_host="0.0.0.0")
    before = store.path.read_bytes(), path.read_bytes()
    calls = []

    def run(actual_store, actual_entry, *, registration=None):
        calls.append(registration)
        assert actual_store.settings.http_host == "0.0.0.0"
        assert actual_store.settings.http_port == PORT
        assert actual_entry == entry
        return 0

    monkeypatch.setattr(module(case, "cli"), "run", run)
    entrypoint = module(case, "cli").main if legacy else cli.main
    assert entrypoint(["run", NAME, "--device-config", str(store.path), *flags], inventory_path=path) == 0
    assert len(calls) == 1
    if flags:
        assert calls[0].registry_url == "http://directory.example:8090"
        assert calls[0].advertise_url == "http://device.example:8088"
    else:
        assert calls[0] is None
    assert (store.path.read_bytes(), path.read_bytes()) == before


@pytest.mark.parametrize("case,legacy", CLI_CASES, ids=["receiver", "backend", "legacy-receiver"])
@pytest.mark.parametrize("flags", [
    ["--registry-url", REGISTRY],
    ["--advertise-url", ADVERTISE],
    ["--registry-url", "https://directory:8090", "--advertise-url", ADVERTISE],
    ["--registry-url", "http://secret-value@directory:8090", "--advertise-url", ADVERTISE],
    ["--registry-url", REGISTRY, "--advertise-url", "http://0.0.0.0:8088"],
    ["--registry-url", REGISTRY, "--advertise-url", "http://device:8089"],
    ["--registry-url", REGISTRY, "--advertise-url", "http://device:8088/private"],
])
def test_invalid_opt_in_rejected_before_device_run(tmp_path, case, legacy, flags, monkeypatch):
    store, _, path = provision(tmp_path, case)
    before = store.path.read_bytes(), path.read_bytes()
    monkeypatch.setattr(module(case, "cli"), "run", lambda *a, **kw: pytest.fail("Device run invoked"))
    entrypoint = module(case, "cli").main if legacy else cli.main
    with pytest.raises(ValueError) as error:
        entrypoint(["run", NAME, "--device-config", str(store.path), *flags], inventory_path=path)
    assert "secret-value" not in str(error.value)
    assert (store.path.read_bytes(), path.read_bytes()) == before


@pytest.mark.parametrize("case,legacy", CLI_CASES, ids=["receiver", "backend", "legacy-receiver"])
def test_init_rejects_deployment_options(tmp_path, case, legacy):
    _, _, path = provision(tmp_path, case)
    fresh = tmp_path / "new.json"
    entrypoint = module(case, "cli").main if legacy else cli.main
    with pytest.raises(SystemExit) as error:
        entrypoint(["init", "new", "--target", TARGET, "--device-config", str(fresh), *OPTIONS],
                   inventory_path=path)
    assert error.value.code == 2
    assert not fresh.exists()


class Device:
    def __init__(self, case, events, *, startup_failure=False):
        self._description = module(case, "state").Description(name=NAME, session_id=str(uuid4()))
        self.session_id = self._description.session_id
        self.events = events
        self.startup_failure = startup_failure

    def description(self):
        return self._description

    def health(self):
        pytest.fail("Registration must not depend on hardware health")

    async def start(self):
        self.events.append("device_start")
        if self.startup_failure:
            raise RuntimeError("startup failed")

    async def close(self):
        self.events.append("device_close")

    def _log(self, level, event, **fields):
        self.events.append((level, event, fields))


class Lifecycle:
    def __init__(self, events, *, start_failure=False, stop_failure=False):
        self.events = events
        self.start_failure = start_failure
        self.stop_failure = stop_failure

    def start(self):
        self.events.append("registration_start")
        if self.start_failure:
            raise RuntimeError("registration start failed")

    def stop(self):
        self.events.append("registration_stop")
        if self.stop_failure:
            raise RuntimeError("registration stop failed")


@pytest.mark.parametrize("case", CASES, ids=["receiver", "backend"])
def test_lifespan_registration_optional_and_public_schema_unchanged(case):
    events = []
    device = Device(case, events)
    standalone = case.app(device)
    with TestClient(standalone) as http:
        expected_description = http.get("/description").json()
        expected_schema = http.get("/openapi.json").json()
    assert events == ["device_start", "device_close"]
    events.clear()
    registration = Lifecycle(events)
    with TestClient(case.app(device, registration=registration)) as http:
        assert events == ["device_start", "registration_start"]
        assert http.get("/description").json() == expected_description
        assert http.get("/openapi.json").json() == expected_schema
    assert events == ["device_start", "registration_start", "registration_stop", "device_close"]


@pytest.mark.parametrize("case", CASES, ids=["receiver", "backend"])
@pytest.mark.parametrize("failure", ["device", "registration_start", "registration_stop"])
def test_lifespan_closes_device_even_on_registration_or_startup_exception(case, failure):
    events = []
    device = Device(case, events, startup_failure=failure == "device")
    registration = Lifecycle(events, start_failure=failure == "registration_start",
                             stop_failure=failure == "registration_stop")
    with pytest.raises(RuntimeError):
        with TestClient(case.app(device, registration=registration)):
            pass
    assert events[0] == "device_start"
    assert events[-2:] == ["registration_stop", "device_close"]
    if failure == "device":
        assert "registration_start" not in events


@pytest.mark.parametrize("case", CASES, ids=["receiver", "backend"])
@pytest.mark.parametrize("enabled", [False, True])
def test_model_runner_builds_optional_worker_inside_logging_scope(tmp_path, case, enabled, monkeypatch):
    store, entry, _ = provision(tmp_path, case)
    events = []
    device = Device(case, events)
    registration = Lifecycle(events) if enabled else None
    options = discovery.registration_options(REGISTRY, ADVERTISE, listener_port=PORT) if enabled else None
    runner = module(case, "cli")
    monkeypatch.setattr(runner, case.state.__name__, lambda *a: device)

    def make(actual_device, settings, actual_options):
        assert actual_device is device and settings is store.settings and actual_options is options
        assert logging.getLogger().handlers[0].formatter.session_id == device.session_id
        return registration

    def serve(app, **kwargs):
        assert kwargs["host"] == "127.0.0.1" and kwargs["port"] == PORT
        with TestClient(app) as http:
            assert http.get("/description").json() == device.description().model_dump(mode="json")

    monkeypatch.setattr(runner, "make_registration", make)
    monkeypatch.setattr("uvicorn.run", serve)
    with store.locked():
        store.load()
        assert runner.run(store, entry, registration=options) == 0
    assert events == (["device_start", "registration_start", "registration_stop", "device_close"]
                      if enabled else ["device_start", "device_close"])


@pytest.mark.parametrize("host,origin", [
    ("0.0.0.0", "http://127.0.0.1:8088"),
    ("::", "http://[::1]:8088"),
    ("0:0:0:0:0:0:0:0", "http://[::1]:8088"),
    ("::1", "http://[::1]:8088"),
    ("127.0.0.2", "http://127.0.0.2:8088"),
    ("Listen.Example", "http://listen.example:8088"),
])
def test_readiness_uses_bind_host_and_exact_description_not_advertised_url(monkeypatch, host, origin):
    case = CASES[0]
    device = Device(case, [])
    settings = case.config.Settings(name=NAME, target=TARGET, http_host=host, http_port=PORT)
    options = discovery.registration_options(REGISTRY, ADVERTISE, listener_port=PORT)
    expected = device.description().model_dump(mode="json")
    good = json.dumps(expected).encode()
    responses = [
        (200, good), (302, good), (503, good), (200, b"not json"),
        (200, json.dumps(expected | {"session_id": str(uuid4())}).encode()),
        (200, json.dumps(expected | {"name": "other"}).encode()),
        (200, json.dumps(expected | {"category": "backend"}).encode()),
        (200, json.dumps(expected | {"hardware_model": "other"}).encode()),
        (200, json.dumps(expected | {"api_version": "2"}).encode()),
        (200, json.dumps(expected | {"device_version": "2"}).encode()),
        (200, json.dumps(expected | {"openapi": "/other"}).encode()),
        (200, json.dumps(expected | {"extra": True}).encode()),
        (200, good[:-1] + b', "name": "device-a"}'),
        (200, b" " * 17000),
        DiscoveryError("TRANSPORT_FAILURE", "private endpoint"),
    ]

    class Transport:
        def request(self, method, url, path, body, *, timeout_ms):
            assert (method, url, path, body) == ("GET", origin, "/description", None)
            assert 0 < timeout_ms <= 1000
            response = responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

        def close(self):
            device.events.append("transport_closed")

    def worker(client, advertisement, *, ready, on_event):
        assert asdict(advertisement) == {**expected, "base_url": "http://device.example:8088"}
        assert ready()
        while responses:
            assert not ready()
        on_event("registration_failed", "REGISTRATION_CONFLICT")
        on_event("registered", None)
        client.close()

    monkeypatch.setattr(discovery, "HttpTransport", Transport)
    monkeypatch.setattr(discovery, "RegistrationWorker", worker)
    discovery.make_registration(device, settings, options)
    assert device.events == [
        (logging.WARNING, "registry_registration_failed", {"code": "REGISTRATION_CONFLICT"}),
        (logging.INFO, "registry_registered", {}),
        "transport_closed",
    ]


def test_standalone_does_not_allocate_or_probe_registry(monkeypatch):
    monkeypatch.setattr(discovery, "HttpTransport", lambda: pytest.fail("Transport constructed"))
    assert discovery.make_registration(None, None, None) is None


@pytest.mark.parametrize("case", CASES, ids=["receiver", "backend"])
def test_worker_announces_only_matching_live_listener_and_releases(case, monkeypatch):
    device = Device(case, [])
    settings = case.config.Settings(name=NAME, target=TARGET, http_port=PORT, **case.model_fields)
    options = discovery.registration_options(REGISTRY, ADVERTISE, listener_port=PORT)
    expected = device.description().model_dump(mode="json")
    listener_ready, probed, registered, released, closed = (Event() for _ in range(5))
    directory = Registry(Inventory([DeclaredDevice(NAME, case.category, case.model, ())]),
                         LeasePolicy(heartbeat_interval_ms=100, lease_duration_ms=500,
                                     request_timeout_ms=50, retry_max_ms=100))

    class Transport:
        def request(self, method, origin, path, body, *, timeout_ms):
            if path == "/description":
                assert origin == "http://127.0.0.1:8088" and method == "GET"
                probed.set()
                description = expected if listener_ready.is_set() else expected | {"session_id": str(uuid4())}
                return 200, json.dumps(description).encode()
            assert origin == "http://directory.example:8090" and method == "POST"
            assert listener_ready.is_set()
            data = json.loads(body)
            if path == "/registrations":
                assert data == {**expected, "base_url": "http://device.example:8088"}
                receipt = directory.register(Advertisement(**data))
                registered.set()
            elif path.endswith("/renew"):
                receipt = directory.renew(NAME, Owner(**data))
            else:
                assert path == f"/registrations/{NAME}/release"
                directory.release(NAME, Owner(**data))
                released.set()
                return 204, b""
            return 200, json.dumps(asdict(receipt)).encode()

        def close(self):
            closed.set()

    monkeypatch.setattr(discovery, "HttpTransport", Transport)
    worker = discovery.make_registration(device, settings, options)
    worker.start()
    try:
        assert probed.wait(1)
        assert not registered.is_set()
        assert not directory.get(NAME).registered
        listener_ready.set()
        assert registered.wait(2)
        assert directory.get(NAME).registration.session_id == device.session_id
    finally:
        worker.stop(timeout_ms=1000)
    assert released.is_set() and closed.is_set()
    assert not directory.get(NAME).registered


@contextmanager
def foreground(tmp_path, label, *arguments):
    stdout, stderr = tmp_path / f"{label}.stdout", tmp_path / f"{label}.stderr"
    with stdout.open("wb") as output, stderr.open("wb") as errors:
        process = subprocess.Popen([sys.executable, "-m", "synqaro", *map(str, arguments)],
                                   cwd=tmp_path, stdout=output, stderr=errors)
        try:
            yield process, stdout, stderr
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                    pytest.fail(f"{label} did not stop promptly")


def wait_http(http, path, predicate, running):
    process, stdout, stderr = running
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline and process.poll() is None:
        try:
            response = http.get(path)
            if response.status_code == 200 and predicate(response.json()):
                return response.json()
        except httpx.HTTPError:
            pass
        time.sleep(0.05)
    pytest.fail(f"HTTP endpoint did not reach expected state: "
                f"{stdout.read_text(errors='replace')[-2000:]}\n"
                f"{stderr.read_text(errors='replace')[-2000:]}")


@pytest.mark.parametrize("case", CASES, ids=["receiver", "backend"])
def test_foreground_opt_in_survives_initial_registry_outage_and_releases(tmp_path, case):
    # Bound but non-listening ports guarantee unavailable hardware and NATS.
    with (socket.socket() as control, socket.socket() as data, socket.socket() as broker,
          socket.socket() as registry_port, socket.socket() as device_port):
        for sock in (control, data, broker, registry_port, device_port):
            sock.bind(("127.0.0.1", 0))
        directory_port = registry_port.getsockname()[1]
        listener_port = device_port.getsockname()[1]
        directory_url = f"http://127.0.0.1:{directory_port}"
        device_url = f"http://127.0.0.1:{listener_port}"
        store, _, simulator_inventory = provision(
            tmp_path, case, http_port=listener_port, control_port=control.getsockname()[1],
            data_port=data.getsockname()[1], nats_url=f"nats://127.0.0.1:{broker.getsockname()[1]}")
        inventory = tmp_path / "declared.json"
        inventory.write_text(json.dumps({"schema_version": 1, "devices": [
            {"name": NAME, "category": case.category, "hardware_model": case.model, "groups": []}]}))
        original = store.path.read_bytes()
        device_port.close()
        with (foreground(tmp_path, "device", "--config", simulator_inventory, "device", "run", NAME,
                         "--device-config", store.path, "--registry-url", directory_url,
                         "--advertise-url", device_url) as device,
              httpx.Client(base_url=device_url, timeout=0.5, trust_env=False) as direct):
            # The registry port is still reserved and not listening.
            description = wait_http(direct, "/description", lambda value: value["name"] == NAME, device)
            health = direct.get("/health").json()
            assert health["device"]["ready"] is False
            assert health["nats"]["status"] == "disconnected"
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and "registry_registration_failed" not in device[1].read_text():
                time.sleep(0.05)
            assert "registry_registration_failed" in device[1].read_text()

            registry_port.close()
            with (foreground(tmp_path, "registry", "registry", "run", "--inventory", inventory,
                             "--port", directory_port, "--heartbeat-ms", 1000,
                             "--lease-ms", 15000, "--request-timeout-ms", 400,
                             "--retry-max-ms", 1000) as registry,
                  httpx.Client(base_url=directory_url, timeout=0.5, trust_env=False) as directory):
                record = wait_http(directory, f"/devices/{NAME}", lambda value: value["registered"], registry)
                assert record["registration"]["session_id"] == description["session_id"]
                assert record["registration"]["base_url"] == device_url
                assert record["registration"]["api_version"] == description["api_version"]
                assert direct.get("/health").json()["device"]["ready"] is False
                # The fresh 15 s lease lasts longer than the shutdown budget:
                # disappearance after a prompt shutdown is matching release.
                assert record["registration"]["expires_in_ms"] > 10000
                start = time.monotonic()
                device[0].terminate()
                assert device[0].wait(timeout=10) in (0, -signal.SIGTERM)
                assert time.monotonic() - start < 10
                assert directory.get(f"/devices/{NAME}").json()["registered"] is False
                records = [json.loads(line) for line in device[1].read_text().splitlines()]
                assert any(line["message"] == "registry_registered" for line in records)
                assert all(line["device_name"] == NAME and line["session_id"] == description["session_id"]
                           for line in records)
        assert store.path.read_bytes() == original
