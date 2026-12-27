"""Reconcile invented executor receipts without opening an archive or starting a game."""
from collections import Counter
from copy import deepcopy

import pytest

from scripts.av2 import interventions as iv
from scripts.av2.turn_receipts import validate


VARIANTS = iv.contrast_plan()["variants"]
END = dict(type="end_turn")
TECH = dict(type="research", tech="mining")
CIVIC = dict(type="civic", civic="code_of_laws")
SCOUT = dict(type="produce", city=7, item={"unit": "scout"})
KEEP = dict(type="keep_city", city=4)
RAZE = dict(type="raze_city", city=4)
PATH = dict(type="move_to", unit=5, to=[3, 1])
ONE = dict(type="move", unit=5, to=[2, 1])
TWO = dict(type="move", unit=5, to=[3, 1])


def request(plan, offset, action, status):
    return dict(plan=plan, offset=offset, action=deepcopy(action), status=status)


def attempt(plan, offset, action, *, refused=False, expansion=False, synthetic=False):
    selection = dict(plan=plan, offset=offset, index=int(action not in (END, KEEP)),
                     prefix_len=2, synthetic=synthetic, expansion=expansion)
    return dict(selection=selection, action=deepcopy(action), refused=refused)


def movement(step, turn=1):
    return {"from": [step, 1], "to": [step+1, 1], "unit": 5, "kind": "warrior",
            "remaining": float(2-step), "previous_link": None, "linked_to": None, "turn": turn}


def report(ledger, attempts, **changes):
    receipt = dict(turn=1, plans=1, ai_clones=1, native_refreshes=0,
                   original_requests=len(ledger), replan_requests=0, unusable=0, overflows=0,
                   rollbacks=1, commits=0, native_mismatches=0, bindings=0, ambiguous=0,
                   cancelled=0, prevented=0, recovered=0, replan_decisions=0, reversals=0,
                   forgotten_moves=0, skipped_conditions=0, expansions=0, arrivals=0,
                   partial=0, synthetic=0, unchanged=0, captures=0, attempts=attempts,
                   movements=[], ledger=ledger, planning_ns=20, replan_ns=0, wall_ns=70)
    return dict(receipt, **changes)


def fixture(name, receipts, requested, covered, *, raw=False, **coverage):
    """Emit choice events and a matching OutcomeRow in the lab's wire format."""
    settings = VARIANTS[name]
    mode = settings["mode"]
    key = dict(study="screen1", seat=0, seed=760100, replicate=0, opp="Basic", free_cities="Basic",
               opponent_seed_salt=0, max_turns=250, fog_honest=True)
    summary = dict(winner=None, verdict=2, turn=251, cities=[1, 1], score=[4, 6], power=[10., 12.])
    end = dict(alive=[True, True], spend=[0, 0], growth=[1, 1])
    arm = dict(id="N", turns=250, end_cause="turn_cap", victory_type="draw", military_provenance="{}",
               **end, cpu_ns=0, wall_ns=900, counters={}, caps=0, branching=[], overflows=0, replans=0,
               snapshots=[dict(horizon=h, terminal=h == 250, at_risk=True, **end, score=[4, 6],
                               power=[10., 12.], cities=[1, 1]) for h in (25, 50, 100, 150, 250)])
    counters = Counter()
    events, refused = [], []
    decision = 0
    state = dict(game="fnv1a64:"+"1"*16, log="fnv1a64:"+"2"*16, visible="3"*64)

    def emit(turn, status, **changes):
        record = dict(key=key, schema="av2.event/1", arm=mode, sequence=len(events), turn=turn,
                      seat=0, decision=decision, plan=None, frame=None, parent=None, order_offset=0,
                      index=None, prefix_len=0, full_rank=None, source="boundary", origin="observed",
                      action=None, refused=None, error=None, units=[], captures=[], queues=[], resources=[],
                      status=status, end_cause=None, before=state, after=state)
        events.append(deepcopy(dict(record, **changes)))

    for r in receipts:
        turn = r["turn"]
        counters.update({k: v for k, v in r.items() if type(v) is int and k != "turn"})
        counters[f"turns_with_{r['plans']}_plans"] += 1
        for offset, a in enumerate(r["attempts"]):
            s, action = a["selection"], a["action"]
            menu = [KEEP, RAZE] if action in (KEEP, RAZE) else [END, TECH if action == END else action]
            units, captures = [], []
            if a["refused"]:
                refused.append([turn, action])
            elif action in (ONE, TWO):
                x, _ = action["to"]
                u = dict(id=5, type="warrior", owner=0, linked_to=None)
                units = [dict(field="5", before=dict(u, pos=[x-1, 1], moves_left=float(4-x)),
                              after=dict(u, pos=[x, 1], moves_left=float(3-x)))]
            elif action in (KEEP, RAZE):
                captures = [dict(field="4", before=[0, 1], after=[0, None] if action == KEEP else None)]
            after = state if a["refused"] else dict(state, game=f"fnv1a64:{decision:016x}",
                                                     log=f"fnv1a64:{decision:016x}")
            status = "refused" if a["refused"] else "applied"
            emit(turn, ("expansion_" if s["expansion"] else "") + status, order_offset=offset,
                 plan=s["plan"], parent=s["offset"], frame=s["plan"]-1, action=action,
                 prefix_len=2, index=s["index"], full_rank=s["index"], refused=a["refused"],
                 error="blocked" if a["refused"] else None, units=units, captures=captures, after=after,
                 source="fallback" if s["synthetic"] else "learner_attempt",
                 resources=[dict(field="offered_prefix", before=menu, after=None)])
            state = after
            decision += 1
        if r is receipts[-1]:
            emit(251, "terminal", end_cause="turn_cap")
        emit(turn, "teacher_turn", plan=r["plans"], resources=[dict(field="executor", before=None, after=r)])
    if decision:
        if settings["profile"] == "F":
            counters.update(unencoded_choices=decision)
        else:
            counters.update(labels_checked=decision, ambiguous_menus=0, ambiguous_labels=0)
    detail = dict(arm, id=mode, counters=dict(counters), branching=[[2, decision]] if decision else [],
                  replans=sum(r["plans"]-1 for r in receipts))
    cov = dict(requested=requested, covered=covered, produce={}, turns=len(receipts), decisions=decision,
               refusals=deepcopy(refused), move_to_progress=0, capture_fallbacks=0)
    row = dict(key=key, schema="av2.outcome/1", run_sha256="a"*64, variant=name, executor=mode,
               ttm=summary, native=summary, coverage=dict(cov, **coverage), ttm_detail=detail, native_detail=arm)
    if raw:
        return dict(row=row, events=events)
    decisions, reports = iv.transcript(dict(row=row, events=events)) if receipts else ([], {})
    return row, decisions, reports, settings.copy()


