"""Synthetic matched receipts for the two births on blocked T51."""
from copy import deepcopy
import json

import pytest

from scripts.av2.birth_steps import analyze


END = dict(type="end_turn")
RITES = dict(type="choose_pantheon", belief="fertility_rites")
BUY = dict(type="buy", currency="gold", city=5, unit="settler", formation=0)
DEDICATION = dict(type="choose_dedication", dedication="exodus_of_the_evangelists")
PEACE = dict(type="propose_deal", player=1, peace=True, give_gold=0., request_gold=0.,
             friendship=False, open_borders=False, alliance=None)
SCOUT = dict(type="produce", city=5, item={"unit": "scout"})
PAID = dict(type="move", unit=28, to=[4, 9])
FREE = dict(PAID, unit=27)
ROUTE = dict(PAID, type="move_to", unit=1 << 20)
OFFERS = [END, FREE, PAID, SCOUT]


def trial(scout="cancelled", move="cancelled", *, automatic=False, post=(END, PAID, FREE), actor=PAID):
    """Omit the log stamps and counters audited by the enclosing turn reader."""
    builder = dict(id=27, kind="builder", owner=0, pos=[4, 8], formation=0, linked_to=None, moves=2.)
    settler = dict(builder, id=28, kind="settler", pos=[5, 8])
    state = dict(current=0, turn=51, gold=260., faith=46., units=[])
    steps, proofs, payments, ledger, auto = [], [], [], [], []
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
                          menu=deepcopy(list(menu)), before=deepcopy(before), after=deepcopy(state)))
        optional = [a for a in menu if a in (RITES, DEDICATION, PEACE)]
        proofs.append(dict(base=len(menu)-len(optional), eligible=deepcopy(optional),
                           effect=deepcopy(effect), error="refusal" if status == "refused" else None))
        payments.append(payment)

    for action in (dict(type="research", tech="mining"), dict(type="civic", civic="code_of_laws")):
        request(action, "exact", [END, action])
    request(RITES, "unexpected_creation", [END, RITES], after=dict(state, units=[builder], faith=33.5),
            effect=dict(kind="choose_pantheon", cost=12.5, before=dict(faith=46., pantheon=None),
                        after=dict(faith=33.5, pantheon="fertility_rites"),
                        free_births=[dict(id=27, kind="builder", owner=0, pos=[4, 8])]))
    # The first projected Settler uses the second handle. Its buy was cancelled.
    builder_move = dict(FREE, to=[5, 8])
    warrior_move = dict(PAID, unit=2, to=[3, 9])
    for action in (BUY, DEDICATION, PEACE, SCOUT, dict(ROUTE, unit=1048577),
                   dict(builder_move, unit=1048576), warrior_move, END):
        request(action, "cancelled")
    plan = 2
    request(BUY, "exact", [END, BUY], after=dict(state, gold=100., units=[builder, settler]),
            payment=dict(price=160., debit=160., population=[3, 2], birth=28, city=5, currency="gold", plot=None))
    request(DEDICATION, "exact", [END, DEDICATION],
            effect=dict(kind="choose_dedication", before=dict(dedications=[], dedication_choices=1),
                        after=dict(dedications=[DEDICATION["dedication"]], dedication_choices=0)))
    war = dict(at_war=True, peace_until=None, next_deal_id=1, pending_ids=[])
    request(PEACE, "refused", OFFERS + [PEACE],
            effect=dict(kind="propose_deal", before=war, after=war.copy(), duration=8, added=None))
    menu = OFFERS
    if scout in ("cancelled", "prevented"):
        request(SCOUT, scout)
    else:
        request(SCOUT, scout, menu, effect=dict(kind="produce", city=5, before=None,
                                                after=None if scout == "refused" else SCOUT["item"]))
        menu = post
    if move in ("cancelled", "advanced", "prevented", "unoffered"):
        request(ROUTE, move)
    else:
        units = [dict(u, pos=actor["to"], moves=1.) if u["id"] == actor["unit"] else u for u in state["units"]]
        request(ROUTE, move, menu, actual=actor, after=state if move == "refused" else dict(state, units=units))
        menu = [END, FREE]
    for action in (builder_move, warrior_move, END):
        request(action, "advanced" if automatic else "cancelled")
    if automatic:
        auto.append(dict(action=END.copy(), before=deepcopy(state), after=deepcopy(dict(state, current=1)),
                         refused=False))
    else:
        request(END, "synthetic", menu, after=dict(state, current=1))
    return dict(mask=7, variant="V1", phase="expanded", steps=steps, proofs=proofs, payments=payments,
                automatic=auto, report=dict(ledger=ledger, plans=2, rollbacks=2, commits=0))


