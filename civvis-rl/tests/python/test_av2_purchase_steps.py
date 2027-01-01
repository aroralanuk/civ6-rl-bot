"""Synthetic Accord trials for the 100123/0 post-refusal purchase comparison."""
from copy import deepcopy
import json

import pytest

from scripts.av2.purchase_steps import analyze


END = dict(type="end_turn")
PEACE = dict(type="propose_deal", player=1, peace=True, give_gold=0., request_gold=0.,
             open_borders=False, friendship=False, alliance=None)
SCOUT = dict(type="produce", city=5, item={"unit": "scout"})
PLOT = dict(type="buy_plot", city=5, pos=[18, 4], cost=25.)
BUILDER = dict(type="buy", city=5, currency="gold", unit="builder", formation=0)
OTHER = dict(PLOT, pos=[18, 5])
OFFERS = [END, SCOUT, OTHER, PLOT, BUILDER]


def trial(order=PLOT, scout="cancelled", purchase="cancelled", *, mask=3, variant="V0",
          post=(END, BUILDER, PLOT, OTHER), automatic=False, later=None, later_status="exact",
          birth=32, price=120.):
    """Represent the audited trial without the caller's stamps and accounting counters."""
    steps, automatic_steps, proofs, payments, ledger = [], [], [], [], []
    warrior = dict(id=2, kind="warrior", pos=[15, 5], owner=0, formation=0, moves=2., linked_to=None)
    state = dict(turn=57 if order == PLOT else 58, current=0, gold=281., faith=0., units=[warrior])
    plan = 1

    def request(action, status, menu=None, *, effect=None, after=None, payment=None):
        nonlocal state
        offset = len(ledger) if status == "synthetic" else sum(e["plan"] == plan for e in ledger)
        ledger.append(dict(plan=plan, offset=offset, action=deepcopy(action), status=status))
        if menu is None:
            return
        selection = dict(plan=plan, offset=offset, index=menu.index(action), prefix_len=len(menu),
                         synthetic=status == "synthetic", expansion=False)
        before, state = state, after or state
        steps.append(dict(selection=selection, action=deepcopy(action), menu=deepcopy(list(menu)),
                          before=deepcopy(before), after=deepcopy(state), refused=status == "refused"))
        eligible = [a for a in menu if a["type"] in ("choose_dedication", "propose_deal")]
        proofs.append(dict(base=len(menu)-len(eligible), eligible=deepcopy(eligible), effect=deepcopy(effect),
                           error="declined" if status == "refused" else None))
        payments.append(payment)

    def buy(action, status, menu):
        plot, paid = action["type"] == "buy_plot", status != "refused"
        quote = action["cost"] if plot else price
        debit = quote if paid else 0.
        payment = dict(city=5, currency="gold", price=quote, debit=debit, birth=None, plot=None,
                       population=[4, 4])
        after = dict(state, gold=state["gold"]-debit)
        if plot:
            payment["plot"] = dict(owner_city=[None, 5 if paid else None], owned_tiles=[False, paid])
        elif paid:
            payment["birth"] = birth
            after["units"] = state["units"] + [dict(warrior, kind="builder", id=birth, pos=[16, 5])]
        request(action, status, menu, payment=payment, after=after)

    for action in (dict(type="research", tech="mining"), dict(type="civic", civic="code_of_laws")):
        request(action, "exact", [END, action])
    dedication = dict(type="choose_dedication", dedication="exodus_of_the_evangelists")
    request(dedication, "exact", [END, OTHER, dedication],
            effect=dict(kind="choose_dedication", before=dict(dedications=[], dedication_choices=1),
                        after=dict(dedications=[dedication["dedication"]], dedication_choices=0)))
    war = dict(at_war=True, pending_ids=[], next_deal_id=1, peace_until=None)
    request(PEACE, "refused", OFFERS+[PEACE],
            effect=dict(kind="propose_deal", before=war, after=war.copy(), duration=8, added=None))
    menu = OFFERS
    if scout in ("cancelled", "prevented"):
        request(SCOUT, scout)
    else:
        request(SCOUT, scout, menu, effect=dict(kind="produce", city=5, before=None,
                                                after=None if scout == "refused" else SCOUT["item"]))
        menu = post
    if purchase in ("cancelled", "advanced", "prevented", "unoffered"):
        request(order, purchase)
    else:
        buy(order, purchase, menu)
        menu = [a for a in (END, OTHER, BUILDER) if a != order]
    if order == BUILDER:
        request(dict(type="move", unit=1 << 20, to=[16, 4]), "advanced" if automatic else "cancelled")
    for action in (dict(type="move", unit=2, to=[16, 5]), END):
        request(action, "advanced" if automatic else "cancelled")
    if variant == "V1":
        plan = 2
        if later:
            buy(later, later_status, menu)
            if later_status == "refused":
                menu = [a for a in menu if a != later]
        else:
            request(PEACE, "prevented")
            request(order, "cancelled")
    commits = int(later is not None and later_status == "exact")
    if automatic:
        automatic_steps.append(dict(action=END.copy(), before=deepcopy(state), refused=False,
                                    after=deepcopy(dict(state, current=1))))
    else:
        request(END, "exact" if commits else "synthetic", menu, after=dict(state, current=1))
    return dict(mask=mask, phase="expanded", variant=variant, steps=steps, automatic=automatic_steps,
                payments=payments, proofs=proofs,
                report=dict(ledger=ledger, plans=plan, rollbacks=plan-commits, commits=commits))


