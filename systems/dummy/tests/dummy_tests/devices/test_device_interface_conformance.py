"""Common infrastructure contract against real Device HTTP apps and simulators.

A new model supplies a case (configuration, hardware fixture, passive groups and
one representative operation), not another copy of the assertions. The broker
transport is controlled; the existing real-broker/installed-process tests are
still required. No test helpers are installed with the application.
"""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from io import StringIO
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx

from dummy_tests.devices.publication_test_support import Broker, until
from simquaro import registry
from simquaro.config import InstanceConfig
from simquaro.configuration import InventoryEntry
from simquaro.server import HardwareServer
from synqaro.device.logging import device_logging
from synqaro_dummy.devices.backend import config as backend_config
from synqaro_dummy.devices.backend.api import create_app as backend_app
from synqaro_dummy.devices.backend.state import BackendState
from synqaro_dummy.devices.mount import config as mount_config
from synqaro_dummy.devices.mount.api import create_app as mount_app
from synqaro_dummy.devices.mount.state import MountState
from synqaro_dummy.hardware.fictitious_mount.config import MountConfig
from synqaro_dummy.hardware.fictitious_mount.model import FictitiousMountSimulator
from synqaro_dummy.devices.receiver import config as receiver_config
from synqaro_dummy.devices.receiver.api import create_app as receiver_app
from synqaro_dummy.devices.receiver.state import ReceiverState
from synqaro_dummy.hardware.fictitious_backend.config import BackendConfig
from synqaro_dummy.hardware.fictitious_backend.model import FictitiousBackendSimulator
from synqaro_dummy.hardware.fictitious_receiver.config import ReceiverConfig
from synqaro_dummy.hardware.fictitious_receiver.model import FictitiousReceiverSimulator


NAME = "conformance-a"
TARGET = "target-a"
PRIVATE_URL = "nats://test-private-credential@localhost:4222"
ENVELOPE = {"device_name", "category", "session_id", "schema_version", "sequence", "published_at"}


@asynccontextmanager
async def receiver_hardware(hardware_id="example-receiver-01"):
    model = FictitiousReceiverSimulator(ReceiverConfig(hardware_id=hardware_id))
    server = HardwareServer(model, "127.0.0.1", 0)
    try:
        await server.start()
        yield model.config, server.port
    finally:
        await server.close()
        await model.close()


@asynccontextmanager
async def backend_hardware(hardware_id="backend-a"):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        data_port = sock.getsockname()[1]
    model = FictitiousBackendSimulator(BackendConfig(hardware_id=hardware_id, data_port=data_port))
    server = HardwareServer(model, "127.0.0.1", 0)
    try:
        await model.start("127.0.0.1", server.port)
        await server.start()
        yield model.config, server.port
    finally:
        await server.close()
        await model.close()


@asynccontextmanager
async def mount_hardware(hardware_id="mount-a"):
    model = FictitiousMountSimulator(MountConfig(hardware_id=hardware_id))
    server = HardwareServer(model, "127.0.0.1", 0)
    try:
        await server.start()
        yield model.config, server.port
    finally:
        await server.close()
        await model.close()


@dataclass(frozen=True)
class DeviceCase:
    category: str
    model: str
    config: object
    state: object
    app: object
    hardware: object
    groups: tuple
    acquire: object
    model_fields: dict
    public_fields: frozenset
    representative_group: str
    observation_path: tuple
    operation: str
    values: tuple
    operation_correlation: bool

    def subject(self, kind):
        prefix = f"{self.category}.{NAME}"
        return f"state.{prefix}.{kind}" if kind in self.groups else f"{kind}.{prefix}"

    def observation(self, group_payload):
        for key in self.observation_path:
            group_payload = group_payload[key]
        return group_payload