@pytest.mark.parametrize("status", ["arrival", "sighting", "step_changed"])
@pytest.mark.parametrize("automatic", [False, True])
def test_reused_handle_resolves_to_paid_birth_in_plan_two(status, automatic):
    pair = trial(), trial("exact", status, automatic=automatic)
    original = deepcopy(pair)
    result = analyze(*pair)
    assert pair == original
    assert json.loads(json.dumps(result, allow_nan=False)) == dict(
        available=True, refusal_step=5, plan=2, offset=2, free_step=2, free_birth=27, free_origin=[4, 8],
        buy_step=3, birth=28, debit=160., handle=1048576, origin=[5, 8], objective=[4, 9],
        scout_index=3, scout_status="exact", scout_step=6, scout_queued=True, post_scout_menu=True,
        builder_index_before=1, builder_index_after=2, move_index_before=2, move_index_after=1,
        move_status=status, move_step=7, arrived=True)


@pytest.mark.parametrize("scout,move,queued,offered,attempted", [
    ("cancelled", "cancelled", False, None, False),
    ("prevented", "cancelled", False, None, False),
    ("refused", "cancelled", False, None, False),
    ("sighting", "cancelled", True, 1, False),
    ("exact", "prevented", True, 1, False),
    ("exact", "refused", True, 1, True),
])
def test_non_recovery_preserves_the_last_observed_menu(scout, move, queued, offered, attempted):
    result = analyze(trial(), trial(scout, move))
    assert (result["scout_status"], result["move_status"]) == (scout, move)
    assert result["scout_step"] == (None if scout in ("cancelled", "prevented") else 6)
    assert result["scout_queued"] is result["post_scout_menu"] is queued
    assert result["move_index_after"] == offered and result["move_step"] == (7 if attempted else None)
    assert not result["arrived"]


def test_offered_builder_only_and_automatic_close_are_distinct():
    result = analyze(trial(), trial("exact", "cancelled", post=[END, FREE]))
    assert result["scout_queued"] and result["post_scout_menu"] and result["builder_index_after"] == 1
    assert result["move_index_after"] is None and not result["arrived"]
    result = analyze(trial(), trial("exact", "advanced", automatic=True))
    assert result["scout_queued"] and not result["post_scout_menu"] and not result["arrived"]
    assert result["builder_index_after"] is result["move_index_after"] is None


def test_already_queued_scout_is_not_a_queue_change():
    treated = trial("no_effect")
    treated["proofs"][6]["effect"]["before"] = SCOUT["item"]
    result = analyze(trial(), treated)
    assert result["scout_step"] == 6 and not result["scout_queued"] and not result["arrived"]


def test_an_offered_builder_step_to_the_same_tile_cannot_count():
    with pytest.raises(ValueError):
        analyze(trial(), trial("exact", "arrival", actor=FREE))