@pytest.mark.parametrize("mask", [3, 7])
@pytest.mark.parametrize("variant", ["V0", "V1"])
@pytest.mark.parametrize("order", [PLOT, BUILDER])
def test_exact_next_order_uses_the_new_index_and_immediate_payment(order, variant, mask):
    opts = dict(variant=variant, mask=mask)
    pair = trial(order, **opts), trial(order, "exact", "exact", birth=41, price=125., **opts)
    old = deepcopy(pair)
    result = analyze(*pair)
    assert old == pair
    assert json.loads(json.dumps(result, allow_nan=False)) == dict(
        available=True, refusal_step=3, plan=1, offset=3, scout_index=1, scout_status="exact",
        scout_step=4, scout_queued=True, post_scout_menu=True, purchase=order,
        purchase_index_before=3 if order == PLOT else 4, purchase_index_after=2 if order == PLOT else 1,
        purchase_status="exact", purchase_step=5, paid=True, debit=25. if order == PLOT else 125.,
        plot=[18, 4] if order == PLOT else None, birth=None if order == PLOT else 41, later_purchases=[])


@pytest.mark.parametrize("scout,purchase,queued,attempted,paid", [
    ("cancelled", "cancelled", False, False, False),
    ("prevented", "cancelled", False, False, False),
    ("refused", "cancelled", False, False, False),
    ("sighting", "cancelled", True, False, False),
    ("exact", "prevented", True, False, False),
    ("exact", "refused", True, True, False),
    ("exact", "sighting", True, True, True),
])
@pytest.mark.parametrize("order", [PLOT, BUILDER])
def test_offer_attempt_and_acquisition_are_separate(order, scout, purchase, queued, attempted, paid):
    result = analyze(trial(order), trial(order, scout, purchase))
    assert (result["scout_status"], result["purchase_status"]) == (scout, purchase)
    assert result["scout_step"] == (None if scout in ("cancelled", "prevented") else 4)
    assert result["scout_queued"] is result["post_scout_menu"] is queued
    assert (result["purchase_index_after"] is not None) is queued
    assert result["purchase_step"] == (5 if attempted else None)
    assert result["paid"] is paid
    if not paid:
        assert result["debit"] == 0 and result["plot"] is result["birth"] is None


@pytest.mark.parametrize("order,decoy", [(PLOT, OTHER), (BUILDER, dict(BUILDER, unit="scout"))])
@pytest.mark.parametrize("status", ["cancelled", "unoffered", "advanced"])
def test_absent_purchase_and_missing_menu_after_automatic_close(order, decoy, status):
    automatic = status == "advanced"
    treated = trial(order, "exact", status, post=[END, decoy], automatic=automatic)
    result = analyze(trial(order), treated)
    assert result["scout_queued"] and result["post_scout_menu"] is not automatic
    assert result["purchase_index_before"] is not None
    assert result["purchase_index_after"] is result["purchase_step"] is None
    assert not result["paid"]


