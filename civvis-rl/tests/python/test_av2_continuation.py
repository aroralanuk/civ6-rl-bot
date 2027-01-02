"""Small invented turns only. The published-history join is checked separately."""
from copy import deepcopy
from itertools import product

import pytest

from scripts.av2 import accord, choice_turn, continuation as c
from test_av2_choice_turn import (END, RESEARCH, board, entry, movement, receipt, step, unit)

DEAL = dict(type="propose_deal", player=0, **accord._terms())
SCOUT = dict(type="produce", city=5, item={"unit": "scout"})
GOAL = dict(type="move_to", unit=12, to=[3, 10])
MOVE = dict(GOAL, type="move")


def resumed():
    pieces = [dict(unit(), pos=[4, 10], kind="settler", moves=2.)]
    a = board(*pieces, turn=51, cities={"5": [1, None]})
    b = dict(a, units=[dict(pieces[0], pos=[3, 10], moves=1.)])
    tail = [entry(1, 0, DEAL, "refused"), entry(1, 1, SCOUT, "exact"),
            entry(1, 2, GOAL, "arrival"), entry(1, 3, RESEARCH, "cancelled"),
            entry(1, 4, END, "synthetic")]
    steps = [step(1, 0, DEAL, a, a, refused=True), step(1, 1, SCOUT, a, a),
             step(1, 2, MOVE, a, b, expansion=True),
             step(1, 4, END, b, dict(b, turn=52), synthetic=True)]
    m = {**movement(1), "turn": 51, "kind": "settler", "from": [4, 10], "to": [3, 10]}
    return receipt(tail, steps, turn=51, commits=0, rollbacks=1, expansions=1, arrivals=1,
                   cancelled=1, synthetic=1, original_requests=4, movements=[m], forgotten_moves=1)


def validate(report, steps, **kwargs):
    choice_turn.validate(report, steps, seat=1, turn=51, variant="V0", **kwargs)


def test_same_receipt_rejected_outside_experiment():
    report, steps = resumed()
    with pytest.raises(ValueError, match="suffix"):
        validate(report, steps)
    validate(report, steps, after_peace=(1, 0))
    with pytest.raises(ValueError, match="suffix"):
        validate(report, steps)


@pytest.mark.parametrize("cut", [(1, 1), (2, 0), (True, 0), (1, False), (1, 0, 0)])
def test_wrong_release_position(cut):
    with pytest.raises(ValueError):
        validate(*resumed(), after_peace=cut)


@pytest.mark.parametrize("i,change", [
    (0, {"peace": False}), (0, {"give_gold": 1.}), (0, {"player": 1}),
    (1, {"item": {"unit": "settler"}}), (2, {"type": "move"}),
])
def test_release_is_neither_a_general_skip_nor_another_proposal(i, change):
    r, steps = resumed()
    for a in [r["ledger"][i]["action"], r["attempts"][i]["action"], steps[i]["action"], steps[i]["menu"][1]]:
        a.update(change)
    with pytest.raises(ValueError):
        validate(r, steps, after_peace=(1, 0))


def test_rollback_remains_compulsory():
    r, steps = resumed()
    r.update(commits=1, rollbacks=0, forgotten_moves=0)
    with pytest.raises(ValueError):
        validate(r, steps, after_peace=(1, 0))


def test_prior_interruption_still_cancels_the_move():
    r, steps = resumed()
    r["ledger"][1]["status"] = "sighting"
    with pytest.raises(ValueError, match="suffix"):
        validate(r, steps, after_peace=(1, 0))


def test_a_guard_can_cancel_the_move():
    r, steps = resumed()
    del steps[2], r["attempts"][2]
    r.update(arrivals=0, expansions=0, movements=[], forgotten_moves=0, cancelled=2)
    r["ledger"][2]["status"] = "cancelled"
    validate(r, steps, after_peace=(1, 0))


def history():
    views = [dict(turn=t, view=f"{t:064x}") for t in (49, 50, 51)]
    timing = [dict(v, alive=[True, True], received_dow=int(v["turn"] >= 50),
                   at_war=v["turn"] >= 50, minimum=8) for v in views]
    rows = [dict(state=v, frame={"requests": [dict(action=DEAL)] if v["turn"] >= 50 else []})
            for v in views[1:]]
    return timing, dict(origin=views[0], observations=rows)


KEY = dict(seed=100123, seat=1, branch="open")