@pytest.mark.parametrize("change", [
    lambda t: t.update(mask=3), lambda t: t.update(phase="stock"), lambda t: t.update(variant="V0"),
    lambda t: t["report"].update(commits=1, rollbacks=1),
    lambda t: t["report"]["ledger"][7]["action"].update(unit=1048576),
    lambda t: t["report"]["ledger"][8].update(status="prevented"),
    lambda t: t["report"]["ledger"][17]["action"].update(to=[4, 9]),
    lambda t: t["report"]["ledger"][16].update(status="exact"),
    lambda t: t["report"]["ledger"].pop(18),
    lambda t: t["steps"][1]["menu"].reverse(),
    lambda t: t["payments"][3].update(price=160),
    lambda t: t["proofs"][5].update(error="changed"),
    lambda t: t["steps"][6]["menu"].reverse(),
    lambda t: t["steps"][-1]["menu"].append(PEACE),
    lambda t: t["proofs"][7]["eligible"].append(PEACE),
    lambda t: t["steps"][6]["selection"].update(index=2),
    lambda t: t["proofs"][6]["effect"].update(after=None),
    lambda t: t["proofs"][6]["effect"].update(before=SCOUT["item"]),
    lambda t: t["report"]["ledger"][14].update(status="sighting"),
    lambda t: t["steps"][7]["before"]["units"][1].update(moves=1.),
    lambda t: t["steps"][7]["selection"].update(index=2),
    lambda t: t["steps"][7]["selection"].update(expansion=False),
    lambda t: t["steps"][7]["selection"].update(plan=1),
    lambda t: t["steps"][7]["after"]["units"][1].update(pos=[5, 8]),
    lambda t: t["steps"][7]["after"]["units"][1].update(moves=2.),
    lambda t: t["steps"][7]["after"]["units"][1].update(kind="builder"),
    lambda t: t["payments"].__setitem__(7, t["payments"][3]),
    lambda t: t["steps"].insert(8, deepcopy(t["steps"][7])),
    lambda t: t["steps"][-1].update(action=FREE),
    lambda t: t["steps"][-1]["selection"].update(synthetic=False),
])
def test_reject_changed_history_or_extra_or_unverified_steps(change):
    treated = trial("exact", "step_changed")
    change(treated)
    with pytest.raises(ValueError):
        analyze(trial(), treated)


@pytest.mark.parametrize("change", [
    lambda t: t["steps"][2]["action"].update(belief="religious_settlements"),
    lambda t: t["proofs"][2]["effect"].update(free_births=[]),
    lambda t: t["payments"][3].update(birth=27),
    lambda t: t["payments"][3].update(price=150., debit=150.),
    lambda t: t["steps"][5].update(refused=False),
    lambda t: t["steps"][5]["selection"].update(synthetic=True),
    lambda t: t["proofs"][5].update(error=""),
    lambda t: t["proofs"][5]["effect"]["after"].update(at_war=False),
    lambda t: t["report"]["ledger"][15]["action"].update(unit=1048577),
    lambda t: t["report"]["ledger"][15]["action"].update(to=[6, 8]),
])
def test_even_matching_evidence_must_establish_both_births_and_the_refused_offer(change):
    pair = trial(), trial("exact", "arrival")
    for run in pair:
        change(run)
    with pytest.raises(ValueError):
        analyze(*pair)


def test_control_stops_immediately_and_cancels_the_whole_tail():
    for control in (trial("exact", "arrival"), trial("prevented")):
        with pytest.raises(ValueError):
            analyze(control, trial("exact", "arrival"))


@pytest.mark.parametrize("entry", [
    dict(plan=3, offset=0, action=FREE, status="cancelled"),
    dict(plan=2, offset=19, action=END, status="synthetic"),
])
def test_no_third_plan_or_extra_fallback_outside_the_compared_proposals(entry):
    treated = trial("exact", "arrival")
    treated["report"]["ledger"].append(entry)
    with pytest.raises(ValueError):
        analyze(trial(), treated)


def test_only_the_single_paid_expansion_can_change_position_and_neither_order_can_debit():
    for change in (lambda b: b["units"][0].update(pos=[4, 9]), lambda b: b.update(gold=99.)):
        treated = trial("exact", "arrival")
        for board in (treated["steps"][7]["after"], treated["steps"][8]["before"], treated["steps"][8]["after"]):
            change(board)
        with pytest.raises(ValueError):
            analyze(trial(), treated)


def test_expansion_is_not_allowed_when_the_real_route_itself_is_offered():
    with pytest.raises(ValueError):
        analyze(trial(), trial("exact", "arrival", post=[END, PAID, FREE, dict(ROUTE, unit=28)]))