CASES = (
    DeviceCase(
        "receiver", "fictitious_receiver", receiver_config, ReceiverState, receiver_app, receiver_hardware,
        ("frequency", "status"), lambda device, group: device.acquire(group), {},
        frozenset({"configuration_revision", "frequency", "status", "health_publication_period_ms",
                   "operation_retention_seconds", "operation_retention_count"}),
        "frequency", (), "frequency", (6, 7, 8), False,
    ),
    DeviceCase(
        "backend", "fictitious_backend", backend_config, BackendState, backend_app, backend_hardware,
        ("settings", "status", "diagnostics"), lambda device, group: device.acquire_group(group),
        {"hardware_model": "fictitious_backend"},
        frozenset({"configuration_revision", "settings", "status", "diagnostics", "health_publication_period_ms",
                   "operation_monitor_period_ms", "operation_retention_seconds", "operation_retention_count", "log_level"}),
        "settings", ("bandwidth",), "bandwidth", (800, 400, 200), True,
    ),
)


# Keep CASES stable for process tests that specialize in receiver/backend.
MOUNT_CASE = DeviceCase(
    "mount", "fictitious_mount", mount_config, MountState, mount_app, mount_hardware,
    ("position", "status"), lambda device, group: device.acquire_group(group),
    {"hardware_model": "fictitious_mount"},
    frozenset({"configuration_revision", "position", "status", "health_publication_period_ms",
               "operation_monitor_period_ms", "operation_retention_seconds", "operation_retention_count", "log_level"}),
    "position", (), "move",
    ({"azimuth": 1, "elevation": 45}, {"azimuth": 2, "elevation": 45}, {"azimuth": 3, "elevation": 45}), True,
)
CONFORMANCE_CASES = (*CASES, MOUNT_CASE)


async def wait_operation(http, operation_id, expected="succeeded"):
    async with asyncio.timeout(10):
        while True:
            response = await http.get(f"/operations/{operation_id}")
            response.raise_for_status()
            operation = response.json()
            if operation["status"] not in ("accepted", "running", "cancelling"):
                assert operation["status"] == expected, operation
                return operation
            await asyncio.sleep(.05)


async def representative_operation(http, case, operation_id, value):
    if case is MOUNT_CASE:
        response = await http.post("/move", json={"operation_id": operation_id, **value})
        assert response.status_code == 202, response.text
        await wait_operation(http, operation_id)
    else:
        response = await http.put(f"/{case.operation}", json={"operation_id": operation_id, "value": value})
        assert response.status_code == 200, response.text
        status = await http.get(f"/operations/{operation_id}")
        status.raise_for_status()
        assert status.json()["status"] == "succeeded"
    return response


@asynccontextmanager
async def running(case, hardware, path, broker, *, passive=False):
    """Provision/reopen a real instance; in passive mode drive acquisition just once."""
    hardware_config, port = hardware
    store = case.config.ConfigurationStore(path, NAME)
    stream = StringIO()
    with store.locked():
        if path.exists():
            store.load(expected_target=TARGET)
        else:
            timing = case.config.Timing(acquisition_period_ms=100, publication_period_ms=30,
                                        stale_after_ms=30_000)
            store.initialize(case.config.Settings(name=NAME, target=TARGET, nats_url=PRIVATE_URL,
                health_publication_period_ms=60, **case.model_fields, **{group: timing for group in case.groups}))
        entry = InventoryEntry(InstanceConfig(TARGET, case.model, "127.0.0.1", port, hardware_config), "simulator")
        device = case.state(store, entry, broker_connector=broker.connect)
        device.publisher.RETRY_SECONDS = .05
        with device_logging(NAME, device.session_id, level=store.settings.log_level, stream=stream):
            try:
                if passive:
                    for group in case.groups:
                        await case.acquire(device, group)
                    device.publisher.start()
                else:
                    await device.start()
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=case.app(device)),
                                              base_url="http://test") as http:
                    await until(lambda: device.health().device.ready, timeout=5)
                    yield device, http, stream
            finally:
                await device.close()


