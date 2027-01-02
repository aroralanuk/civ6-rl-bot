"""Invented pending-decision receipts. No simulator or archived choices."""
from copy import deepcopy

import pytest

from scripts.av2.choice_turn import validate


END = dict(type="end_turn")
RESEARCH = dict(type="research", tech="mining")
SCOUT = dict(type="produce", city=7, item={"unit": "scout"})
BUY = dict(type="buy", city=7, unit="warrior", formation=0, currency="gold")
PATH = dict(type="move_to", unit=12, to=[3, 5])
ONE = dict(type="move", unit=12, to=[2, 5])
TWO = dict(type="move", unit=12, to=[3, 5])


def unit(x=1, **changes):
    row = dict(id=12, owner=1, kind="warrior", formation=0, pos=[x, 5], moves=float(3-x), linked_to=None)
    return dict(row, **changes)


def board(*units, **changes):
    return dict(dict(turn=19, units=list(units), cities={"7": [1, None]}, gold=250.), **changes)


def movement(x, **changes):
    row = {"turn": 19, "unit": 12, "kind": "warrior", "from": [x, 5], "to": [x+1, 5],
           "remaining": float(2-x), "previous_link": None, "linked_to": None}
    return dict(row, **changes)


def entry(plan, offset, action, status):
    return dict(plan=plan, offset=offset, action=deepcopy(action), status=status)


def step(plan, offset, action, before, after, *, menu=None, refused=False, expansion=False, synthetic=False):
    if menu is None:
        menu = [END, RESEARCH if action == END else action]
    selection = dict(plan=plan, offset=offset, index=menu.index(action), prefix_len=len(menu),
                     expansion=expansion, synthetic=synthetic)
    return dict(selection=selection, action=deepcopy(action), refused=refused, menu=deepcopy(menu),
                before=deepcopy(before), after=deepcopy(after))


def receipt(ledger, steps, **changes):
    attempts = [deepcopy({k: s[k] for k in ("selection", "action", "refused")}) for s in steps]
    report = dict(turn=19, plans=1, ai_clones=1, native_refreshes=0, original_requests=len(ledger),
                  replan_requests=0, unusable=0, overflows=0, rollbacks=0, commits=1, native_mismatches=0,
                  bindings=0, ambiguous=0, cancelled=0, prevented=0, recovered=0, replan_decisions=0,
                  reversals=0, forgotten_moves=0, skipped_conditions=0, expansions=0, arrivals=0,
                  partial=0, synthetic=0, unchanged=0, captures=0, attempts=attempts, movements=[], ledger=ledger)
    return dict(report, **changes), steps


def check(report, steps, variant="V2"):
    return validate(report, steps, seat=1, turn=19, variant=variant)


def replanned():
    # Stock menu lacks the buy. A replan expands a route into two indices
    # and rolls back even on arrival. The next frame recovers with EndTurn.
    ledger = [entry(1, 0, BUY, "unoffered"), entry(1, 1, END, "cancelled"),
              entry(2, 0, PATH, "arrival"), entry(2, 1, END, "cancelled"),
              entry(3, 0, SCOUT, "exact"), entry(3, 1, END, "exact")]
    a, b, c = [board(unit(i)) for i in (1, 2, 3)]
    d = dict(c, produced=[7])
    steps = [step(2, 0, ONE, a, b, expansion=True), step(2, 0, TWO, b, c, expansion=True),
             step(3, 0, SCOUT, c, d), step(3, 1, END, d, dict(d, turn=20))]
    return receipt(ledger, steps, plans=3, ai_clones=3, original_requests=2, replan_requests=4,
                   replan_decisions=4, recovered=2, cancelled=2, unchanged=1, unusable=1, rollbacks=2,
                   expansions=2, arrivals=1, movements=[movement(1), movement(2)], forgotten_moves=2)


@pytest.mark.parametrize("variant", ["L", "R0", "R1", "R2", "V0", "V1", "V2"])
def test_end_alone_at_pending_decision_is_valid(variant):
    ledger = [entry(1, 0, END, "applied" if variant == "L" else "exact")]
    steps = [step(1, 0, END, board(), board(turn=20), menu=[END, BUY])]
    report, steps = receipt(ledger, steps, native_refreshes=int(variant[0] != "V"))
    assert check(report, steps, variant) is None


