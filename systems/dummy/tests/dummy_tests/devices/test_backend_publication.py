"""Independent Core NATS publication checks and real-simulator API integration."""

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import shutil
import socket
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel

from synqaro_dummy.devices.backend.publication import BackendPublisher


SETTINGS = "state.backend.spectrometer-a.settings"
STATUS = "state.backend.spectrometer-a.status"
DIAGNOSTICS = "state.backend.spectrometer-a.diagnostics"
HEALTH = "health.backend.spectrometer-a"
OPERATIONS = "operations.backend.spectrometer-a"
CONFIGURATION = "configuration.backend.spectrometer-a"


async def until(predicate, timeout=5):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(.01)


class FakeConnection:
    def __init__(self, disconnected):
        self.disconnected = disconnected
        self.is_connected = True
        self.messages = []
        self.closed = False
        self.blocked = False
        self.entered = asyncio.Event()

    async def publish(self, subject, payload):
        if not self.is_connected:
            raise ConnectionError("Disconnected")
        if self.blocked:
            self.entered.set()
            await asyncio.Future()
        self.messages.append((subject, json.loads(payload)))

    async def flush(self, timeout):
        if not self.is_connected:
            raise ConnectionError("Disconnected")

    async def close(self):
        self.closed = True
        self.is_connected = False

    async def lose(self):
        self.is_connected = False
        await self.disconnected()

    def on(self, subject):
        return [message for name, message in self.messages if name == subject]


class FakeBroker:
    def __init__(self):
        self.available = False
        self.connections = []
        self.attempts = 0

    async def connect(self, url, disconnected):
        self.attempts += 1
        if not self.available:
            raise OSError("Private URL must not appear in logs")
        client = FakeConnection(disconnected)
        self.connections.append(client)
        return client


class Payload(BaseModel):
    value: int = 500
    received_at: str = "2026-12-01T00:00:00Z"
    quality: str = "valid"


class Snapshot(BaseModel):
    configuration_revision: int
    settings: Payload
    status: Payload
    diagnostics: Payload


class HealthPayload(BaseModel):
    connected: bool


class PassiveDevice:
    """Publisher-only oracle: no hardware methods exist on this object."""

    def __init__(self, broker):
        timing = lambda ms: SimpleNamespace(publication_period_ms=ms)
        self.store = SimpleNamespace(name="spectrometer-a", settings=SimpleNamespace(
            nats_url="nats://private-secret@localhost:4222", settings=timing(30),
            status=timing(45), diagnostics=timing(60), health_publication_period_ms=70))
        self.session_id = str(uuid4())
        self.clock = SimpleNamespace(utcnow=lambda: datetime.now(timezone.utc))
        self.value = 500
        self.revision = 1
        self.publisher = BackendPublisher(self, connector=broker.connect)
        self.publisher.RETRY_SECONDS = .05
        self.publisher.SEND_TIMEOUT = .15

    def _log(self, *args, **fields):
        pass

    def health(self):
        return HealthPayload(connected=self.publisher.connected)

    def snapshot(self):
        return Snapshot(configuration_revision=self.revision, settings=Payload(value=self.value),
                        status=Payload(value=0), diagnostics=Payload(value=1))


def test_publisher_passive_periods_reconnect_and_no_replay():
    async def exercise():
        broker = FakeBroker()
        device = PassiveDevice(broker)
        publisher = device.publisher
        publisher.start()
        try:
            await until(lambda: broker.attempts > 0)
            publisher.offer("operations", Payload(value=10))
            publisher.configuration_changed(Payload(value=11))
            assert not publisher._events
            broker.available = True
            await until(lambda: broker.connections and all(len(broker.connections[-1].on(s)) >= 2
                        for s in (SETTINGS, STATUS, DIAGNOSTICS, HEALTH)))
            first = broker.connections[-1]
            for subject in (SETTINGS, STATUS, DIAGNOSTICS, HEALTH):
                messages = first.on(subject)
                assert [m["sequence"] for m in messages] == list(range(1, len(messages) + 1))
                assert all(m["category"] == "backend" and m["schema_version"] == ("1" if subject == HEALTH else "2")
                           and m["device_name"] == "spectrometer-a" and m["session_id"] == device.session_id
                           and m["published_at"].endswith("Z") for m in messages)
            assert not first.on(OPERATIONS) and not first.on(CONFIGURATION)
            assert {m["data"]["received_at"] for m in first.on(SETTINGS)} == {Payload().received_at}
            assert all(m["configuration_revision"] == 1 for m in first.on(DIAGNOSTICS))
            publisher.offer("operations", Payload(value=20), correlation_id="test-correlation")
            publisher.configuration_changed(Payload(value=21))
            await until(lambda: first.on(OPERATIONS) and first.on(CONFIGURATION))
            assert first.on(OPERATIONS)[0]["correlation_id"] == "test-correlation"
            broker.available = False
            await first.lose()
            device.value, device.revision = 800, 2
            publisher.offer("operations", Payload(value=30))
            publisher.configuration_changed(Payload(value=31))
            assert not publisher._events
            broker.available = True
            await until(lambda: len(broker.connections) >= 2 and broker.connections[-1].on(SETTINGS))
            second = broker.connections[-1]
            assert first.closed
            assert second.on(SETTINGS)[0]["sequence"] > first.on(SETTINGS)[-1]["sequence"]
            assert second.on(SETTINGS)[0]["data"]["value"] == 800
            assert second.on(SETTINGS)[0]["configuration_revision"] == 2
            assert not second.on(OPERATIONS) and not second.on(CONFIGURATION)
            # A retired client's late callback must not disconnect its successor.
            await first.disconnected()
            assert publisher.connected
            publisher.offer("operations", Payload(value=40))
            await until(lambda: second.on(OPERATIONS))
            assert second.on(OPERATIONS)[0]["sequence"] == 2
            assert "private-secret" not in json.dumps(second.messages)
        finally:
            await publisher.close()
        assert second.closed and not publisher.connected
    asyncio.run(exercise())


