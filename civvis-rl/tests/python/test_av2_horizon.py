"""Use the closed controls for openings, with a synthetic paired world transition."""
import gzip
import json
from copy import deepcopy

import pytest

from scripts.av2 import founding, horizon, refresh_controls
from scripts.av2.causes import ROOT

TAG = "av2_horizon case "


def records():
    old = ROOT / "results/action_v2/retry-da0c0c9/founding.txt.gz"
    rows = []
    for line, (key, path, _) in zip(gzip.decompress(old.read_bytes()).decode().splitlines(),
                                     founding._paths(), strict=True):
        case = json.loads(line.removeprefix(founding.TAG))
        wrap = None
        if key == (100123, 1):
            live = case["evidence"]["path"][3]
            pre = dict(turn=1, seat=1, cap=3, stamp=path[3]["before"], strikes=0, sites=[])
            actual = dict(turn=2, seat=0, cap=3, stamp=path[3]["after"], strikes=1, sites=[[2, 4]])
            normalized = dict(actual, strikes=0, sites=[], stamp=live["at_three"][1])
            wrap = dict(before=pre, actual=actual, replay=actual,
                        long_before=dict(pre, cap=250, stamp=live["before"]),
                        long_after=dict(normalized, cap=250, stamp=live["after"]),
                        normalized=normalized, meteor=actual)
        case["evidence"]["path"] = path
        rows.append(dict(case, max_turns=3, wrap=wrap))
    return deepcopy(json.loads(json.dumps(rows)))


def text(rows):
    return "".join(TAG + json.dumps(case, allow_nan=False) + "\n" for case in rows)


@pytest.fixture(scope="module")
def cases():
    return refresh_controls._release()


def test_same_forecast_uses_real_stamps_and_complete_transcript(cases):
    summary = horizon.verify(text(records()), cases)
    assert summary["scope"] == "engineering" and summary["promotion"] == "HOLD"
    assert summary["founding_forecast"] and summary["wrap"]["forecast"]
    assert summary["wrap"]["sufficient"] and summary["wrap"]["extra_sites"] == [[2, 4]]
    assert [row["ai_batches"] for row in summary["rows"]] == [1, 3, 1, 1]
    assert [row["matched"] for row in summary["rows"]] == [True] * 4
    assert [row["isolated"] for row in summary["rows"]] == [[], [], [[3, 9]], [[19, 7]]]
    assert sum(row["offers"] for row in summary["rows"]) == 291


@pytest.mark.parametrize("field", ["game", "visible"])
def test_meteor_can_leave_residual_state_changes(cases, field):
    rows = records()
    wrap = rows[1]["wrap"]
    wrap["meteor"]["stamp"][field] = wrap["before"]["stamp"][field]
    summary = horizon.verify(text(rows), cases)
    assert summary["wrap"]["forecast"] and not summary["wrap"]["sufficient"]
    assert summary["wrap"]["residual"] == [field]


def test_no_impact_is_a_reportable_miss(cases):
    rows = records()
    w = rows[1]["wrap"]
    for side in ("actual", "replay"):
        w[side].update(sites=[], strikes=0)
    w["meteor"] = w["normalized"]
    result = horizon.verify(text(rows), cases)
    assert not result["wrap"]["forecast"] and not result["wrap"]["sufficient"]


def test_coal_is_a_specific_prediction(cases):
    rows = records()
    rows[2]["evidence"]["panels"]["candidates"][0]["resource"] = "iron"
    summary = horizon.verify(text(rows), cases)
    assert not summary["founding_forecast"] and not summary["rows"][2]["same_panels"]


@pytest.mark.parametrize("field", ["seed", "seat", "max_turns", "source", "index", "menu", "stamp",
                                  "site", "closing", "rollbacks", "commits", "missing", "extra",
                                  "reversed", "wrap", "duplicate_wrap", "adjusted", "automatic"])
def test_decision_attribution_cannot_be_reassigned(cases, field):
    rows = records()
    case = rows[2]
    ev = case["evidence"]
    step = ev["path"][0]
    if field in {"seed", "seat", "max_turns"}:
        case[field] = True if field == "seat" else 250
    elif field in {"index", "source"}:
        step[field] = 3 if field == "index" else "fallback"
    elif field == "adjusted":
        step["at_three"] = [step["before"], step["after"]]
    elif field == "menu":
        step["menu"][0], step["menu"][1] = step["menu"][1], step["menu"][0]
    elif field == "stamp":
        step["before"] = step["after"]
    elif field == "site":
        ev["panels"] = rows[3]["evidence"]["panels"]
    elif field == "closing":
        ev["closing"][-1]["status"] = "exact"
    elif field in {"rollbacks", "commits"}:
        ev[field] = not ev[field]
    elif field == "missing":
        rows.pop()
    elif field == "extra":
        rows.append(case)
    elif field == "reversed":
        rows.reverse()
    elif field == "wrap":
        rows[1]["wrap"] = None
    elif field == "duplicate_wrap":
        case["wrap"] = rows[1]["wrap"]
    elif field == "automatic":
        ev["path"].pop(3)
    with pytest.raises(ValueError):
        horizon.verify(text(rows), cases)


@pytest.mark.parametrize(("side", "field", "value"), [
    ("before", "cap", 250), ("replay", "turn", 1), ("actual", "seat", False),
    ("long_after", "turn", True), ("long_before", "sites", [[8, 9]]),
    ("normalized", "strikes", 2), ("normalized", "seat", 1),
    ("meteor", "sites", [[2, 4], [2, 4]]), ("meteor", "sites", [[1, 4]]),
    ("meteor", "strikes", True), ("meteor", "unexpected", 1)])
def test_wrap_integrity(cases, side, field, value):
    rows = records()
    rows[1]["wrap"][side][field] = value
    with pytest.raises(ValueError):
        horizon.verify(text(rows), cases)


@pytest.mark.parametrize("side", ["before", "actual", "replay", "long_before", "long_after", "normalized", "meteor"])
def test_log_identity_required_at_every_treatment(side, cases):
    rows = records()
    rows[1]["wrap"][side]["stamp"]["log"] = "fnv1a64:0000000000000000"
    with pytest.raises(ValueError):
        horizon.verify(text(rows), cases)


def test_control_must_include_simulator_opponent_batches(cases):
    changed = dict(cases)
    k = ("M-V-0-checkpoint", 100139, 0)
    changed[k] = deepcopy(changed[k])
    events = changed[k]["events"]
    events.remove(next(e for e in events if e["arm"] == "V" and e["source"] == "ai_log"))
    with pytest.raises(ValueError):
        horizon.verify(text(records()), changed)


def test_no_removal_is_not_a_null_result(cases):
    rows = records()
    rows[0]["evidence"]["panels"]["candidates"].clear()
    summary = horizon.verify(text(rows), cases)
    assert not summary["rows"][0]["prediction"] and not summary["founding_forecast"]


@pytest.mark.parametrize("pos", [[-2, 4], [25, 4]])
def test_axial_coordinates_include_negative_columns(cases, pos):
    rows = records()
    for name in ("actual", "replay", "meteor"):
        rows[1]["wrap"][name]["sites"] = [pos]
    assert horizon.verify(text(rows), cases)["wrap"]["extra_sites"] == [pos]


@pytest.mark.parametrize("pos", [[-3, 4], [26, 4], [0, 18], [False, 0]])
def test_meteor_must_be_on_the_registered_map(cases, pos):
    rows = records()
    for name in ("actual", "replay", "meteor"):
        rows[1]["wrap"][name]["sites"] = [pos]
    with pytest.raises(ValueError):
        horizon.verify(text(rows), cases)
