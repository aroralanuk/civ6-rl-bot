"""Synthetic, already audited turn inputs for the engineering comparison."""
from itertools import product
import json

import pytest

from scripts.av2.choice_effects import summarize
from scripts.av2.turn_receipts import COUNTS


KEYS = list(product((100123, 100139), (0, 1), ("blocked", "open")))
PHASES = ("stock", "one", "paid")
VARIANTS = ("L", "R0", "R1", "R2", "V0", "V1", "V2")
BUY = dict(type="buy", city=4, unit="warrior", formation=0, currency="gold")
END = dict(type="end_turn")
HILL = [-1, 2]
MOVE = dict(type="move", unit=8, to=HILL)


def unit(actor=8, pos=(0, 2), **changes):
    return dict(dict(id=actor, owner=0, kind="warrior", formation=0, pos=list(pos),
                     moves=2.0, linked_to=None), **changes)


def step(action, before=(), after=(), *, index=1, refused=False, synthetic=False, plan=1, offset=0):
    menu = [END] if action == END else [END, dict(type="research", tech="mining")][:index] + [action]
    choice = dict(index=index, prefix_len=len(menu), synthetic=synthetic, expansion=False,
                  plan=plan, offset=offset)
    return dict(action=action, selection=choice, refused=refused, menu=menu,
                before=dict(units=list(before), gold=200.0),
                after=dict(units=list(after), gold=40.0 if action == BUY and not refused else 200.0))


def turn(trial, orders, steps, **counts):
    # Keep the executor wire shape. This reducer consumes the checked ledger
    # and plan totals, leaving counter reconciliation to the caller.
    ledger = [dict(plan=p, offset=i, action=a, status=s) for p, i, a, s in orders]
    report = dict.fromkeys(COUNTS - {"planning_ns", "replan_ns", "wall_ns"}, 0)
    report.update(turn=1, plans=1, ledger=ledger, movements=[],
                  attempts=[{k: s[k] for k in ("action", "selection", "refused")} for s in steps])
    report.update(counts)
    trial.update(report=report, steps=steps)
    return trial


def panel():
    rows = []
    for seed, seat, branch in KEYS:
        rows.append(dict(seed=seed, seat=seat, branch=branch, reason="terrain", buy=None,
                         newborn=None, target=None, trials=[]))
        if (seed, seat) != (100139, 1):
            trials = [turn(dict(phase=p, variant=v), [(1, 0, END, "applied" if v == "L" else "exact")],
                           [step(END, index=0)]) for p, v in product(PHASES, VARIANTS)]
            rows[-1].update(reason=None, buy=BUY.copy(), newborn=8, target=HILL.copy(), trials=trials)
    return rows


def case(rows, phase, variant):
    return next(t for t in rows[0]["trials"] if (t["phase"], t["variant"]) == (phase, variant))


def test_complete_zero_panel_keeps_terrain_and_matched_denominators():
    rows = panel()
    result = summarize(rows)
    assert json.loads(json.dumps(result, allow_nan=False)) == result
    assert (result["scope"], result["promotion"]) == ("engineering", "HOLD")
    assert [(p["seed"], p["seat"], p["branch"]) for p in result["prefixes"]] == KEYS
    assert all(p["reason"] == "terrain" and not p["observations"] for p in result["prefixes"][-2:])
    for phase, variant in product(PHASES, VARIANTS):
        cell = result["cells"][phase][variant]
        assert (cell["assigned"], cell["eligible"], cell["decisions"]) == (8, 6, 6)
        assert cell["buy_requested"] == cell["buy_applied"] == cell["moved"] == cell["hill"] == 0
        assert cell["first_requested"] == cell["first_submitted"] == {"end_turn": 6}
        assert cell["first_block"] == {"none": 6}
        pair = result["stock_vs_one"][variant]
        assert pair["matched"] == 6 and not any(pair["delta"].values())
        assert pair["changed_actions"] == pair["changed_indices"] == pair["changed_outcomes"] == 0


