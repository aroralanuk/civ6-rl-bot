"""Decision costs for one audited Task 29 variant and matchup.

Count trainer-visible choices separately from requested orders and plans.
An expansion can take multiple decisions. An omitted request takes none.
U has no offered menu, and F's choices have no learner representation.
"""
from collections import Counter

from .causes import require, uint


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
        require(all(uint(n) for n in (turns, choices, replans, arm["turns"], arm["caps"], arm["overflows"]))
                and turns <= arm["turns"] and arm["caps"] <= turns
                and isinstance(cov["refusals"], list) and len(cov["refusals"]) <= choices
                and all(uint(n) for n in c.values()), "invalid decision totals")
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
        require(replans <= settings.get("extra", 0) * turns
                and recovered <= replans and recovered <= retries <= choices
                and (replans or not (retries or c.get("replan_requests", 0))), "invalid replan accounting")
        if profile != "U":
            require(c.get("plans", 0) == turns + replans and
                    c.get("original_requests", 0) + c.get("replan_requests", 0) == sum(req.values()),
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
