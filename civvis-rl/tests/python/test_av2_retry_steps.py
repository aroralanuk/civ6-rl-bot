"""Synthetic V1 pairs at the prevented peace repeat. No archived histories."""
from copy import deepcopy
import json

import pytest

from scripts.av2.retry_steps import analyze
from test_av2_choice_turn import RESEARCH, entry, step, unit
from test_av2_purchase_steps import BUILDER, END, OTHER, PEACE, PLOT, SCOUT


FARM = dict(type="improve", unit=7, improvement="farm")
MOVE = dict(type="move", unit=41, to=[16, 4])
CASES = [
    ("stop", PLOT, SCOUT, dict(scout_queued=True)),
    ("stop", BUILDER, SCOUT, dict(scout_queued=True)),
    ("scout", PLOT, PLOT, dict(debit=25., plot=[18, 4])),
    ("scout", BUILDER, BUILDER, dict(debit=111., birth=41)),
    ("full", PLOT, FARM, dict(farm=[13, 5])),
    ("full", BUILDER, MOVE, dict(moved=41, destination=[16, 4])),
]


def trial(arm, buy, status=None, *, mask=3, automatic=False, charges=2):
    """Leave stamps, counters and unrelated effects to the caller's turn audit."""
    builder = unit(id=7, kind="builder", owner=0, pos=[13, 5])
    state = dict(turn=57 if buy == PLOT else 58, current=0, gold=280., faith=10.,
                 units=[builder], cities={"5": [0, None]})
    steps, proofs, payments, ledger, auto = [], [], [], [], []
    war = dict(at_war=True, peace_until=None, next_deal_id=1, pending_ids=[])
    work = None

    def submit(plan, offset, action, menu, refused=False):
        nonlocal work
        before = deepcopy(state)
        effect = payment = None
        if action == PEACE:
            effect = dict(kind="propose_deal", before=war.copy(), after=war.copy(), duration=8, added=None)
        elif action == SCOUT:
            effect = dict(kind="produce", city=5, before=None, after=None if refused else {"unit": "scout"})
        elif action == buy:
            price = 25. if buy == PLOT else 111.
            payment = dict(city=5, price=price, currency="gold", population=[4, 4], plot=None,
                           debit=0. if refused else price, birth=None)
            state["gold"] -= payment["debit"]
            if buy == PLOT:
                payment["plot"] = dict(owned_tiles=[False, not refused], owner_city=[None, None if refused else 5])
            elif not refused:
                payment["birth"] = 41
                state["units"].append(dict(builder, id=41, pos=[16, 5]))
        elif action == MOVE and not refused:
            state["units"][-1].update(pos=[16, 4], moves=1.)
        elif action == FARM:
            old = dict(improvement=None, charges=charges)
            work = dict(unit=7, pos=[13, 5], owner_city=5, before=old, after=old.copy())
            if not refused:
                work["after"] = dict(improvement="farm", charges=charges-1 or None)
                if charges == 1:
                    state["units"].pop()
                else:
                    builder["moves"] = 0.
        elif action == END:
            state["current"] = 1
        steps.append(step(plan, offset, action, before, state, menu=menu, refused=refused, synthetic=action == END))
        eligible = [a for a in menu if a["type"] in ("choose_dedication", "propose_deal")]
        proofs.append(dict(base=len(menu)-len(eligible), eligible=deepcopy(eligible), effect=effect,
                           error="refusal" if refused else None))
        payments.append(payment)

    civic = dict(type="civic", civic="code_of_laws")
    dedication = dict(type="choose_dedication", dedication="free_inquiry")
    offers = [END, OTHER, SCOUT, buy]
    first = [RESEARCH, civic, dedication, PEACE, SCOUT, buy]
    first += [FARM] if buy == PLOT else [dict(MOVE, unit=1 << 20), dict(FARM, unit=1 << 20)]
    first.append(END)
    cut = {"stop": 4, "scout": 5, "full": 6}[arm]
    menus = [[END, RESEARCH], [END, civic], [END, dedication], offers+[PEACE],
             offers, [END, buy, OTHER], [END, OTHER, FARM if buy == PLOT else MOVE]]
    for i, action in enumerate(first):
        ledger.append(entry(1, i, action, "cancelled" if i >= cut else "refused" if i == 3 else "exact"))
        if i < cut:
            submit(1, i, action, menus[i], refused=i == 3)
    second = [PEACE, *first[cut:]]
    if buy == BUILDER and arm == "full":
        second[1:3] = [MOVE, dict(FARM, unit=41)]
    ledger.append(entry(2, 0, PEACE, "prevented"))
    ledger.append(entry(2, 1, second[1], status or "cancelled"))
    for i, action in enumerate(second[2:], 2):
        ledger.append(entry(2, i, action, "advanced" if automatic else "cancelled"))
    menu = menus[cut]
    if status not in (None, "cancelled", "unit_changed"):
        submit(2, 1, second[1], menu, refused=status == "refused")
        menu = [END, OTHER]
    if automatic:
        auto.append(dict(action=END.copy(), before=deepcopy(state), after=deepcopy(dict(state, current=1)),
                         refused=False))
    else:
        submit(2, len(ledger), END, menu)
        ledger.append(entry(2, len(ledger), END, "synthetic"))
    run = dict(phase="expanded", mask=mask, variant="V1", steps=steps, proofs=proofs, payments=payments,
               automatic=auto, report=dict(plans=2, rollbacks=2, commits=0, ledger=ledger))
    return run if status is None else dict(run, work=work)


