"""Synthetic executor costs only. No games, manifests or saved outcomes."""
from collections import Counter

import pytest

from scripts.av2 import execution


def report(turn, plans, mode):
    # Each proposal makes one selection. Only the last one completes.
    attempts, ledger = [], []
    for plan in range(1, plans + 1):
        status = "applied" if mode == "L" else "exact" if plan == plans else "sighting"
        ledger.append(dict(plan=plan, offset=0, status=status))
        attempts.append(dict(selection=dict(plan=plan, synthetic=False)))
    return dict(turn=turn, plans=plans, ai_clones=plans, native_refreshes=2 if mode == "R" else 0,
                original_requests=1, replan_requests=plans-1, unusable=0, overflows=0,
                rollbacks=plans-1, commits=1, native_mismatches=0, bindings=0, ambiguous=0,
                cancelled=0, prevented=0, recovered=int(plans > 1), replan_decisions=plans-1,
                reversals=0, forgotten_moves=0, skipped_conditions=0, expansions=0, arrivals=0,
                partial=0, synthetic=0, unchanged=0, captures=0, attempts=attempts, movements=[],
                ledger=ledger, planning_ns=5*plans, replan_ns=5*(plans-1), wall_ns=50)


def case(*counts, profile="M", mode="V", extra=2):
    settings = dict(profile=profile, mode=mode, extra=extra, k=512 if profile == "M" else None)
    reports = {turn:report(turn, n, mode) for turn,n in enumerate(counts, 1)}
    counters = Counter()
    for r in reports.values():
        counters[f"turns_with_{r['plans']}_plans"] += 1
        counters.update({k:v for k,v in r.items() if k != "turn" and type(v) is int})
    decisions = sum(counts)
    if decisions:
        counters["labels_checked" if profile == "M" else "unencoded_choices"] = decisions
    coverage = dict(turns=len(counts), decisions=decisions, refusals=[],
                    requested={"move":decisions}, covered={"move":len(counts)})
    detail = dict(turns=4, caps=0, overflows=0, branching=[[3,decisions]] if decisions else [],
                  replans=decisions-len(counts), counters=dict(counters), wall_ns=2000)
    return dict(executor=mode, coverage=coverage, ttm_detail=detail), settings, reports


@pytest.mark.parametrize("profile,mode,extra,counts", [
    ("M","L",0,(1,1)), ("F","R",0,(1,)), ("M","V",1,(2,1)), ("F","R",2,(3,1,2)),
    ("M","V",2,()),  # automated episode
])
def test_sparse_histograms_and_joined_teacher_turns(profile, mode, extra, counts):
    row, settings, reports = case(*counts, profile=profile, mode=mode, extra=extra)
    summary = execution.summarize([row], settings)
    assert summary["teacher_turns"] == len(counts)
    assert summary["replan_decisions"] == sum(counts) - len(counts)
    execution.validate_reports(row, settings, reports)


def test_empty_replan_costs_a_plan_but_its_fallback_is_not_a_replan_decision():
    row, settings, reports = case(2)
    r = reports[1]
    r["attempts"][1]["selection"]["synthetic"] = True
    r["ledger"][1]["status"] = "synthetic"
    for item in (r, row["ttm_detail"]["counters"]):
        item.update(recovered=0, replan_decisions=0, replan_requests=0, unusable=1,
                    rollbacks=2, commits=0, synthetic=1)
    row["coverage"].update(requested={"move":1}, covered={})
    assert execution.summarize([row], settings)["replan_decisions"] == 0
    execution.validate_reports(row, settings, reports)


def test_automatic_gap_and_multiple_expansion_steps_on_one_replanned_request():
    row, settings, reports = case(1, 2)
    last = reports[4] = reports.pop(2)
    last["turn"] = 4
    last["attempts"].append(dict(selection=dict(plan=2, synthetic=False)))
    last["ledger"][-1]["status"] = "arrival"
    arm = row["ttm_detail"]
    for item in (last, arm["counters"]):
        item.update(replan_decisions=2, expansions=2, arrivals=1)
    arm["counters"]["labels_checked"] = row["coverage"]["decisions"] = arm["branching"][0][1] = 4
    assert execution.summarize([row], settings)["requested"] == 3
    execution.validate_reports(row, settings, reports)


@pytest.mark.parametrize("extra,counts", [(0,(2,)), (1,(3,1))])
def test_another_turn_cannot_donate_its_unused_budget(extra, counts):
    row, settings, reports = case(*counts, extra=extra)
    with pytest.raises(ValueError):
        execution.summarize([row], settings)
    with pytest.raises(ValueError):
        execution.validate_reports(row, settings, reports)


@pytest.mark.parametrize("extra", [-1, True, 1.0, None, 3, float("inf")])
def test_only_the_finite_rust_budgets_are_valid(extra):
    row, settings, _ = case(1, extra=extra)
    with pytest.raises(ValueError):
        execution.summarize([row], settings)