@pytest.mark.parametrize("variant", ["L", "R0", "V2"])
def test_singleton_end_cancels_the_tail_without_a_submitted_end(variant):
    legacy = variant == "L"
    ledger = [entry(1, 0, ONE, "applied" if legacy else "exact"), entry(1, 1, END, "advanced")]
    steps = [step(1, 0, ONE, board(unit()), board(unit(2)))]
    args = receipt(ledger, steps, commits=int(legacy), rollbacks=int(not legacy),
                   movements=[movement(1)], cancelled=int(not legacy), forgotten_moves=int(not legacy))
    assert check(*args, variant) is None


@pytest.mark.parametrize("variant", ["L", "R0", "V0"])
def test_direct_move_to_is_one_decision_with_no_expansions(variant):
    legacy = variant == "L"
    ledger = [entry(1, 0, PATH, "applied" if legacy else "exact")]
    steps = [step(1, 0, PATH, board(unit()), board(unit(3)), menu=[END, ONE, PATH])]
    report, steps = receipt(ledger, steps, arrivals=int(not legacy),
                            movements=[movement(1, to=[3, 5], remaining=0.)])
    assert check(report, steps, variant) is None
    with pytest.raises(ValueError):
        check(dict(report, arrivals=int(legacy)), steps, variant)


def test_native_mismatch_can_rollback_a_complete_turn_only_in_r():
    args = receipt([entry(1, 0, END, "exact")], [step(1, 0, END, board(), board(turn=20))],
                   native_mismatches=1, commits=0, rollbacks=1)
    assert check(*args, "R0") is None
    with pytest.raises(ValueError):
        check(*args, "V0")


def test_replan_budget_counts_plans_not_attempts_and_keeps_inputs_intact():
    args = replanned()
    initial = deepcopy(args)
    for mode in ("R", "V"):
        assert check(*args, mode+"2") is None
        with pytest.raises(ValueError):
            check(*args, mode+"1")
    assert args == initial


@pytest.mark.parametrize("name", """
    plans ai_clones native_refreshes original_requests replan_requests unusable overflows rollbacks
    commits native_mismatches bindings ambiguous cancelled prevented recovered replan_decisions
    reversals forgotten_moves skipped_conditions expansions arrivals partial synthetic unchanged captures
""".split())
def test_reject_false_counter(name):
    report, steps = replanned()
    report[name] += 1
    with pytest.raises(ValueError):
        check(report, steps)


@pytest.mark.parametrize("record,field,value", [
    ("report", "planning_ns", 0), ("report", "commits", True), ("report", "ledger", []),
    ("report", "turn", 20), ("step", "extra", 0), ("step", "source", "ai_log"),
    ("step", "refused", True), ("step", "menu", [ONE, END]), ("before", "turn", 18),
    ("attempt", "menu", [END, ONE]), ("attempt", "selection", None), ("attempt", "action", TWO),
    ("movement", "remaining", 0.), ("first", "offset", 2), ("first", "plan", 2),
    ("route", "status", "exact"), ("target", "unit", 44), ("target", "to", [9, 5]),
    ("setting", "variant", "V02"), ("setting", "seat", True), ("setting", "turn", 19.),
])
def test_corrupt_or_detached_evidence(record, field, value):
    report, steps = replanned()
    kwargs = dict(seat=1, turn=19, variant="V2")
    records = dict(report=report, step=steps[0], before=steps[0]["before"], setting=kwargs,
                   attempt=report["attempts"][0], movement=report["movements"][0],
                   first=report["ledger"][0], route=report["ledger"][2], target=report["ledger"][2]["action"])
    records[record][field] = value
    with pytest.raises(ValueError):
        validate(report, steps, **kwargs)


