"""Compare authenticated Task 28 engineering receipts with the reviewed release.

The caller supplies iv.audited_cases(root) and the four decoded direct_native
records. Only the reference histories are read here. No games or publication.
"""
from collections import Counter
from itertools import product, zip_longest

from scripts.av2 import causes, gates, interventions as iv, refresh_controls, turn_receipts
from scripts.av2.causes import fields, require, same, uint


REVIEWED = "18c462cd45604e9977ddcf9a895b725ae928e69d5ec0824552b4ddc65fadb1b9"


def _paths(records):
    paths = causes.unique(((p["seed"], p["seat"]), p) for p in records)
    require(same(sorted(paths), sorted(product(iv.SEEDS, range(2)))), "wrong direct native grid")
    for (_, seat), path in paths.items():
        states = path["states"]
        require(path.keys() == {"seed", "seat", "states", "summary"}
                and isinstance(states, list) and len(states) == 8
                and all(turn_receipts._stamp(s) for s in states), "invalid direct native path")
        gates._validate_arm(path["summary"], seat, 3, "direct native")
    return paths


def _parts(case):
    row, events = case["row"], case["events"]
    native = [e for e in events if e["arm"] == "N"]
    played = [e for e in events if e["arm"] == row["executor"]]
    require(isinstance(events, list) and native and played and len(native) + len(played) == len(events)
            and all(same(e["key"], row["key"]) for e in events), "detached engineering events")
    choices = [e for e in played if e["index"] is not None]
    reports = [e for e in played if e["status"] == "teacher_turn"]
    turns = [fields(e)["executor"][1] for e in reports]
    require(all(uint(t[k]) for t in turns for k in ("turn", "plans", "commits", "rollbacks", "recovered")),
            "invalid turn counts")
    parts = dict(
        native=dict(summary=row["native"], detail=row["native_detail"], events=native),
        executor_events=played,
        choices=choices, automatic=[e for e in played if e["source"] == "automatic"],
        fallback=[e for e in played if e["source"] == "fallback"], reports=reports,
        turn_plans=[[t["turn"], t["plans"]] for t in turns],
        choice_plans=[[e["turn"], e["decision"], e["plan"]] for e in choices],
        rollbacks=[[t["turn"], t["rollbacks"]] for t in turns],
        recoveries=[[t["turn"], t["recovered"]] for t in turns],
        counters=[row["native_detail"]["counters"], row["ttm_detail"]["counters"]])
    legacy = row["variant"] == iv.LEGACY
    counts = dict(cases=1, events=len(events), native_transitions=len(native),
                  choices=len(choices), automatic=len(parts["automatic"]), fallback=len(parts["fallback"]),
                  reports=len(reports), turns=len({t["turn"] for t in turns}),
                  plans=sum(t["plans"] for t in turns), replans=sum(t["plans"] - 1 for t in turns),
                  choice_plans=len({(e["turn"], e["plan"]) for e in choices}),
                  commits=sum(t["commits"] for t in turns), rollbacks=sum(t["rollbacks"] for t in turns),
                  recoveries=sum(t["recovered"] for t in turns),
                  legacy_cases=int(legacy), legacy_choices=len(choices) if legacy else 0)
    return parts, counts


def _first(previous, current):
    """Prefer the first physical event difference to a derived outcome difference."""
    for a, b in zip_longest(previous["events"], current["events"]):
        if iv.fingerprint(a) == iv.fingerprint(b):
            continue
        event = a or b
        if event["arm"] == "N":
            return "native"
        if event["source"] in ("automatic", "fallback"):
            return event["source"]
        if event["index"] is not None:
            return "choice"
        return "report" if event["status"] == "teacher_turn" else event["status"]
    left, right = previous["row"], current["row"]
    for name, category in (("native", "native"), ("native_detail", "native"),
                           ("ttm", "summary"), ("coverage", "coverage")):
        if iv.fingerprint(left[name]) != iv.fingerprint(right[name]):
            return category
    left, right = left["ttm_detail"], right["ttm_detail"]
    if iv.fingerprint(left["counters"]) != iv.fingerprint(right["counters"]):
        return "counters"
    if iv.fingerprint(left) != iv.fingerprint(right):
        return "detail"
    return "other"


def compare(cases, paths):
    """Return fresh counts and whole-case matches for each part of the history.

    Choices include fallbacks. Automatic orders are separate. Choice plans
    count distinct plans with an indexed choice, while plans include empty ones.
    Each changed history has one entry in key order. Direct native mismatches
    are listed separately and also fail parity. Malformed inputs raise ValueError.
    """
    try:
        return _compare(cases, _paths(paths))
    except (AttributeError, EOFError, IndexError, KeyError, OSError, OverflowError, TypeError) as error:
        raise ValueError("malformed engineering parity evidence") from error


def _compare(cases, paths):
    previous = refresh_controls._release()
    keys = sorted(previous)
    require(len(keys) == 36 and iv.fingerprint([previous[k] for k in keys]) == REVIEWED,
            "wrong reviewed Task 28 histories")
    require(same(sorted(cases), keys), "incomplete engineering case grid")
    counts, matches = Counter(), Counter()
    changes, mismatches = [], []
    for key in keys:
        variant, seed, seat = key
        old, new = previous[key], cases[key]
        row = new["row"]
        require(row["variant"] == variant and row["executor"] == variant[2]
                and same(row["key"], old["row"]["key"]), "wrong engineering case identity")
        parts, totals = _parts(new)
        counts.update(totals)
        # Check the fresh direct evidence even for exact historical matches.
        try:
            iv.check_native_path(paths[seed, seat], row["key"], row["native"], parts["native"]["events"])
        except ValueError:
            mismatches.append(list(key))
        equal = iv.fingerprint(old) == iv.fingerprint(new)
        matches.update(normalized=int(equal), legacy=int(equal and variant == iv.LEGACY))
        if equal:
            matches.update(parts.keys())
        else:
            original, _ = _parts(old)
            for name, values in parts.items():
                matches[name] += int(iv.fingerprint(values) == iv.fingerprint(original[name]))
            changes.append(dict(case=list(key), first_difference=_first(old, new)))

    return dict(scope="engineering", promotion="HOLD", parity=not changes and not mismatches,
                previous_sha256=REVIEWED, current_sha256=iv.fingerprint([cases[k] for k in keys]),
                counts=dict(counts), matching_cases=dict(matches), changes=changes,
                direct=dict(paths=len(paths), joined=len(keys) - len(mismatches), mismatches=mismatches))