def recovered():
    # One refused attempt cancels the original tail. Each later plan recovers
    # only once, even when multiple requests or steps succeed.
    r = report([request(1, 0, TECH, "refused"), request(1, 1, END, "cancelled"),
                request(2, 0, CIVIC, "exact"), request(2, 1, PATH, "arrival"),
                request(2, 2, END, "cancelled"), request(3, 0, SCOUT, "exact"),
                request(3, 1, END, "exact")],
               [attempt(1, 0, TECH, refused=True), attempt(2, 0, CIVIC),
                attempt(2, 1, ONE, expansion=True), attempt(2, 1, TWO, expansion=True),
                attempt(3, 0, SCOUT), attempt(3, 1, END)],
               plans=3, ai_clones=3, original_requests=2, replan_requests=5, cancelled=2,
               replan_decisions=5, recovered=2, expansions=2, arrivals=1, commits=1, rollbacks=2,
               unchanged=1, forgotten_moves=2, movements=[movement(1), movement(2)], replan_ns=12)
    return fixture("F-V-2-fresh", [r], dict(research=1, end_turn=3, civic=1, move_to=1, produce=1),
                   dict(civic=1, produce=1, end_turn=1), produce={"unit:scout": 1}, move_to_progress=1)


def fallback():
    # A declined request, an empty replan, then mandatory and end fallbacks.
    # Fallback offsets count the whole ledger, not the current proposal.
    r = report([request(1, 0, TECH, "mandatory"), request(1, 1, END, "cancelled"),
                request(2, 2, KEEP, "synthetic"), request(2, 3, END, "synthetic")],
               [attempt(2, 2, KEEP, synthetic=True), attempt(2, 3, END, synthetic=True)],
               plans=2, ai_clones=2, rollbacks=2, original_requests=2, unusable=2, cancelled=1,
               unchanged=2, replan_ns=10, synthetic=2, captures=1)
    return fixture("F-R-2-checkpoint", [r], dict(research=1, end_turn=1), {}, capture_fallbacks=1)


