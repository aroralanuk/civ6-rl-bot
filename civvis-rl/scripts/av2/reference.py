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
    require(isinstance(data, dict), f"invalid record for {key}")
    value = data.get(key, None if required else 0)
    require(type(value) is int and value >= 0, f"missing or invalid count {key}")
    return value


def field(event, name):
    resources = event.get("resources")
    require(isinstance(resources, list) and all(isinstance(r, dict) and "field" in r for r in resources),
            f"invalid resources for {name}")
    matches = [r for r in resources if r["field"] == name]
    require(len(matches) == 1, f"missing or duplicate {name} evidence")
    return matches[0]


def log_lengths(event):
    span = field(event, "state")
    return (count(span.get("before"), "log_len", required=True),
            count(span.get("after"), "log_len", required=True))


def ai_log_offset(event, *, legacy=True):
    """Successful log index within an AI batch. Deltas still cover the entire batch."""
    require(event["status"] == "first_log_difference" and event["source"] == "ai_log",
            "expected an AI log difference")
    start, end = log_lengths(event)
    prefix = field(event, "common_prefix")
    aligned = count(prefix, "before", required=True)
    require(aligned == count(prefix, "after", required=True) and start <= aligned < end,
            "common prefix outside AI batch")
    # d9e6289 recorded zero at the start of every AI batch.
    offset = count(event, "order_offset", required=True)
    require(offset == aligned - start or (legacy and offset == 0), "inconsistent AI offset")
    return aligned - start


def is_log_entry(entry):
    return (isinstance(entry, list) and len(entry) == 2
            and type(entry[0]) is int and 0 <= entry[0] <= 2
            and isinstance(entry[1], dict) and isinstance(entry[1].get("type"), str)
            and bool(entry[1]["type"]) and (entry[1]["type"] != "end_turn" or len(entry[1]) == 1))


def check_log_source(row, event):
    """Replay::append_log observes either an AI batch or a successful Env attempt."""
    source = event.get("source")
    require(source in ("ai_log", "learner_attempt", "automatic", "fallback")
            and event.get("origin") == "observed"
            and all(event.get(k) is None for k in ("plan", "parent", "frame", "end_cause"))
            and {"error", "refused", "index", "full_rank"} <= event.keys()
            and event["error"] is None and event["refused"] is (None if source == "ai_log" else False),
            "invalid first log difference source")
    c = row["ttm_detail"]["counters"]
    teacher = count(row["key"], "seat", required=True)
    seat = count(event, "seat", required=True)
    decision = count(event, "decision", required=True)
    decisions = count(row["coverage"], "decisions", required=True)
    offset = count(event, "order_offset", required=True)
    length = count(event, "prefix_len", required=True)
    require(teacher < 2 and decision <= decisions and offset < 2**32, "invalid first log difference position")
    if source in ("ai_log", "fallback"):
        # Both the opponent and free cities are controlled by BasicAi.
        require(seat != teacher and count(c, "ai_turns") > 0, "invalid AI log seat or batch")
    else:
        # The teacher's turn offset includes refused attempts.
        require(seat == teacher and offset <= decision, "invalid teacher log seat or offset")
    if source == "learner_attempt":
        # Includes mandatory captures and synthetic ends. RawMenu always
        # places EndTurn first when it is offered.
        index = count(event, "index", required=True)
        require(decision < decisions and index == count(event, "full_rank", required=True) < length
                and (event["action"]["type"] != "end_turn" or index == 0),
                "invalid first log difference learner attempt")
        return
    require(length == 0 and event["index"] is event["full_rank"] is None,
            "unexpected menu at first log difference")
    if source == "fallback":
        require(event["action"] == {"type": "end_turn"} and count(c, "ai_fallbacks") > 0 and offset == 0,
                "invalid AI fallback end")
    if source == "automatic":
        require(event["action"] == {"type": "end_turn"} and count(c, "dead_seat_ends") > 0,
                "invalid eliminated learner end")


def check_first_log(row, events, *, legacy):
    """Join the first unequal successful order to the final shared prefix."""
    c = row["ttm_detail"]["counters"]
    native = count(row["native_detail"]["counters"], "successful_orders", required=True)
    total = count(c, "successful_orders", required=True)
    aligned = count(c, "aligned_orders", required=True)
    terminal = field(events[-1], "common_prefix")
    require(log_lengths(events[-1]) == (native, total) and aligned <= min(native, total)
            and count(c, "log_equal", required=True) == int(aligned == native == total)
            and count(terminal, "after", required=True) == aligned and "before" in terminal,
            "inconsistent terminal log prefix")
    expected = terminal["before"]
    require(expected is None if aligned == native else is_log_entry(expected),
            "invalid next native log entry")
    # A native-only tail has no actual order for append_log to witness.
    differences = [e for e in events if e["status"] == "first_log_difference"]
    require(len(differences) == int(aligned < total) and (row["variant"] != "E0" or not differences),
            "missing or unexpected first log difference")
    if not differences:
        return None
    event = differences[0]
    entry = field(event, "log_entry")
    require("before" in entry and baseline.encode(entry["before"]) == baseline.encode(expected)
            and is_log_entry(entry.get("after")) and entry["after"] != expected
            and baseline.encode(entry["after"]) == baseline.encode([event.get("seat"), event.get("action")]),
            "inconsistent first log entry")
    check_log_source(row, event)
    prefix = field(event, "common_prefix")
    start, end = log_lengths(event)
    require(count(prefix, "before", required=True) == count(prefix, "after", required=True) == aligned
            and end <= total, "detached first log difference")
    if event["source"] == "ai_log":
        return ai_log_offset(event, legacy=legacy)
    require(start == aligned and end == start + 1, "invalid single-order log span")
    return None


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
    require(seen == expected, f"unlisted witnesses for {arm} {row['key']}: {seen} != {expected}")
    offset = check_first_log(row, events, legacy=legacy)
    if offset is not None:
        totals["ai_log_batches"] += 1
        totals["ai_log_nonzero_offsets"] += int(offset > 0)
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
