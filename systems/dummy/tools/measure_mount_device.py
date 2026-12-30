#!/usr/bin/env python3
"""Nominal local mount Device acceptance using real TCP HTTP and Core NATS.

Observe the existing production schedules; do not drive or replace them.
A strict five-second reference window begins at a real scheduled deadline,
not a delayed dispatch, and is reported separately from the observed
duration of 100 consecutive publication instants. This is a
local acceptance experiment, not a universal real-time deadline.
"""

import asyncio
from collections import Counter
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
from importlib.metadata import version
import json
import logging
import math
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from typing import Literal
from uuid import uuid4

import httpx
import uvicorn

from measure_mount_polling import distribution
from simquaro.config import InstanceConfig
from simquaro.configuration import InventoryEntry
from simquaro.server import HardwareServer
from simquaro.registry import MODELS
from synqaro_protocol.clock import SystemClock
from synqaro_dummy.devices.mount.api import create_app
from synqaro_dummy.devices.mount.config import ConfigurationStore, Settings
from synqaro_dummy.devices.mount.state import MountState
from synqaro_dummy.devices.publication import connect_nats
from synqaro_dummy.hardware.fictitious_mount.config import MountConfig
from synqaro_dummy.hardware.fictitious_mount.model import FictitiousMountSimulator
from synqaro_dummy.registration import initialize


PERIOD = .05
SLOTS = 100
HOST = "127.0.0.1"
NAME = "measurement-mount"
TARGET = "measurement-target"
HARDWARE_ID = "measurement-hardware"
SUBJECT = f"state.mount.{NAME}.position"
OP_SUBJECT = f"operations.mount.{NAME}"
CONFIG_SUBJECT = f"configuration.mount.{NAME}"
OBSERVATION_KEYS = ("value", "quality", "acquired_at", "received_at", "reason", "code")


def decode_position_message(raw):
    """Reject incompatible position publications before using measurement evidence."""
    message = json.loads(raw)
    if (not isinstance(message, dict)
            or message.keys() != {"schema_version", "category", "device_name", "session_id",
                                  "sequence", "configuration_revision", "published_at", "data"}
            or message["schema_version"] != "2"
            or message["category"] != "mount" or message["device_name"] != NAME
            or not isinstance(message["session_id"], str) or not message["session_id"]
            or not is_timestamp(message["published_at"])
            or any(type(message[key]) is not int or message[key] <= 0
                   for key in ("sequence", "configuration_revision"))):
        raise ValueError("Expected a schema 2 mount position envelope")
    observation = message["data"]
    if (not isinstance(observation, dict) or observation.keys() != set(OBSERVATION_KEYS)
            or any(observation[k] is not None and not is_timestamp(observation[k])
                   for k in ("received_at", "acquired_at"))
            or observation["quality"] not in ("valid", "stale", "invalid", "unavailable")):
        raise ValueError("Invalid position observation")
    value = observation["value"]
    if value is not None or observation["quality"] in ("valid", "stale"):
        if (not isinstance(value, dict) or value.keys() != {"azimuth", "elevation"}
                or any(type(axis) not in (int, float) for axis in value.values())
                or not -180 <= value["azimuth"] <= 180 or not 0 <= value["elevation"] <= 90):
            raise ValueError("Invalid position value")
    return message


@dataclass
class Trace:
    # All records are collected as events happen, for a bounded experiment.
    # The Device's bounded protocol ring is never used to count requests.
    schedules: list = field(default_factory=list)
    acquisitions: list = field(default_factory=list)
    requests: list = field(default_factory=list)
    wire: list = field(default_factory=list)
    hardware_reads: list = field(default_factory=list)
    starts: list = field(default_factory=list)
    dispatches: list = field(default_factory=list)
    publications: list = field(default_factory=list)
    subscribers: list = field(default_factory=list)


class MeasuredClock(SystemClock):
    """Observe requested position sleep deadlines using unchanged real waits."""

    def __init__(self, trace):
        self.trace = trace
        self.last_position_now = None

    def monotonic(self):
        now = super().monotonic()
        task = asyncio.current_task()
        if task is not None and task.get_name() == "mount-position":
            self.last_position_now = now
        return now

    async def sleep(self, seconds):
        task = asyncio.current_task()
        if task is not None and task.get_name() == "mount-position":
            # _periodic computes next_at - clock.monotonic() immediately
            # before sleep. Record that actual deadline, before awaiting.
            due = self.last_position_now + seconds
            schedules = self.trace.schedules
            if schedules:
                # The production scheduler is a fixed-period lattice and
                # may skip ahead. Retain its observed index, not iteration count.
                index = round((due - schedules[0]["due"]) / PERIOD)
            else:
                index = 0
            schedules.append({"due": due, "index": index})
        await super().sleep(seconds)


class MeasuredSimulator(FictitiousMountSimulator):
    def __init__(self, trace):
        super().__init__(MountConfig(hardware_id=HARDWARE_ID))
        self.trace = trace

    async def handle(self, request, *, session_id):
        before = time.monotonic()
        reply = await super().handle(request, session_id=session_id)
        after = time.monotonic()
        if request.verb == "get" and request.fields.get("name") == "position":
            self.trace.hardware_reads.append((request.request_id, before, after))
        if request.verb == "run" and request.fields.get("name") == "move":
            # Bracket the actual simulator command handler, independently of
            # HTTP admission, network latency and the Device's operation state.
            self.trace.starts.append((before, after))
        return reply