def legacy():
    # L inserts the capture before the last logged EndTurn and uses orders.len()
    # as its offset. The next reported turn need not be adjacent.
    r = report([request(1, 0, PATH, "arrival"), request(1, 1, TECH, "unoffered"),
                request(1, 3, KEEP, "synthetic"), request(1, 2, END, "applied")],
               [attempt(1, 0, ONE, expansion=True), attempt(1, 0, TWO, expansion=True),
                attempt(1, 3, KEEP, synthetic=True), attempt(1, 2, END)],
               original_requests=3, commits=1, rollbacks=0, expansions=2, arrivals=1, captures=1,
               movements=[movement(1), movement(2)], synthetic=1)
    later = report([request(1, 0, CIVIC, "applied"), request(1, 1, END, "advanced")],
                   [attempt(1, 0, CIVIC)], turn=3, commits=1, rollbacks=0)
    return fixture("M", [r, later], dict(move_to=1, research=1, end_turn=2, civic=1),
                   dict(move_to=1, end_turn=1, civic=1), move_to_progress=1, capture_fallbacks=1)


@pytest.mark.parametrize("build", [recovered, fallback, legacy, lambda: fixture("M", [], {}, {})])
def test_whole_receipt_checked_without_mutation(build):
    args = build()
    copy = deepcopy(args)
    assert validate(*args) is None
    assert args == copy


@pytest.mark.parametrize("name,status", [
    ("M-R-0-checkpoint", "refused"), ("F-V-0-checkpoint", "sighting"),
    ("M-V-0-checkpoint", "step_changed"), ("F-R-0-checkpoint", "partial"),
    ("M-V-0-checkpoint", "prevented"), ("F-R-0-checkpoint", "reversal"),
])
def test_interrupted_movement_can_make_progress_without_covering_the_request(name, status):
    steps = [attempt(1, 0, ONE, expansion=True)]
    if status == "refused":
        steps.append(attempt(1, 0, TWO, expansion=True, refused=True))
    r = report([request(1, 0, PATH, status), request(1, 1, END, "synthetic")],
               [*steps, attempt(1, 1, END, synthetic=True)], original_requests=1, partial=1,
               synthetic=1, movements=[movement(1)], forgotten_moves=1, expansions=len(steps),
               prevented=int(status == "prevented"), reversals=int(status == "reversal"))
    validate(*fixture(name, [r], dict(move_to=1), {}, move_to_progress=1))


def test_actual_automatic_change_counts_as_covered_but_does_not_recover_a_plan():
    r = report([request(1, 0, TECH, "unoffered"), request(2, 0, CIVIC, "automatic_change"),
                request(2, 2, END, "synthetic")],
               [attempt(2, 0, CIVIC), attempt(2, 2, END, synthetic=True)], plans=2, ai_clones=2,
               original_requests=1, replan_requests=1, replan_decisions=1, rollbacks=2,
               synthetic=1, unchanged=1, unusable=1, replan_ns=8)
    validate(*fixture("M-V-1-checkpoint", [r], dict(research=1, civic=1), dict(civic=1)))


@pytest.mark.parametrize("section,position,field,value", [
    ("choice", 0, "error", None), ("choice", 0, "error", True), ("choice", 0, "error", ""),
    ("choice", 0, "before", {}), ("choice", 0, "refused", 1), ("choice", 0, "status", "applied"),
    ("choice", 1, "status", "exact"), ("choice", 1, "error", "unexpected"),
    ("choice", 1, "source", "fallback"), ("choice", 1, "origin", "reconstructed"),
    ("choice", 1, "seat", 1), ("choice", 1, "turn", 2), ("choice", 1, "arm", "L"),
    ("choice", 1, "decision", True), ("choice", 1, "plan", 1), ("choice", 1, "frame", 2),
    ("choice", 1, "parent", 1), ("choice", 1, "order_offset", 0), ("choice", 1, "full_rank", 0),
    ("choice", 2, "action", TWO), ("choice", 2, "status", "applied"),
    ("attempt", 0, "refused", False), ("attempt", 1, "refused", 0), ("attempt", 1, "action", TECH),
    ("selection", 1, "plan", 1), ("selection", 1, "offset", False),
    ("selection", 2, "prefix_len", 5), ("selection", 2, "index", 0),
    ("selection", 2, "expansion", False), ("selection", 2, "synthetic", True),
    ("ledger", 0, "status", "unoffered"), ("ledger", 1, "status", "exact"),
    ("ledger", 2, "action", TECH), ("ledger", 2, "status", "applied"),
    ("ledger", 2, "plan", True), ("ledger", 2, "offset", 1),
    ("ledger", 3, "action", dict(PATH, unit=6)), ("ledger", 3, "action", dict(PATH, to=[4, 1])),
    ("ledger", 3, "status", "exact"), ("ledger", 3, "status", "unknown"),
    ("movement", 0, "unit", 2), ("movement", 0, "remaining", 9.),
    ("movement", 0, "to", [3, 1]), ("movement", 1, "turn", True),
])
def test_reject_detached_or_mistyped_choice(section, position, field, value):
    args = recovered()
    r = args[2][1]
    records = dict(choice=args[1], attempt=r["attempts"], ledger=r["ledger"], movement=r["movements"],
                   selection=[a["selection"] for a in r["attempts"]])
    records[section][position][field] = value
    with pytest.raises(ValueError):
        validate(*args)


