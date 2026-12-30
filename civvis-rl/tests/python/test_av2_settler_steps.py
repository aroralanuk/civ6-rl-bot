"""Synthetic Accord trials at the peace refusal boundary."""
from copy import deepcopy
import json

import pytest

from scripts.av2.settler_steps import analyze


BUY = dict(type="buy", unit="settler", formation=0, city=5, currency="gold")
PEACE = dict(type="propose_deal", player=0, peace=True, alliance=None, friendship=False,
             open_borders=False, give_gold=0., request_gold=0.)
SCOUT = dict(type="produce", city=5, item={"unit": "scout"})
MOVE = dict(type="move", unit=26, to=[3, 10])
OTHER = dict(MOVE, unit=4)
END = dict(type="end_turn")
OFFERS = [END, MOVE, OTHER, SCOUT]
WAR = dict(next_deal_id=2, at_war=True, peace_until=None, pending_ids=[])


def trial(*, blocked=False, variant="V0", scout="cancelled", move="cancelled", fresh=None, origin=(4, 10)):
    """Keep only the fields needed after the caller's turn and proof audits."""
    steps, ledger, proofs, payments = [], [], [], []
    unit = dict(id=26, owner=1, kind="settler", pos=list(origin), moves=2., formation=0, linked_to=None)
    state = dict(current=1, turn=56 if blocked else 51, gold=170., faith=20.,
                 units=[dict(unit, id=4, kind="warrior", pos=[3, 11])])
    plan = 1

    def request(action, status, menu=None, *, actual=None, after=None, effect=None, payment=None):
        nonlocal state
        offset = len(ledger) if status == "synthetic" else sum(e["plan"] == plan for e in ledger)
        ledger.append(dict(plan=plan, offset=offset, action=deepcopy(action), status=status))
        if menu is None:
            return
        submitted = actual or action
        selection = dict(plan=plan, offset=offset, index=menu.index(submitted), prefix_len=len(menu),
                         synthetic=status == "synthetic", expansion=actual is not None)
        before, state = state, after or state
        steps.append(dict(action=deepcopy(submitted), selection=selection, refused=status == "refused",
                          menu=deepcopy(menu), before=deepcopy(before), after=deepcopy(state)))
        proofs.append(dict(base=len(menu), eligible=[], effect=deepcopy(effect),
                           error="declined" if status == "refused" else None))
        payments.append(payment)

    request(BUY, "sighting" if blocked else "exact", [END, BUY],
            after=dict(state, gold=10., units=state["units"]+[unit]),
            payment=dict(birth=26, price=160., debit=160., population=[4, 3], plot=None,
                         currency="gold", city=5))
    projected = dict(MOVE, type="move_to", unit=1 << 20)
    if blocked:
        for action in (PEACE, SCOUT, projected, OTHER):
            request(action, "cancelled")
        if variant == "V1":
            plan = 2
    menu = OFFERS
    if not blocked or plan == 2:
        request(PEACE, "refused", OFFERS+[PEACE],
                effect=dict(kind="propose_deal", before=WAR, after=WAR, added=None, duration=8))
        if scout in ("cancelled", "unoffered", "prevented"):
            request(SCOUT, scout)
            if scout == "unoffered":
                menu = OFFERS[:-1]
        else:
            queued = scout != "refused"
            request(SCOUT, scout, menu, effect=dict(kind="produce", city=5, before=None,
                                                   after=SCOUT["item"] if queued else None))
            if queued:
                menu = [END, OTHER] if move == "unoffered" else [END, OTHER, MOVE]
        path = dict(projected, unit=26) if blocked else projected
        if move in ("cancelled", "unoffered", "prevented"):
            request(path, move)
        else:
            arrived = dict(unit, pos=MOVE["to"], moves=1.)
            request(path, move, menu, actual=MOVE, after=state if move == "refused" else
                    dict(state, units=[state["units"][0], arrived]))
        request(OTHER, "cancelled")
    if fresh:
        plan = 2
        if scout == "cancelled":
            request(SCOUT, "exact", menu, effect=dict(kind="produce", city=5, before=None, after=SCOUT["item"]))
        units = [dict(u, pos=fresh["to"], moves=u["moves"]-1.) if u["id"] == fresh["unit"] else u
                 for u in state["units"]]
        request(fresh, "exact", [END, fresh], after=dict(state, units=units))
        request(END, "exact", [END, OTHER])
    else:
        if variant == "V1" and plan == 1:
            plan = 2
            request(PEACE, "prevented")
            request(SCOUT, "cancelled")
            request(dict(MOVE, type="move_to"), "cancelled")
        request(END, "synthetic", menu)
    commits = int(fresh is not None)
    report = dict(ledger=ledger, plans=plan, commits=commits, rollbacks=plan-commits)
    return dict(mask=3, phase="expanded", variant=variant, steps=steps, automatic=[],
                payments=payments, proofs=proofs, report=report)