class MeasuredMount(MountState):
    """Test-tool-only observation of real Device calls and NATS sends."""

    def __init__(self, store, entry, trace, *, connect_allowed=None):
        self.trace = trace
        self.connect_allowed = connect_allowed
        super().__init__(store, entry, clock=MeasuredClock(trace),
                         broker_connector=self._connect_measured)
        original_periodic = self.publisher._send_periodic

        async def send_periodic(kind, payload, due, period):
            if kind != "position":
                return await original_periodic(kind, payload, due, period)
            # Capture the production deadline and actual dispatch together.
            # Do not infer a slot from the previous delayed dispatch.
            record = {"due": due, "period": period, "started": time.monotonic(),
                      "payload": payload, "finished": None, "ok": False}
            trace.dispatches.append(record)
            try:
                next_due = await original_periodic(kind, payload, due, period)
                record["ok"] = self.publisher.connected
                return next_due
            finally:
                record["finished"] = time.monotonic()

        self.publisher._send_periodic = send_periodic

    async def _connect_measured(self, url, disconnected):
        if self.connect_allowed is not None:
            await self.connect_allowed.wait()
        client = await connect_nats(url, disconnected)
        original_publish = client.publish

        async def publish(subject, payload=b"", *args, **kwargs):
            if subject == SUBJECT:
                # Capture the original serialized message and local timestamp
                # at the actual NATS publish call. Parse it after the run.
                self.trace.publications.append((time.monotonic(), payload))
            return await original_publish(subject, payload, *args, **kwargs)

        client.publish = publish
        return client

    def _observe(self, event):
        self.trace.wire.append((time.monotonic(), event))
        super()._observe(event)

    async def _request(self, client, verb, fields=None):
        if (verb, (fields or {}).get("name")) != ("get", "position"):
            return await super()._request(client, verb, fields)
        task = asyncio.current_task()
        record = {"started": time.monotonic(), "periodic": task.get_name() == "mount-position",
                  "request_id": None, "received_at": None, "ok": False, "finished": None}
        self.trace.requests.append(record)
        try:
            response, receipt = await super()._request(client, verb, fields)
            record.update(request_id=response.request_id, received_at=receipt, ok=response.verb == "ok")
            return response, receipt
        finally:
            record["finished"] = time.monotonic()

    async def acquire_group(self, group):
        if group != "position" or asyncio.current_task().get_name() != "mount-position":
            return await super().acquire_group(group)
        slot = self.trace.schedules[-1]
        record = {**slot, "started": time.monotonic(), "finished": None, "observation": None}
        self.trace.acquisitions.append(record)
        try:
            await super().acquire_group(group)
            # The actual validated Device observation, not the expected value.
            record["observation"] = self.snapshot().position.model_dump(mode="json")
        finally:
            record["finished"] = time.monotonic()


def available_port():
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        return listener.getsockname()[1]


async def wait_until(predicate, description, timeout=10):
    try:
        async with asyncio.timeout(timeout):
            while True:
                value = predicate()
                if value:
                    return value
                await asyncio.sleep(.01)
    except TimeoutError:
        raise TimeoutError(f"Timed out waiting for {description}") from None


def prerequisites():
    import nats

    executable = shutil.which("nats-server")
    if not executable:
        raise RuntimeError("nats-server is required for actual Core NATS measurement")
    return nats, executable


@asynccontextmanager
async def broker(port):
    nats, executable = prerequisites()
    url = f"nats://{HOST}:{port}"
    process = await asyncio.create_subprocess_exec(
        executable, "-a", HOST, "-p", str(port),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    probe = None
    try:
        async with asyncio.timeout(8):
            while process.returncode is None:
                try:
                    probe = await nats.connect(url, allow_reconnect=False, max_reconnect_attempts=1,
                                               connect_timeout=.2, reconnect_time_wait=.05)
                    break
                except Exception:
                    await asyncio.sleep(.05)
        if probe is None or process.returncode is not None:
            raise RuntimeError("Owned test broker did not start")
        await asyncio.wait_for(probe.close(), 5)
        probe = None
        yield url
    finally:
        if probe is not None:
            await asyncio.wait_for(probe.close(), 5)
        if process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 5)
            except TimeoutError:
                process.kill()
                await process.wait()
                raise RuntimeError("Owned test broker did not stop promptly")


@asynccontextmanager
async def subscribers(url, count, trace, *, events=False):
    nats, _ = prerequisites()
    clients = []
    operations, configurations = [], []
    try:
        for _ in range(count):
            client = await nats.connect(url, allow_reconnect=False, max_reconnect_attempts=1,
                                        connect_timeout=1)
            clients.append(client)
            received = []
            trace.subscribers.append(received)

            async def receive(message, records=received):
                records.append((time.monotonic(), message.data))

            await client.subscribe(SUBJECT, cb=receive)
        if events:
            async def receive_operation(message):
                operations.append((time.monotonic(), message.data))

            async def receive_configuration(message):
                configurations.append((time.monotonic(), message.data))

            await clients[0].subscribe(OP_SUBJECT, cb=receive_operation)
            await clients[0].subscribe(CONFIG_SUBJECT, cb=receive_configuration)
        for client in clients:
            await client.flush(timeout=2)
        yield operations, configurations
    finally:
        await asyncio.gather(*(asyncio.wait_for(client.close(), 5) for client in clients),
                             return_exceptions=True)