def test_slow_publisher_queue_bound_and_sequence_order():
    async def exercise():
        broker = FakeBroker()
        broker.available = True
        device = PassiveDevice(broker)
        publisher = device.publisher
        publisher.QUEUE_LIMIT = 2
        publisher.start()
        try:
            await until(lambda: broker.connections and broker.connections[-1].on(SETTINGS))
            first = broker.connections[-1]
            # No await between offers: overflow is deterministic.
            for value in (1, 2, 3):
                publisher.offer("operations", Payload(value=value))
            assert len(publisher._events) == 2
            await until(lambda: len(first.on(OPERATIONS)) == 2)
            publisher.offer("operations", Payload(value=4))
            await until(lambda: len(first.on(OPERATIONS)) == 3)
            assert [m["sequence"] for m in first.on(OPERATIONS)] == [1, 2, 4]
            assert [m["value"] for m in first.on(OPERATIONS)] == [1, 2, 4]
            first.blocked = True
            await asyncio.wait_for(first.entered.wait(), 2)
            publisher.offer("operations", Payload(value=5))
            assert publisher._events
            broker.available = False
            await first.lose()
            assert not publisher._events
            await until(lambda: first.closed)
            broker.available = True
            await until(lambda: len(broker.connections) >= 2 and broker.connections[-1].on(SETTINGS))
            second = broker.connections[-1]
            assert not second.on(OPERATIONS)
            publisher.offer("operations", Payload(value=6))
            await until(lambda: second.on(OPERATIONS))
            assert second.on(OPERATIONS)[0]["sequence"] == 6
        finally:
            await publisher.close()
    asyncio.run(exercise())


@asynccontextmanager
async def running_device(tmp_path, *, connector=None, url="nats://127.0.0.1:4222"):
    import httpx
    from synqaro_dummy.devices.backend.api import create_app
    from synqaro_dummy.devices.backend.config import Timing
    from synqaro_dummy.devices.backend.state import BackendState
    from .test_backend_read_side import entry, settings, store_for
    from test_backend_data_server import RunningBackend

    async with RunningBackend() as hardware:
        store = store_for(tmp_path)
        with store.locked():
            policy = settings().model_copy(update={"nats_url": url,
                "settings": Timing(acquisition_period_ms=100, publication_period_ms=30),
                "status": Timing(acquisition_period_ms=100, publication_period_ms=45),
                "diagnostics": Timing(acquisition_period_ms=100, publication_period_ms=60),
                "health_publication_period_ms": 70})
            store.initialize(policy)
            device = BackendState(store, entry(hardware.control.port, hardware.model.config),
                                  broker_connector=connector)
            device.publisher.RETRY_SECONDS = .1
            # Drive hardware reads explicitly. Publication is independent of them.
            for group in ("settings", "status", "diagnostics"):
                await device.acquire_group(group)
            device.publisher.start()
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(device)),
                                              base_url="http://test") as http:
                    yield device, http, hardware
            finally:
                await device.close()