def empty(action, status, index=None):
    return dict(submitted=index is not None, index=index, status=status, action=action, scout_queued=False,
                debit=0, plot=None, birth=None, farm=None, moved=None, destination=None)


@pytest.mark.parametrize("arm,buy,action,effect", CASES)
@pytest.mark.parametrize("mask,automatic,status", [(3, False, "exact"), (7, True, "projection_changed")])
def test_only_the_new_order_counts_even_when_verification_fails(arm, buy, action, effect, mask, automatic, status):
    pair = trial(arm, buy, mask=mask), trial(arm, buy, status, mask=mask, automatic=automatic)
    original = deepcopy(pair)
    actual = analyze(*pair, arm)
    assert original == pair
    index = pair[0]["steps"][-1]["menu"].index(action)
    assert json.loads(json.dumps(actual, allow_nan=False)) == dict(empty(action, status, index), **effect)


@pytest.mark.parametrize("arm,buy,action,effect", CASES)
@pytest.mark.parametrize("status", ["cancelled", "unit_changed", "refused"])
def test_negative_outcomes_never_inherit_prefix_credit(arm, buy, action, effect, status):
    control = trial(arm, buy)
    index = control["steps"][-1]["menu"].index(action) if status == "refused" else None
    assert analyze(control, trial(arm, buy, status), arm) == empty(action, status, index)


def test_same_queue_front_does_not_earn_new_scout_credit():
    treated = trial("stop", PLOT, "no_effect")
    treated["proofs"][4]["effect"]["before"] = SCOUT["item"]
    assert analyze(trial("stop", PLOT), treated, "stop") == empty(SCOUT, "no_effect", 2)


def test_last_charge_requires_the_farm_and_removal():
    treated = trial("full", PLOT, "exact", charges=1)
    assert analyze(trial("full", PLOT), treated, "full")["farm"] == [13, 5]
    treated["work"]["after"]["charges"] = 0
    with pytest.raises(ValueError):
        analyze(trial("full", PLOT), treated, "full")
    treated["work"]["after"]["charges"] = None
    after = treated["steps"][6]["after"]
    after["units"].append(unit(id=7, kind="builder", owner=0, pos=[13, 5], moves=0.))
    treated["steps"][-1]["before"] = deepcopy(after)
    with pytest.raises(ValueError):
        analyze(trial("full", PLOT), treated, "full")


def replan(run, offset):
    return next(e for e in run["report"]["ledger"] if e["plan"] == 2 and e["offset"] == offset)


@pytest.mark.parametrize("change", [
    lambda r: r.update(mask=7), lambda r: r.update(variant="V0"), lambda r: r.pop("work"),
    lambda r: r.update(work={}), lambda r: r["report"].update(commits=1, rollbacks=1),
    lambda r: r["report"]["ledger"][6].update(status="exact"),
    lambda r: r["report"]["ledger"][6]["action"].update(unit=41),
    lambda r: replan(r, 0).update(status="unoffered"),
    lambda r: replan(r, 1)["action"].update(unit=7),
    lambda r: replan(r, 2).update(status="exact"),
    lambda r: replan(r, 2)["action"].update(unit=7),
    lambda r: r["steps"][0]["menu"].reverse(), lambda r: r["payments"][5].update(debit=108.),
    lambda r: r["proofs"][4]["effect"].update(before=SCOUT["item"]),
    lambda r: r["steps"][6]["before"].update(gold=0.),
    lambda r: r["steps"][6]["menu"].reverse(), lambda r: r["proofs"][6].update(base=1),
    lambda r: r["steps"][6]["selection"].update(index=1),
    lambda r: r["steps"][6]["selection"].update(offset=2),
    lambda r: r["steps"][6]["selection"].update(plan=1),
    lambda r: r["steps"][6]["selection"].update(expansion=True),
    lambda r: r["steps"][6]["selection"].update(synthetic=True),
    lambda r: r["steps"][-1]["selection"].update(synthetic=False),
    lambda r: r["steps"][-1]["selection"].update(offset=1),
    lambda r: r["steps"][-1]["menu"].append(PEACE), lambda r: r["proofs"][-1]["eligible"].append(PEACE),
    lambda r: r["steps"][-1].update(action=FARM),
    lambda r: r["automatic"].append(r["steps"][-1]),
    lambda r: r["payments"].__setitem__(-1, r["payments"][5]),
])
def test_no_changed_proposal_prefix_selection_or_extra_tail(change):
    treated = trial("full", BUILDER, "exact")
    change(treated)
    with pytest.raises(ValueError):
        analyze(trial("full", BUILDER), treated, "full")


