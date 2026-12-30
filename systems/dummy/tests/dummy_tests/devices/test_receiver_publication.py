"""Core NATS policy tests with a controlled connection and an optional real broker."""

import asyncio
from contextlib import asynccontextmanager
import json
import shutil
import socket
from uuid import uuid4

import httpx
import pytest

from simquaro.config import InstanceConfig
from simquaro.configuration import InventoryEntry
from simquaro.server import HardwareServer
from synqaro_dummy.devices.receiver.api import create_app
from synqaro_dummy.devices.receiver.config import ConfigurationStore, Settings, Timing
from synqaro_dummy.devices.receiver.state import ReceiverState
from synqaro_dummy.hardware.fictitious_receiver.config import ReceiverConfig
from synqaro_dummy.hardware.fictitious_receiver.model import FictitiousReceiverSimulator


async def until(predicate, timeout=5):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(.01)


@asynccontextmanager
async def running_device(path, *, connector=None, url="nats://127.0.0.1:4222"):
    config = ReceiverConfig()
    model = FictitiousReceiverSimulator(config)
    server = HardwareServer(model, "127.0.0.1", 0)
    await server.start()
    store = ConfigurationStore(path / "pippo.json", "pippo")
    try:
        with store.locked():
            store.initialize(Settings(name="pippo", target="receiver-a", nats_url=url,
                frequency=Timing(acquisition_period_ms=100, publication_period_ms=50),
                status=Timing(acquisition_period_ms=100, publication_period_ms=70),
                health_publication_period_ms=100))
            entry = InventoryEntry(InstanceConfig("receiver-a", "fictitious_receiver",
                                                   "127.0.0.1", server.port, config))
            device = ReceiverState(store, entry, broker_connector=connector)
            device.publisher.RETRY_SECONDS = .1
            app = create_app(device)
            await device.start()
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                              base_url="http://test") as http:
                    await until(lambda: device.health().device.ready)
                    yield device, http
            finally:
                await device.close()
    finally:
        await server.close()
        await model.close()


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
        return [m for s, m in self.messages if s == subject]


class FakeBroker:
    def __init__(self):
        self.available = False
        self.connections = []
        self.attempts = 0

    async def connect(self, url, disconnected):
        self.attempts += 1
        if not self.available:
            raise OSError("Private URL must not appear in log")
        client = FakeConnection(disconnected)
        self.connections.append(client)
        return client


FREQUENCY = "state.receiver.pippo.frequency"
STATUS = "state.receiver.pippo.status"
HEALTH = "health.receiver.pippo"
OPERATIONS = "operations.receiver.pippo"
CONFIGURATION = "configuration.receiver.pippo"


def test_broker_outage_reconnect_state_and_notifications(tmp_path, caplog):
    async def scenario():
        broker = FakeBroker()
        async with running_device(tmp_path, connector=broker.connect, url="nats://secret@localhost:4222") as (device, http):
            await until(lambda: broker.attempts > 0)
            health = (await http.get("/health")).json()
            assert health["device"] == {"health": "degraded", "ready": True}
            assert health["nats"]["status"] == "disconnected"
            offline_id = str(uuid4())
            assert (await http.put("/frequency", json={"operation_id": offline_id, "value": 6})).status_code == 200
            assert (await http.patch("/configuration", json={"configuration_revision": 1,
                     "frequency": {"publication_period_ms": 20, "acquisition_period_ms": 500}})).status_code == 200
            assert not device.publisher._events
            broker.available = True
            await until(lambda: broker.connections and len(broker.connections[-1].on(FREQUENCY)) >= 3)
            first = broker.connections[-1]
            assert not first.on(OPERATIONS) and not first.on(CONFIGURATION)
            assert first.on(HEALTH)[-1]["nats"]["status"] == "connected"
            assert (await http.get("/health")).json()["device"]["health"] == "healthy"
            msgs = first.on(FREQUENCY)
            assert [m["sequence"] for m in msgs] == list(range(1, len(msgs) + 1))
            assert all(m["configuration_revision"] == 2 and m["session_id"] == device.session_id for m in msgs)
            assert msgs[-1]["data"]["value"] == 6
            # Publication does not refresh the hardware observation or its timestamps.
            assert any(a["data"]["received_at"] == b["data"]["received_at"] for a, b in zip(msgs, msgs[1:]))
            assert first.on(STATUS)[0]["sequence"] == 1
            assert "secret" not in json.dumps(first.messages)
            # Actual effective PATCH only; no-op and conflict produce no notification.
            assert (await http.patch("/configuration", json={"configuration_revision": 2})).status_code == 200
            assert (await http.patch("/configuration", json={"configuration_revision": 1})).status_code == 409
            assert (await http.patch("/configuration", json={"configuration_revision": 2,
                      "health_publication_period_ms": 500})).status_code == 200
            await until(lambda: len(first.on(CONFIGURATION)) == 1)
            notification = first.on(CONFIGURATION)[0]
            assert notification["configuration_revision"] == 3
            assert notification["health_publication_period_ms"] == 500
            assert "nats_url" not in notification and "configuration_hash" not in notification
            online_id = str(uuid4())
            assert (await http.put("/frequency", json={"operation_id": online_id, "value": 7})).status_code == 200
            await until(lambda: any(m["status"] == "succeeded" for m in first.on(OPERATIONS)))
            changes = first.on(OPERATIONS)
            assert [m["status"] for m in changes] == ["accepted", "running", "succeeded"]
            assert all(m["operation_id"] == online_id for m in changes)
            await until(lambda: any(not m["device"]["ready"] for m in first.on(HEALTH)))
            await until(lambda: first.on(HEALTH)[-1]["device"]["ready"])
            # Disconnect, change configuration and hardware, then restore broker.
            broker.available = False
            await first.lose()
            assert (await http.get("/health")).json()["nats"]["status"] == "disconnected"
            offline_id2 = str(uuid4())
            assert (await http.put("/frequency", json={"operation_id": offline_id2, "value": 8})).status_code == 200
            assert (await http.patch("/configuration", json={"configuration_revision": 3,
                      "frequency": {"publication_period_ms": 100}})).status_code == 200
            broker.available = True
            await until(lambda: len(broker.connections) >= 2 and broker.connections[-1].on(FREQUENCY))
            second = broker.connections[-1]
            assert first.closed
            assert second.on(FREQUENCY)[0]["sequence"] > first.on(FREQUENCY)[-1]["sequence"]
            assert second.on(FREQUENCY)[0]["configuration_revision"] == 4
            assert second.on(FREQUENCY)[0]["session_id"] == device.session_id
            assert not second.on(OPERATIONS) and not second.on(CONFIGURATION)
            await until(lambda: any(m["data"]["value"] == 8 for m in second.on(FREQUENCY)))
            assert (await http.get(f"/operations/{offline_id2}")).json()["status"] == "succeeded"
            assert (await http.get("/state")).json()["configuration_revision"] == 4
        assert second.closed
        assert "secret" not in caplog.text
    asyncio.run(scenario())


