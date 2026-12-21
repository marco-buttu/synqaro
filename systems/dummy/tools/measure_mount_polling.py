#!/usr/bin/env python3
"""Explicit nominal localhost acceptance measurement, not a real-time guarantee."""

import asyncio
from collections import Counter
from datetime import datetime
from decimal import Decimal
import json
import math
import os
import platform
import statistics
import sys
import time

from simquaro.server import HardwareServer
from synqaro_protocol.codec import NumericToken
from synqaro_dummy.hardware.fictitious_mount.client import MountClient
from synqaro_dummy.hardware.fictitious_mount.config import MountConfig
from synqaro_dummy.hardware.fictitious_mount.model import FictitiousMountSimulator
from synqaro_dummy.profiles.fictitious_mount import decode_position


PERIOD = 0.05
SLOTS = 100


def distribution(seconds):
    """Nearest-rank p95 and median, expressed in milliseconds."""
    if not seconds:
        return None
    values = sorted(seconds)
    return {name: round(value * 1000, 3) for name, value in (
        ("min", values[0]), ("median", statistics.median(values)),
        ("p95", values[math.ceil(0.95 * len(values)) - 1]), ("max", values[-1]))}


async def measure(client, events, *, moving):
    events.clear()
    failures = Counter()
    latencies = []
    scheduled_attempts = []
    error_details = []
    timestamp_intervals = []
    samples = []
    origin = time.monotonic()
    for index in range(SLOTS):
        scheduled = origin + index * PERIOD
        slot_end = origin + (index + 1) * PERIOD
        await asyncio.sleep(max(0, scheduled - time.monotonic()))
        started = time.monotonic()
        if started >= slot_end:
            failures["missed_slot"] += 1
            continue
        scheduled_attempts.append(scheduled)
        try:
            result = await client.request("get", {"name": "position"})
            sample = decode_position(result)
            finished = time.monotonic()
            latencies.append(finished - started)
            if finished - started >= PERIOD:
                failures["response_not_within_50ms"] += 1
            if sample.sampled_at is None:
                failures["missing_trusted_timestamp"] += 1
            else:
                sampled = datetime.fromisoformat(sample.sampled_at.replace("Z", "+00:00"))
                if samples:
                    interval = (sampled - samples[-1][0]).total_seconds()
                    timestamp_intervals.append(interval)
                    if interval <= 0:
                        failures["non_increasing_sample_time"] += 1
                samples.append((sampled, sample.azimuth, sample.elevation))
            if moving:
                # Both axes start at (0,45) and increase at the same speed;
                # elevation stops first at 90 degrees, with no azimuth wrap.
                if not (0 < sample.azimuth < 180
                        and sample.elevation == min(Decimal(90), Decimal(45) + sample.azimuth)):
                    failures["incoherent_moving_position"] += 1
            elif (sample.azimuth, sample.elevation) != (0, 45):
                failures["nonstationary_idle_position"] += 1
        except Exception as exc:
            failures[f"invalid_or_failed_response:{type(exc).__name__}"] += 1
            if len(error_details) < 5:
                error_details.append(str(exc))
    await asyncio.sleep(max(0, origin + SLOTS * PERIOD - time.monotonic()))
    duration = time.monotonic() - origin

    position_events = [(stamp, event) for stamp, event in events
                       if (event.verb, event.target) == ("get", "position")]
    tx = [(stamp, event.request_id) for stamp, event in position_events if event.kind == "tx"]
    rx = [(stamp, event.request_id) for stamp, event in position_events if event.kind == "rx"]
    tx_ids = [rid for _, rid in tx]
    rx_ids = [rid for _, rid in rx]
    if (len(tx_ids) != SLOTS or len(set(tx_ids)) != SLOTS or tx_ids != rx_ids
            or len(latencies) != SLOTS or len(samples) != SLOTS):
        failures["count_or_correlation_mismatch"] += 1
    if any(event.kind not in ("tx", "rx") for _, event in events):
        failures["unexpected_protocol_event"] += 1
    if moving and (not samples or samples[-1][1] <= samples[0][1]
                   or any(b[1] < a[1] for a, b in zip(samples, samples[1:]))):
        failures["motion_did_not_progress"] += 1

    matched = dict((rid, stamp) for stamp, rid in rx)
    wire_latency = [matched[rid] - stamp for stamp, rid in tx if rid in matched]
    intervals = [b[0] - a[0] for a, b in zip(tx, tx[1:])]
    jitter = [abs(interval - PERIOD) for interval in intervals]
    schedule_lateness = ([stamp - scheduled for (stamp, _), scheduled in zip(tx, scheduled_attempts)]
                         if len(tx) == len(scheduled_attempts) else [])
    # In a successful window there must be a send in every scheduled slot.
    if any(late < 0 or late >= PERIOD for late in schedule_lateness):
        failures["send_outside_slot"] += 1
    if any(latency >= PERIOD or latency < 0 for latency in wire_latency):
        failures["wire_response_not_within_50ms"] += 1

    return {
        "condition": "moving" if moving else "idle",
        "scheduled_samples": SLOTS,
        "requests_attempted": len(scheduled_attempts),
        "requests_transmitted": len(tx),
        "responses_received": len(rx),
        "valid_responses": len(latencies),
        "timestamped_samples": len(samples),
        "unanswered_requests": len(set(tx_ids) - set(rx_ids)),
        "window_seconds": round(duration, 6),
        "request_to_validated_response_ms": distribution(latencies),
        "tx_to_rx_ms": distribution(wire_latency),
        "tx_interval_ms": distribution(intervals),
        "absolute_interval_jitter_ms": distribution(jitter),
        "send_slot_lateness_ms": distribution(schedule_lateness),
        "sample_interval_ms": distribution(timestamp_intervals),
        "failures": dict(failures),
        "error_details": error_details,
        "passed": not failures,
    }


async def run():
    events = []
    model = FictitiousMountSimulator(MountConfig(hardware_id="polling-mount"))
    server = HardwareServer(model, "127.0.0.1", 0)
    client = None
    try:
        await server.start()
        client = await MountClient.connect(
            "127.0.0.1", server.port, expected_hardware_id="polling-mount",
            observe=lambda event: events.append((time.monotonic(), event)),
        )
        results = [await measure(client, events, moving=False)]
        move = await client.request("run", {"name": "move", "azimuth": NumericToken("180"),
                                           "elevation": NumericToken("90"), "unit": "deg"})
        if move.verb != "accepted":
            raise RuntimeError("Moving window could not start")
        # The move is intentionally much longer than the measuring window.
        results.append(await measure(client, events, moving=True))
        state = await client.request("status", {"name": "move"})
        if state.verb != "ok" or state.fields["state"] != "running":
            results[-1]["failures"]["move_not_running_at_end"] = 1
            results[-1]["passed"] = False
        return {
            "environment": {
                "platform": platform.platform(),
                "python": platform.python_version(),
                "logical_cpus": os.cpu_count(),
                "load_average": os.getloadavg(),
                "transport": "IPv4 loopback TCP; one client and simulator in one process",
                "event_loop_debug": asyncio.get_running_loop().get_debug(),
                "clock": "real monotonic scheduler and system UTC",
            },
            "results": results,
            "passed": all(window["passed"] for window in results),
        }
    finally:
        if client is not None:
            await client.close()
        await server.close()
        await model.close()


if __name__ == "__main__":
    report = asyncio.run(run())
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["passed"] else 1)