@pytest.mark.parametrize("field", [
    "ai_clones", "plans", "rollbacks", "commits", "expansions", "cancelled", "prevented",
    "recovered", "replan_decisions", "replan_requests", "original_requests", "arrivals",
    "partial", "forgotten_moves", "reversals", "synthetic", "overflows", "unusable",
    "native_mismatches", "native_refreshes", "skipped_conditions", "ambiguous", "captures",
])
def test_consistent_aggregate_cannot_hide_a_false_turn_counter(field):
    args = recovered()
    args[2][1][field] += 1
    args[0]["ttm_detail"]["counters"][field] += 1
    with pytest.raises(ValueError):
        validate(*args)


@pytest.mark.parametrize("fault", [
    "schema", "settings", "mode", "budget", "fresh", "extra", "report_turn", "missing",
    "sparse", "wrong_type", "reordered", "truncated", "tail", "dropped", "phantom",
    "orders", "coverage", "claimed_arrival", "production", "refusals", "progress", "turns",
    "decisions", "branching", "replans", "timing", "plans_histogram", "labels", "shape",
])
def test_bad_joins_and_inconsistent_totals(fault):
    row, choices, reports, settings = recovered()
    r, arm, cov = reports[1], row["ttm_detail"], row["coverage"]
    if fault == "schema":
        row["schema"] = "av2.outcome/0"
    if fault == "settings":
        settings["profile"] = "U"
    if fault == "mode":
        row["executor"] = "L"
    if fault == "budget":
        settings["extra"] = 1
    if fault == "fresh":
        settings["fresh_per_turn"] = 1
    if fault == "extra":
        settings["extra"] = 3
    if fault == "report_turn":
        r["turn"] = True
    if fault == "missing":
        del r["native_mismatches"]
    if fault == "sparse":
        del arm["counters"]["replan_requests"]
    if fault == "wrong_type":
        r["partial"] = False
    if fault == "reordered":
        r["attempts"].reverse()
    if fault == "truncated":
        r["attempts"].pop()
    if fault == "tail":
        r["ledger"].pop()
    if fault == "dropped":
        choices.pop()
    if fault == "phantom":
        choices.append(choices[-1])
    if fault == "orders":
        cov["requested"]["research"] += 1
    if fault == "coverage":
        cov["covered"]["civic"] -= 1
    if fault == "claimed_arrival":
        cov["covered"]["move_to"] = 1
    if fault == "production":
        cov["produce"] = {"unit:warrior": 1}
    if fault == "refusals":
        cov["refusals"] = [[1, CIVIC]]
    if fault == "progress":
        cov["move_to_progress"] = 2
    if fault == "turns":
        cov["turns"] = True
    if fault == "decisions":
        cov["decisions"] = 4
    if fault == "branching":
        arm["branching"] = [[4, 6]]
    if fault == "replans":
        arm["replans"] -= 1
    if fault == "timing":
        arm["counters"]["replan_ns"] += 1
    if fault == "plans_histogram":
        arm["counters"]["turns_with_3_plans"] = 0
    if fault == "labels":
        arm["counters"]["unencoded_choices"] = 0
    if fault == "shape":
        r["attempts"][0]["selection"] = None
    with pytest.raises(ValueError):
        validate(row, choices, reports, settings)


@pytest.mark.parametrize("fault", ["off_plan", "phantom", "retried", "wrong_offset", "priority", "kind", "cap"])
def test_fallback_is_not_proposal_evidence(fault):
    row, choices, reports, settings = fallback()
    r = reports[1]
    if fault in ("off_plan", "wrong_offset"):
        name, value = ("plan", 1) if fault == "off_plan" else ("offset", 0)
        r["ledger"][2][name] = r["attempts"][0]["selection"][name] = value
        choices[0].update(dict(plan=1, frame=0) if name == "plan" else dict(parent=0))
    if fault in ("phantom", "retried"):
        field = "recovered" if fault == "phantom" else "replan_decisions"
        r[field] = row["ttm_detail"]["counters"][field] = 1
    if fault in ("priority", "kind"):
        action = RAZE if fault == "priority" else TECH
        r["ledger"][2]["action"] = r["attempts"][0]["action"] = choices[0]["action"] = action
        choices[0]["resources"][0]["before"] = [action, KEEP]
    if fault == "cap":
        row["coverage"]["capture_fallbacks"] = 0
    with pytest.raises(ValueError):
        validate(row, choices, reports, settings)