def test_backend_api_publication_and_offline_commands(tmp_path):
    async def exercise():
        broker = FakeBroker()
        async with running_device(tmp_path, connector=broker.connect,
                                  url="nats://private-secret@localhost:4222") as (device, http, hardware):
            await until(lambda: broker.attempts > 0)
            assert (await http.get("/health")).json()["device"] == {"health": "degraded", "ready": True}
            offline_id = str(uuid4())
            assert (await http.put("/bandwidth", json={"operation_id": offline_id, "value": 800})).status_code == 200
            await device.acquire_group("settings")
            assert (await http.patch("/configuration", json={"configuration_revision": 1,
                "settings": {"publication_period_ms": 20}})).status_code == 200
            broker.available = True
            await until(lambda: broker.connections and len(broker.connections[-1].on(SETTINGS)) >= 2)
            first = broker.connections[-1]
            assert (await http.get("/health")).json()["nats"]["status"] == "connected"
            assert (await http.get("/health")).json()["device"]["health"] == "healthy"
            assert not first.on(OPERATIONS) and not first.on(CONFIGURATION)
            assert first.on(SETTINGS)[0]["data"]["bandwidth"]["value"] == 800
            count = len(device.client.evidence)
            received_at = first.on(SETTINGS)[-1]["data"]["bandwidth"]["received_at"]
            messages = len(first.on(SETTINGS))
            await until(lambda: len(first.on(SETTINGS)) > messages)
            assert first.on(SETTINGS)[-1]["data"]["bandwidth"]["received_at"] == received_at
            assert len(device.client.evidence) == count
            assert (await http.patch("/configuration", json={"configuration_revision": 2})).status_code == 200
            assert (await http.patch("/configuration", json={"configuration_revision": 1})).status_code == 409
            assert (await http.patch("/configuration", json={"configuration_revision": 2,
                "diagnostics": {"publication_period_ms": 20}})).status_code == 200
            await until(lambda: len(first.on(CONFIGURATION)) == 1)
            assert first.on(CONFIGURATION)[0]["configuration_revision"] == 3
            assert "nats_url" not in first.on(CONFIGURATION)[0]
            online_id = str(uuid4())
            assert (await http.put("/channels", json={"operation_id": online_id, "value": 256})).status_code == 200
            await until(lambda: any(m["status"] == "succeeded" for m in first.on(OPERATIONS)))
            assert [m["status"] for m in first.on(OPERATIONS)] == ["accepted", "running", "succeeded"]
            assert all(m["operation_id"] == online_id for m in first.on(OPERATIONS))
            assert (await http.get(f"/operations/{offline_id}")).json()["status"] == "succeeded"
            # Publish acquisition progress and completion, not merely receipt refreshes.
            acquisition_id = str(uuid4())
            response = await http.post("/acquire_single", json={"operation_id": acquisition_id})
            assert response.status_code == 202, response.text
            record = device.operations.records[UUID(acquisition_id)]
            await asyncio.wait_for(asyncio.shield(record.task), 5)
            await hardware.clock.advance(0)
            await hardware.clock.advance(.5)
            await device.operations.poll()
            await until(lambda: any(m.get("acquisition") and m["acquisition"]["progress"] == 50
                for m in first.on(OPERATIONS) if m["operation_id"] == acquisition_id))
            await hardware.clock.advance(.51)
            await device.operations.poll()
            await until(lambda: any(m["status"] == "succeeded" and m["operation_id"] == acquisition_id
                for m in first.on(OPERATIONS)))
            terminal = [m for m in first.on(OPERATIONS) if m["operation_id"] == acquisition_id][-1]
            assert terminal["result"]["state"] == "succeeded"
            assert terminal["result"]["progress"] == 100
            assert "private-secret" not in json.dumps(first.messages)
    asyncio.run(exercise())


def test_backend_real_broker_two_subscribers(tmp_path):
    nats = pytest.importorskip("nats", reason="Install nats-py for actual broker verification")
    executable = shutil.which("nats-server")
    if not executable:
        pytest.skip("Install nats-server for actual broker verification")

    async def exercise():
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"nats://127.0.0.1:{port}"
        async def launch():
            return await asyncio.create_subprocess_exec(executable, "-a", "127.0.0.1", "-p", str(port),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)

        async def subscriber():
            for _ in range(40):
                try:
                    client = await nats.connect(url, allow_reconnect=False, max_reconnect_attempts=1,
                                                reconnect_time_wait=.05, connect_timeout=.2)
                    return client
                except Exception:
                    await asyncio.sleep(.05)
            else:
                raise AssertionError("Test broker did not start")
        process = await launch()
        clients = []
        try:
            clients.append(await subscriber())
            clients.append(await subscriber())
            subscriptions = [await client.subscribe(SETTINGS) for client in clients]
            for client in clients:
                await client.flush()
            async with running_device(tmp_path, url=url) as (device, http, hardware):
                messages = [json.loads((await sub.next_msg(timeout=5)).data) for sub in subscriptions]
                assert messages[0] == messages[1]
                assert messages[0]["sequence"] == 1 and messages[0]["data"]["bandwidth"]["value"] == 500
                assert messages[0]["session_id"] == device.session_id
                await until(lambda: device.publisher.connected)
                process.terminate()
                await asyncio.wait_for(process.wait(), 5)
                await until(lambda: not device.publisher.connected, timeout=8)
                oid = str(uuid4())
                assert (await http.put("/bandwidth", json={"operation_id": oid, "value": 800})).status_code == 200
                await device.acquire_group("settings")
                process = await launch()
                recovered = await subscriber()
                clients.append(recovered)
                subscription = await recovered.subscribe(SETTINGS)
                await recovered.flush()
                message = json.loads((await subscription.next_msg(timeout=8)).data)
                assert message["session_id"] == device.session_id
                assert message["sequence"] > messages[0]["sequence"]
                assert message["data"]["bandwidth"]["value"] == 800
                assert (await http.get(f"/operations/{oid}")).json()["status"] == "succeeded"
        finally:
            for client in clients:
                await client.close()
            if process.returncode is None:
                process.terminate()
                await asyncio.wait_for(process.wait(), 5)
    asyncio.run(exercise())