def test_every_attempt_and_movement_is_required_in_order():
    report, steps = replanned()
    for bad in (tuple(steps), steps[::-1], steps[:-1], steps + [steps[-1]]):
        with pytest.raises(ValueError):
            check(report, bad)
    with pytest.raises(ValueError):
        check(dict(report, attempts=[]), [])
    with pytest.raises(ValueError):
        check(dict(report, movements=report["movements"][:-1]), steps)
    with pytest.raises(ValueError):
        check(dict(report, commits=0, rollbacks=3), steps)
    del report["partial"]
    with pytest.raises(ValueError):
        check(report, steps)


@pytest.mark.parametrize("offered", [BUY, PATH])
def test_cannot_decline_or_expand_an_offered_order(offered):
    report, steps = replanned()
    steps[0]["menu"].append(offered)
    steps[0]["selection"]["prefix_len"] = report["attempts"][0]["selection"]["prefix_len"] = 3
    with pytest.raises(ValueError):
        check(report, steps)


def test_inactive_tail_cannot_hide_a_later_plan_or_pending_request():
    ledger = [entry(1, 0, SCOUT, "city_changed")]
    steps = [step(1, 0, SCOUT, board(), board(produced=[7]))]
    report, steps = receipt(ledger, steps, commits=0, rollbacks=1)
    assert check(report, steps) is None
    with pytest.raises(ValueError):
        check(dict(report, plans=2, ai_clones=2, rollbacks=2, unchanged=1, unusable=1), steps)
    ledger.append(entry(1, 1, END, "cancelled"))
    with pytest.raises(ValueError):
        check(dict(report, original_requests=2, cancelled=1), steps)


@pytest.mark.parametrize("field,value", [
    ("index", -1), ("index", True), ("index", 2), ("prefix_len", 1), ("plan", 2.0),
    ("offset", False), ("expansion", 1), ("synthetic", 0), ("synthetic", True),
    ("expansion", False), ("offset", 1), ("plan", 0), ("extra", 0),
])
def test_matching_bad_selection_is_still_invalid(field, value):
    report, steps = replanned()
    steps[0]["selection"][field] = report["attempts"][0]["selection"][field] = value
    with pytest.raises(ValueError):
        check(report, steps)


def test_only_the_observed_birth_can_bind_a_projected_order():
    proposed = dict(ONE, unit=1 << 20)
    ledger = [entry(1, 0, BUY, "exact"), entry(1, 1, proposed, "exact"), entry(1, 2, END, "exact")]
    paid, moved = board(unit(), gold=100.), board(unit(2), gold=100.)
    steps = [step(1, 0, BUY, board(), paid), step(1, 1, ONE, paid, moved),
             step(1, 2, END, moved, dict(moved, turn=20))]
    args = receipt(ledger, steps, bindings=1, commits=0, rollbacks=1, movements=[movement(1)], forgotten_moves=1)
    assert check(*args) is None  # A direct Move never increments MoveTo arrivals.
    for changes in ({"id": 13}, {"owner": 0}, {"kind": "scout"}, {"formation": 1}):
        report, bad = deepcopy(args)
        bad[0]["after"]["units"][0].update(changes)
        with pytest.raises(ValueError):
            check(report, bad)
    with pytest.raises(ValueError):
        check(dict(args[0], commits=1, rollbacks=0, forgotten_moves=0), steps)


def test_linked_follower_and_movement_debit_are_in_numeric_id_order():
    escort = unit(id=2, kind="settler", linked_to=12)
    before = board(escort, unit(linked_to=2))
    after = board(dict(escort, pos=[2, 5], moves=1.), unit(2, linked_to=2))
    history = [movement(1, unit=2, kind="settler", previous_link=12, linked_to=12),
               movement(1, previous_link=2, linked_to=2)]
    args = receipt([entry(1, 0, ONE, "exact")], [step(1, 0, ONE, before, after)], movements=history)
    assert check(*args) is None
    history.reverse()
    with pytest.raises(ValueError):
        check(*args)