def test_legacy_post_advance_miss_can_still_show_immediate_arrival():
    r = report([request(1, 0, PATH, "partial"), request(1, 1, END, "advanced")],
               [attempt(1, 0, ONE, expansion=True), attempt(1, 0, TWO, expansion=True)],
               expansions=2, movements=[movement(1), movement(2)], arrivals=1, commits=1, rollbacks=0)
    validate(*fixture("M", [r], dict(move_to=1, end_turn=1), {}, move_to_progress=1))


def test_empty_proposals_count_even_when_no_request_has_an_offset():
    r = report([request(2, 0, END, "synthetic")], [attempt(2, 0, END, synthetic=True)],
               plans=2, ai_clones=2, rollbacks=2, original_requests=0, unusable=2,
               synthetic=1, unchanged=2, replan_ns=10)
    validate(*fixture("F-R-2-checkpoint", [r], {}, {}))
    for bad in (dict(plans=0, ai_clones=0, rollbacks=0), dict(unchanged=1),
                dict(plans=3, ai_clones=3, rollbacks=3, unusable=3)):
        invalid = dict(deepcopy(r), **bad)
        invalid["ledger"][0]["plan"] = invalid["attempts"][0]["selection"]["plan"] = invalid["plans"]
        with pytest.raises(ValueError):
            validate(*fixture("F-R-2-checkpoint", [invalid], {}, {}))


def test_conditional_skip_needs_no_choice_and_end_alone_can_recover():
    strike = dict(type="ranged", unit=16, target=[3, 4])
    r = report([request(1, 0, SCOUT, "unoffered"), request(2, 0, strike, "condition_false"),
                request(2, 1, END, "exact")], [attempt(2, 1, END)], plans=2, ai_clones=2, commits=1,
               original_requests=1, replan_requests=2, skipped_conditions=1, replan_decisions=1,
               recovered=1, unusable=1, unchanged=1, replan_ns=9)
    validate(*fixture("F-V-1-checkpoint", [r], dict(produce=1, ranged=1, end_turn=1),
                      dict(end_turn=1), produce={"unit:scout": 1}))


def test_replanning_after_a_complete_frame_cannot_manufacture_recovery():
    r = report([request(1, 0, TECH, "exact"), request(2, 0, END, "exact")],
               [attempt(1, 0, TECH), attempt(2, 0, END)], plans=2, ai_clones=2, commits=1,
               original_requests=1, replan_requests=1, recovered=1, replan_decisions=1, replan_ns=7)
    with pytest.raises(ValueError):
        validate(*fixture("F-V-1-checkpoint", [r], dict(research=1, end_turn=1), dict(research=1, end_turn=1)))


def test_verified_projection_handles_are_local_to_the_creating_frame():
    buy = dict(type="buy", unit="warrior", formation=0, city=7, currency="gold")
    predicted = dict(ONE, unit=1 << 20)
    r = report([request(1, 0, buy, "exact"), request(1, 1, predicted, "exact"), request(1, 2, END, "exact")],
               [attempt(1, 0, buy), attempt(1, 1, ONE), attempt(1, 2, END)],
               bindings=1, movements=[movement(1)], forgotten_moves=1)
    counts = dict(buy=1, move=1, end_turn=1)
    args = fixture("F-V-0-checkpoint", [r], counts, counts)
    born = dict(id=5, type="warrior", owner=0, formation=0, linked_to=None, pos=[1, 1], moves_left=2.)
    args[1][0]["units"] = [dict(field="5", before=None, after=born)]
    args[1][0]["resources"].append(dict(field="gold_faith_0", before=[300., 0.], after=[150., 0.]))
    validate(*args)
    for fault in ("handle", "operand", "kind", "commit"):
        row, choices, reports, settings = deepcopy(args)
        turn = reports[1]
        if fault == "handle":
            choices[0]["units"][0].update(field="6", after=dict(born, id=6))
        if fault == "operand":
            turn["ledger"][1]["action"]["to"] = [4, 1]
        if fault == "kind":
            choices[0]["units"][0]["after"]["type"] = "settler"
        if fault == "commit":
            turn.update(commits=1, rollbacks=0, forgotten_moves=0)
            row["ttm_detail"]["counters"].update(commits=1, rollbacks=0, forgotten_moves=0)
        with pytest.raises(ValueError):
            validate(row, choices, reports, settings)


