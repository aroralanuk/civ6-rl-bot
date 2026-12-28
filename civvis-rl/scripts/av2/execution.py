"""Decision costs for one audited Task 29 variant and matchup.

Count trainer-visible choices separately from requested orders and plans.
An expansion can take multiple decisions. An omitted request takes none.
U has no offered menu, and F's choices have no learner representation.
"""
from collections import Counter

from .causes import compact, require, same, uint


# Audit::report sums the numeric Report fields except turn, including zeros.
# Its overflows and wall_ns are distinct from the arm's menu and episode costs.
_REPORT_COUNTERS = {
    "plans", "ai_clones", "native_refreshes", "original_requests", "replan_requests",
    "unusable", "overflows", "rollbacks", "commits", "native_mismatches", "bindings",
    "ambiguous", "cancelled", "prevented", "recovered", "replan_decisions", "reversals",
    "forgotten_moves", "skipped_conditions", "expansions", "arrivals", "partial", "synthetic",
    "unchanged", "captures", "planning_ns", "replan_ns", "wall_ns",
}


def unrestricted(rows):
    """Check the untreated U arm before interpreting any exclusions.

    A skipped order invalidates this control. Keep actual N/U outcome
    discrepancies as evidence, including differences hidden by an equal
    summary. Neither the snapshots nor these counters certify log identity.
    """
    seen, discrepancies, orders = set(), [], 0
    shared = ("ai_turns", "ai_fallbacks", "successful_orders", "teacher_gold_milli",
              "teacher_faith_milli", "opponent_gold_milli", "opponent_faith_milli")
    for row in rows:
        key = row["key"]
        identity = compact(key, sort=True)
        native, replay = row["native_detail"], row["ttm_detail"]
        require(identity not in seen and key["fog_honest"] is True
                and (key["study"], row["variant"]) in (("screen1","U"), ("C","controls"))
                and native["id"] == "N" and row["executor"] == replay["id"] == "U",
                "expected one unmodified N/U pair per case")
        seen.add(identity)
        cov, counts = row["coverage"], replay["counters"]
        requested = cov["requested"]
        require(all(kind and uint(count) for kind, count in requested.items()), "invalid U request count")
        n = sum(requested.values())
        # The observer inserts replay counters only when a teacher batch
        # runs. Seat 1 may never be asked to play if the opening AI wins.
        expected = dict(replay_requested=n, replay_applied=n, replay_skips=0, replay_refusals=0)
        replay_counts = {k: counts[k] for k in expected if k in counts}
        if key["study"] == "screen1" and same(cov.get("turns"), 0):
            require(key["seat"] == 1 and not requested and replay["end_cause"] == "finished"
                    and row["ttm"]["turn"] == 1 and same(counts.get("ai_turns"), 1),
                    "no replay turns outside opening termination")
            expected = {}
        require(same(requested, cov["covered"]) and same(cov["decisions"], n)
                and same(cov["capture_fallbacks"], 0) and same(cov["refusals"], [])
                and same(replay_counts, expected)
                and same(counts.get("substitutions", 0), 0)
                and same(counts.get("teacher_uses_player_observation"), 1)
                and same(native["counters"].get("teacher_probe_uses_player_observation"), 1),
                "unrestricted replay lost or changed a request")
        require(all(uint(arm["counters"].get(k)) for arm in (native,replay) for k in shared)
                and n <= counts["successful_orders"], "missing native or replay order evidence")
        orders += n
        changed = ["summary."+k for k in ("score","cities","power","winner","turn","verdict")
                   if not same(row["native"][k], row["ttm"][k])]
        changed.extend(k for k in ("snapshots","alive","turns","growth","spend","end_cause",
                                    "military_provenance","victory_type") if not same(native[k],replay[k]))
        changed.extend("counters."+k for k in shared if not same(native["counters"][k], counts[k]))
        if changed:
            discrepancies.append(dict(key=key, fields=sorted(changed)))
    require(seen, "missing unmodified replay controls")
    return dict(cases=len(seen), orders=orders, matched=len(seen)-len(discrepancies),
                discrepancies=discrepancies)