@pytest.mark.parametrize("blocked,variant", [(False, "V0"), (False, "V1"), (True, "V1")])
def test_paid_handle_resolution_and_current_menu(blocked, variant):
    options = dict(blocked=blocked, variant=variant)
    control, treated = trial(**options), trial(**options, scout="exact", move="arrival")
    original = deepcopy([control, treated])
    result = analyze(control, treated)
    assert [control, treated] == original
    assert json.loads(json.dumps(result)) == dict(
        available=True, refusal_step=1, plan=2 if blocked else 1, offset=0 if blocked else 1,
        birth=26, origin=[4, 10], objective=[3, 10], scout_index=3, move_index_before=1,
        scout_status="exact", scout_step=2, scout_queued=True, post_scout_menu=True,
        move_index_after=2, move_status="arrival", move_step=3, arrived=True, later_moves=[])


def test_cancelled_peace_is_unavailable_and_entire_trial_must_match():
    control = trial(blocked=True)
    other = deepcopy(control)
    result = analyze(control, other)
    assert not result["available"] and result["refusal_step"] is None and not result["arrived"]
    other["proofs"][-1]["base"] = 4.0
    with pytest.raises(ValueError):
        analyze(control, other)


@pytest.mark.parametrize("scout,move,queued,offered,arrived", [
    ("cancelled", "cancelled", False, None, False),
    ("prevented", "cancelled", False, None, False),
    ("refused", "cancelled", False, None, False),
    ("sighting", "cancelled", True, 2, False),
    ("exact", "unoffered", True, None, False),
    ("exact", "prevented", True, 2, False),
    ("exact", "refused", True, 2, False),
    ("exact", "sighting", True, 2, True),
])
def test_menu_attempt_and_actual_effect_are_separate(scout, move, queued, offered, arrived):
    result = analyze(trial(), trial(scout=scout, move=move))
    assert (result["scout_status"], result["move_status"]) == (scout, move)
    assert result["scout_queued"] is result["post_scout_menu"] is queued
    assert result["move_index_after"] == offered and result["arrived"] is arrived
    assert result["move_step"] == (3 if move in ("refused", "sighting") else None)


def test_missing_scout_and_unobserved_post_production_menu_are_distinct():
    unavailable = trial(scout="unoffered")
    assert analyze(unavailable, deepcopy(unavailable))["scout_index"] is None
    treated = trial(scout="exact")
    end = treated["steps"].pop()
    treated["automatic"] = [{k: end[k] for k in ("before", "after", "action", "refused")}]
    treated["report"]["ledger"].pop()
    for entry in treated["report"]["ledger"][-2:]:
        entry["status"] = "advanced"
    treated["proofs"].pop()
    treated["payments"].pop()
    result = analyze(trial(), treated)
    assert result["scout_queued"] and not result["post_scout_menu"] and not result["arrived"]


def test_scout_interruption_cannot_release_another_request():
    with pytest.raises(ValueError):
        analyze(trial(), trial(scout="refused", move="prevented"))


def test_fresh_plan_can_commit_and_move_but_cannot_earn_waiver_credit():
    control = trial(variant="V1")
    treated = trial(variant="V1", fresh=MOVE)
    result = analyze(control, treated)
    assert result["scout_step"] is result["move_step"] is None
    assert not result["scout_queued"] and not result["arrived"]
    assert result["later_moves"] == [dict(step=3, plan=2, index=1, origin=[4, 10], to=[3, 10])]
    treated["report"].update(commits=2, rollbacks=0)
    with pytest.raises(ValueError):
        analyze(control, treated)