def test_cancelled_and_alternate_requests_are_visible_without_purchase_credit():
    rows = panel()
    others = [dict(BUY, **patch) for patch in (dict(city=6), dict(currency="faith"),
                                               dict(formation=1), dict(unit="scout"))]
    others += [dict(type="buy_plot", city=4, pos=HILL, cost=30.0),
               dict(type="buy_district", city=4, district="campus", pos=HILL, currency="gold"),
               dict(type="buy_building", city=4, building="granary", currency="gold")]
    for phase in ("stock", "one"):
        orders = [(1, 0, MOVE, "condition_false"), (1, 1, others[0], "unoffered")]
        orders += [(1, j, a, "cancelled") for j, a in enumerate([BUY, *others[1:]], 2)]
        orders.append((1, len(orders), END, "synthetic"))
        turn(case(rows, phase, "V0"), orders, [step(END, synthetic=True, index=0, offset=len(orders)-1)])
    result = summarize(rows)
    obs = result["prefixes"][0]["observations"]["one"]["V0"]
    assert obs["first_requested"] == MOVE and obs["first_submitted"] == END and obs["first_synthetic"]
    assert obs["first_block"] == dict(plan=1, offset=1, action=others[0], status="unoffered")
    assert obs["buy_requested"] and obs["buy_requests"] == obs["buy_cancelled"] == 1
    assert obs["buy_submitted"] == obs["buy_applied"] == obs["other_buys_applied"] == 0
    assert obs["other_buy_requests"] == len(others) and obs["purchases"][1]["action"] == BUY
    assert result["cells"]["stock"]["V0"]["first_block"] == {"unoffered": 1, "none": 5}


def test_matched_proposals_use_actual_birth_and_immediate_arrival_even_after_remap():
    rows = panel()
    actual = dict(MOVE, unit=11)
    old, born = unit(pos=[2, 1]), unit(11)
    turn(case(rows, "stock", "R0"),
         [(1, 0, BUY, "unoffered"), (1, 1, MOVE, "cancelled"), (1, 2, END, "synthetic")],
         [step(END, index=0, synthetic=True, offset=2)])
    turn(case(rows, "one", "R0"), [(1, 0, BUY, "exact"), (1, 1, MOVE, "sighting"), (1, 2, END, "synthetic")],
         [step(BUY, [old], [old, born], index=2),
          step(actual, [old, born], [old, unit(11, HILL, moves=0.0)], offset=1),
          step(END, index=0, synthetic=True, offset=2)])
    result = summarize(rows)
    prefix = result["prefixes"][0]
    obs = prefix["observations"]["one"]["R0"]
    assert obs["buy_requested"] and obs["buy_applied"] == obs["buy_submitted"] == 1
    assert obs["actors"] == [11] and obs["moved"] and obs["hill"]
    pair = prefix["stock_vs_one"]["R0"]
    assert pair["first_plan"] == [BUY, MOVE]
    assert pair["differences"][1]["one"]["action"] == actual
    assert pair["differences"][1]["stock"] is None
    assert pair["changed_actions"] and pair["changed_indices"] and pair["changed_outcomes"]
    assert result["stock_vs_one"]["R0"]["delta"]["hill"] == 1


@pytest.mark.parametrize("new", [[], [unit(8), unit(9)], [unit(owner=1)], [unit(kind="scout")]])
def test_missing_or_ambiguous_natural_birth_cannot_use_the_scripted_actor(new):
    rows = panel()
    turn(case(rows, "stock", "L"), [(1, 0, BUY, "unoffered")], [])
    turn(case(rows, "one", "L"), [(1, 0, BUY, "applied")], [step(BUY, [], new)])
    with pytest.raises(ValueError, match="birth"):
        summarize(rows)


def test_later_alternate_purchase_and_scripted_id_do_not_establish_natural_deployment():
    rows = panel()
    other = dict(BUY, currency="faith")
    turn(case(rows, "stock", "R1"), [(1, 0, MOVE, "unoffered"), (1, 1, END, "synthetic")],
         [step(END, synthetic=True, index=0, offset=1)])
    turn(case(rows, "one", "R1"), [(1, 0, MOVE, "unoffered"), (2, 0, other, "exact"), (2, 1, MOVE, "exact")],
         [step(other, [], [unit()], plan=2), step(MOVE, [unit()], [unit(pos=HILL)], plan=2, offset=1)],
         plans=2, recovered=1)
    result = summarize(rows)
    cell = result["cells"]["one"]["R1"]
    assert cell["other_buy_requests"] == cell["other_buys_applied"] == cell["fresh_calls"] == 1
    assert cell["buy_requested"] == cell["buy_applied"] == cell["moved"] == 0
    assert result["prefixes"][0]["stock_vs_one"]["R1"]["first_plan"] == [MOVE]


