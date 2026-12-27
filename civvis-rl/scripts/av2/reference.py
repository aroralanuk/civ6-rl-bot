"""Additional Task 26 evidence checks over the completed collector output.

Run python -m scripts.av2.reference --root OUT after collection and before
accepting a panel. This is read-only. It supplements the shard, custody and
terminal checks and also accepts the original frozen producer's AI offsets.
"""
import argparse
from collections import Counter
from itertools import groupby
import json
from pathlib import Path
import re

from . import baseline, custody, gates

VARIANTS = {"E0"} | {f"{v}-{mode}" for v in ("E", "E+", "F", "F+")
                     for mode in ("exact", "expanded")}
CLASSES = ("unlisted_executable", "unlisted_short", "unlisted_refused")
FIRST = ("first_unlisted_witnesses", "first_unlisted_real_apply_ok", "first_unlisted_view_apply_ok")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def count(data, key, *, required=False):
    value = data.get(key, None if required else 0)
    require(type(value) is int and value >= 0, f"missing or invalid count {key}")
    return value


def field(event, name):
    matches = [r for r in event["resources"] if r["field"] == name]
    require(len(matches) == 1, f"missing or duplicate {name} evidence")
    return matches[0]


def ai_log_offset(event, *, legacy=True):
    """Successful log index within an AI batch. Deltas still cover the entire batch."""
    require(event["status"] == "first_log_difference" and event["source"] == "ai_log",
            "expected an AI log difference")
    span = field(event, "state")
    prefix = field(event, "common_prefix")
    start = count(span["before"], "log_len", required=True)
    end = count(span["after"], "log_len", required=True)
    aligned = count(prefix, "before", required=True)
    require(aligned == count(prefix, "after", required=True) and start <= aligned < end,
            "common prefix outside AI batch")
    # d9e6289 recorded zero at the start of every AI batch.
    offset = count(event, "order_offset", required=True)
    require(offset == aligned - start or (legacy and offset == 0), "inconsistent AI offset")
    return aligned - start


def omission(event):
    probes = field(event, "clone_apply")["after"]
    real = probes["real"]
    for probe in (real, probes["view"]):
        if probe["error"] is not None:
            require(isinstance(probe["error"], str) and probe["before"] == probe["after"],
                    "mutable or invalid unlisted refusal")
    require(event["error"] == real["error"], "unlisted refusal disagrees with real probe")
    move = real["movement"]
    if event["action"]["type"] == "move_to":
        require(isinstance(move, dict) and event["action"]["to"] is not None
                and move["arrived"] is (move["to"] == event["action"]["to"]),
                "invalid unlisted MoveTo endpoint")
    else:
        require(move is None, "unexpected unlisted movement evidence")
    if real["error"] is not None:
        kind = "unlisted_refused"
    elif move is not None and not move["arrived"]:
        kind = "unlisted_short"
    else:
        kind = "unlisted_executable"
    return kind, probes["view"]["error"] is None


def check_script(row, events):
    """U's replay counts exclude all native end fallbacks. Its AI count includes both seats."""
    u = row["native_detail"]["counters"]
    c = row["ttm_detail"]["counters"]
    cov = row["coverage"]
    requests = count(c, "requested")
    for name, expected in (("replay_requested", requests), ("replay_applied", requests),
                           ("replay_skips", 0), ("replay_refusals", 0),
                           ("ai_fallbacks", count(c, "ai_fallbacks") + count(c, "teacher_fallbacks"))):
        require(count(u, name, required=True) == expected, f"U/E0 {name} mismatch")
    for kinds in (cov["requested"], cov["covered"]):
        require(isinstance(kinds, dict) and sum(count(kinds, name) for name in kinds) == requests,
                "E0 kind counts mismatch")
    require(requests == count(c, "exact_applied") and cov["requested"] == cov["covered"],
            "E0 coverage mismatch")
    require(count(c, "sentinels") == count(cov, "turns", required=True), "E0 sentinel mismatch")
    ends = [e for e in events if e["status"] == "teacher_fallback"]
    require(len(ends) == count(c, "teacher_fallbacks")
            and count(c, "verified_orders") == requests + len(ends), "E0 verified order mismatch")
    for e in ends:
        require(e["action"] == {"type": "end_turn"} and e["source"] in ("automatic", "fallback")
                and e["seat"] == row["key"]["seat"] and e["refused"] is False and e["error"] is None,
                "invalid E0 fallback")


