"""Simulated event timings for S2 preflight. No EEG files required."""
import pytest

from eeg_analysis.paradigms import TEMPLATES, evaluate


META = dict(sampling_rate_hz=500, samples=5000, channels=["C3", "C4"], units=["µV", "µV"])
EVENTS = [dict(label="21", sample_index=100), dict(label="22", sample_index=4599),
          dict(label="21", sample_index=4600), dict(label="sync", sample_index=4500)]


def config(**changes):
    settings = dict(template="execution", goal="erp", confirmed=True,
                    stages=TEMPLATES[1]["stages"], lock_stage=1,
                    mapping={"21": "左手", "22": "右手"}, expected=4, channels=["C3"],
                    epoch=[-.2, .8], baseline=[-.2, 0])
    return {**settings, **changes}


def test_counts_are_before_artifact_rejection():
    result = evaluate(config(), META, EVENTS)
    assert result["counts"] == {"左手": 2, "右手": 1}
    assert (result["expected"], result["actual"], result["usable"]) == (4, 3, 2)
    assert result["timeline"][1]["start"] == 0
    assert result["status"] == "process"


def test_no_events_limits_only_event_goals():
    assert evaluate(config(), META, [])["status"] == "blocked"
    assert evaluate(config(goal="erd", template="imagery"), META, [])["status"] == "blocked"
    plan = config(template="rest", stages=TEMPLATES[0]["stages"], lock_stage=0,
                  goal="continuous", epoch=None, baseline=None, mapping={})
    result = evaluate(plan, META, [])
    assert result["status"] == "ready"
    assert result["actual"] is None and result["usable"] is None
    plan["confirmed"] = False
    assert evaluate(plan, META, [])["status"] == "review"


def test_matching_and_channels():
    assert evaluate(config(mapping={}), META, EVENTS)["status"] == "blocked"
    assert evaluate(config(channels=["Cz"]), META, EVENTS)["status"] == "blocked"
    assert evaluate(config(), META, EVENTS[2:])["status"] == "blocked"
    assert evaluate(config(expected=2), META, EVENTS[:2])["status"] == "ready"
    out = evaluate(config(lock_stage=2, expected=2), META, EVENTS[:2])
    assert any("提示阶段" in reason for reason in out["reasons"])
    assert out["status"] == "process"


def test_quality_evidence_is_optional():
    plan = config(expected=2)
    report = dict(coverage_percent=40, items=[dict(id="flat_channels", channels=[])])
    result = evaluate(plan, META, EVENTS[:2], report)
    assert result["status"] == "ready" and "40%" in str(result)
    report["items"][0]["channels"] = ["C4"]
    assert evaluate(plan, META, EVENTS[:2], report)["status"] == "process"
    assert "平坦通道" not in str(evaluate(plan, META, EVENTS[:2]))


@pytest.mark.parametrize("change", [
    {"template": "unknown"}, {"goal": "unknown"}, {"confirmed": "false"},
    {"lock_stage": True}, {"lock_stage": 4}, {"stages": []}, {"expected": -1},
    {"stages": [{"name": "提示", "duration": 0}]}, {"epoch": [0, float("nan")]},
    {"channels": ["C3", "C3"]}, {"baseline": [-1, .1]}, {"mapping": {"21": 1}},
])
def test_malformed_plan(change):
    with pytest.raises(ValueError):
        evaluate(config(**change), META, EVENTS)