def test_only_explicit_refusals_are_charged_and_masked():
    r = report([request(1, 0, CIVIC, "refused"), request(1, 1, CIVIC, "refused"),
                request(1, 2, END, "applied")],
               [attempt(1, 0, CIVIC, refused=True), attempt(1, 1, CIVIC, refused=True), attempt(1, 2, END)],
               commits=1, rollbacks=0)
    args = fixture("M-mask_refused-false", [r], dict(civic=2, end_turn=1), dict(end_turn=1))
    args[1][0]["automatic_before"] = [dict(source="ai_log", action=None, refused=None, turn=1, seat=1)]
    validate(*args)
    with pytest.raises(ValueError):
        validate(*fixture("M", [r], dict(civic=2, end_turn=1), dict(end_turn=1)))


def test_empty_legacy_frame_can_fall_back_but_not_replan():
    r = report([request(1, 0, END, "synthetic")], [attempt(1, 0, END, synthetic=True)],
               original_requests=0, commits=1, rollbacks=0, synthetic=1)
    validate(*fixture("M", [r], {}, {}))


def test_fresh_and_checkpoint_variants_cannot_exchange_receipts():
    row, choices, reports, settings = recovered()
    with pytest.raises(ValueError):
        validate(row, choices, reports, dict(settings, fresh_per_turn=False))


def test_arrival_alone_recovers_the_frame_even_when_fallback_selects_end():
    r = report([request(1, 0, SCOUT, "unoffered"), request(2, 0, PATH, "arrival"),
                request(2, 2, END, "synthetic")],
               [attempt(2, 0, ONE, expansion=True), attempt(2, 0, TWO, expansion=True),
                attempt(2, 2, END, synthetic=True)], original_requests=1, replan_requests=1,
               plans=2, ai_clones=2, rollbacks=2, unchanged=1, unusable=1,
               expansions=2, arrivals=1, recovered=1, replan_decisions=2, replan_ns=6,
               movements=[movement(1), movement(2)], forgotten_moves=2, synthetic=1)
    validate(*fixture("F-V-1-checkpoint", [r], dict(produce=1, move_to=1), {},
                      produce={"unit:scout": 1}, move_to_progress=1))


def test_capture_chain_counts_the_automatic_prefix_only():
    row, choices, reports, settings = legacy()
    auto = dict(source="automatic", action=KEEP, refused=False, turn=1, seat=0)
    choices[3]["automatic_before"] = [auto, dict(source="ai_log", action=None, refused=None)]
    reports[1]["captures"] = row["ttm_detail"]["counters"]["captures"] = 2
    validate(row, choices, reports, settings)
    auto["refused"] = True
    with pytest.raises(ValueError):
        validate(row, choices, reports, settings)


def test_request_inspection_limit_excludes_legacy_and_fallback():
    def long_frame(n, legacy):
        orders = [request(1, i, SCOUT, "unoffered" if legacy or not i else "cancelled") for i in range(n)]
        r = report([*orders, request(1, n, END, "synthetic")], [attempt(1, n, END, synthetic=True)],
                   original_requests=n, synthetic=1, cancelled=0 if legacy else n-1,
                   unusable=int(not legacy), unchanged=int(not legacy), commits=int(legacy),
                   rollbacks=int(not legacy), overflows=int(not legacy))
        return fixture("M" if legacy else "M-R-0-checkpoint", [r], dict(produce=n), {},
                       produce={"unit:scout": n})
    validate(*long_frame(257, True))
    validate(*long_frame(256, False))
    with pytest.raises(ValueError):
        validate(*long_frame(257, False))


def test_expansion_limit_is_per_corrected_request_only():
    def path(n, legacy):
        target = dict(PATH, to=[n+1, 1])
        moves = [dict(ONE, to=[x+2, 1]) for x in range(n)]
        r = report([request(1, 0, target, "arrival"), request(1, 1, END, "synthetic")],
                   [*(attempt(1, 0, move, expansion=True) for move in moves),
                    attempt(1, 1, END, synthetic=True)], original_requests=1, synthetic=1,
                   commits=int(legacy), rollbacks=int(not legacy), expansions=n, arrivals=1,
                   movements=[dict(movement(i+1), remaining=float(n-i-1)) for i in range(n)],
                   forgotten_moves=0 if legacy else n)
        args = fixture("F" if legacy else "F-V-0-checkpoint", [r], dict(move_to=1),
                       dict(move_to=1) if legacy else {}, move_to_progress=1)
        for i, e in enumerate(args[1][:-1]):
            unit = dict(id=5, type="warrior", owner=0, linked_to=None)
            e["units"] = [dict(field="5", before=dict(unit, pos=[i+1, 1], moves_left=float(n-i)),
                               after=dict(unit, pos=[i+2, 1], moves_left=float(n-i-1)))]
        return args
    validate(*path(17, True))
    validate(*path(16, False))
    with pytest.raises(ValueError):
        validate(*path(17, False))