def _offers(arm, settings, decisions):
    widths = Counter()
    last = 0
    k = settings.get("k")
    for size, count in arm["branching"]:
        require(uint(size) and last < size and (k is None or size <= k)
                and uint(count) and count > 0, "invalid offered-prefix histogram")
        widths[size] = count
        last = size
    expected = 0 if settings["profile"] == "U" else decisions
    require(sum(widths.values()) == expected and arm["overflows"] <= widths[k]
            and (settings.get("cap") is not None or not arm["caps"]),
            "unaccounted decisions, overflows or cap hits")
    return widths


def _p95(widths):
    # Nearest rank over actual decisions, without expanding per-decision rows.
    remaining = (95 * sum(widths.values()) + 99) // 100
    for size, count in sorted(widths.items()):
        remaining -= count
        if remaining <= 0:
            return size
    return None


def _plan_histogram(row, settings):
    """Rust creates one bin per observed plan count, including empty proposals."""
    arm, turns = row["ttm_detail"], row["coverage"]["turns"]
    c, replans = arm["counters"], arm["replans"]
    require(uint(turns) and uint(replans) and uint(arm["turns"]) and turns <= arm["turns"]
            and all(isinstance(k, str) and uint(n) for k,n in c.items()), "invalid planner totals")
    bins = {k:v for k,v in c.items() if k.startswith("turns_with_")}
    if settings["profile"] == "U" or not turns:
        require(not bins and not replans and not any(c[k] for k in _REPORT_COUNTERS & c.keys()),
                "planning costs without executor turns")
    if settings["profile"] == "U":
        return {}
    extra = settings.get("extra")
    require(uint(extra) and extra <= 2 and (settings.get("mode") != "L" or extra == 0),
            "invalid outer planning budget")
    allowed = {f"turns_with_{n}_plans": n for n in range(1, extra + 2)}
    require(bins.keys() <= allowed.keys() and all(bins.values()), "invalid plans per teacher turn")
    histogram = {allowed[k]:v for k,v in bins.items()}
    plans = sum(n * count for n,count in histogram.items())
    require(sum(histogram.values()) == turns and plans == c.get("plans", 0) == turns + replans,
            "incomplete planner histogram or inconsistent plan totals")
    require(c.get("ai_clones", plans) == plans, "planner clone count disagrees with plans")
    if "commits" in c or "rollbacks" in c:
        require(c.get("commits", 0) + c.get("rollbacks", 0) == plans, "unaccounted planner forks")
    return histogram


def _check_proposals(report):
    plans = report["plans"]
    require(report["ai_clones"] == plans == report["commits"] + report["rollbacks"]
            and report["replan_ns"] <= report["planning_ns"]
            and (plans > 1 or not report["replan_ns"]), "inconsistent per-turn planning costs")
    attempts, ledger = report.get("attempts"), report.get("ledger")
    require(isinstance(attempts, list) and isinstance(ledger, list), "missing executor proposals")
    # A fallback uses the last plan number, but runs outside the frame whose
    # steps count towards replan_decisions. Empty frames still consume budget.
    steps, requests, recovered = Counter(), Counter(), set()
    for attempt in attempts:
        selection = attempt.get("selection") if isinstance(attempt, dict) else None
        require(isinstance(selection, dict) and uint(selection.get("plan"))
                and 1 <= selection["plan"] <= plans and type(selection.get("synthetic")) is bool,
                "attempt outside its proposal")
        if not selection["synthetic"]:
            steps[selection["plan"]] += 1
    for entry in ledger:
        plan = entry.get("plan") if isinstance(entry, dict) else None
        require(uint(plan) and 1 <= plan <= plans and isinstance(entry.get("status"), str),
                "invalid proposal disposition")
        if entry["status"] != "synthetic":
            requests[plan] += 1
        if plan > 1 and entry["status"] in ("exact", "arrival"):
            require(steps[plan], "recovery without a selection")
            recovered.add(plan)
    require(report["original_requests"] == requests[1]
            and report["replan_requests"] == requests.total() - requests[1]
            and report["replan_decisions"] == steps.total() - steps[1]
            and report["recovered"] == len(recovered)
            and report["synthetic"] == len(attempts) - steps.total() == len(ledger) - requests.total(),
            "per-turn proposal counters disagree with attempts or ledger")


