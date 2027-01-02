"""Synthetic public snapshots. No engineering receipts or simulations in pytest."""
from copy import deepcopy

import pytest

from scripts.av2 import choice_turn
from test_av2_birth_steps import trial
from test_av2_choice_turn import receipt


def _turn(status="arrival"):
    run = trial("exact", status)
    for step in run["steps"]:
        for state in [step["before"], step["after"]]:
            state.update(view="a"*64, cities={"5": [0, None]})
    ledger = run["report"]["ledger"]
    watch = {"unit": 28, "kind": "settler", "turn": 51, "from": [5, 8], "to": [4, 9],
             "remaining": 1., "previous_link": None, "linked_to": None}
    run["report"], _ = receipt(ledger, run["steps"], plans=2, turn=51, ai_clones=2,
            rollbacks=2, commits=0, bindings=1, original_requests=11, replan_requests=8,
            replan_decisions=5, cancelled=11, recovered=1, synthetic=1, expansions=1,
            movements=[watch], forgotten_moves=1, arrivals=1, partial=int(status != "arrival"))
    return run


def _check(run, **kw):
    choice_turn.validate(run["report"], run["steps"], seat=0, turn=51, variant="V1", **kw)


@pytest.mark.parametrize("status", ["arrival", "step_changed", "sighting"])
def test_refusal_requires_explicit_two_birth_cut(status):
    run = _turn(status)
    with pytest.raises(ValueError):
        _check(run)
    _check(run, after_peace=(2, 2))
    for cut in [(1, 2), (2, 1), (2, 3)]:
        with pytest.raises(ValueError):
            _check(run, after_peace=cut)


def _sample(missing=False):
    run = _turn("step_changed" if missing else "arrival")
    move = run["steps"][7]
    rival = dict(id=8, owner=1, kind="warrior", pos=[7, 8], moves=0.)

    def snap(state, lost=False):
        units = [{k: u[k] for k in rival} for u in state["units"]]
        return dict(view=state["view"], visible_origins=([27, 28] if lost else [8, 27, 28]),
                    roster=dict(units=units if lost else [rival, *units], cities=[5]))

    before, projected = snap(move["before"]), snap(move["after"])["roster"]
    move["after"]["view"] = run["steps"][8]["before"]["view"] = "b"*64
    after = snap(move["after"], missing)
    diff = dict(field="units.present", id=8, expected={k: rival[k] for k in ("owner", "kind", "pos")},
                observed=None)
    after.update(failure="roster_changed" if missing else None, difference=diff if missing else None)
    step = dict(action=move["action"], selection=move["selection"], before=before,
                projected=projected, immediate=after, pending=after, apply_error=None,
                first_failure="immediate" if missing else None)
    births = []
    for i, uid, reason in [(2, 27, "unexpected_creation"), (3, 28, None)]:
        item = run["steps"][i]
        actual = {k: item["after"]["units"][-1][k] for k in ("id", "pos", "kind")}
        births.append(dict(plan=item["selection"]["plan"], offset=item["selection"]["offset"],
                           projected=[dict(actual, id=1 << 20)], observed=[actual], failure=reason))
    return run, deepcopy(dict(step=step, births=births))


def _analyze(run, audit):
    from scripts.av2.step_audit import projection
    return projection(run, audit, 7)


@pytest.mark.parametrize("missing", [True, False])
def test_loss_of_sight_is_independent_of_physical_arrival(missing):
    run, audit = _sample(missing)
    observed = _analyze(run, audit)
    assert observed["first_failure"] == ("immediate" if missing else None)
    assert observed["lost_sight"] == observed["missing"] == ([8] if missing else [])
    assert observed["pending_checked"] is (not missing)


def test_missing_visible_entity_does_not_imply_loss_of_sight():
    run, audit = _sample(True)
    audit["step"]["immediate"]["visible_origins"].insert(0, 8)
    assert _analyze(run, audit)["lost_sight"] == []


def test_failed_application_does_not_supply_binding_evidence():
    run, audit = _sample(True)
    step = audit["step"]
    step.update(first_failure="apply", projected=None, apply_error="invalid move")
    with pytest.raises(ValueError):
        _analyze(run, audit)
    step["immediate"].update(failure=None, difference=None)
    assert _analyze(run, audit)["first_failure"] == "apply"