def test_failed_frame_cannot_be_recast_as_a_commit_or_vice_versa():
    row, choices, reports, settings = recovered()
    for data in (reports[1], row["ttm_detail"]["counters"]):
        data.update(commits=0, rollbacks=3)
    with pytest.raises(ValueError):
        validate(row, choices, reports, settings)


def test_native_checkpoint_failure_can_follow_a_verified_end():
    r = report([request(1, 0, END, "exact")], [attempt(1, 0, END)],
               native_refreshes=4, native_mismatches=1)
    validate(*fixture("F-R-0-checkpoint", [r], dict(end_turn=1), dict(end_turn=1)))


def test_conditional_backup_can_be_released_after_a_combat_mismatch():
    strike = dict(type="ranged", unit=7, target=[3, 1])
    backup = dict(strike, unit=8)
    r = report([request(1, 0, strike, "unit_changed"), request(1, 1, backup, "exact"),
                request(1, 2, SCOUT, "cancelled"), request(1, 3, END, "synthetic")],
               [attempt(1, 0, strike), attempt(1, 1, backup), attempt(1, 3, END, synthetic=True)],
               original_requests=3, cancelled=1, synthetic=1)
    validate(*fixture("F-V-0-checkpoint", [r], dict(ranged=2, produce=1), dict(ranged=1),
                      produce={"unit:scout": 1}))

def test_receipts_checked_before_treatment_comparison():
    r = report([request(1, 0, END, "exact")], [attempt(1, 0, END)], commits=1, rollbacks=0)
    case = fixture("M-R-0-checkpoint", [r], dict(end_turn=1), dict(end_turn=1), raw=True)
    assert iv.verified_transcript(case) == iv.transcript(case)
    # A plausible terminal summary cannot rescue the altered choice.
    case["row"]["coverage"]["covered"] = {}
    assert iv.transcript(case)[1][1] == r
    with pytest.raises(ValueError, match="coverage"):
        iv.verified_transcript(case)


def test_receipts_keep_legacy_labels_and_studies_separate():
    r = report([request(1, 0, END, "applied")], [attempt(1, 0, END)], commits=1, rollbacks=0)
    case = fixture("M", [r], dict(end_turn=1), dict(end_turn=1), raw=True)
    assert iv.verified_transcript(case) == iv.transcript(case)
    for study, variant in [("screen1", iv.LEGACY), ("engineering", "M"),
                           ("C", "M"), ("screen1", "U")]:
        broken = deepcopy(case)
        broken["row"]["key"]["study"] = study
        broken["row"]["variant"] = variant
        with pytest.raises(ValueError):
            iv.verified_transcript(broken)


def test_all_arms_need_a_honest_plan_histogram_before_replan_comparison():
    from scripts.av2 import continuations

    variant = "M-V-2-checkpoint"
    cases = {}
    for name in (variant, *continuations.controls(variant).values()):
        disposition = "applied" if name == "M" else "exact"
        r = report([request(1, 0, END, disposition)], [attempt(1, 0, END)], commits=1, rollbacks=0)
        case = fixture(name, [r], dict(end_turn=1), dict(end_turn=1), raw=True)
        first = case["events"][0]
        native = dict(first, arm="N", source="ai_log", status="ai_batch", after=first["before"],
                      index=None, prefix_len=0, action=None, refused=None, resources=[], full_rank=None)
        case["events"][:0] = [native, dict(native, status="terminal", source="boundary", sequence=1,
                                           turn=251, end_cause="turn_cap")]
        cases[name] = case
    assert continuations.verified_compare(variant, cases) == continuations.compare(variant, cases)
    for name in cases:
        damaged = deepcopy(cases)
        del damaged[name]["row"]["ttm_detail"]["counters"]["turns_with_1_plans"]
        with pytest.raises(ValueError, match="histogram"):
            continuations.verified_compare(variant, damaged)


