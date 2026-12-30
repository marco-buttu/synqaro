"""Independent boundary checks for the nominal publication measurement."""

import asyncio
import json
from pathlib import Path

import pytest


@pytest.fixture
def measurement(monkeypatch):
    # The command-line tool imports its sibling hardware measurement module.
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "tools"))
    import measure_mount_device
    return measure_mount_device


def timing_trace(measurement):
    """Warm-up and 101 actual dispatches after the first nominal boundary."""
    trace = measurement.Trace(schedules=[{"due": 100.05, "index": 0}])
    for index in range(102):
        due = 100 + index * .05
        # The first measured dispatch is late but still within its slot.
        # The next warm-edge dispatch occurs before first_actual + 5 s.
        started = due + (.003 if index == 1 else .001)
        trace.dispatches.append({"due": due, "period": .05, "started": started,
                                 "finished": started + .0001, "ok": True, "payload": {}})
    return trace


def timing_report(measurement, trace):
    # Only timing evidence is supplied here. Missing hardware and transport
    # evidence must still fail overall; those are exercised by the real tool.
    return measurement.summarize(trace, "idle", 100, 100.005, "session")


def test_first_actual_dispatch_lateness_does_not_shift_nominal_window(measurement):
    report = timing_report(measurement, timing_trace(measurement))
    assert report["publication"]["dispatches_in_nominal_window"] == 100
    assert "nominal_window_publication_count_mismatch" not in report["failures"]


def test_missing_publication_slot_is_not_hidden_by_diagnostic_tail(measurement):
    trace = timing_trace(measurement)
    del trace.dispatches[50]
    report = timing_report(measurement, trace)
    assert report["publication"]["dispatches_in_nominal_window"] == 99
    assert "publication_due_slot_mismatch" in report["failures"]


def test_duplicate_due_slot_is_rejected_even_with_correct_dispatch_count(measurement):
    trace = timing_trace(measurement)
    trace.dispatches[50]["due"] = trace.dispatches[49]["due"]
    report = timing_report(measurement, trace)
    assert report["publication"]["dispatches_in_nominal_window"] == 100
    assert "publication_due_slot_mismatch" in report["failures"]


def test_dispatch_after_its_due_slot_is_rejected(measurement):
    trace = timing_trace(measurement)
    trace.dispatches[50]["started"] = trace.dispatches[50]["due"] + .0505
    trace.dispatches[50]["finished"] = trace.dispatches[50]["started"] + .0001
    report = timing_report(measurement, trace)
    assert report["publication"]["dispatches_in_nominal_window"] == 100
    assert "publication_dispatch_outside_due_slot" in report["failures"]


def test_position_reader_requires_v2(measurement):
    observation = {"value": {"azimuth": 1, "elevation": 45}, "quality": "valid",
                   "received_at": "2026-12-01T00:00:00Z", "acquired_at": None,
                   "reason": None, "code": None}
    envelope = {"device_name": measurement.NAME, "category": "mount", "session_id": "session",
                "configuration_revision": 1, "published_at": "2026-12-01T00:00:01Z", "sequence": 1}
    valid = dict(envelope, schema_version="2", data=observation)
    assert measurement.latest_message([(0, json.dumps(valid))]) == valid
    for invalid in (dict(envelope, schema_version="1", **observation),
                    dict(valid, schema_version="3"), dict(valid, schema_version=2),
                    dict(valid, data=[]), dict(valid, data={}), dict(valid, sequence=True)):
        with pytest.raises(ValueError):
            measurement.latest_message([(0, json.dumps(invalid))])


def test_measurement_preserves_nested_timestamps_and_rejects_v1(measurement):
    trace = timing_trace(measurement)
    records = []
    trace.subscribers.append(records)
    for index, row in enumerate(trace.dispatches[1:101], start=1):
        stamp = f"2026-12-01T00:00:00.{index:06d}Z"
        data = {"value": {"azimuth": 0, "elevation": 45}, "quality": "valid",
                "acquired_at": stamp, "received_at": stamp, "reason": None, "code": None}
        row["payload"] = {"configuration_revision": 1, "data": data}
        message = dict(row["payload"], schema_version="2", category="mount",
                       device_name=measurement.NAME, session_id="session",
                       sequence=index, published_at=stamp)
        raw = json.dumps(message).encode()
        trace.publications.append((row["started"], raw))
        records.append((row["finished"], raw))
    result = timing_report(measurement, trace)
    for stream in (result["publication"], result["subscribers"][0]):
        assert stream["distinct_observations"] == 100
        assert stream["distinct_hardware_timestamps"] == 100
        assert stream["quality_counts"] == {"valid": 100}
    assert "publication_changed_observation" not in result["failures"]
    legacy = json.dumps({"schema_version": "1", **data}).encode()
    records[-1] = (records[-1][0], legacy)
    trace.publications[-1] = (trace.publications[-1][0], legacy)
    failures = timing_report(measurement, trace)["failures"]
    assert failures["invalid_publication_message"] == failures["invalid_subscriber_message"] == 1
    with pytest.raises(ValueError):
        asyncio.run(measurement.wait_message(records, lambda m: True, "recovery"))