def validate_reports(row, settings, reports):
    """Join F/M teacher-turn reports to the outcome, allowing automatic turns."""
    arm, cov = row["ttm_detail"], row["coverage"]
    require(settings["profile"] in ("F", "M") and isinstance(reports, dict)
            and len(reports) == cov["turns"], "missing or unexpected executor reports")
    histogram = _plan_histogram(row, settings)
    observed, totals = Counter(), Counter()
    decisions = 0
    for turn, report in reports.items():
        require(uint(turn) and 1 <= turn <= arm["turns"] and isinstance(report, dict)
                and uint(report.get("turn")) and report["turn"] == turn, "wrong executor report turn")
        require(all(uint(report.get(k)) for k in _REPORT_COUNTERS) and report["plans"] in histogram,
                "invalid executor report costs or plan count")
        _check_proposals(report)
        observed[report["plans"]] += 1
        decisions += len(report["attempts"])
        totals.update({k:report[k] for k in _REPORT_COUNTERS})
    require(observed == histogram and all(arm["counters"].get(k) == v for k,v in totals.items()),
            "executor report totals disagree with counters")
    require(decisions == cov["decisions"] and totals["original_requests"] + totals["replan_requests"]
            == sum(cov["requested"].values()), "executor reports disagree with coverage")


def summarize(rows, settings):
    """Aggregate descriptive counts only. Games and maps remain the trial units."""
    profile = settings["profile"]
    require(rows and profile in ("F", "M", "U"), "missing execution evidence")
    requested, covered, widths = Counter(), Counter(), Counter()
    totals = Counter()
    for row in rows:
        arm, cov = row["ttm_detail"], row["coverage"]
        c = arm["counters"]
        turns, choices, replans = cov["turns"], cov["decisions"], arm["replans"]
        req, hits = cov["requested"], cov["covered"]
        _plan_histogram(row, settings)
        require(all(uint(n) for n in (choices, arm["caps"], arm["overflows"])) and arm["caps"] <= turns
                and isinstance(cov["refusals"], list) and len(cov["refusals"]) <= choices,
                "invalid decision totals")
        require(all(kind and uint(count) for kind,count in req.items())
                and all(uint(n) and kind in req and n <= req[kind] for kind,n in hits.items()),
                "covered an unrequested order")
        widths.update(_offers(arm, settings, choices))
        require(c.get("labels_checked", 0) == (choices if profile == "M" else 0)
                and c.get("unencoded_choices", 0) == (choices if profile == "F" else 0)
                and c.get("ambiguous_labels", 0) <= c.get("ambiguous_menus", 0) <= c.get("labels_checked", 0),
                "wrong label scope")
        recovered = c.get("recovered", 0)
        retries = c.get("replan_decisions", 0)
        require(recovered <= replans and recovered <= retries <= choices
                and (replans or not (retries or c.get("replan_requests", 0) or c.get("replan_ns", 0))),
                "invalid replan accounting")
        if profile != "U":
            require(c.get("original_requests", 0) + c.get("replan_requests", 0) == sum(req.values()),
                    "planner requests and teacher decisions disagree")
        requested.update(req)
        covered.update(hits)
        totals.update(teacher_turns=turns, decisions=choices, refusals=len(cov["refusals"]),
                      recovered=recovered, replan_decisions=retries,
                      labels_checked=c.get("labels_checked", 0), unencoded_choices=c.get("unencoded_choices", 0),
                      ambiguous_labels=c.get("ambiguous_labels", 0), ambiguous_menus=c.get("ambiguous_menus", 0))
    turns, decisions = totals["teacher_turns"], totals["decisions"]
    unit = "replay_order" if profile == "U" else "offered_index"
    return dict(**totals, decision_unit=unit, episodes=len(rows),
                requested=sum(requested.values()), covered=sum(covered.values()),
                by_kind={k:dict(requested=requested[k], covered=covered[k]) for k in sorted(requested)},
                misses=dict(sorted((requested - covered).items())), offered_p95=_p95(widths),
                offered_max=max(widths, default=None), decisions_per_episode=decisions/len(rows),
                decisions_per_teacher_turn=decisions/turns if turns else None,
                refusal_rate=totals["refusals"]/decisions if decisions else None)