@pytest.mark.parametrize("field", ["plans", "ai_clones", "commits", "rollbacks", "replan_ns"])
def test_zero_budget_planner_totals_cannot_disagree_with_histogram(field):
    row, settings, _ = case(1, 1, extra=0)
    row["ttm_detail"]["counters"][field] += 1
    with pytest.raises(ValueError):
        execution.summarize([row], settings)


def test_no_report_costs_on_automated_only_episodes():
    row, settings, reports = case()
    row["ttm_detail"]["counters"]["planning_ns"] = 1
    with pytest.raises(ValueError):
        execution.summarize([row], settings)
    with pytest.raises(ValueError):
        execution.validate_reports(row, settings, reports)


@pytest.mark.parametrize("bins", [
    {}, {"turns_with_2_plans":1}, {"turns_with_1_plans":2}, {"turns_with_1_plans":4},
    {"turns_with_02_plans":2}, {"turns_with_2_plans":2, "turns_with_3_plans":0},
    {"turns_with_2_plans":2, "turns_with_0_plans":1},
    {"turns_with_2_plans":2, "turns_with_many_plans":1},
])
def test_complete_canonical_histogram_has_exact_turn_and_plan_totals(bins):
    row, settings, _ = case(2, 2)
    c = row["ttm_detail"]["counters"]
    del c["turns_with_2_plans"]
    c.update(bins)
    with pytest.raises(ValueError):
        execution.summarize([row], settings)


@pytest.mark.parametrize("field", [
    "plans", "turns_with_1_plans", "original_requests", "replan_requests", "replan_decisions",
    "recovered", "ai_clones", "commits", "rollbacks", "planning_ns", "replan_ns",
])
def test_replay_has_orders_without_executor_planning_costs(field):
    row, _, _ = case(1)
    row["executor"] = "U"
    row["ttm_detail"].update(branching=[], counters={"replay_requested":1})
    settings = dict(profile="U")
    assert execution.summarize([row], settings)["decision_unit"] == "replay_order"
    row["ttm_detail"]["counters"][field] = 1
    with pytest.raises(ValueError):
        execution.summarize([row], settings)


@pytest.mark.parametrize("extra", [1,2])
def test_reports_must_match_the_distribution_even_when_totals_agree(extra):
    row, settings, _ = case(2, 2, extra=extra)
    _, _, reports = case(3, 1)
    # Match the recovered scalar too, to isolate the distribution mismatch.
    row["ttm_detail"]["counters"]["recovered"] = 1
    execution.summarize([row], settings)
    with pytest.raises(ValueError):
        execution.validate_reports(row, settings, reports)


@pytest.mark.parametrize("field", [
    "turn", "plans", "ai_clones", "commits", "rollbacks", "replan_requests", "original_requests",
    "replan_decisions", "recovered", "native_refreshes", "overflows", "planning_ns", "replan_ns", "wall_ns",
])
def test_each_report_scalar_is_joined_to_the_outcome(field):
    row, settings, reports = case(1, 2)
    reports[2][field] += 1
    with pytest.raises(ValueError):
        execution.validate_reports(row, settings, reports)


@pytest.mark.parametrize("fault", [
    "missing_turn", "bool_turn", "bool_plan", "zero_plan", "clones", "rollback", "ledger", "attempt",
    "missing_counter", "missing_field", "retries_on_first_turn", "missing_status", "bad_attempt",
    "out_of_range_turn", "missing_zero_counter",
])
def test_report_joins_and_per_turn_costs_cannot_hide_behind_totals(fault):
    row, settings, reports = case(1, 2)
    first, last = reports.values()
    if fault == "missing_turn":
        del reports[2]
    elif fault == "bool_turn":
        reports[True] = reports.pop(1)
    elif fault == "bool_plan":
        first["plans"] = True
    elif fault == "zero_plan":
        first["plans"], last["plans"] = 0, 3
    elif fault == "clones":
        first["ai_clones"], last["ai_clones"] = 2, 1
    elif fault == "rollback":
        first["rollbacks"], last["rollbacks"] = 1, 0
    elif fault == "ledger":
        first["ledger"][0]["plan"] = 2
    elif fault == "attempt":
        first["attempts"][0]["selection"]["plan"] = 2
    elif fault == "missing_counter":
        del row["ttm_detail"]["counters"]["replan_decisions"]
    elif fault == "missing_field":
        del first["replan_requests"]
    elif fault == "retries_on_first_turn":
        first["replan_decisions"], last["replan_decisions"] = 1, 0
    elif fault == "missing_status":
        del last["ledger"][0]["status"]
    elif fault == "bad_attempt":
        first["attempts"][0] = None
    elif fault == "out_of_range_turn":
        last["turn"] = 5
        reports[5] = reports.pop(2)
    elif fault == "missing_zero_counter":
        del row["ttm_detail"]["counters"]["overflows"]
    with pytest.raises(ValueError):
        execution.validate_reports(row, settings, reports)
