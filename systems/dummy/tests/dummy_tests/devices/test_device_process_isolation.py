"""Foreground Device processes must remain isolated even within one category."""

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
import json
import os
from pathlib import Path
import signal
import socket
import sys
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from uuid import UUID, uuid4

import httpx

from dummy_tests.devices.test_device_interface_conformance import CASES
from simquaro import registry
from simquaro.config import InstanceConfig
from simquaro.configuration import ConfigStore, InventoryEntry


REPO = Path(__file__).resolve().parents[5]


def loopback_socket():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    return sock


def foreground(root, environment, inventory, name, device_config, port, suffix, *options):
    return foreground_cli(root, environment, f"{name}-{suffix}", port, "--config", inventory,
                          "device", "run", name, "--device-config", device_config, *options)


@asynccontextmanager
async def foreground_cli(root, environment, label, port, *arguments):
    """Run the actual foreground CLI and capture its separate process logs."""
    stdout = root / f"{label}.jsonl"
    stderr = root / f"{label}.stderr"
    with stdout.open("wb") as output, stderr.open("wb") as errors:
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "synqaro", *map(str, arguments), cwd=root, env=environment,
            stdout=output, stderr=errors,
        )
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=1,
                                         trust_env=False) as http:
                yield process, http, stdout, stderr
        finally:
            if process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=10)
                except TimeoutError:
                    process.kill()
                    await process.wait()
                    raise AssertionError(f"{label} failed to shut down")


async def wait_health(running, *, ready):
    process, http, stdout, stderr = running
    try:
        async with asyncio.timeout(12):
            while process.returncode is None:
                try:
                    response = await http.get("/health")
                    if response.status_code == 200:
                        health = response.json()
                        if (health["device"]["ready"] is ready
                                and health["hardware"]["connected"] is ready
                                and health["nats"]["status"] == "disconnected"):
                            return health
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(.05)
    except TimeoutError:
        pass
    raise AssertionError(f"Device did not reach ready={ready}: "
                         f"{stdout.read_text(errors='replace')[-2000:]}\n{stderr.read_text(errors='replace')[-2000:]}")


def process_environment(root):
    system = root / "system.json"
    system.write_text(json.dumps({"name": "dummy", "distribution": "synqaro-dummy",
                                 "initializer": "synqaro_dummy.registration:initialize"}))
    home = root / "home"
    home.mkdir()
    env = os.environ.copy()
    env.pop("PYTHONHOME", None)
    env.update(
        HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local/share"),
        SYNQARO_SYSTEM_FILE=str(system), PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
        PYTHONPATH=os.pathsep.join((str(REPO / "src"), str(REPO / "systems/dummy/src"))),
    )
    return env


async def provision_peers(root, resources, cases, names, url):
    hardware_stacks = []
    entries = {}
    configs = []
    targets = []
    for case, name in zip(cases, names):
        stack = await resources.enter_async_context(AsyncExitStack())
        hardware_stacks.append(stack)
        model_config, control_port = await stack.enter_async_context(
            case.hardware(hardware_id=f"{name}-hardware"))
        target = f"{name}-target"
        targets.append(target)
        entries[target] = InventoryEntry(InstanceConfig(
            target, case.model, "127.0.0.1", control_port, model_config), "simulator")
        configs.append(root / f"{name}.json")
    inventory = ConfigStore(root / "inventory.json")
    snapshot = inventory.initialize()
    inventory.save(entries, expected_revision=snapshot.revision)

    # Reserve different HTTP ports simultaneously before handing
    # them over to the independent foreground processes.
    sockets = [loopback_socket() for _ in cases]
    try:
        ports = [sock.getsockname()[1] for sock in sockets]
        for case, name, target, path, port in zip(cases, names, targets, configs, ports):
            store = case.config.ConfigurationStore(path, name)
            timing = case.config.Timing(acquisition_period_ms=100, publication_period_ms=50)
            with store.locked():
                store.initialize(case.config.Settings(
                    name=name, target=target, http_port=port, nats_url=url,
                    **case.model_fields, **{group: timing for group in case.groups}))
    finally:
        for sock in sockets:
            sock.close()
    return hardware_stacks, inventory, configs, ports, targets