def test_fresh_moves_track_only_the_paid_actor_and_keep_the_original_arrival():
    control = trial(variant="V1")
    other = analyze(control, trial(variant="V1", fresh=OTHER))
    assert not other["arrived"] and not other["later_moves"]
    fresh = dict(MOVE, to=[2, 10])
    result = analyze(control, trial(variant="V1", scout="exact", move="arrival", fresh=fresh))
    assert result["arrived"] and result["objective"] == [3, 10]
    assert result["later_moves"] == [dict(step=4, plan=2, index=1, origin=[3, 10], to=[2, 10])]


@pytest.mark.parametrize("fresh", [None, dict(MOVE, to=[1, 10])])
def test_a_direct_move_must_be_adjacent_even_if_the_menu_and_board_agree(fresh):
    options = dict(variant="V1", origin=(5, 10) if fresh is None else (4, 10))
    treated = trial(**options, fresh=fresh) if fresh else trial(**options, scout="exact", move="arrival")
    with pytest.raises(ValueError):
        analyze(trial(**options), treated)


@pytest.mark.parametrize("change", [
    lambda t: t.update(variant="V1"), lambda t: t.update(phase="stock"), lambda t: t.update(mask=3.0),
    lambda t: t.update(extra=False), lambda t: t["steps"][0]["before"].update(gold=171.),
    lambda t: t["proofs"][1].update(error="another error"), lambda t: t["payments"][0].update(price=160),
    lambda t: t["report"]["ledger"][4]["action"].update(unit=7),
    lambda t: t["report"]["ledger"].pop(4), lambda t: t["report"]["ledger"][1].update(status="exact"),
    lambda t: t["report"].update(rollbacks=0, commits=1),
    lambda t: t["steps"][2]["menu"].reverse(), lambda t: t["steps"][-1]["menu"].append(PEACE),
    lambda t: t["steps"][2]["before"]["units"][-1].update(pos=[3, 11]),
    lambda t: t["steps"][2]["selection"].update(offset=3), lambda t: t["steps"][2].update(action=OTHER),
    lambda t: t["proofs"][2]["effect"].update(after=None),
    lambda t: t["proofs"][2]["effect"].update(city=6),
    lambda t: t["steps"][3]["selection"].update(index=1), lambda t: t["steps"][3]["menu"].pop(),
    lambda t: t["steps"][3]["selection"].update(synthetic=True),
    lambda t: t["steps"][3]["selection"].update(expansion=False),
    lambda t: t["steps"][3]["before"]["units"][-1].update(moves=0.),
    lambda t: t["steps"][3]["after"]["units"][-1].update(moves=2.),
    lambda t: t["steps"][3]["after"]["units"][-1].update(pos=[4, 10]),
    lambda t: t["steps"][3]["after"]["units"][-1].update(kind="builder"),
    lambda t: t["steps"][3]["after"]["units"][-1].update(owner=0),
    lambda t: t["steps"][3].update(action=OTHER),
    lambda t: t["report"]["ledger"][2].update(status="sighting"),
    lambda t: t["proofs"][2]["effect"].update(before=SCOUT["item"]),
    lambda t: t["report"]["ledger"][4].update(status="exact"),
    lambda t: t["steps"][-1]["selection"].update(synthetic=False),
])
def test_rejects_mismatched_history_or_invalid_waiver(change):
    treated = trial(scout="exact", move="arrival")
    change(treated)
    with pytest.raises(ValueError):
        analyze(trial(), treated)


def test_match_every_proposal_in_the_earlier_interrupted_plan():
    control = trial(blocked=True, variant="V1")
    treated = trial(blocked=True, variant="V1", scout="exact", move="arrival")
    treated["report"]["ledger"][4]["action"]["to"] = [2, 10]
    with pytest.raises(ValueError):
        analyze(control, treated)


@pytest.mark.parametrize("change", [
    lambda t: t["report"]["ledger"][3]["action"].update(unit=4),
    lambda t: t["report"]["ledger"][3]["action"].update(to=[3, 11]),
    lambda t: t["report"]["ledger"][2]["action"].update(city=6),
    lambda t: t["proofs"][1].update(error=None),
    lambda t: t["steps"][1]["after"].update(gold=20.),
    lambda t: t["payments"][0].update(birth=4),
])
def test_matching_bad_evidence_does_not_authorize_the_waiver(change):
    control, treated = trial(), trial(scout="exact", move="arrival")
    for t in (control, treated):
        change(t)
    with pytest.raises(ValueError):
        analyze(control, treated)