@asynccontextmanager
async def hardware(trace):
    # The checkout tool explicitly associates the Dummy system; no user
    # inventory or installed control-system association is consulted.
    if not MODELS:
        initialize()
    model = MeasuredSimulator(trace)
    server = HardwareServer(model, HOST, 0)
    try:
        await model.start(HOST, 0)
        await server.start()
        yield model, InventoryEntry(InstanceConfig(TARGET, "fictitious_mount", HOST, server.port,
                                                    model.config), "simulator")
    finally:
        await server.close()
        await model.close()


@asynccontextmanager
async def device_http(root, entry, url, trace, *, connect_allowed=None):
    # No default inventory, configuration, broker or Device listener.
    path = Path(root) / "mount.json"
    store = ConfigurationStore(path, NAME)
    with store.locked(), socket.socket() as listener:
        if path.exists():
            store.load(expected_target=TARGET)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((HOST, store.settings.http_port))
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((HOST, 0))
            store.initialize(Settings(name=NAME, target=TARGET, hardware_model="fictitious_mount",
                                      http_port=listener.getsockname()[1], nats_url=url))
        port = store.settings.http_port
        if (store.settings.position.acquisition_period_ms, store.settings.position.publication_period_ms) != (50, 50):
            raise RuntimeError("Measurement must use the default 50 ms position periods")
        listener.listen()
        device = MeasuredMount(store, entry, trace, connect_allowed=connect_allowed)
        server = uvicorn.Server(uvicorn.Config(create_app(device), host=HOST, port=port,
                                                 log_config=None, access_log=False, lifespan="on"))
        worker = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            await wait_until(lambda: server.started or worker.done(), "HTTP startup")
            if not server.started:
                await worker
                raise RuntimeError("HTTP Device failed to start")
            async with httpx.AsyncClient(base_url=f"http://{HOST}:{port}", timeout=3,
                                         trust_env=False) as http:
                yield device, http
        finally:
            server.should_exit = True
            try:
                await asyncio.wait_for(worker, 10)
            finally:
                await device.close()


async def get(http, path):
    response = await http.get(path)
    response.raise_for_status()
    return response.json()


async def post(http, path, body=None):
    response = await http.post(path, json=body)
    if response.status_code != 202:
        raise RuntimeError(f"{path}: expected HTTP 202, got {response.status_code}: {response.text}")
    return response.json()


async def wait_http(http, path, predicate, timeout=12):
    async with asyncio.timeout(timeout):
        while True:
            result = await get(http, path)
            if predicate(result):
                return result
            await asyncio.sleep(.05)


async def ready(http, *, connected=True):
    return await wait_http(http, "/health", lambda h: h["device"]["ready"]
                           and h["hardware"]["connected"]
                           and h["nats"]["status"] == ("connected" if connected else "disconnected"))


async def move(http, azimuth, elevation):
    oid = str(uuid4())
    await post(http, "/move", {"operation_id": oid, "azimuth": azimuth, "elevation": elevation})
    return oid


async def outcome(http, oid, expected):
    result = await wait_http(http, f"/operations/{oid}",
                             lambda op: op["status"] not in ("accepted", "running", "cancelling"))
    if result["status"] != expected or not result["cessation_verified"]:
        raise RuntimeError(f"Operation {oid} did not reach verified {expected}: {result}")
    return result


def is_timestamp(value):
    try:
        return isinstance(value, str) and datetime.fromisoformat(value).utcoffset() == timezone.utc.utcoffset(None)
    except ValueError:
        return False


def timeseries(stamps):
    intervals = [b - a for a, b in zip(stamps, stamps[1:])]
    return {
        "interval_ms": distribution(intervals),
        "absolute_interval_jitter_ms": distribution([abs(interval - PERIOD) for interval in intervals]),
        "effective_hz": round((len(stamps) - 1) / (stamps[-1] - stamps[0]), 6)
        if len(stamps) > 1 and stamps[-1] > stamps[0] else None,
    }


def select_windows(trace, warm):
    acquisition = next((item for item in trace.schedules if item["due"] >= warm), None)
    if not acquisition or not trace.dispatches:
        return None
    # The first deadline is measured during warm-up. Select the first
    # nominal slot at/after warm, even if that slot is subsequently missed.
    origin = trace.dispatches[0]["due"]
    publication_start = origin + max(0, math.ceil((warm - origin) / PERIOD)) * PERIOD
    return acquisition, publication_start