class DeviceProcessIsolation(IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        if not registry.MODELS:
            from synqaro_dummy.registration import initialize
            initialize()

    async def check_command(self, running, case, value):
        process, http, _, _ = running
        self.assertIsNone(process.returncode)
        operation_id = str(uuid4())
        response = await http.put(f"/{case.operation}", json={"operation_id": operation_id, "value": value})
        self.assertEqual(response.status_code, 200, response.text)
        status = await http.get(f"/operations/{operation_id}")
        self.assertEqual(status.status_code, 200, status.text)
        self.assertEqual(status.json()["status"], "succeeded")

    async def check_identity(self, running, case, name):
        _, http, _, _ = running
        response = await http.get("/description")
        self.assertEqual(response.status_code, 200, response.text)
        description = response.json()
        self.assertEqual((description["name"], description["category"], description["hardware_model"]),
                         (name, case.category, case.model))
        UUID(description["session_id"])
        return description["session_id"]

    def check_logs(self, running, name, session, *, killed=False):
        _, _, stdout, _ = running
        data = stdout.read_text()
        lines = data.splitlines()
        if killed and not data.endswith("\n"):
            # An intentional SIGKILL may interrupt a final write.
            lines = lines[:-1]
        self.assertTrue(lines)
        records = [json.loads(line) for line in lines]
        self.assertTrue(all(record["device_name"] == name and record["session_id"] == session
                            for record in records))
        return records

    async def test_three_processes_survive_peer_crash_restart_and_hardware_loss(self):
        receiver, backend = CASES
        cases = (receiver, receiver, backend)
        names = ("receiver-one", "receiver-two", "backend-one")
        with TemporaryDirectory(prefix="sq-isolation-") as temporary, loopback_socket() as broker:
            root = Path(temporary)
            env = process_environment(root)
            # Keep this port bound but not listening: the Devices experience
            # a real broker outage regardless of any locally running NATS.
            url = f"nats://127.0.0.1:{broker.getsockname()[1]}"
            async with AsyncExitStack() as resources:
                hardware_stacks, inventory, configs, ports, targets = await provision_peers(
                    root, resources, cases, names, url)
                inventory_bytes = inventory.path.read_bytes()

                process_stacks = []
                running = []
                for name, path, port in zip(names, configs, ports):
                    stack = await resources.enter_async_context(AsyncExitStack())
                    process_stacks.append(stack)
                    running.append(await stack.enter_async_context(
                        foreground(root, env, inventory.path, name, path, port, "initial")))
                for member in running:
                    await wait_health(member, ready=True)
                sessions = [await self.check_identity(member, case, name)
                            for member, case, name in zip(running, cases, names)]
                self.assertEqual(len(set(sessions)), 3)
                self.assertEqual(len({member[0].pid for member in running}), 3)

                initial_bytes = [path.read_bytes() for path in configs]
                initial_public = [(await member[1].get("/configuration")).json() for member in running]
                updated = await running[0][1].patch("/configuration", json={
                    "configuration_revision": 1, "health_publication_period_ms": 200})
                self.assertEqual(updated.status_code, 200, updated.text)
                self.assertEqual(updated.json()["configuration_revision"], 2)
                self.assertEqual(json.loads(configs[0].read_text())["configuration_revision"], 2)
                correlation = updated.headers["X-Correlation-ID"]
                committed_bytes = configs[0].read_bytes()

                # A live Device owns only its own file lock.
                with self.assertRaisesRegex(ValueError, "already in use"):
                    with cases[0].config.ConfigurationStore(configs[0], names[0]).locked():
                        self.fail("A second writer acquired a live Device's lock")
                for index in (1, 2):
                    self.assertEqual(configs[index].read_bytes(), initial_bytes[index])
                    self.assertEqual((await running[index][1].get("/configuration")).json(), initial_public[index])

                # Abruptly stop only receiver-one. Its peers still serve actual
                # model-specific hardware commands with the broker unavailable.
                crashed = running[0]
                crashed[0].kill()
                await asyncio.wait_for(crashed[0].wait(), timeout=10)
                self.assertEqual(crashed[0].returncode, -signal.SIGKILL)
                await process_stacks[0].aclose()
                logs = self.check_logs(crashed, names[0], sessions[0], killed=True)
                commits = [row for row in logs if row["message"] == "configuration_changed"]
                self.assertEqual(len(commits), 1)
                self.assertEqual(commits[0]["correlation_id"], correlation)
                for index in (1, 2):
                    await wait_health(running[index], ready=True)
                    await self.check_command(running[index], cases[index], cases[index].values[0])

                # The crashed process's committed configuration is reusable
                # without rewriting it or restarting any peer.
                resumed = await process_stacks[0].enter_async_context(
                    foreground(root, env, inventory.path, names[0], configs[0], ports[0], "restart"))
                await wait_health(resumed, ready=True)
                new_session = await self.check_identity(resumed, cases[0], names[0])
                self.assertNotIn(new_session, sessions)
                self.assertEqual((await resumed[1].get("/configuration")).json(), updated.json())
                self.assertEqual(configs[0].read_bytes(), committed_bytes)

                # Remove only the restarted Device's real simulator. This
                # exercises hardware loss independently of the process crash.
                await hardware_stacks[0].aclose()
                await wait_health(resumed, ready=False)
                self.assertIsNone(resumed[0].returncode)
                for index in (1, 2):
                    await wait_health(running[index], ready=True)
                    self.assertEqual(await self.check_identity(running[index], cases[index], names[index]), sessions[index])
                    await self.check_command(running[index], cases[index], cases[index].values[1])
                    self.assertEqual((await running[index][1].get("/configuration")).json(), initial_public[index])
                    self.assertEqual(configs[index].read_bytes(), initial_bytes[index])
                self.assertEqual(inventory.path.read_bytes(), inventory_bytes)
                self.assertEqual(configs[0].read_bytes(), committed_bytes)

                # Inspect log files after independent normal shutdowns.
                for index in (0, 1, 2):
                    await process_stacks[index].aclose()
                for index, member, session in ((0, resumed, new_session),
                                                (1, running[1], sessions[1]),
                                                (2, running[2], sessions[2])):
                    self.assertIn(member[0].returncode, (0, -signal.SIGTERM))
                    self.check_logs(member, names[index], session)
                    with cases[index].config.ConfigurationStore(configs[index], names[index]).locked() as store:
                        store.load(expected_target=targets[index])
                        self.assertEqual(store.revision, 2 if index == 0 else 1)