def test_refused_expansion_charges_both_indices_but_only_one_partial():
    ledger = [entry(1, 0, PATH, "refused"), entry(1, 1, END, "synthetic")]
    a, b = board(unit()), board(unit(2))
    steps = [step(1, 0, ONE, a, b, expansion=True), step(1, 0, TWO, b, b, refused=True, expansion=True),
             step(1, 1, END, b, dict(b, turn=20), synthetic=True)]
    report, steps = receipt(ledger, steps, commits=0, rollbacks=1, partial=1, expansions=2,
                            original_requests=1, synthetic=1, movements=[movement(1)], forgotten_moves=1)
    assert check(report, steps, "R0") is None
    for invalid in (dict(partial=0), dict(unchanged=1)):
        with pytest.raises(ValueError):
            check(dict(report, **invalid), steps, "R0")


def test_refusal_alone_leaves_the_view_unchanged_and_blocks_a_retry():
    ledger = [entry(1, 0, BUY, "refused"), entry(2, 0, END, "exact")]
    steps = [step(1, 0, BUY, board(), board(), refused=True), step(2, 0, END, board(), board(turn=20))]
    report, steps = receipt(ledger, steps, plans=2, ai_clones=2, original_requests=1, replan_requests=1,
                            rollbacks=1, recovered=1, unchanged=1, replan_decisions=1)
    assert check(report, steps, "V1") is None
    with pytest.raises(ValueError):
        check(dict(report, unchanged=0), steps, "V1")
    ledger[1:] = [entry(2, 0, BUY, "refused"), entry(2, 2, END, "synthetic")]
    steps[1:] = [step(2, 0, BUY, board(), board(), refused=True),
                 step(2, 2, END, board(), board(turn=20), synthetic=True)]
    retry = receipt(ledger, steps, plans=2, ai_clones=2, original_requests=1, replan_requests=1,
                    rollbacks=2, commits=0, unchanged=2, synthetic=1, replan_decisions=1)
    with pytest.raises(ValueError, match="retried refusal"):
        check(*retry, "V1")


def test_only_indexed_capture_resolutions_count():
    keep, raze = dict(type="keep_city", city=7), dict(type="raze_city", city=7)
    ledger = [entry(1, 0, BUY, "mandatory"), entry(1, 1, keep, "synthetic"), entry(1, 2, END, "synthetic")]
    pending = board(cities={"7": [1, 0]})
    steps = [step(1, 1, keep, pending, board(), menu=[raze, keep], synthetic=True),
             step(1, 2, END, board(), board(turn=20), synthetic=True)]
    report, steps = receipt(ledger, steps, original_requests=1, commits=0, rollbacks=1, unusable=1,
                            synthetic=2, unchanged=1, captures=1)
    assert check(report, steps, "R0") is None
    with pytest.raises(ValueError):
        check(dict(report, captures=2), steps, "R0")
    steps[0]["after"] = pending
    with pytest.raises(ValueError):
        check(report, steps, "R0")


def test_two_idle_plans_then_a_synthetic_end_are_no_recovery():
    ledger = [entry(2, 0, END, "synthetic")]
    steps = [step(2, 0, END, board(), board(turn=20), synthetic=True)]
    report, steps = receipt(ledger, steps, plans=2, ai_clones=2, original_requests=0, synthetic=1,
                            unusable=2, unchanged=2, rollbacks=2, commits=0)
    assert check(report, steps) is None
    for invalid in (dict(unchanged=1), dict(recovered=1), dict(replan_decisions=1)):
        with pytest.raises(ValueError):
            check(dict(report, **invalid), steps)


def test_open_production_requires_a_verified_city_birth():
    found = dict(type="found_city", unit=8)
    ledger = [entry(1, 0, found, "exact"), entry(1, 1, END, "production_opened"), entry(2, 0, SCOUT, "exact")]
    before = board(unit(id=8, kind="settler"), cities={})
    steps = [step(1, 0, found, before, board()), step(2, 0, SCOUT, board(), board(produced=[7]))]
    report, steps = receipt(ledger, steps, plans=2, ai_clones=2, original_requests=2, replan_requests=1,
                            rollbacks=1, recovered=1, replan_decisions=1, bindings=1)
    assert check(report, steps, "V1") is None
    steps[0]["before"]["cities"] = board()["cities"]
    with pytest.raises(ValueError):
        check(report, steps, "V1")