@pytest.mark.parametrize("change", [
    lambda r: r["report"]["ledger"][3].update(status="unoffered"),
    lambda r: r["steps"][3].update(refused=False),
    lambda r: r["steps"][3]["selection"].update(index=0),
    lambda r: r["steps"][3]["after"].update(gold=282.),
    lambda r: r["proofs"][3].update(error=""),
    lambda r: r["proofs"][3]["effect"]["before"].update(at_war=False),
    lambda r: r["steps"][3]["menu"].__setitem__(1, MOVE),
    lambda r: r["steps"][4]["menu"].append(PEACE),
    lambda r: r["steps"][4]["menu"].append(SCOUT),
    lambda r: replan(r, 0).update(status="cancelled"),
    lambda r: replan(r, 0)["action"].update(request_gold=1.),
])
def test_matching_inputs_still_require_a_real_refusal_and_its_removal(change):
    pair = trial("stop", PLOT), trial("stop", PLOT, "exact")
    for run in pair:
        change(run)
    with pytest.raises(ValueError):
        analyze(*pair, "stop")


def test_even_an_unchanged_pending_deal_disqualifies_the_repeat():
    pair = trial("stop", PLOT), trial("stop", PLOT, "exact")
    for run in pair:
        for side in ("before", "after"):
            run["proofs"][3]["effect"][side]["pending_ids"] = [0]
    with pytest.raises(ValueError):
        analyze(*pair, "stop")


def test_first_matching_index_does_not_prove_a_unique_offer():
    pair = trial("full", BUILDER), trial("full", BUILDER, "exact")
    for run in pair:
        choice = run["steps"][6]
        choice["menu"].append(MOVE)
        choice["selection"]["prefix_len"] += 1
        run["proofs"][6]["base"] += 1
    with pytest.raises(ValueError, match="one unmasked"):
        analyze(*pair, "full")


def test_same_changed_peace_terms_cannot_authorize_the_retry():
    pair = trial("full", BUILDER), trial("full", BUILDER, "exact")
    for run in pair:
        for action in (run["steps"][3]["action"], run["steps"][3]["menu"][-1],
                       run["proofs"][3]["eligible"][0], run["report"]["ledger"][3]["action"],
                       replan(run, 0)["action"]):
            action.update(give_gold=1.)
    with pytest.raises(ValueError):
        analyze(*pair, "full")


def test_an_extra_index_fails_even_if_its_ledger_row_still_says_cancelled():
    treated = trial("full", BUILDER, "exact")
    after = treated["steps"][6]["after"]
    improve = replan(treated, 2)["action"]
    treated["steps"].insert(7, step(2, 2, improve, after, after, refused=True))
    treated["proofs"].insert(7, dict(base=2, eligible=[], effect=None, error="refusal"))
    treated["payments"].insert(7, None)
    with pytest.raises(ValueError, match="extra order"):
        analyze(trial("full", BUILDER), treated, "full")


def test_an_unoffered_first_proposal_is_not_refusal_provenance():
    pair = trial("stop", PLOT), trial("stop", PLOT, "exact")
    for run in pair:
        run["report"]["ledger"][3]["status"] = "unoffered"
        for key in ("steps", "payments", "proofs"):
            del run[key][3]
    with pytest.raises(ValueError):
        analyze(*pair, "stop")


def test_same_price_and_menu_do_not_authorize_a_different_plot():
    treated = trial("scout", PLOT, "exact")
    choice = treated["steps"][5]
    choice["action"] = OTHER
    choice["selection"]["index"] = choice["menu"].index(OTHER)
    with pytest.raises(ValueError):
        analyze(trial("scout", PLOT), treated, "scout")


