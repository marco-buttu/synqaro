"""Independent boundary checks for the nominal publication measurement."""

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