def test_unit_disagreement_is_a_different_hypothesis():
    run, audit = _sample(False)
    step = audit["step"]
    step["projected"]["units"][-1]["moves"] = 0.
    step["immediate"].update(failure="unit_changed", difference=dict(
        field="units.moves_left", id=28, expected=0., observed=1.))
    step["first_failure"] = "immediate"
    run["report"]["ledger"][15]["status"] = "step_changed"
    assert _analyze(run, audit)["missing"] == []


@pytest.mark.parametrize("path,value", [
    (("step", "first_failure"), "pending"), (("step", "pending"), None),
    (("step", "selection", "index"), 0), (("step", "action", "unit"), 27),
    (("step", "before", "view"), "b"*64), (("step", "apply_error"), "different"),
    (("step", "immediate", "failure"), "unit_changed"),
    (("step", "immediate", "difference", "id"), 27),
    (("step", "immediate", "difference", "field"), "cities.present"),
    (("step", "immediate", "difference", "observed"), {}),
    (("step", "immediate", "visible_origins"), [27, 27]),
    (("step", "immediate", "visible_origins"), [27, 28, 39]),
    (("step", "immediate", "roster", "units", 1, "pos"), [4, 8]),
    (("step", "projected", "units", 0, "id"), 7),
    (("step", "projected", "units", 1, "id"), 8),
    (("births", 1, "projected", 0, "id"), 1048577),
    (("births", 1, "observed", 0, "id"), 27), (("births", 1, "plan"), 1),
    (("births", 0, "failure"), None), (("births", 0, "projected", 0, "kind"), "settler"),
    (("births",), []), (("step",), None),
])
def test_reject_detached_audit_evidence(path, value):
    run, audit = _sample(True)
    parent = audit
    for key in path[:-1]:
        parent = parent[key]
    parent[path[-1]] = value
    with pytest.raises(ValueError):
        _analyze(run, audit)


def test_same_view_must_have_the_same_readings():
    run, audit = _sample(True)
    second = deepcopy(audit["step"]["immediate"])
    second["visible_origins"].insert(0, 8)
    audit["step"]["pending"] = second
    with pytest.raises(ValueError):
        _analyze(run, audit)


@pytest.mark.parametrize("n", [0, 3, 5])
def test_complete_marker_count(n):
    from scripts.av2.step_audit import extract
    with pytest.raises(ValueError):
        extract("av2_step case {}\n"*n)


@pytest.mark.parametrize("reason,field,uid,expected,observed", [
    ("economy_or_relations_changed", "players.gold", None, 260, 100),
    ("city_changed", "cities.pop", 5, 3, 2),
    ("unit_changed", "units.zoc_stopped", 28, True, False),
    ("unbound_unit", "units.binding", 28, 28, None),
])
def test_first_failure_cannot_skip_visible_unit_fields(reason, field, uid, expected, observed):
    run, audit = _sample()
    step = audit["step"]
    step["projected"]["units"][-1]["moves"] = 0.
    step["immediate"].update(failure=reason, difference=dict(
        field=field, id=uid, expected=expected, observed=observed))
    step["first_failure"] = "immediate"
    run["report"]["ledger"][15]["status"] = "step_changed"
    with pytest.raises(ValueError):
        _analyze(run, audit)


def test_earlier_unit_disagreement_precedes_the_movers_disagreement():
    run, audit = _sample()
    step = audit["step"]
    step["projected"]["units"][-1]["moves"] = 0.
    step["immediate"].update(failure="unit_changed", difference=dict(
        field="units.hp", id=27, expected=87, observed=86))
    step["first_failure"] = "immediate"
    run["report"]["ledger"][15]["status"] = "step_changed"
    assert _analyze(run, audit)["difference"]["id"] == 27
    units = step["projected"]["units"]
    units[0] = dict(units[0], pos=[7, 9])
    with pytest.raises(ValueError):
        _analyze(run, audit)


def test_player_comparison_requires_matching_city_identities():
    run, audit = _sample()
    step = audit["step"]
    step["immediate"].update(failure="economy_or_relations_changed", difference=dict(
        field="players.faith", id=None, expected=46., observed=33.5))
    step["first_failure"] = "immediate"
    run["report"]["ledger"][15]["status"] = "step_changed"
    assert _analyze(run, audit)["difference"]["field"] == "players.faith"
    step["projected"]["cities"] = [6]
    with pytest.raises(ValueError):
        _analyze(run, audit)