def test_public_timing_is_joined_by_view_before_using_retrospective_dates():
    rows, prior = history()
    old = deepcopy(rows)
    out = c.timing(KEY, rows, prior)
    assert rows == old
    assert [r["age_min"] for r in out] == [0, 1]
    assert all(r["first_seen"] == 50 and r["corroborated"] for r in out)
    assert all(r["branch"] == "open" and r["seat"] == 1 for r in out)
    rows[-1]["received_dow"] += 1
    assert c.timing(KEY, rows, prior)[-1]["status"] == "unknown"


@pytest.mark.parametrize("field,value", [
    ("view", "a" * 64), ("turn", 52), ("declared", 50), ("at_war", 1), ("minimum", 7),
])
def test_detached_or_privileged_observation(field, value):
    rows, prior = history()
    rows[-1][field] = value
    with pytest.raises(ValueError):
        c.timing(KEY, rows, prior)


@pytest.mark.parametrize("missing", [0, 1, 2])
def test_every_observation_including_origin_is_required(missing):
    rows, prior = history()
    del rows[missing]
    with pytest.raises(ValueError):
        c.timing(KEY, rows, prior)


def test_cannot_invent_a_proposal_on_a_terrain_exclusion():
    assert c.timing(KEY, [], None) == []
    with pytest.raises(ValueError):
        c.timing(KEY, history()[0], None)


def test_marker_order_and_exhaustion():
    lines = [f'{c.TAG}{{"seed":{s},"seat":{n}}}\n' for s, n in product([100123, 100139], [0, 1])]
    text = "".join(lines)
    assert c.extract("other target\n" + text) == text
    for bad in (text + lines[0], text + "av2_continuation error\n", "".join(lines[1:])):
        with pytest.raises(ValueError):
            c.extract(bad)


def test_authenticate_the_preceding_controls_before_decode(tmp_path, monkeypatch):
    path = tmp_path / "altered.gz"
    path.write_bytes(c.gzip.compress(b"not valid JSON\n"))
    monkeypatch.setattr(c, "CONTROLS", path)
    with pytest.raises(ValueError, match="changed Accord"):
        c.controls()


def predictions():
    return [dict(turn=t, variant=v,
                 recheck=dict(purchases=[dict(refused=False, payment=dict(birth=uid))]),
                 comparison=dict(available=hit, scout_queued=hit, arrived=hit,
                                 objective=[3, 10], birth=uid, plan=plan))
            for t, uid, plan in ((56, 27, 2), (51, 26, 1))
            for v in ("V0", "V1") for hit in [t == 51 or v == "V1"]]


@pytest.mark.parametrize("index,field,value", [
    (1, "available", False), (1, "plan", 1), (2, "scout_queued", False),
    (0, "available", True), (2, "birth", 27), (3, "objective", [3, 11]), (3, "arrived", False),
])
def test_forecast_scored_on_each_assignment(index, field, value):
    pairs = predictions()
    assert c._forecast(pairs)["passed"]
    pairs[index]["comparison"][field] = value
    score = c._forecast(pairs)
    assert not score["passed"] and score["by_assignment"].index(False) == index


def test_a_second_payment_would_miss_the_prediction():
    pairs = predictions()
    pairs[2]["recheck"]["purchases"] *= 2
    assert not c._forecast(pairs)["passed"]


def test_refusal_remains_the_interruption_only_when_released():
    report, _ = resumed()
    entries = report["ledger"]
    assert c._stop(entries, 1, None) == entries[0]
    assert c._stop(entries, 1, (1, 0)) == entries[2]
    assert c.earned.first_break(entries) == entries[0]


@pytest.mark.parametrize("at,status", [(1, "cancelled"), (1, "sighting"),
                                       (2, "cancelled"), (2, "step_changed")])
def test_stop_retains_a_guard_cancellation_or_later_interruption(at, status):
    report, _ = resumed()
    entries = report["ledger"]
    entries[at]["status"] = status
    for later in entries[at+1:-1]:
        later["status"] = "cancelled"
    assert c._stop(entries, 1, (1, 0)) == entries[at]


def test_another_plan_does_not_inherit_the_recheck():
    report, _ = resumed()
    later = [entry(2, 0, DEAL, "prevented"), entry(2, 1, SCOUT, "cancelled")]
    assert c._stop(report["ledger"] + later, 2, (1, 0)) == later[0]