@pytest.mark.parametrize("before", [SCOUT["item"], {"unit": "builder"}])
def test_release_requires_an_empty_queue(before):
    treated = trial(PLOT, "exact")
    treated["proofs"][4]["effect"]["before"] = before
    with pytest.raises(ValueError, match="empty queue"):
        analyze(trial(), treated)


@pytest.mark.parametrize("scout,step,index", [("cancelled", 4, 3), ("exact", 5, 2)])
def test_the_same_purchase_on_a_fresh_plan_only_counts_there(scout, step, index):
    result = analyze(trial(variant="V1"), trial(PLOT, scout, variant="V1", later=PLOT))
    assert not result["paid"] and result["purchase_step"] is result["plot"] is None
    assert result["debit"] == 0
    assert result["later_purchases"] == [dict(step=step, plan=2, index=index, action=PLOT,
                                              refused=False, debit=25., plot=[18, 4], birth=None)]


def test_distinct_later_payment_does_not_overwrite_the_first():
    result = analyze(trial(variant="V1"), trial(PLOT, "exact", "exact", variant="V1", later=BUILDER))
    assert result["paid"] and result["plot"] == [18, 4] and result["birth"] is None
    assert result["debit"] == 25.
    assert result["later_purchases"] == [dict(step=6, plan=2, index=2, action=BUILDER,
                                              refused=False, debit=120., birth=32, plot=None)]


def test_later_refusal_cannot_cancel_an_earlier_payment():
    treated = trial(PLOT, "exact", "exact", variant="V1", later=BUILDER, later_status="refused")
    result = analyze(trial(variant="V1"), treated)
    assert result["paid"] and result["debit"] == 25. and result["plot"] == [18, 4]
    assert result["later_purchases"] == [dict(step=6, plan=2, index=2, action=BUILDER,
                                              refused=True, debit=0., birth=None, plot=None)]


def test_plot_cannot_be_acquired_on_a_refusal():
    treated = trial(PLOT, "exact", "refused")
    treated["payments"][5]["plot"].update(owner_city=[None, 5], owned_tiles=[False, True])
    with pytest.raises(ValueError, match="plot changed"):
        analyze(trial(), treated)


def test_another_offered_plot_with_the_same_price_is_not_the_proposed_order():
    treated = trial(PLOT, "exact", "exact")
    step = treated["steps"][5]
    step["action"] = OTHER
    step["selection"]["index"] = step["menu"].index(OTHER)
    with pytest.raises(ValueError, match="continuation request"):
        analyze(trial(), treated)


@pytest.mark.parametrize("change", [
    lambda t: t.update(extra=True), lambda t: t.update(variant="V1"), lambda t: t.update(phase="stock"),
    lambda t: t.update(mask=3.), lambda t: t.update(mask=7),
    lambda t: t["steps"][0]["menu"].reverse(), lambda t: t["proofs"][3].update(error="other"),
    lambda t: t["payments"].__setitem__(0, t["payments"][5]),
    lambda t: t["report"]["ledger"][1].update(status="sighting"),
    lambda t: t["report"]["ledger"][6]["action"].update(unit=3),
    lambda t: t["report"]["ledger"].pop(7),
    lambda t: t["report"]["ledger"][6].update(status="exact"),
    lambda t: t["report"].update(commits=1, rollbacks=0),
    lambda t: t["steps"][4]["menu"].reverse(), lambda t: t["steps"][-1]["menu"].append(PEACE),
    lambda t: t["proofs"][5]["eligible"].append(PEACE),
    lambda t: t["steps"][4]["selection"].update(offset=5), lambda t: t["steps"][4].update(action=OTHER),
    lambda t: t["steps"][4]["before"].update(gold=266.),
    lambda t: t["proofs"][4]["effect"].update(city=6),
    lambda t: t["proofs"][4]["effect"].update(after=None),
    lambda t: t["proofs"][4]["effect"].update(before=SCOUT["item"]),
    lambda t: t["report"]["ledger"][4].update(status="sighting"),
    lambda t: t["steps"][5]["before"].update(current=1),
    lambda t: t["steps"][5]["selection"].update(index=3),
    lambda t: t["steps"][5]["selection"].update(offset=6),
    lambda t: t["steps"][5]["selection"].update(synthetic=True),
    lambda t: t["steps"][5]["selection"].update(expansion=True),
    lambda t: t["steps"][5]["selection"].update(plan=2),
    lambda t: t["steps"][5]["menu"].pop(2),
    lambda t: t["steps"][5].update(action=OTHER),
    lambda t: t["payments"][5].update(debit=24.),
    lambda t: t["payments"][5]["plot"].update(owned_tiles=[False, False]),
    lambda t: t["payments"][5]["plot"].update(owner_city=[None, 6]),
    lambda t: t["payments"][5].update(birth=32),
    lambda t: t["payments"].append(t["payments"][5]),
    lambda t: t["payments"].__setitem__(-1, t["payments"][5]),
    lambda t: t["steps"][-1]["selection"].update(synthetic=False),
])
def test_reject_changed_history_or_unverified_same_plan_claim(change):
    treated = trial(PLOT, "exact", "exact")
    change(treated)
    with pytest.raises(ValueError):
        analyze(trial(), treated)