def check_case(row, events, *, legacy=True):
    """Check sparse witnesses per case before aggregation. Return witness counts, not win counts."""
    arm = row["variant"]
    require(arm in VARIANTS and row["ttm_detail"]["id"] == arm
            and row["native_detail"]["id"] == ("U" if arm == "E0" else "N"), "wrong reference arms")
    require(events and events[-1]["status"] == "terminal", "missing terminal witness")
    if arm == "E0":
        check_script(row, events)
    c = row["ttm_detail"]["counters"]
    require(count(c, "unlisted") == sum(count(c, kind) for kind in CLASSES), "unlisted total")
    expected = Counter({kind: 1 for kind in CLASSES if count(c, kind)})
    seen, totals = Counter(), Counter()
    for i, event in enumerate(events):
        require(event["schema"] == "av2.event/1" and baseline.encode(event["key"]) == baseline.encode(row["key"])
                and event["arm"] == arm and count(event, "sequence", required=True) == i
                and (event["status"] == "terminal") == (i == len(events) - 1), "misjoined witness")
        if not legacy and event["status"] in ("unlisted", "c10_masked", "refusal", "advanced", "partial_move_to"):
            probes = field(event, "clone_apply")["after"]
            # Both probes must start with the same serialized player view.
            # This does not establish learner observation equivalence.
            require(probes["real"]["before"]["visible"] == probes["view"]["before"]["visible"],
                    "probe does not match the original decision view")
        if event["status"] == "unlisted":
            kind, view_ok = omission(event)
            seen[kind] += 1
            totals["first_unlisted_witnesses"] += 1
            totals["first_unlisted_real_apply_ok"] += int(kind != "unlisted_refused")
            totals["first_unlisted_view_apply_ok"] += int(view_ok)
            totals["first_" + kind] += 1
        if event["status"] == "first_log_difference" and event["source"] == "ai_log":
            totals["ai_log_batches"] += 1
            totals["ai_log_nonzero_offsets"] += int(ai_log_offset(event, legacy=legacy) > 0)
    require(seen == expected, f"unlisted witnesses for {arm} {row['key']}: {seen} != {expected}")
    return totals


def audit(root):
    d = root / "reference"
    report = json.loads((d / "capabilities.json").read_bytes(), object_pairs_hook=gates._unique)
    variants = report["variants"]
    require(report["schema"] == "task26.reference-capabilities/1" and report["pin"] == custody.PIN
            and report["constructors"] == 3600 and variants.keys() == VARIANTS, "wrong reference panel")
    for name in ("pairs.jsonl", "first.jsonl"):
        require(report["sha256"][name] == baseline.file_hash(d / name), f"{name} digest mismatch")

    rows = gates.read_jsonl(d / "pairs.jsonl")
    groups = groupby(gates.read_jsonl(d / "first.jsonl"), lambda e: (e["arm"], e["key"]))
    total = Counter()
    runs = {v["run_sha256"]: arm for arm, v in variants.items()}
    require(len(runs) == len(VARIANTS), "duplicate reference run")
    for run, arm in sorted(runs.items()):
        require(re.fullmatch("[0-9a-f]{64}", run), "invalid reference run")
        spec = d / run / "run.json"
        require(baseline.file_hash(spec) == run, "reference design digest mismatch")
        design = json.loads(spec.read_bytes(), object_pairs_hook=gates._unique)["design"]
        require(design["variant"] == arm and design["settings"] == variants[arm]["settings"],
                "reference design mismatch")
        version = design["settings"].get("reference_diagnostics", 1)
        require(type(version) is int and version in (1, 2), "unknown reference diagnostics")
        total[f"diagnostics_v{version}_runs"] += 1
        cells = {False: Counter(), True: Counter()}
        for seed in baseline.SEEDS:
            for fog in (False, True):
                for seat in (0, 1):
                    key = dict(study="C", seed=seed, seat=seat, fog_honest=fog, max_turns=250,
                               opp="Basic", free_cities="Basic", replicate=0, opponent_seed_salt=0)
                    r = next(rows, None)
                    require(r and r["schema"] == "av2.outcome/1" and r["variant"] == arm
                            and r["run_sha256"] == run and baseline.encode(r["key"]) == baseline.encode(key),
                            f"missing or misordered case {arm} {key}")
                    identity, stream = next(groups, (None, ()))
                    require(identity == (arm, key), f"missing witness group {arm} {key}")
                    cells[fog].update(check_case(r, list(stream), legacy=version == 1))
                    cells[fog].update(cases=1, scripted=int(arm == "E0"))
        for fog, cell in cells.items():
            published = variants[arm]["modes"]["fog" if fog else "full"]
            for name in ("cases", *FIRST):
                require(count(published, name) == cell[name], f"{arm} cell mismatch in {name}")
            total.update(cell)
    require(next(rows, None) is None and next(groups, None) is None, "extra cases or witnesses")
    require(not (total["diagnostics_v1_runs"] and total["diagnostics_v2_runs"]),
            "mixed reference diagnostics")
    return dict(total)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    print(json.dumps(audit(parser.parse_args().root), sort_keys=True))