class DeviceInterfaceConformance(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        # pytest associates Dummy through conftest; also allow a focused
        # unittest invocation without pytest.
        if not registry.MODELS:
            from synqaro_dummy.registration import initialize
            initialize()

    def assert_envelope(self, message, case, session, *, state=False):
        self.assertEqual(message["device_name"], NAME)
        self.assertEqual(message["category"], case.category)
        self.assertEqual(message["session_id"], session)
        self.assertEqual(message["schema_version"], "2" if state else "1")
        self.assertIs(type(message["sequence"]), int)
        self.assertGreater(message["sequence"], 0)
        self.assertRegex(message["published_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z$")
        datetime.fromisoformat(message["published_at"])

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        error = response.json()["error"]
        self.assertEqual(error["code"], code)
        self.assertEqual(error["correlation_id"], response.headers["X-Correlation-ID"])
        UUID(error["correlation_id"])

    async def active_connection(self, broker, case, index=0):
        await until(lambda: len(broker.connections) > index and all(
            broker.connections[index].on(case.subject(group)) for group in (*case.groups, "health")), timeout=5)
        return broker.connections[index]

    async def committed_notice(self, connection, case, effective, session):
        subject = case.subject("configuration")
        await until(lambda: connection.on(subject))
        self.assertEqual(len(connection.on(subject)), 1)
        message = connection.on(subject)[0]
        self.assert_envelope(message, case, session)
        self.assertEqual(message["sequence"], 1)
        self.assertEqual({key: value for key, value in message.items() if key not in ENVELOPE}, effective)

    async def test_configuration_atomicity_privacy_and_correlated_log(self):
        for case in CONFORMANCE_CASES:
            with self.subTest(category=case.category), TemporaryDirectory() as directory:
                path = Path(directory) / "device.json"
                broker = Broker()
                async with case.hardware() as hardware, running(case, hardware, path, broker) as (device, http, stream):
                    connection = await self.active_connection(broker, case)
                    description = (await http.get("/description")).json()
                    self.assertEqual((description["name"], description["category"], description["hardware_model"]),
                                     (NAME, case.category, case.model))
                    session = description["session_id"]
                    UUID(session)
                    request = await http.get("/configuration")
                    self.assertEqual(request.status_code, 200)
                    initial = request.json()
                    self.assertEqual(set(initial), case.public_fields)
                    self.assertEqual(initial["configuration_revision"], 1)
                    self.assertNotIn(PRIVATE_URL, request.text)
                    openapi = (await http.get("/openapi.json")).json()
                    routes = openapi["paths"]["/configuration"]
                    schema = routes["get"]["responses"]["200"]["content"]["application/json"]["schema"]
                    properties = openapi["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]["properties"]
                    self.assertEqual(set(properties), case.public_fields)
                    schema = routes["patch"]["requestBody"]["content"]["application/json"]["schema"]
                    patch_fields = openapi["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]["properties"]
                    self.assertIn("configuration_revision", patch_fields)
                    self.assertFalse(set(patch_fields) & {"name", "target", "http_host", "http_port",
                                                          "nats_url", "configuration_hash", "hardware_model"})
                    raw = path.read_bytes()
                    inode = path.stat().st_ino
                    self.assertEqual(json.loads(raw)["nats_url"], PRIVATE_URL)
                    self.assertEqual((await http.patch("/configuration", json={"configuration_revision": 1})).json(), initial)
                    conflict = await http.patch("/configuration", json={"configuration_revision": 2})
                    self.assert_error(conflict, 409, "CONFIGURATION_REVISION_MISMATCH")
                    invalid = await http.patch("/configuration", json={
                        "configuration_revision": 1, "health_publication_period_ms": 200,
                        "nats_url": "nats://submitted-private-credential@localhost:4222",
                    })
                    self.assert_error(invalid, 422, "INVALID_REQUEST")
                    self.assertNotIn("submitted-private-credential", invalid.text)
                    change = {"configuration_revision": 1, "health_publication_period_ms": 200}
                    with patch("synqaro.device.configuration.os.replace", side_effect=OSError("disk failure")):
                        failed = await http.patch("/configuration", json=change)
                    self.assert_error(failed, 500, "CONFIGURATION_SAVE_FAILED")
                    self.assertEqual((await http.get("/configuration")).json(), initial)
                    self.assertEqual(path.read_bytes(), raw)
                    self.assertEqual(path.stat().st_ino, inode)
                    # A later state sample proves the publisher had a chance to run.
                    group_subject = case.subject(case.representative_group)
                    count = len(connection.on(group_subject))
                    await until(lambda: len(connection.on(group_subject)) > count)
                    self.assertEqual(connection.on(case.subject("configuration")), [])
                    response = await http.patch("/configuration", json=change)
                    self.assertEqual(response.status_code, 200, response.text)
                    expected = {**initial, "configuration_revision": 2, "health_publication_period_ms": 200}
                    self.assertEqual(response.json(), expected)
                    self.assertEqual(json.loads(path.read_text())["configuration_revision"], 2)
                    self.assertEqual(json.loads(path.read_text())["health_publication_period_ms"], 200)
                    await self.committed_notice(connection, case, expected, session)
                    await until(lambda: connection.on(group_subject)[-1]["configuration_revision"] == 2)
                    self.assertEqual((await http.get("/state")).json()["configuration_revision"], 2)
                    records = [json.loads(line) for line in stream.getvalue().splitlines()]
                    commits = [row for row in records if row["message"] == "configuration_changed"]
                    self.assertEqual(len(commits), 1)
                    self.assertEqual(commits[0]["configuration_revision"], 2)
                    self.assertEqual(commits[0]["correlation_id"], response.headers["X-Correlation-ID"])
                    self.assertEqual((commits[0]["device_name"], commits[0]["session_id"]), (NAME, session))
                    self.assertNotIn("private-credential", json.dumps(connection.messages))
                    self.assertNotIn("private-credential", stream.getvalue())

    async def test_competing_http_revisions_commit_only_one_change(self):
        for case in CONFORMANCE_CASES:
            with self.subTest(category=case.category), TemporaryDirectory() as directory:
                path = Path(directory) / "device.json"
                broker = Broker()
                async with case.hardware() as hardware, running(case, hardware, path, broker) as (device, http, stream):
                    connection = await self.active_connection(broker, case)
                    initial = (await http.get("/configuration")).json()
                    values = (200, 300)
                    responses = await asyncio.gather(*(http.patch("/configuration", json={
                        "configuration_revision": 1, "health_publication_period_ms": value,
                    }) for value in values))
                    self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
                    winning_index = next(i for i, response in enumerate(responses) if response.status_code == 200)
                    winner, loser = responses[winning_index], responses[1 - winning_index]
                    self.assert_error(loser, 409, "CONFIGURATION_REVISION_MISMATCH")
                    expected = {**initial, "configuration_revision": 2,
                                "health_publication_period_ms": values[winning_index]}
                    self.assertEqual(winner.json(), expected)
                    self.assertEqual((await http.get("/configuration")).json(), expected)
                    await self.committed_notice(connection, case, expected, device.session_id)
                    group_subject = case.subject(case.representative_group)
                    await until(lambda: connection.on(group_subject)[-1]["configuration_revision"] == 2)
                    self.assertEqual(len(connection.on(case.subject("configuration"))), 1)
                    self.assertEqual(json.loads(path.read_text())["configuration_revision"], 2)
                    self.assertEqual(json.loads(path.read_text())["health_publication_period_ms"],
                                     expected["health_publication_period_ms"])
                    events = [json.loads(line) for line in stream.getvalue().splitlines()]
                    committed = [row for row in events if row["message"] == "configuration_changed"]
                    self.assertEqual(len(committed), 1)
                    self.assertEqual(committed[0]["correlation_id"], winner.headers["X-Correlation-ID"])

    async def test_passive_http_and_periodic_state_do_not_read_hardware(self):
        for case in CONFORMANCE_CASES:
            with self.subTest(category=case.category), TemporaryDirectory() as directory:
                broker = Broker()
                async with case.hardware() as hardware, running(
                    case, hardware, Path(directory) / "device.json", broker, passive=True,
                ) as (device, http, _):
                    connection = await self.active_connection(broker, case)
                    evidence_count = len(device.client.evidence)
                    state = (await http.get("/state")).json()
                    observation = case.observation(state[case.representative_group])
                    self.assertEqual(observation["quality"], "valid")
                    self.assertIsNotNone(observation["received_at"])
                    for route in ("/description", "/health", "/state", "/configuration", "/openapi.json"):
                        self.assertEqual((await http.get(route)).status_code, 200)
                    for group in case.groups:
                        with self.subTest(group=group):
                            subject = case.subject(group)
                            count = len(connection.on(subject))
                            await until(lambda: len(connection.on(subject)) >= count + 2)
                            messages = connection.on(subject)
                            self.assertEqual([m["sequence"] for m in messages], list(range(1, len(messages) + 1)))
                            for message in messages:
                                self.assert_envelope(message, case, device.session_id, state=True)
                                self.assertEqual(message["configuration_revision"], 1)
                                self.assertEqual(set(message), ENVELOPE | {"configuration_revision", "data"})
                                self.assertEqual(json.dumps(message["data"], sort_keys=True),
                                                 json.dumps(state[group], sort_keys=True))
                    periodic = case.observation(connection.on(case.subject(case.representative_group))[-1]["data"])
                    self.assertEqual(periodic["received_at"], observation["received_at"])
                    self.assertEqual(periodic["value"], observation["value"])
                    self.assertEqual(periodic["quality"], observation["quality"])
                    response = await http.patch("/configuration", json={
                        "configuration_revision": 1, "health_publication_period_ms": 200})
                    self.assertEqual(response.status_code, 200)
                    subject = case.subject(case.representative_group)
                    await until(lambda: connection.on(subject)[-1]["configuration_revision"] == 2)
                    self.assertEqual(connection.on(subject)[-1]["data"], state[case.representative_group])
                    self.assertEqual(len(device.client.evidence), evidence_count)

    async def test_offline_operation_reconnect_and_new_session(self):
        for case in CONFORMANCE_CASES:
            with self.subTest(category=case.category), TemporaryDirectory() as directory:
                path = Path(directory) / "device.json"
                broker = Broker(available=False)
                async with case.hardware() as hardware:
                    async with running(case, hardware, path, broker) as (device, http, _):
                        await until(lambda: broker.attempts > 0)
                        health = (await http.get("/health")).json()
                        self.assertEqual(health["nats"]["status"], "disconnected")
                        self.assertTrue(health["device"]["ready"])
                        offline = str(uuid4())
                        response = await representative_operation(http, case, offline, case.values[0])
                        self.assertEqual((await http.get(f"/operations/{offline}")).json()["status"], "succeeded")
                        result = await http.patch("/configuration", json={"configuration_revision": 1,
                                                                          "health_publication_period_ms": 100})
                        self.assertEqual(result.status_code, 200, result.text)
                        effective = result.json()
                        self.assertEqual(effective["configuration_revision"], 2)
                        broker.available = True
                        first = await self.active_connection(broker, case)
                        state_subject = case.subject(case.representative_group)
                        operations = case.subject("operations")
                        configurations = case.subject("configuration")
                        await until(lambda: any(case.observation(m["data"])["value"] == case.values[0]
                                                for m in first.on(state_subject)), timeout=5)
                        self.assertEqual(first.on(operations), [])
                        self.assertEqual(first.on(configurations), [])
                        self.assertEqual(first.on(state_subject)[0]["configuration_revision"], 2)
                        session = device.session_id
                        online = str(uuid4())
                        response = await representative_operation(http, case, online, case.values[1])
                        await until(lambda: any(m["status"] == "succeeded" for m in first.on(operations)))
                        messages = first.on(operations)
                        self.assertEqual([m["status"] for m in messages], ["accepted", "running", "succeeded"])
                        self.assertTrue(all(m["operation_id"] == online for m in messages))
                        for message in messages:
                            self.assert_envelope(message, case, session)
                            if case.operation_correlation:
                                self.assertEqual(message["correlation_id"], response.headers["X-Correlation-ID"])
                            else:
                                self.assertNotIn("correlation_id", message)
                        broker.available = False
                        await first.lose()
                        offline2 = str(uuid4())
                        response = await representative_operation(http, case, offline2, case.values[2])
                        self.assertEqual((await http.get(f"/operations/{offline2}")).json()["status"], "succeeded")
                        broker.available = True
                        second = await self.active_connection(broker, case, index=1)
                        self.assertTrue(first.closed)
                        self.assertGreater(second.on(state_subject)[0]["sequence"], first.on(state_subject)[-1]["sequence"])
                        self.assertEqual(second.on(state_subject)[0]["session_id"], session)
                        await until(lambda: any(case.observation(m["data"])["value"] == case.values[2]
                                                for m in second.on(state_subject)), timeout=5)
                        self.assertEqual(second.on(operations), [])
                        self.assertEqual(second.on(configurations), [])
                    self.assertTrue(second.closed)
                    previous = path.read_bytes()
                    restart_broker = Broker()
                    async with running(case, hardware, path, restart_broker) as (device, http, _):
                        restarted = await self.active_connection(restart_broker, case)
                        new_session = (await http.get("/description")).json()["session_id"]
                        UUID(new_session)
                        self.assertNotEqual(new_session, session)
                        self.assertEqual(new_session, device.session_id)
                        self.assertEqual((await http.get("/configuration")).json(), effective)
                        self.assertEqual(path.read_bytes(), previous)
                        for group in (*case.groups, "health"):
                            message = restarted.on(case.subject(group))[0]
                            self.assert_envelope(message, case, device.session_id, state=group != "health")
                            self.assertEqual(message["sequence"], 1)
                        self.assertEqual(restarted.on(operations), [])
                        self.assertEqual(restarted.on(configurations), [])

    async def test_mount_typed_axes_and_status_contract(self):
        case = MOUNT_CASE
        with TemporaryDirectory() as directory:
            broker = Broker()
            async with case.hardware() as hardware, running(
                case, hardware, Path(directory) / "device.json", broker
            ) as (device, http, _):
                connection = await self.active_connection(broker, case)
                schema = (await http.get("/openapi.json")).json()
                components = schema["components"]["schemas"]
                position = components["PositionValue"]["properties"]
                move = components["MoveRequest"]["properties"]
                for axis, low, high in (("azimuth", -180, 180), ("elevation", 0, 90)):
                    for fields in (position, move):
                        self.assertEqual(fields[axis]["type"], "number")
                        self.assertEqual(fields[axis]["x-unit"], "deg")
                        self.assertEqual((fields[axis]["minimum"], fields[axis]["maximum"]), (low, high))
                    self.assertEqual(move[axis]["multipleOf"], .001)
                self.assertEqual(set(position), {"azimuth", "elevation"})
                initial = (await http.get("/position?fresh=true")).json()
                self.assertEqual(initial["value"], {"azimuth": 0, "elevation": 45})
                self.assertEqual(initial["quality"], "valid")
                self.assertIsNotNone(initial["acquired_at"])
                self.assertIsNotNone(initial["received_at"])
                oid = str(uuid4())
                response = await http.post("/move", json={"operation_id": oid, "azimuth": 10, "elevation": 45})
                self.assertEqual(response.status_code, 202, response.text)

                async def tracked():
                    state = (await http.get("/state")).json()["status"]
                    return state["tracking"] == "tracked" and state["operation_id"] == oid

                async with asyncio.timeout(5):
                    while not await tracked():
                        await asyncio.sleep(.02)
                await until(lambda: any(m["data"]["tracking"] == "tracked" and m["data"]["operation_id"] == oid
                                        for m in connection.on(case.subject("status"))), timeout=5)
                terminal = await wait_operation(http, oid)
                self.assertTrue(terminal["cessation_verified"])
                self.assertEqual((await http.get("/position?fresh=true")).json()["value"],
                                 {"azimuth": 10, "elevation": 45})
