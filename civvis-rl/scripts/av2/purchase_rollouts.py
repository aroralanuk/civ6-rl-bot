"""Section 7.1 P0 arithmetic for sampled, paired rollouts only.

The disjoint evaluator must score the *first* failure, even if a later
order would recover. An unsuccessful early exit fails its next incomplete
stage. A null first_failure denotes a verified complete chain. The draw
is the slot of the common randomness assigned before action selection.

Input panel IDs are opaque ordinals retaining the original sorted map
order. No map discovery, actor inference or custody access takes place here.
A sampled PASS cannot clear the independent support, scripted, negative,
replay and isolation checks. Greedy evaluations use a separate stream.
"""
from collections import Counter

import numpy as np

from scripts import ttm_stats
from .causes import require, uint

FITS = (11, 12, 13)
REPEATS = 4
POLICIES = ("clone", "uniform", "prior", "shuffled")
STAGES = {"blocked": ("enable", "buy", "birth", "deploy"),
          "open": ("buy", "birth", "deploy")}
FIELDS = {"panel", "seat", "branch", "fit", "repeat", "policy",
          "draw", "first_failure", "decisions", "refusals"}


def _joint(labels):
    if "FAIL" in labels:
        return "FAIL"
    return "INCONCLUSIVE" if "INCONCLUSIVE" in labels else "PASS"


def _contrast(actor, control):
    # Keep one row per map. interval sums each complete row before resampling.
    delta = (actor - control).reshape((32, len(FITS) * REPEATS))
    point, low, high = map(float, ttm_stats.interval(delta))
    label = "PASS" if low > .20 else "FAIL" if high <= .20 else "INCONCLUSIVE"
    return {"interval": [point, low, high], "status": label}


def _policy(hits, totals, stages):
    trials = hits.size
    failures = {s: totals[s] for s in stages}
    conditional = {}
    remaining = trials
    for stage, failed in failures.items():
        conditional[stage] = (remaining-failed) / remaining if remaining else None
        remaining -= failed
    require(remaining == hits.sum(), "broken rollout denominator")
    return dict(starts=trials, successes=remaining, rate=remaining/trials,
                per_fit=hits.mean(axis=(0, 2)).tolist(), map_successes=hits.sum(axis=(1, 2)).tolist(),
                first_failure=failures, rates=conditional,
                decisions=totals["decisions"], refusals=totals["refusals"])


def _branch(stages, hits, totals):
    report = {p: _policy(hits[p], totals[p], stages) for p in POLICIES}
    for model in ("clone", "shuffled"):
        trial = report[model]
        enough = trial["rate"] >= .60 and sum(v >= .60 for v in trial["per_fit"]) >= 2
        trial["vs"] = {p: _contrast(hits[model], hits[p]) for p in ("uniform", "prior")}
        trial["status"] = _joint([c["status"] for c in trial["vs"].values()]) if enough else "FAIL"
    return report


def evaluate(roster, rows):
    """Evaluate the complete sampled grid, raising ValueError on integrity errors.

    roster is the frozen sequence of (panel ordinal, seat) pairs. Consume
    each already-scored row once, without retaining caller-owned records.
    """
    try:
        seats = {}
        for panel, seat in roster:
            require(uint(panel) and panel not in seats and uint(seat) and seat in (0, 1),
                    "invalid or duplicate panel assignment")
            seats[panel] = seat
        require(len(seats) == 32 and sum(seats.values()) == 16, "expected 16 scheduled maps per seat")
        index = {p: i for i, p in enumerate(sorted(seats))}
        shape = (len(seats), len(FITS), REPEATS)
        hits = {b: {p: np.full(shape, -1, dtype=np.int64) for p in POLICIES} for b in STAGES}
        totals = {b: {p: Counter() for p in POLICIES} for b in STAGES}
        draws = {}
        for row in rows:
            require(isinstance(row, dict) and row.keys() == FIELDS
                    and all(uint(row[k]) for k in ("panel", "seat", "fit", "repeat", "draw",
                                                  "refusals", "decisions")), "invalid rollout fields")
            panel, branch, policy = row["panel"], row["branch"], row["policy"]
            failure, decisions, refusals = row["first_failure"], row["decisions"], row["refusals"]
            require(seats[panel] == row["seat"] and branch in STAGES and policy in POLICIES
                    and row["fit"] in FITS and row["repeat"] < REPEATS, "unexpected evaluation cell")
            slot = (index[panel], FITS.index(row["fit"]), row["repeat"])
            require(hits[branch][policy][slot] == -1, "duplicate rollout")
            require(draws.setdefault((branch, slot), row["draw"]) == row["draw"], "unpaired randomness")
            require((failure is None or failure in STAGES[branch]) and decisions <= 6
                    and refusals <= decisions, "invalid rollout disposition")
            # A buy and its verified birth are effects of a single attempted index.
            completed = {"enable": 0, "buy": 1, "birth": 2, "deploy": 2, None: 3}[failure]
            require(decisions - refusals >= completed - int(branch == "open"),
                    "insufficient successful orders for the reported prefix")
            hits[branch][policy][slot] = int(failure is None)
            counts = totals[branch][policy]
            if failure is not None:
                counts[failure] += 1
            counts["decisions"] += decisions
            counts["refusals"] += refusals
        require(all((matrix >= 0).all() for group in hits.values() for matrix in group.values()),
                "missing scheduled rollout")
        require(len(draws) == len(set(draws.values())), "randomness slot reused outside matched conditions")
    except (KeyError, TypeError) as error:
        raise ValueError("invalid or unassigned rollout") from error

    branches = {b: _branch(stages, hits[b], totals[b]) for b, stages in STAGES.items()}
    clone, shuffled = (_joint([b[p]["status"] for b in branches.values()])
                       for p in ("clone", "shuffled"))
    # The control must actually fail. Uncertainty alone cannot demonstrate it failed.
    negative = {"PASS": "FAIL", "FAIL": "PASS", "INCONCLUSIVE": "INCONCLUSIVE"}[shuffled]
    return dict(maps=len(seats), panels=sorted(seats), branches=branches,
                clone=clone, shuffled=shuffled, sampled=_joint([clone, negative]), clearance="HOLD")