def summarize(trace, condition, slots, warm, session):
    """Evaluate observed, independently anchored windows without inventing samples."""
    failures = Counter()
    windows = select_windows(trace, warm)
    if windows is None:
        return {"condition": condition, "subscriber_count": len(trace.subscribers),
                "failures": {"missing_schedule": 1}, "passed": False}
    first, p0 = windows
    a0, a1 = first["due"], first["due"] + slots * PERIOD
    p1 = p0 + slots * PERIOD
    expected = set(range(first["index"], first["index"] + slots))
    schedules = [row for row in trace.schedules if row["index"] in expected]
    acquisitions = [row for row in trace.acquisitions if row["index"] in expected]
    attempted_indexes = [row["index"] for row in acquisitions]
    if len(schedules) != slots or set(row["index"] for row in schedules) != expected:
        failures["missing_or_duplicate_scheduled_acquisition_slots"] += 1
    absent = expected - set(attempted_indexes)
    if absent or len(attempted_indexes) != slots:
        failures["missing_or_duplicate_acquisition_attempts"] += 1

    valid = []
    requests = []
    for row in acquisitions:
        if row["finished"] is None:
            failures["acquisition_not_completed"] += 1
            continue
        matched = [r for r in trace.requests if r["periodic"] and row["started"] <= r["started"] <= row["finished"]]
        requests.extend(matched)
        observation = row["observation"]
        if (len(matched) != 1 or not matched[0]["ok"] or observation is None
                or observation["quality"] != "valid" or observation["received_at"] != matched[0]["received_at"]
                or not is_timestamp(observation["acquired_at"]) or not is_timestamp(observation["received_at"])):
            failures["missing_or_invalid_observation"] += 1
            continue
        valid.append((row, matched[0], observation))

    position_wire = [(at, e) for at, e in trace.wire if (e.verb, e.target) == ("get", "position")]
    tx = [(at, e) for at, e in position_wire if e.kind == "tx" and a0 <= at < a1]
    tx_ids = [e.request_id for _, e in tx]
    rx = [(at, e) for at, e in position_wire if e.kind == "rx" and e.request_id in tx_ids]
    rx_ids = [e.request_id for _, e in rx]
    request_ids = [r["request_id"] for r in requests]
    if len(tx) != slots or len(set(tx_ids)) != slots or tx_ids != rx_ids or tx_ids != request_ids:
        failures["wire_count_or_correlation_mismatch"] += 1
    if len(valid) != slots:
        failures["valid_acquisition_count_mismatch"] += 1
    for at, e in position_wire:
        if a0 <= at < a1 and e.kind not in ("tx", "rx"):
            failures[f"position_wire_{e.kind}"] += 1
    receipt_stamps = {e.request_id: at for at, e in rx}
    tx_stamps = {e.request_id: at for at, e in tx}
    wire_lateness = [tx_stamps[r["request_id"]] - row["due"] for row, r, _ in valid if r["request_id"] in tx_stamps]
    if any(value < -.001 or value >= PERIOD for value in wire_lateness):
        failures["wire_send_outside_due_slot"] += 1

    observations = [obs for _, _, obs in valid]
    observed_times = [obs["acquired_at"] for obs in observations]
    if len(set(observed_times)) != len(observed_times) or any(b <= a for a, b in zip(observed_times, observed_times[1:])):
        failures["non_increasing_hardware_timestamp"] += 1
    azimuths, elevations = [], []
    reads = {rid: (before, after) for rid, before, after in trace.hardware_reads}
    for _, r, obs in valid:
        try:
            az, el = (Decimal(str(obs["value"][axis])) for axis in ("azimuth", "elevation"))
            if not az.is_finite() or not el.is_finite():
                raise ValueError("Nonfinite axis")
            azimuths.append(az)
            elevations.append(el)
            if condition == "idle":
                if (az, el) != (0, 45):
                    failures["nonstationary_idle_position"] += 1
            else:
                # The two axes start at (0, 45) with equal 10 deg/s speed,
                # and elevation stops first. Bracket the actual simulator
                # handler times rather than equating receipt time to acquisition.
                if not (0 < az < 180 and el == min(Decimal(90), Decimal(45) + az)):
                    failures["incoherent_moving_pair"] += 1
                if len(trace.starts) != 1 or r["request_id"] not in reads:
                    failures["missing_motion_timing_evidence"] += 1
                else:
                    start_before, start_after = trace.starts[0]
                    read_before, read_after = reads[r["request_id"]]
                    low = max(0, (read_before - start_after) * 10) - .001
                    high = min(180, (read_after - start_before) * 10) + .001
                    if not low <= float(az) <= high:
                        failures["position_inconsistent_with_nominal_rate"] += 1
        except (KeyError, TypeError, ValueError, ArithmeticError):
            failures["malformed_position"] += 1
    if condition == "moving":
        if not azimuths or azimuths[-1] <= azimuths[0] or any(b < a for a, b in zip(azimuths, azimuths[1:])):
            failures["movement_did_not_progress"] += 1
        if not any(el < 90 for el in elevations) or not any(el == 90 for el in elevations):
            failures["missing_elevation_clamp_evidence"] += 1

    # Count actual dispatches in the independently anchored deadline window
    # and check that each corresponds to a different expected due slot.
    # Keep the first 100 actual instants for diagnostics even on failure.
    consecutive = [row for row in trace.dispatches if row["started"] >= p0][:slots]
    dispatches = [row for row in trace.dispatches if p0 <= row["started"] < p1]
    slot_indexes = [round((row["due"] - p0) / PERIOD) for row in dispatches]
    if len(dispatches) != slots:
        failures["nominal_window_publication_count_mismatch"] += 1
    if slot_indexes != list(range(slots)) or any(
            row["period"] != PERIOD or not math.isclose(row["due"], p0 + index * PERIOD,
                                                       rel_tol=0, abs_tol=1e-6)
            for row, index in zip(dispatches, slot_indexes)):
        failures["publication_due_slot_mismatch"] += 1
    if any(not row["due"] <= row["started"] < row["due"] + row["period"] for row in dispatches):
        failures["publication_dispatch_outside_due_slot"] += 1
    actual_calls_in_window = sum(p0 <= at < p1 for at, _ in trace.publications)
    if actual_calls_in_window != slots:
        failures["nominal_window_publish_call_count_mismatch"] += 1
    if len(consecutive) != slots:
        failures["insufficient_consecutive_publication_instants"] += 1
    if any(not row["ok"] or row["finished"] is None for row in consecutive):
        failures["publisher_send_or_flush_failed"] += 1
    publication_intervals = [b["started"] - a["started"] for a, b in zip(consecutive, consecutive[1:])]
    missed_intervals = sum(max(0, math.floor(interval / PERIOD) - 1) for interval in publication_intervals)
    if missed_intervals:
        failures["missed_publication_intervals"] += missed_intervals

    # Match each dispatch to the actual serialized NATS call, and each
    # received message to the same session and sequence. Keep original
    # observation identity even when a good sample is republished.
    sent = []
    nominal_sequences = set()
    for row in consecutive:
        matches = [(at, raw) for at, raw in trace.publications
                   if row["finished"] is not None and row["started"] <= at <= row["finished"]]
        if len(matches) != 1:
            failures["publication_wire_mismatch"] += 1
            continue
        at, raw = matches[0]
        try:
            message = decode_position_message(raw)
        except ValueError:
            failures["invalid_publication_message"] += 1
            continue
        sent.append((at, raw, message))
        if row["started"] < p1:
            nominal_sequences.add(message.get("sequence"))
        if message["session_id"] != session or message["configuration_revision"] != 1:
            failures["invalid_publication_envelope"] += 1
        if message["data"] != row["payload"]["data"]:
            failures["publication_changed_observation"] += 1
        if message["data"]["quality"] != "valid" or not all(
                is_timestamp(message["data"][k]) for k in ("acquired_at", "received_at")):
            failures["invalid_published_observation"] += 1

    sequence = [message.get("sequence") for _, _, message in sent]
    if (len(sequence) != slots or any(type(n) is not int or n <= 0 for n in sequence)
            or any(b != a + 1 for a, b in zip(sequence, sequence[1:]))):
        failures["publisher_sequence_gap"] += 1
    sent_by_sequence = {m.get("sequence"): (at, raw, m) for at, raw, m in sent}
    # A dispatch can start just before the reference boundary and finish
    # after it. The reference dispatch set is distinct from actual publish
    # counts in the reference window.
    # All acquired observations, including warm-up samples that can still
    # legitimately be published at the independent publication-window edge.
    evidence = {row["observation"]["received_at"]: row for row in trace.acquisitions
                if row["observation"] and row["observation"]["quality"] == "valid"
                and row["observation"]["received_at"] is not None}
    acquisition_to_publication = []
    for at, _, msg in sent:
        source = evidence.get(msg["data"]["received_at"])
        if (source is None or source["finished"] is None or source["finished"] > at
                or msg["data"] != source["observation"]):
            failures["publication_observation_correlation_failed"] += 1
        else:
            acquisition_to_publication.append(at - source["finished"])

    consumer_results = []
    for index, records in enumerate(trace.subscribers, 1):
        deliveries = []
        malformed = 0
        for at, raw in records:
            try:
                msg = decode_position_message(raw)
            except ValueError:
                malformed += 1
                continue
            if msg.get("sequence") in sent_by_sequence:
                deliveries.append((at, raw, msg))
        if malformed:
            failures["invalid_subscriber_message"] += malformed
        received_ids = [m.get("sequence") for _, _, m in deliveries]
        if received_ids != sequence or len(received_ids) != slots:
            failures[f"subscriber_{index}_sequence_or_delivery_mismatch"] += 1
        latencies, acquisition_to_receipt = [], []
        for at, raw, msg in deliveries:
            sent_at, sent_raw, _ = sent_by_sequence[msg.get("sequence")]
            if raw != sent_raw or at < sent_at:
                failures[f"subscriber_{index}_payload_or_receipt_mismatch"] += 1
            else:
                latencies.append(at - sent_at)
                source = evidence.get(msg["data"]["received_at"])
                if source and source["finished"] is not None and at >= source["finished"]:
                    acquisition_to_receipt.append(at - source["finished"])
        distinct = len({m["data"]["received_at"] for _, _, m in deliveries})
        consumer_results.append({
            "subscriber": index, "received": len(deliveries),
            "valid": sum(m["data"]["quality"] == "valid" for _, _, m in deliveries),
            "quality_counts": dict(Counter(m["data"]["quality"] for _, _, m in deliveries)),
            "received_from_nominal_dispatches": sum(n in nominal_sequences for n in received_ids),
            "receipts_in_nominal_window": sum(p0 <= at < p1 for at, _, _ in deliveries),
            "missing_sequences": len(set(sequence) - set(received_ids)),
            "duplicate_sequences": len(received_ids) - len(set(received_ids)),
            "first_sequence": received_ids[0] if received_ids else None,
            "last_sequence": received_ids[-1] if received_ids else None,
            "distinct_observations": distinct, "repeated_observations": len(deliveries) - distinct,
            "distinct_hardware_timestamps": len({m["data"]["acquired_at"] for _, _, m in deliveries}),
            "publish_to_receipt_ms": distribution(latencies),
            "acquisition_to_receipt_ms": distribution(acquisition_to_receipt),
            **timeseries([at for at, _, _ in deliveries]),
        })

    valid_times = [row["finished"] for row, _, _ in valid]
    positions = [obs["value"] for obs in observations]
    quality = Counter(row["observation"]["quality"] if row["observation"] else "unavailable" for row in acquisitions)
    publication_quality = Counter(m["data"]["quality"] for _, _, m in sent)
    distinct_publications = len({m["data"]["received_at"] for _, _, m in sent})
    return {
        "condition": condition, "subscriber_count": len(trace.subscribers),
        "period_ms": 50, "nominal_window_seconds": round(slots * PERIOD, 6),
        "acquisition": {
            "scheduled_slots": slots, "observed_due_slots": len(schedules), "attempted_slots": len(acquisitions),
            "missed_slots": len(absent), "requests_attempted": len(requests),
            "requests_transmitted": len(tx), "responses_received": len(rx),
            "unanswered_requests": len(set(tx_ids) - set(rx_ids)),
            "validated_samples": len(valid), "distinct_hardware_timestamps": len(set(observed_times)),
            "quality_counts": dict(quality),
            "first_position": positions[0] if positions else None,
            "last_position": positions[-1] if positions else None,
            "elevation_clamped_samples": sum(el == 90 for el in elevations),
            "tx_to_rx_ms": distribution([receipt_stamps[rid] - tx_stamps[rid] for rid in tx_ids if rid in receipt_stamps]),
            "request_to_validated_response_ms": distribution([row["finished"] - r["started"] for row, r, _ in valid]),
            "send_slot_lateness_ms": distribution(wire_lateness),
            "sample_interval_ms": distribution([(datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()
                                                for a, b in zip(observed_times, observed_times[1:])]),
            "validated_interval_ms": distribution([b - a for a, b in zip(valid_times, valid_times[1:])]),
            **timeseries([at for at, _ in tx]),
        },
        "publication": {
            "scheduled_slots": slots,
            "observed_due_slots": len(set(slot_indexes) & set(range(slots))),
            "missed_due_slots": len(set(range(slots)) - set(slot_indexes)),
            "duplicate_due_slots": len(slot_indexes) - len(set(slot_indexes)),
            "dispatches_in_nominal_window": len(dispatches),
            "consecutive_instants_observed": len(consecutive), "actual_publish_calls": len(sent),
            "actual_publish_calls_in_nominal_window": actual_calls_in_window,
            "confirmed_flushes": sum(row["ok"] for row in consecutive),
            "consecutive_span_seconds": round(consecutive[-1]["started"] - consecutive[0]["started"], 6)
            if consecutive else None,
            "missed_intervals": missed_intervals,
            "quality_counts": dict(publication_quality), "distinct_observations": distinct_publications,
            "distinct_hardware_timestamps": len({m["data"]["acquired_at"] for _, _, m in sent}),
            "repeated_observations": len(sent) - distinct_publications,
            "first_sequence": sequence[0] if sequence else None, "last_sequence": sequence[-1] if sequence else None,
            "dispatch_lateness_ms": distribution([row["started"] - row["due"] for row in dispatches]),
            "interval_minus_period_ms": distribution([interval - PERIOD for interval in publication_intervals]),
            "acquisition_to_publication_ms": distribution(acquisition_to_publication),
            "actual_publish_call_timing": timeseries([at for at, _, _ in sent]),
            **timeseries([row["started"] for row in consecutive]),
        },
        "subscribers": consumer_results, "failures": dict(failures), "passed": not failures,
    }


async def measure_condition(condition: Literal["idle", "moving"], subscriber_count: int, slots: int = SLOTS) -> dict:
    if condition not in ("idle", "moving") or subscriber_count < 1 or slots < SLOTS:
        raise ValueError("Expected idle/moving, at least one subscriber and at least 100 slots")
    trace = Trace()
    with TemporaryDirectory(prefix="sq-mount-measure-") as root:
        async with broker(available_port()) as url, subscribers(url, subscriber_count, trace), hardware(trace) as (model, entry):
            async with device_http(root, entry, url, trace) as (device, http):
                await ready(http)
                await wait_until(lambda: all(len(records) >= 3 for records in trace.subscribers)
                                 and len(trace.acquisitions) >= 3, "subscriber and acquisition warm-up")
                await wait_http(http, "/state", lambda state: state["position"]["quality"] == "valid"
                                and state["position"]["value"] == {"azimuth": 0, "elevation": 45})
                oid = None
                if condition == "moving":
                    oid = await move(http, 180, 90)
                    await wait_http(http, "/state", lambda s: s["status"]["tracking"] == "tracked"
                                    and s["status"]["operation_id"] == oid
                                    and s["position"]["quality"] == "valid"
                                    and s["position"]["value"]["azimuth"] > 0)
                    await wait_until(lambda: all((message := latest_message(records))
                                     and message["data"]["quality"] == "valid"
                                     and message["data"]["value"]["azimuth"] > 0
                                     for records in trace.subscribers), "moving subscriber warm-up")
                # Warm-up complete; no explicit position reads during either window.
                warm = time.monotonic()
                await wait_until(lambda: select_windows(trace, warm) is not None, "independent schedule starts")
                a, p = select_windows(trace, warm)
                deadline = max(a["due"], p) + slots * PERIOD
                await asyncio.sleep(max(0, deadline - time.monotonic()))
                # A bounded diagnostic tail captures 100 actual instants even
                # when a strict nominal window has too few. Primary counts
                # remain anchored to the original deadlines.
                try:
                    await wait_until(lambda: len([r for r in trace.dispatches if r["started"] >= p]) >= slots + 1,
                                     "diagnostic publication tail", timeout=2)
                except TimeoutError:
                    pass
                await asyncio.sleep(.1)
                report = summarize(trace, condition, slots, warm, device.session_id)
                if condition == "moving":
                    state = await get(http, f"/operations/{oid}")
                    if state["status"] != "running":
                        report["failures"]["move_not_running_at_end"] = 1
                    else:
                        await post(http, f"/operations/{oid}/cancel")
                        await outcome(http, oid, "cancelled")
                if not device.health().device.ready or not device.publisher.connected:
                    report["failures"]["device_or_broker_not_ready_at_end"] = 1
                report["passed"] = not report["failures"]
                return report


def latest_message(records, session=None):
    for _, raw in reversed(records):
        payload = decode_position_message(raw)
        if session is None or payload.get("session_id") == session:
            return payload
    return None


async def wait_message(records, predicate, description, *, decode=decode_position_message):
    def matching():
        for _, raw in reversed(records):
            message = decode(raw)
            if predicate(message):
                return message
        return None

    return await wait_until(matching, description)


def require(predicate, description):
    if not predicate:
        raise RuntimeError(description)


async def outage_and_restart():
    """Separate failure experiment; never mix outage samples with nominal counts."""
    trace = Trace()
    allowed = asyncio.Event()
    allowed.set()
    port = available_port()
    with TemporaryDirectory(prefix="sq-mount-outage-") as root:
        async with AsyncExitStack() as resources, hardware(trace) as (model, entry):
            live = await resources.enter_async_context(AsyncExitStack())
            url = await live.enter_async_context(broker(port))
            await live.enter_async_context(subscribers(url, 1, trace))
            device_stack = await resources.enter_async_context(AsyncExitStack())
            device, http = await device_stack.enter_async_context(
                device_http(root, entry, url, trace, connect_allowed=allowed))
            await ready(http)
            session = device.session_id
            initial = await wait_message(trace.subscribers[0], lambda m: m["data"]["quality"] == "valid"
                                         and m.get("session_id") == session, "initial position publication")
            old_boot = (await get(http, "/state"))["status"]["general"]["value"]["boot_id"]
            allowed.clear()
            await live.aclose()
            await ready(http, connected=False)
            last_before = latest_message(trace.subscribers[0], session)
            before_count = sum(e.kind == "tx" and (e.verb, e.target) == ("get", "position")
                               for _, e in trace.wire)
            before_receipt = (await get(http, "/state"))["position"]["received_at"]
            offline = await move(http, 1, 45)
            await outcome(http, offline, "succeeded")
            changed = await http.patch("/configuration", json={
                "configuration_revision": 1, "health_publication_period_ms": 800})
            changed.raise_for_status()
            require(changed.json()["configuration_revision"] == 2, "Offline configuration update did not advance revision")
            during = await wait_http(http, "/state", lambda s: s["position"]["quality"] == "valid"
                                     and s["position"]["received_at"] != before_receipt
                                     and s["position"]["value"] == {"azimuth": 1, "elevation": 45})
            after_count = sum(e.kind == "tx" and (e.verb, e.target) == ("get", "position")
                              for _, e in trace.wire)
            require(after_count > before_count, "No position acquisition while broker was offline")
            require(during["session_id"] == session, "Device session changed during broker outage")

            recovery = await resources.enter_async_context(AsyncExitStack())
            recovered_url = await recovery.enter_async_context(broker(port))
            operations, configurations = await recovery.enter_async_context(
                subscribers(recovered_url, 1, trace, events=True))
            recovered_records = trace.subscribers[-1]
            allowed.set()
            after = await wait_message(recovered_records, lambda m: m.get("session_id") == session
                                       and m["data"]["quality"] == "valid"
                                       and m["data"]["value"] == {"azimuth": 1, "elevation": 45},
                                       "recovered current position")
            await ready(http)
            first_after = decode_position_message(recovered_records[0][1])
            require(first_after["session_id"] == session and after["configuration_revision"] == 2,
                    "Broker recovery did not preserve session and current configuration")
            require(first_after["sequence"] > last_before["sequence"], "Position sequence did not advance after recovery")
            await wait_until(lambda: len(recovered_records) >= 3, "post-reconnect publication")
            require(not operations and not configurations, "Offline events replayed")
            online = await move(http, 2, 45)
            await outcome(http, online, "succeeded")
            await wait_message(operations, lambda m: m.get("operation_id") == online
                               and m.get("status") == "succeeded", "new operation publication", decode=json.loads)
            require(all(json.loads(raw)["operation_id"] == online for _, raw in operations),
                    "An unrelated or offline operation was published after recovery")
            require(not configurations, "Offline configuration replayed")
            last_current = await wait_message(recovered_records, lambda m: m.get("session_id") == session
                                              and m["data"]["quality"] == "valid"
                                              and m["data"]["value"] == {"azimuth": 2, "elevation": 45},
                                              "current position before Device restart")
            await device_stack.aclose()

            restarted_trace = Trace()
            restarted_stack = await resources.enter_async_context(AsyncExitStack())
            replacement, new_http = await restarted_stack.enter_async_context(
                device_http(root, entry, recovered_url, restarted_trace))
            await ready(new_http)
            new_session = replacement.session_id
            require(new_session != session, "Device restart reused its previous session")
            new_message = await wait_message(recovered_records, lambda m: m.get("session_id") == new_session
                                              and m["data"]["quality"] == "valid", "new Device session publication")
            new_sequences = [m["sequence"] for _, raw in recovered_records
                             if (m := decode_position_message(raw))["session_id"] == new_session]
            require(new_sequences[0] == 1 and all(b == a + 1 for a, b in zip(new_sequences, new_sequences[1:])),
                    "Restarted session did not begin a fresh contiguous sequence at 1")
            state = await get(new_http, "/state")
            require(state["status"]["general"]["value"]["boot_id"] == old_boot == model.boot_id,
                    "Device restart unexpectedly changed the hardware boot")
            require(state["status"]["tracking"] == "none", "Device restart retained old motion tracking")
            require(new_message["data"]["value"] == {"azimuth": 2, "elevation": 45}, "Device restart did not observe current position")
            require((await new_http.get(f"/operations/{online}")).status_code == 404, "Old operation survived Device restart")
            require((await get(new_http, "/configuration"))["configuration_revision"] == 2,
                    "Device restart did not preserve configuration revision")
            return {
                "initial_session": session, "initial_valid_sequence": initial["sequence"],
                "last_sequence_before_broker_outage": last_before["sequence"],
                "first_sequence_after_broker_recovery": first_after["sequence"],
                "observed_sequence_gap_across_outage": first_after["sequence"] - last_before["sequence"] - 1,
                "position_wire_requests_while_offline": after_count - before_count,
                "offline_move_succeeded": True, "offline_events_replayed": False,
                "last_valid_sequence_before_device_restart": last_current["sequence"],
                "new_session": new_session, "first_new_session_sequence": new_sequences[0],
                "first_valid_new_session_sequence": new_message["sequence"],
                "hardware_boot_unchanged": True, "old_operation_absent": True,
                "configuration_revision_after_restart": 2, "passed": True,
            }


def environment():
    path = Path(__file__).resolve()
    repo = path.parents[3]

    def git(*args):
        result = subprocess.run(["git", "-C", str(repo), *args], text=True, capture_output=True,
                                timeout=5, check=False)
        return result.stdout.strip() if result.returncode == 0 else None

    executable = shutil.which("nats-server")
    broker_version = None
    if executable:
        result = subprocess.run([executable, "--version"], text=True, capture_output=True,
                                timeout=5, check=False)
        broker_version = (result.stdout or result.stderr).strip()
    return {
        "platform": platform.platform(), "python": platform.python_version(),
        "logical_cpus": os.cpu_count(), "load_average_before": os.getloadavg(),
        "nats_server": broker_version, "nats_py": version("nats-py"), "uvicorn": version("uvicorn"),
        "source_commit": git("rev-parse", "HEAD"),
        "tool_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "working_tree_status": git("status", "--short"),
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "topology": "One Python process: real simulator TCP server, actual MountState and Uvicorn HTTP, "
                    "real NATS subscriber connections; separate owned nats-server process; IPv4 loopback",
        "clock": "time.monotonic() and real asyncio scheduler on one host; system UTC for hardware acquisition "
                 "and Device receipt/publication; latency uses same-host monotonic observations",
        "event_loop_debug": asyncio.get_running_loop().get_debug(),
        "nominal_gate": "100 fixed 50-ms due slots for acquisition and publication, independently "
                        "anchored to measured scheduler deadlines; require one dispatch per due slot, "
                        "100 actual publish calls in the fixed reference and matching subscriber delivery; "
                        "also report 100 consecutive actual publication instants and their measured duration",
    }


async def run() -> dict:
    report = {"environment": {}, "results": [], "comparison": {}, "outage_and_restart": None, "passed": False}
    try:
        report["environment"] = environment()
        prerequisites()
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        return report
    for condition in ("idle", "moving"):
        for count in (1, 2):
            try:
                result = await measure_condition(condition, count)
            except Exception as exc:
                result = {"condition": condition, "subscriber_count": count,
                          "error": f"{type(exc).__name__}: {exc}", "passed": False}
            report["results"].append(result)
        one, two = report["results"][-2:]
        a, b = one.get("acquisition"), two.get("acquisition")
        if a is None or b is None:
            comparison = {"passed": False, "reason": "missing acquisition evidence"}
        else:
            comparison = {
                "one_subscriber_wire_requests": a["requests_transmitted"],
                "two_subscribers_wire_requests": b["requests_transmitted"],
                "one_subscriber_scheduled_slots": a["scheduled_slots"],
                "two_subscribers_scheduled_slots": b["scheduled_slots"],
                "passed": (a["requests_transmitted"] == b["requests_transmitted"] == SLOTS
                           and a["scheduled_slots"] == b["scheduled_slots"] == SLOTS),
            }
        report["comparison"][condition] = comparison
    try:
        report["outage_and_restart"] = await outage_and_restart()
    except Exception as exc:
        report["outage_and_restart"] = {"error": f"{type(exc).__name__}: {exc}", "passed": False}
    report["environment"]["load_average_after"] = os.getloadavg()
    report["environment"]["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
    report["passed"] = (all(r["passed"] for r in report["results"])
                        and all(c["passed"] for c in report["comparison"].values())
                        and report["outage_and_restart"]["passed"])
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    result = asyncio.run(run())
    print(json.dumps(result, indent=2, allow_nan=False))
    sys.exit(0 if result["passed"] else 1)
