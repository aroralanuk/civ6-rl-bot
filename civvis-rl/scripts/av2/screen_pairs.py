"""Offline Screen1 pair accounting for one fresh, serial sweep (DRAFT/HOLD).

Use verify_sweep for the joint marker, use and outcome check. The caller
authenticates manifests and checks shard integrity, events, assignments
and outcome semantics separately.
"""
from collections.abc import Iterable, Sequence
from itertools import product
import re

from . import interventions, screen_starts
from .causes import require, uint


def _grid(starts):
    """Recover the run bindings and map IDs, then replay the complete serial order."""
    seeds, runs = set(), {}
    for start in starts:
        require(isinstance(start, dict) and start.keys() == {"run_sha256", "variant", "key", "arm"}
                and isinstance(start["key"], dict), "invalid projected start")
        key, run, name = start["key"], start["run_sha256"], start["variant"]
        require(uint(key.get("seed")) and isinstance(key.get("opp"), str)
                and isinstance(run, str) and isinstance(name, str), "invalid projected identity")
        seeds.add(key["seed"])
        template = name, key["opp"]
        require(runs.setdefault(run, template) == template, "mixed treatments or opponents in one run")

    variants = interventions.contrast_plan()["variants"]
    keys = list(interventions.screen_keys(seeds))
    require(len(variants) == 56 and len(keys) == 72 and len(runs) == 112
            and set(runs.values()) == set(product(variants, {k["opp"] for k in keys})),
            "expected one run per Screen1 treatment and opponent")
    # Each run owes every ordered key for its opponent exactly once. Compare
    # this order to the original starts and both streams without sorting them.
    for run, (name, opp) in sorted(runs.items()):
        require(re.fullmatch("[0-9a-f]{64}", run), "invalid run digest")
        treatment = variants[name]
        executor = "U" if treatment["profile"] == "U" else treatment["mode"]
        for key in keys:
            if key["opp"] == opp:
                yield run, name, key, executor


def _matches_key(actual, expected):
    # CaseKey has only scalar fields. Python equality alone aliases False, 0 and 0.0.
    return isinstance(actual, dict) and actual.keys() == expected.keys() and all(
        type(actual[k]) is type(v) and actual[k] == v for k, v in expected.items())


def _record(stream, run, label, position):
    item = next(stream, None)
    require(isinstance(item, (tuple, list)) and len(item) == 2 and item[0] == run
            and isinstance(item[1], dict), f"missing or misplaced {label} at pair {position}")
    return item[1]


def verify(starts, uses, outcomes):
    """Return the number of matched pairs in screen_starts.project order.

    For each N/executor pair, supply one (run digest, CaseKey) from uses.jsonl
    and one (run digest, OutcomeRow) from outcomes.jsonl. Each outer digest
    identifies the enclosing run independently of the decoded record.
    """
    require(isinstance(starts, Sequence) and len(starts) == 8064, "expected 8064 projected starts")
    require(isinstance(uses, Iterable) and isinstance(outcomes, Iterable), "expected use and outcome streams")
    uses, outcomes = iter(uses), iter(outcomes)
    require(uses is not outcomes, "aliased use and outcome streams")
    count = 0
    for run, name, key, executor in _grid(starts):
        for i, arm in enumerate(("N", executor), 2 * count):
            start = starts[i]
            require(start["run_sha256"] == run and start["variant"] == name
                    and start["arm"] == arm and _matches_key(start["key"], key),
                    f"unexpected projected start {i + 1}")
        count += 1
        use = _record(uses, run, "use", count)
        require(_matches_key(use, key), f"unexpected use key at pair {count}")
        row = _record(outcomes, run, "outcome", count)
        require(row.get("schema") == "av2.outcome/1" and row.get("run_sha256") == run
                and row.get("variant") == name and row.get("executor") == executor
                and _matches_key(row.get("key"), key)
                and isinstance(row.get("native_detail"), dict) and row["native_detail"].get("id") == "N"
                and isinstance(row.get("ttm_detail"), dict) and row["ttm_detail"].get("id") == executor,
                f"unexpected outcome at pair {count}")

    end = object()
    require(count == 4032 and next(uses, end) is end and next(outcomes, end) is end,
            "expected exactly 4032 uses and outcomes")
    return count


def verify_sweep(seeds, specs, stderr, uses, outcomes):
    """Join a fresh serial run's markers to its two ordered evidence streams.

    Check the full start log before consuming either iterator. A resumed
    campaign needs separate accounting for each attempt.
    """
    return verify(screen_starts.verified_starts(seeds, specs, stderr), uses, outcomes)