@pytest.mark.parametrize("arm,buy,status,change", [
    ("stop", PLOT, "exact", lambda r: r["proofs"][4]["effect"].update(after=None)),
    ("scout", PLOT, "exact", lambda r: r["payments"][5]["plot"].update(owned_tiles=[False, False])),
    ("scout", PLOT, "refused", lambda r: r["payments"][5]["plot"].update(owner_city=[None, 5])),
    ("scout", BUILDER, "exact", lambda r: r["payments"][5].update(birth=7)),
    ("scout", BUILDER, "exact", lambda r: r["payments"][5].update(debit=108.)),
    ("full", PLOT, "refused", lambda r: r["work"]["after"].update(improvement="farm")),
    ("full", PLOT, "cancelled", lambda r: r.update(work={})),
    ("full", PLOT, "exact", lambda r: r.update(work=None)),
    ("full", PLOT, "exact", lambda r: r["work"].update(extra=True)),
    ("full", PLOT, "exact", lambda r: r["work"].update(owner_city=6)),
    ("full", PLOT, "exact", lambda r: r["work"].update(pos=[18, 4])),
    ("full", PLOT, "exact", lambda r: r["work"].update(unit=41)),
    ("full", PLOT, "exact", lambda r: r["work"]["before"].update(improvement="farm")),
    ("full", PLOT, "exact", lambda r: r["work"]["after"].update(improvement="mine")),
    ("full", PLOT, "exact", lambda r: r["work"]["after"].update(charges=True)),
    ("full", PLOT, "exact", lambda r: r["work"]["after"].update(charges=2)),
    ("full", PLOT, "exact", lambda r: r["work"]["after"].update(charges=None)),
])
def test_reject_unproved_effects(arm, buy, status, change):
    treated = trial(arm, buy, status)
    change(treated)
    with pytest.raises(ValueError):
        analyze(trial(arm, buy), treated, arm)


@pytest.mark.parametrize("buy,change", [
    (PLOT, lambda units: units.clear()),
    (PLOT, lambda units: units[0].update(pos=[18, 4])),
    (PLOT, lambda units: units[0].update(kind="warrior")),
    (BUILDER, lambda units: units[-1].update(moves=2.)),
    (BUILDER, lambda units: units[-1].update(pos=[16, 5])),
    (BUILDER, lambda units: units[-1].update(owner=1)),
    (BUILDER, lambda units: units[0].update(pos=[16, 4])),
])
def test_check_immediate_actor_and_other_units_even_on_failed_verification(buy, change):
    treated = trial("full", buy, "roster_changed")
    after = treated["steps"][6]["after"]
    change(after["units"])
    treated["steps"][-1]["before"] = deepcopy(after)
    with pytest.raises(ValueError):
        analyze(trial("full", buy), treated, "full")


@pytest.mark.parametrize("false_birth", [False, True])
def test_a_real_move_by_an_existing_builder_cannot_use_the_purchase_as_proof(false_birth):
    control, treated = trial("full", BUILDER), trial("full", BUILDER, "exact")
    other = dict(MOVE, unit=7, to=[13, 4])
    for run in (control, treated):
        replan(run, 1)["action"] = other
        run["steps"][6]["menu"][2] = other
        if false_birth:
            run["payments"][5]["birth"] = 7
    move = treated["steps"][6]
    move["action"] = other
    move["after"] = deepcopy(move["before"])
    move["after"]["units"][0].update(pos=other["to"], moves=1.)
    treated["steps"][-1]["before"] = deepcopy(move["after"])
    with pytest.raises(ValueError, match="newborn" if false_birth else "paid Builder"):
        analyze(control, treated, "full")


@pytest.mark.parametrize("status", ["no_effect", "partial"])
def test_unfinished_paid_step_cannot_claim_arrival(status):
    control = trial("full", BUILDER)
    treated = trial("full", BUILDER, status)
    with pytest.raises(ValueError):
        analyze(control, treated, "full")
    move, close = treated["steps"][-2:]
    actor = move["before"]["units"][-1]
    move["after"]["units"][-1] = dict(actor, moves=actor["moves"] if status == "no_effect" else 1.)
    close["before"] = deepcopy(move["after"])
    row = analyze(control, treated, "full")
    assert row["submitted"] and row["moved"] is None and row["destination"] is None
    move["after"]["units"][-1]["moves"] = 4.
    close["before"] = deepcopy(move["after"])
    with pytest.raises(ValueError):
        analyze(control, treated, "full")
