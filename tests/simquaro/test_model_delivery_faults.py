"""Independent framework-only model exercising custom finite delivery effects."""

import pytest

from simquaro.faults import FaultContext, FaultController, FaultDefinition, FaultEffect, FaultRule, Scenario

EVENTS = ("response_ready", "control_phase", "header_ready", "sample_ready")
COMMON = ("response_ready", "control_phase")
DEFINITIONS = (
    FaultDefinition("bad_sample", False, "Corrupt one selected frame.", ("header_ready", "sample_ready")),
    FaultDefinition("short_sample", False, "Truncate one selected frame.", ("sample_ready",)),
    FaultDefinition("bad_header", False, "Corrupt one header.", ("header_ready",)),
    FaultDefinition("sensor_fault", True, "Persistent sensor fault."),
)


def controller(scenario=Scenario()):
    return FaultController(scenario, definitions=DEFINITIONS, events=EVENTS, delivery_events=COMMON)


def test_model_effect_admission_consumption_cancel_and_evidence():
    faults = controller()
    first = faults.schedule("bad_sample", when="sample_ready", times=2)
    second = faults.schedule("bad_sample", when="header_ready")
    common = faults.schedule("disconnect", when="response_ready")
    assert faults.emit(FaultContext("control_phase")) == ()
    assert faults.emit(FaultContext("sample_ready", "one", target="sample"))[0].rule_id == first
    assert faults.snapshot()["last_event"] == {"event": "sample_ready", "session_id": "one",
                                               "request_id": None, "command": None, "target": "sample",
                                               "rule_ids": [first]}
    assert faults.snapshot()["rules"][0]["remaining"] == 1
    faults.cancel(first)
    assert faults.emit(FaultContext("sample_ready")) == ()
    assert faults.emit(FaultContext("header_ready"))[0].rule_id == second
    assert faults.emit(FaultContext("response_ready"))[0].rule_id == common
    assert faults.snapshot()["rules"] == []
    assert faults.snapshot()["active"] == []


@pytest.mark.parametrize("name,event,parameters", [
    ("bad_sample", "response_ready", None), ("disconnect", "sample_ready", None),
    ("short_sample", "header_ready", None), ("unknown", "sample_ready", None),
    ("bad_sample", "sample_ready", {"x": 1}),
])
def test_invalid_schedule_has_no_effect(name, event, parameters):
    faults = controller()
    before = faults.snapshot()
    with pytest.raises(ValueError):
        faults.schedule(name, when=event, parameters=parameters)
    assert faults.snapshot() == before


def test_conflicts_and_scenario_admission():
    rules = (FaultRule("bad_sample", "sample_ready"), FaultRule("short_sample", "sample_ready"))
    with pytest.raises(ValueError):
        controller(Scenario(rules=rules))
    faults = controller(Scenario(rules=(rules[0], FaultRule("bad_header", "header_ready"))))
    before = faults.snapshot()
    with pytest.raises(ValueError):
        faults.schedule("bad_sample", when="sample_ready")
    assert faults.snapshot() == before
    with pytest.raises(ValueError):
        controller(Scenario(initial_faults=(FaultEffect("bad_sample"),)))
    with pytest.raises(ValueError):
        faults.activate("bad_sample")
    with pytest.raises(ValueError):
        faults.clear("bad_sample")
    with pytest.raises(ValueError):
        faults.activation_token("bad_sample")
    with pytest.raises(ValueError):
        faults.validate_delivery_effects((FaultEffect("bad_sample"),))


@pytest.mark.parametrize("definition", [
    FaultDefinition("bad", False, "No events."),
    FaultDefinition("bad", False, "Control event.", ("response_ready",)),
    FaultDefinition("bad", False, "Control phase.", ("control_phase",)),
    FaultDefinition("bad", False, "Unknown event.", ("unknown",)),
    FaultDefinition("bad", False, "Duplicate events.", ("sample_ready", "sample_ready")),
    FaultDefinition("bad", True, "Persistent with delivery event.", ("sample_ready",)),
    FaultDefinition("disconnect", False, "Override.", ("sample_ready",)),
])
def test_invalid_model_definitions(definition):
    with pytest.raises(ValueError):
        FaultController(definitions=(definition,), events=EVENTS, delivery_events=COMMON)


def test_catalog_matches_admission_and_common_defaults():
    faults = controller()
    catalog = {item["name"]: item for item in faults.catalog()}
    assert catalog["bad_sample"]["events"] == ["header_ready", "sample_ready"]
    assert catalog["bad_sample"]["example"] == {"name": "bad_sample", "when": "header_ready"}
    assert catalog["bad_sample"]["parameters"] == {} and not catalog["bad_sample"]["activation_allowed"]
    assert "disconnect" in catalog["bad_sample"]["compatible_with"]
    assert "short_sample" not in catalog["bad_sample"]["compatible_with"]
    assert "short_sample" in catalog["bad_sample"]["compatible_at_distinct_events"]
    assert "bad_header" in catalog["short_sample"]["compatible_with"]
    assert catalog["disconnect"]["events"] == list(COMMON)
    assert "drop_response" not in catalog["disconnect"]["compatible_with"]
    assert "compatible_at_distinct_events" not in catalog["disconnect"]
    assert all("compatible_at_distinct_events" not in item for item in FaultController().catalog())
    # Common rules remain conservatively incompatible even at different hooks.
    faults.schedule("disconnect", when="response_ready")
    with pytest.raises(ValueError):
        faults.schedule("drop_response", when="control_phase")