def test_slow_connection_does_not_block_operations_and_drops_pending(tmp_path):
    async def scenario():
        broker = FakeBroker()
        broker.available = True
        async with running_device(tmp_path, connector=broker.connect) as (device, http):
            await until(lambda: broker.connections and broker.connections[-1].on(FREQUENCY))
            first = broker.connections[-1]
            first.blocked = True
            await asyncio.wait_for(first.entered.wait(), timeout=3)
            oid = str(uuid4())
            # Hardware operation runs while the publication task is blocked.
            response = await http.put("/frequency", json={"operation_id": oid, "value": 9})
            assert response.status_code == 200
            assert device.publisher._events
            broker.available = False
            await first.lose()
            assert not device.publisher._events
            await until(lambda: first.closed)
            broker.available = True
            await until(lambda: len(broker.connections) >= 2 and broker.connections[-1].on(FREQUENCY))
            assert not broker.connections[-1].on(OPERATIONS)
            assert (await http.get(f"/operations/{oid}")).json()["status"] == "succeeded"
    asyncio.run(scenario())


def test_real_core_nats_two_subscribers_and_restart(tmp_path):
    nats = pytest.importorskip("nats", reason="Install nats-py for actual broker verification")
    executable = shutil.which("nats-server")
    if not executable:
        pytest.skip("Install nats-server for actual broker verification")

    async def scenario():
        # Isolated loopback broker on a free port; never modify the user's service.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"nats://127.0.0.1:{port}"

        async def launch():
            process = await asyncio.create_subprocess_exec(executable, "-a", "127.0.0.1", "-p", str(port),
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            return process

        async def subscriber():
            for _ in range(40):
                try:
                    return await nats.connect(url, allow_reconnect=False, max_reconnect_attempts=1,
                                              reconnect_time_wait=.05, connect_timeout=.2)
                except Exception:
                    await asyncio.sleep(.05)
            raise AssertionError("Test broker did not start")

        async def stop(process):
            if process.returncode is None:
                process.terminate()
                await asyncio.wait_for(process.wait(), timeout=5)

        process = await launch()
        clients = []
        try:
            a, b = await subscriber(), await subscriber()
            clients.extend([a, b])
            sa, sb = await a.subscribe(FREQUENCY), await b.subscribe(FREQUENCY)
            await a.flush(); await b.flush()
            async with running_device(tmp_path, url=url) as (device, http):
                ma = json.loads((await sa.next_msg(timeout=5)).data)
                mb = json.loads((await sb.next_msg(timeout=5)).data)
                assert ma == mb and ma["sequence"] == 1
                await until(lambda: device.publisher.connected)
                await stop(process)
                await until(lambda: not device.publisher.connected, timeout=8)
                oid = str(uuid4())
                assert (await http.put("/frequency", json={"operation_id": oid, "value": 7})).status_code == 200
                process = await launch()
                c = await subscriber()
                clients.append(c)
                sc = await c.subscribe(FREQUENCY)
                await c.flush()
                async with asyncio.timeout(8):
                    while True:
                        message = json.loads((await sc.next_msg(timeout=5)).data)
                        assert message["schema_version"] == "2"
                        if message["data"]["value"] == 7:
                            break
                assert message["session_id"] == ma["session_id"]
                assert message["sequence"] > ma["sequence"]
                assert (await http.get("/operations/" + oid)).json()["status"] == "succeeded"
        finally:
            for client in clients:
                await client.close()
            await stop(process)
    asyncio.run(scenario())