def opened_city(*, treatment="F-V-1-checkpoint", next_action=SCOUT, assigned=None):
    found = {"type": "found_city", "unit": 14}
    first = [found, *([dict(SCOUT, city=assigned)] if assigned is not None else [])]
    ledger = [request(1, i, a, "exact") for i, a in enumerate(first)]
    ledger += [request(1, len(first), END, "production_opened"), request(2, 0, next_action, "exact")]
    attempts = [attempt(1, i, a) for i, a in enumerate(first)] + [attempt(2, 0, next_action)]
    produced = int(assigned is not None) + int(next_action == SCOUT)
    receipt = report(ledger, attempts, plans=2, ai_clones=2, commits=1, bindings=1,
                     original_requests=len(first)+1, replan_requests=1, recovered=1, replan_decisions=1)
    covered = Counter(a["action"]["type"] for a in attempts)
    row, decisions, reports, settings = fixture(treatment, [receipt], covered + Counter(end_turn=1),
                                                covered, produce={"unit:scout": produced} if produced else {})
    decisions[0]["captures"] = [dict(field="7", before=None, after=[0, None])]
    decisions[0]["queues"] = [dict(field="7", before=None, after=[])]
    if next_action == END:
        decisions[-1]["resources"][0]["before"] = [END, SCOUT]
    return row, decisions, reports, settings


@pytest.mark.parametrize("settings", ["F-V-1-checkpoint", "M-V-2-checkpoint", "F-V-2-fresh"])
def test_observed_refresh_needs_an_open_menu_but_does_not_choose_for_the_next_plan(settings):
    for action in (END, SCOUT):
        validate(*opened_city(treatment=settings, next_action=action))
    validate(*opened_city(treatment=settings, assigned=8))


def test_refresh_can_lead_to_an_empty_proposal_and_fallback_on_the_same_menu():
    row, decisions, reports, settings = opened_city(next_action=END)
    r = reports[1]
    r["ledger"][-1].update(offset=2, status="synthetic")
    r["attempts"][-1]["selection"].update(offset=2, synthetic=True)
    decisions[-1].update(parent=2, source="fallback")
    for data in (r, row["ttm_detail"]["counters"]):
        data.update(replan_requests=0, commits=0, rollbacks=2, recovered=0,
                    replan_decisions=0, synthetic=1, unchanged=1, unusable=1)
    row["coverage"].update(requested=dict(found_city=1, end_turn=1), covered=dict(found_city=1))
    validate(row, decisions, reports, settings)
    decisions[-1]["resources"][0]["before"][1] = TECH
    with pytest.raises(ValueError, match="missing open production choice"):
        validate(row, decisions, reports, settings)


@pytest.mark.parametrize("damage", ["native", "no_birth", "different_city", "assigned", "no_end",
                                    "no_production", "wrong_kind", "lost_plan", "used_budget", "queued",
                                    "missing_queue", "lost_owner", "wrong_city_type"])
def test_reject_unsubstantiated_production_refresh(damage):
    row, decisions, reports, settings = opened_city(
        treatment="F-R-1-checkpoint" if damage == "native" else "F-V-1-checkpoint",
        assigned=7 if damage == "assigned" else None, next_action=END if damage == "no_production" else SCOUT)
    if damage == "no_birth":
        decisions[0]["captures"].clear()
    elif damage == "different_city":
        decisions[0]["captures"][0]["field"] = "8"
    elif damage == "no_end":
        decisions[-1]["resources"][0]["before"][0] = TECH
    elif damage == "no_production":
        decisions[-1]["resources"][0]["before"][1] = TECH
    elif damage == "wrong_kind":
        reports[1]["ledger"][1]["action"] = CIVIC
        row["coverage"]["requested"] = dict(found_city=1, civic=1, produce=1)
    elif damage == "lost_plan":
        reports[1]["ledger"][2]["plan"] = 1
    elif damage == "used_budget":
        settings["extra"] = 0
        row["variant"] = "F-V-0-checkpoint"
    elif damage == "queued":
        decisions[0]["queues"] = [dict(field="7", before=None, after=[SCOUT["item"]])]
    elif damage == "missing_queue":
        decisions[0]["queues"].clear()
    elif damage == "lost_owner":
        decisions[0]["captures"][0]["after"] = [1, None]
    elif damage == "wrong_city_type":
        for field in [decisions[-1]["action"], reports[1]["attempts"][-1]["action"],
                      reports[1]["ledger"][-1]["action"], decisions[-1]["resources"][0]["before"][1]]:
            field["city"] = 7.0
    with pytest.raises(ValueError):
        validate(row, decisions, reports, settings)