@pytest.mark.parametrize("change", [
    lambda t: t["payments"][5].update(birth=2),
    lambda t: t["steps"][5]["after"]["units"][-1].update(kind="settler"),
    lambda t: t["steps"][5]["after"]["units"][-1].update(owner=1),
    lambda t: t["steps"][5]["after"]["units"][-1].update(formation=1),
    lambda t: t["steps"][5]["after"]["units"].append(dict(t["steps"][5]["after"]["units"][-1], id=33)),
    lambda t: t["steps"][5]["after"].update(gold=281.),
    lambda t: t["report"]["ledger"][6]["action"].update(unit=32),
])
def test_builder_requires_a_unique_paid_birth_and_unchanged_projected_tail(change):
    treated = trial(BUILDER, "exact", "exact")
    change(treated)
    # Preserve continuity so the payment evidence itself must fail.
    treated["steps"][-1]["before"] = deepcopy(treated["steps"][5]["after"])
    with pytest.raises(ValueError):
        analyze(trial(BUILDER), treated)


@pytest.mark.parametrize("change", [
    lambda t: t["steps"][3].update(refused=False),
    lambda t: t["proofs"][3].update(error=""),
    lambda t: t["report"]["ledger"][4]["action"].update(city=6),
    lambda t: t["report"]["ledger"][5]["action"].update(pos=[18, 5]),
    lambda t: t["report"]["ledger"][5].update(action=BUILDER),
    lambda t: t["steps"][3]["before"].update(current=1),
])
def test_a_matching_bad_control_does_not_define_a_new_assignment(change):
    pair = trial(), trial()
    for run in pair:
        change(run)
    with pytest.raises(ValueError):
        analyze(*pair)


def test_reject_an_extra_physical_submission_even_if_the_tail_still_says_cancelled():
    treated = trial(PLOT, "exact", "exact")
    end = treated["steps"][-1]
    move = treated["report"]["ledger"][6]["action"]
    extra = dict(before=end["before"], after=end["before"], action=move, refused=True, menu=[END, move],
                 selection=dict(plan=1, offset=6, index=1, prefix_len=2, synthetic=False, expansion=False))
    treated["steps"].insert(6, extra)
    treated["proofs"].insert(6, dict(base=2, eligible=[], error="declined", effect=None))
    treated["payments"].insert(6, None)
    with pytest.raises(ValueError, match="continued past"):
        analyze(trial(), treated)


def test_the_same_plot_cannot_be_acquired_again_on_a_later_plan():
    treated = trial(PLOT, "exact", "exact", variant="V1", later=OTHER)
    treated["steps"][6]["menu"][1] = treated["steps"][6]["action"] = PLOT
    treated["report"]["ledger"][8]["action"] = PLOT
    with pytest.raises(ValueError, match="duplicate acquisition"):
        analyze(trial(variant="V1"), treated)