def test_paid_setup_earns_no_buy_and_extra_calls_include_no_recovery_and_signed_losses():
    rows = panel()
    for variant, to in (("V0", HILL), ("V1", [1, 2])):
        action = dict(MOVE, type="move_to", to=to)
        turn(case(rows, "paid", variant), [(1, 0, action, "exact")],
             [step(action, [unit()], [unit(pos=to, moves=0.0)])])
    turn(case(rows, "paid", "V2"), [(1, 0, MOVE, "unoffered"), (2, 0, MOVE, "prevented"), (3, 0, END, "exact")],
         [step(END, index=0, plan=3)], plans=3, recovered=1)
    result = summarize(rows)
    paid = result["cells"]["paid"]
    assert paid["V0"]["moved"] == paid["V0"]["hill"] == paid["V1"]["moved"] == 1
    assert paid["V1"]["hill"] == paid["V0"]["buy_applied"] == paid["V0"]["buy_requested"] == 0
    delta = result["budgets"]["paid"]
    assert delta["V1-V0"]["moved"] == 0 and delta["V1-V0"]["hill"] == -1
    assert delta["V2-V0"]["fresh_calls"] == 2 and delta["V2-V0"]["recovered"] == 1


@pytest.mark.parametrize("event", [
    step(MOVE, [unit()], [unit(pos=HILL)], refused=True),
    step(MOVE, [unit()], [unit(pos=[1, 2])]),
    step(MOVE, [unit(pos=HILL)], [unit(pos=HILL)]),
    step(MOVE, [], [unit(pos=HILL)]),
    step(MOVE, [unit()], [unit(9, HILL)]),
    step(MOVE, [unit(owner=1)], [unit(pos=HILL)]),
    step(MOVE, [unit()], [unit(pos=HILL, kind="scout")]),
    step(MOVE, [unit()], [unit(pos=HILL, formation=1)]),
    step(dict(MOVE, unit=9), [unit(), unit(9)], [unit(pos=HILL), unit(9, HILL)]),
])
def test_refusal_partial_progress_or_different_actor_is_not_an_arrival(event):
    rows = panel()
    turn(case(rows, "paid", "L"), [(1, 0, event["action"], "refused" if event["refused"] else "applied")],
         [event])
    assert summarize(rows)["cells"]["paid"]["L"]["moved"] == 0


def test_choice_indices_and_refusals_compare_separately_and_buy_requires_application():
    rows = panel()
    for phase, index in (("stock", 1), ("one", 2)):
        turn(case(rows, phase, "L"), [(1, 0, MOVE, "applied")], [step(MOVE, index=index)])
    turn(case(rows, "stock", "R0"), [(1, 0, MOVE, "refused")], [step(MOVE, refused=True)])
    turn(case(rows, "one", "R0"), [(1, 0, MOVE, "exact")], [step(MOVE, [unit()], [unit(pos=HILL)])])
    turn(case(rows, "paid", "R0"), [(1, 0, BUY, "refused")], [step(BUY, refused=True)])
    result = summarize(rows)
    pair = result["stock_vs_one"]["L"]
    assert pair["changed_indices"] == 1 and pair["changed_actions"] == pair["changed_outcomes"] == 0
    pair = result["stock_vs_one"]["R0"]
    assert pair["changed_outcomes"] == 1 and pair["changed_actions"] == pair["changed_indices"] == 0
    paid = result["cells"]["paid"]["R0"]
    assert paid["buy_requested"] == paid["buy_submitted"] == 1 and paid["buy_applied"] == 0


def test_match_requires_whole_first_action_sequence_including_cancelled_suffix():
    rows = panel()
    for phase, action in (("stock", BUY), ("one", dict(BUY, unit="scout"))):
        turn(case(rows, phase, "R0"), [(1, 0, MOVE, "unoffered"), (1, 1, action, "cancelled")], [])
    with pytest.raises(ValueError, match="first plan"):
        summarize(rows)


@pytest.mark.parametrize("damage", [
    lambda r: r.pop(), lambda r: r.reverse(), lambda r: r[0].update(extra=1),
    lambda r: r[0].update(seat=False), lambda r: r[0].update(reason="terrain"),
    lambda r: r[-1].update(reason=None), lambda r: r[-1].update(newborn=8),
    lambda r: r[-1].update(trials=r[0]["trials"]), lambda r: r[0].update(newborn=False),
    lambda r: r[0].update(target=[True, 2]), lambda r: r[0]["buy"].update(currency="faith"),
    lambda r: r[0]["trials"].pop(), lambda r: r[0]["trials"].reverse(),
    lambda r: r[0]["trials"][1].update(variant="L"),
])
def test_reject_incomplete_reordered_or_mislabeled_input(damage):
    rows = panel()
    damage(rows)
    with pytest.raises(ValueError):
        summarize(rows)
