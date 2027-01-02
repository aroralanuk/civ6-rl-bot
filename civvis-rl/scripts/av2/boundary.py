"""Test the visibility flush boundary on the frozen Task 26 first board differences.

This diagnostic accepts one archived event stream. It issues no training actions
and grants no clearance for Task 27. Each case uses one native constructor.
"""
import argparse
from collections import Counter
from dataclasses import asdict
import json
import os
from pathlib import Path
import re
import subprocess

from . import baseline, causes, custody
from .causes import compact, decode, read, require, same, sha

EVENTS = "becc3c0111d6fedab131bfb861241306cea896f44f1c66584091901e869aecf1"
PAIRS = "577ef7fa24df2489790cbef96e400f3d944af21f134907fa84794038d49f0a74"
SCHEDULE = "f42f5cab741318744bee9ca53931e0177444a433d8809a12508417d12065c859"
SPLIT = "b27ea41f81635dc7efaed82a86c68cacec6029724af9918773729c7bd318aa75"
ORIGINAL = "ff26ab3b60691ef5f80581396024f337fbee5efd7e77b6f1eb0f5a6752f4e764"
REPORT = "64d75e7fb952187a3e41392ff3cb2ef5afbe371f27e5df956c0ccd6332305b3f"
RECEIPT = "visibility/report.json"
MEMORY = {"remembered_cities", "remembered_tiles", "turn_units", "turn_visible"}
BUILD = ["cargo", "build", "--release", "--locked", "-p", "civvis-ttm", "--features",
         "v2-lab", "--example", "av2_boundary", "--message-format=json"]


def batches(targets):
    return [[t["key"]["seed"], t["key"]["seat"], t["turn"]] for t in targets]


def subsequent_split(row, events):
    """Verify the second, distinct observation in the blocked version 1 traces.

    A reconstructed gap explains the missing log entry only. The original
    sequence and the blocking decision about its earlier batch stay intact.
    """
    batch = [e for e in events if e["status"] == "first_board_difference"]
    differences = [e for e in events if e["status"] == "first_log_difference"]
    require(len(batch) == len(differences) == 1, "expected two distinct breaks")
    earlier, split = batch[0], differences[0]
    left, right = causes.fields(earlier)["state"]
    n = row["ttm_detail"]["counters"]["aligned_orders"]
    seat = row["key"]["seat"]
    suffix = events[events.index(earlier)+1:]
    gap = causes.break_witness(row, suffix)
    require(earlier["source"] == "boundary" and earlier["origin"] == "observed"
            and left["log_len"] == right["log_len"] <= n and left["log"] == right["log"]
            and gap is not None and gap["status"] == "unlisted"
            and gap["source"] == "proposal" and gap["origin"] == "reconstructed"
            and split["source"] == "learner_attempt" and split["origin"] == "observed"
            and earlier["seat"] == gap["seat"] == split["seat"] == seat
            and earlier["sequence"] < gap["sequence"] < split["sequence"]
            and earlier["turn"] < gap["turn"] <= split["turn"], "unmatched later omission")
    fields = causes.fields(split)
    proposed, actual = fields["log_entry"]
    reason, blocked = causes.reference_break(row, suffix)
    require(not blocked and reason in ("executable_unlisted", "view_unavailable")
            and fields["common_prefix"] == (n,n)
            and same(proposed, [seat, gap["action"]]) and same(actual, [seat, split["action"]])
            and not same(proposed, actual), "unexplained first log split")
    return dict(turn=split["turn"], prefix=n, kind=gap["action"]["type"],
                mechanism=reason, gap=gap["sequence"], split=split["sequence"])


def archived_batch(pair, event):
    """Recover the successful teacher slice from the pinned Task 26 witnesses."""
    # d9e6289 Replay::attempt calls complete_batch *before* resetting offset or
    # incrementing coverage.decisions. Offset counts attempts within the
    # turn. Decision counts learner attempts across turns. Both include
    # refusals, so check the refusal history through this boundary first.
    native, coverage = pair["native_detail"], pair["coverage"]
    counters = pair["ttm_detail"]["counters"]
    refusals = coverage["refusals"]
    offset, decision = event["order_offset"], event["decision"]
    end = causes.fields(event)["state"][0]["log_len"]
    require(causes.uint(offset) and causes.uint(decision) and causes.uint(end)
            and causes.uint(coverage["decisions"]) and offset <= decision < coverage["decisions"]
            and decision < end and same(counters.get("dead_seat_ends", 0), 0)
            and isinstance(refusals, list) and same(counters.get("refusal", 0), len(refusals))
            and all(causes.uint(turn) and turn > event["turn"] for turn, _ in refusals),
            "unsupported teacher decision or order offset")
    # N counts post-AI fallback ends across the entire episode. Only zero
    # identifies the fallback status of this particular batch unambiguously.
    require(native["id"] == "N" and same(native["counters"].get("ai_fallbacks"), 0),
            "unsupported native fallback evidence")
    orders = offset + 1
    return dict(start=end - orders, orders=orders, decision=decision, fallback=False)


def targets(first):
    """Deduplicate only identical pre-log-break endpoints, retaining all arm joins."""
    require(sha(first) == EVENTS, "expected archived Task 26 first.jsonl")
    pairs = first.with_name("pairs.jsonl")
    require(sha(pairs) == PAIRS, "expected archived Task 26 pairs.jsonl")
    joined = {}
    for pair, events in causes.groups(causes.lines(first), causes.lines(pairs)):
        arm = pair["variant"]
        seed, seat, _ = causes.case(pair["key"])
        for e in events:
            if e["status"] != "first_board_difference":
                continue
            key = e["key"]
            causes.check_events(key, arm, events)
            left, right = causes.fields(e)["state"]
            require(key["study"] == "C" and key["fog_honest"] is False and seat == e["seat"]
                    and left["log_len"] == right["log_len"] and left["log"] == right["log"]
                    and left["fog_memory"] != right["fog_memory"], "unsupported batch")
            row = dict(key=key, turn=e["turn"], native=left, scalar=right,
                       terminal=causes.fields(events[-1])["state"][0], **archived_batch(pair, e))
            prior = joined.setdefault((seed, seat), dict(**row, arms=[], later={}))
            require(arm not in prior["arms"] and same(prior, dict(**row, arms=prior["arms"], later=prior["later"])),
                    "conflicting archive witnesses")
            prior["arms"].append(arm)
            prior["later"][arm] = subsequent_split(pair, events)
    out = [joined[k] for k in sorted(joined)]
    require(sum(len(t["arms"]) for t in out) == 62 and causes.digest(batches(out)) == SCHEDULE,
            "unexpected batch roster")
    return out


def log_after(previous, orders):
    """The C14 action chain uses original serde bytes, including field order."""
    value = int(previous.removeprefix("fnv1a64:"), 16)
    for order in orders:
        data = value.to_bytes(8, "little") + compact(order)
        value = 0xcbf29ce484222325
        for byte in data:
            value = ((value ^ byte) * 0x100000001b3) & ((1 << 64) - 1)
    return f"fnv1a64:{value:016x}"


def gameplay_paths(paths):
    """Check the probe's escaped field paths against C14's gameplay projection."""
    if not isinstance(paths, list):
        return False
    for path in paths:
        if not isinstance(path, str) or not re.fullmatch(r"(?:/(?:[^/~\s]|~[01])+)+", path):
            return False
        parts = path.split("/")[1:]
        if parts[0] == "players" and (len(parts) < 3 or parts[1] not in {"0", "1", "2"}):
            return False
        if "fog_memory" in parts or MEMORY.intersection(parts):
            return False
    return len(paths) == len(set(paths))


def compare(target, out):
    """Only the paired flush intervention can earn a mechanism label.

    Both local clones replay successful logged orders from the native
    snapshot with its old notes. Compare material fingerprints there. The
    rolling path has no deferred arm. Check its immediate endpoint including
    notes, without inferring any private attempts or a rolling intervention.
    """
    before, prefix = out["before"], out["prefix"]
    expected, scalar = target["native"], target["scalar"]
    actions, fallback = out["actions"], out["fallback"]
    seat = target["key"]["seat"]
    for name in ("before", "prefix", "immediate", "deferred", "native", "rolling", "terminal"):
        causes.validate_state(out[name])
    fields = out["memory"]
    paths = out["gameplay"]
    if not (same(out["key"], target["key"]) and same(out["turn"], target["turn"])
            and same(out["native"], expected) and same(out["terminal"], target["terminal"])
            and same(out["rolling"], scalar) and same(out["previous_differences"], 0)
            and causes.stable(before, prefix) and causes.stable(out["immediate"], scalar)
            and causes.stable(out["deferred"], expected)
            and out["native_only"] == [] and out["native_only_memory"] == []
            and isinstance(actions, list) and actions and type(fallback) is bool
            and fallback is target["fallback"] and same(len(actions), target["orders"])
            and same(before["log_len"], target["start"])
            and causes.digest(actions) == out["action_sha256"]
            and all(isinstance(a, list) and len(a) == 2 and same(a[0], seat)
                    and isinstance(a[1], dict) and isinstance(a[1].get("type"), str) for a in actions)
            and expected["log_len"] == before["log_len"] + len(actions) + fallback == scalar["log_len"]
            and log_after(before["log"], actions + ([[seat, {"type": "end_turn"}]] if fallback else []))
            == expected["log"] == scalar["log"]
            and isinstance(fields, list) and fields and expected["fog_memory"] != scalar["fog_memory"]
            and all(set(f) == {"seat", "field"} and causes.uint(f["seat"]) and f["seat"] < 3
                    and f["field"] in MEMORY for f in fields)
            and len(fields) == len({(f["seat"], f["field"]) for f in fields})
            and gameplay_paths(paths)
            and bool(paths) == (expected["game"] != scalar["game"])):
        return "unexplained"
    return "deferred_visibility_and_gameplay" if paths else "deferred_visibility"


def proof(path):
    record = read(path)
    wire = record.pop("wire")
    require("actions" not in record and isinstance(wire, str), "missing original action serialization")
    record["actions"] = decode(wire)
    require(compact(record["actions"]) == wire.encode(), "changed action serialization")
    return record


def marker(data, target):
    seed, seat, turn = batches([target])[0]
    return data == f"av2_boundary start {seed} {seat} {turn}\n".encode()


def observe(root, rows, binary, stamp):
    ledger = baseline.campaign(root)
    for row in rows:
        seed, seat, turn = batches([row])[0]
        case = f"boundary/{seed}/{seat}"
        folder = root / case
        folder.mkdir(parents=True)
        require(sha(binary) == stamp, "changed executable")
        cmd = [binary, root, compact(row["key"]).decode(), str(turn)]
        with (folder / "proof.json").open("xb") as dst, (folder / "stderr").open("xb") as err:
            ledger.reserve(case, [custody.Use("dev", seed)])
            proc = subprocess.run(cmd, stdout=dst, stderr=err, check=False)
        data = (folder / "stderr").read_bytes()
        starts = re.findall(rb"^av2_boundary start (\d+) \d+ \d+$", data, re.M)
        ledger.actual(case, [custody.Use("dev", int(s)) for s in starts])
        ledger.reconcile()
        baseline.write_json(folder / "execution.json", dict(exit=proc.returncode, binary=stamp,
                            stderr=sha(folder / "stderr"), proof=sha(folder / "proof.json")))
        require(proc.returncode == 0 and marker(data, row), f"failed {case}")
        print(case, compare(row, proof(folder / "proof.json")), flush=True)


def check_stamp(stamp, source, binary):
    require(stamp["repo_commit"] == source["head"] and stamp["civvis_commit"] == custody.PIN
            and stamp["clean"] is True and stamp["submodule_clean"] is True
            and stamp["features"] == causes.FEATURES and stamp["profile"] == "release"
            and stamp["rustflags"] == "" and stamp["rustc"] and stamp["platform"]
            and stamp["binary_sha256"] == binary and stamp["cargo_lock_sha256"] == source["cargo_lock"]
            and stamp["civvis_lock_sha256"] == source["simulator_lock"]
            and re.fullmatch("[a-f0-9]{64}", stamp["scripts_config_sha256"])
            and stamp["rules_fingerprint"] == "fnv1a64:193d6179c1b5efb3",
            "expected the clean lab release with the Task 26 rules and unchanged simulator")


def _report(root, rows, *, archived_build=None):
    """Read back the full schedule, source, markers and actuals before reporting."""
    baseline.campaign(root)
    require(sha(root / "split.json") == SPLIT and same(read(root / "batches.json"), batches(rows))
            and causes.digest(batches(rows)) == SCHEDULE, "changed campaign")
    build_bytes = (root / "build.json").read_bytes()
    build_hash = baseline.digest(build_bytes)
    if archived_build is not None:
        # The reviewed build digest binds the 44fb274 source, both lockfiles,
        # release stamp, binary and cargo log independently of their agreement.
        require(build_hash == archived_build, "unreviewed visibility build")
    build = decode(build_bytes)
    baseline.check_source(build["source"], build["commit"])
    check_stamp(build["stamp"], build["source"], build["binary"])
    require(build["argv"] == BUILD and re.fullmatch("[0-9a-f]{40}", build["commit"])
            and re.fullmatch("[0-9a-f]{64}", build["binary"])
            and build["cargo_log"] == sha(root / "cargo.jsonl"), "build provenance")
    ledger = list(causes.lines(root / "ledger.jsonl"))[1:]
    require(len(ledger) == len(rows) * 2, "unexpected physical starts")
    results = []
    for i, row in enumerate(rows):
        seed, seat, turn = batches([row])[0]
        case = f"boundary/{seed}/{seat}"
        folder = root / case
        for entry, event in zip(ledger[i*2:i*2+2], ("plan", "actual"), strict=True):
            require(entry["id"] == case and entry["event"] == event
                    and same(entry["uses"], [asdict(custody.Use("dev", seed))]), "ledger case")
        require(marker((folder / "stderr").read_bytes(), row) and same(
            read(folder / "execution.json"), dict(exit=0, binary=build["binary"],
                stderr=sha(folder / "stderr"), proof=sha(folder / "proof.json"))), "constructor evidence")
        out = proof(folder / "proof.json")
        results.append(dict(seed=seed, seat=seat, turn=turn, arms=row["arms"], later=row["later"],
                            reason=compare(row, out),
                            orders=len(out["actions"]), fallback=out["fallback"], memory=out["memory"],
                            gameplay=out["gameplay"], native_only=out["native_only"],
                            proof=sha(folder / "proof.json")))
    return dict(schema="av2.boundary/1", events=EVENTS, pairs=PAIRS, build=build_hash,
                ledger=sha(root / "ledger.jsonl"), starts=len(rows), confirmation="HOLD",
                batches=Counter(r["reason"] for r in results),
                comparisons=Counter(r["reason"] for r in results for _ in r["arms"]), results=results)


def verify(root, rows):
    """A closed archive must reproduce the reviewed receipt, including build.json."""
    path = root / "report.json"
    data = path.read_bytes()
    require(baseline.digest(data) == REPORT, "missing or changed visibility report")
    frozen = decode(data)
    report = _report(root, rows, archived_build=frozen["build"])
    require(same(report, frozen) and sha(path) == REPORT, "inconsistent visibility evidence")
    return report


def link_proof(entry, result, arm, *, decision):
    """Only attach a verified batch to its observed break and separate later omission."""
    require(arm in {"E+-exact", "E+-expanded", "F+-exact", "F+-expanded"}
            and arm in result["arms"] and arm in result["later"], "wrong visibility arm")
    first, split = entry["first"], entry["first_log"]
    later = result["later"][arm]
    reason = "deferred_visibility_and_gameplay" if result["gameplay"] else "deferred_visibility"
    require(entry["blocking"] is True and entry["mechanism"] == "unknown_boundary"
            and entry["log_equal"] is False and result["reason"] == reason
            and gameplay_paths(result["gameplay"])
            and first and first["status"] == "first_board_difference"
            and causes.uint(first["order_offset"]) and causes.uint(decision)
            and same(first["decision"], decision) and first["order_offset"] <= decision < later["prefix"]
            and same(first["order_offset"] + 1, result["orders"]) and result["fallback"] is False
            and split and split["status"] == "first_log_difference"
            and first["arm"] == split["arm"] == arm
            and first["seat"] == split["seat"] == result["seat"]
            and result["turn"] == first["turn"] < split["turn"] == later["turn"]
            and first["sequence"] < later["gap"] < split["sequence"] == later["split"]
            and entry["aligned_orders"] == later["prefix"], "mismatched visibility break")
    return dict(entry, mechanism=reason, blocking=False,
                visibility=dict(report=REPORT, proof=result["proof"], original=entry["mechanism"],
                                later=later))


def attach(root, binding, records, specs):
    """Join the frozen intervention only after regenerating the original HOLD and all proofs.

    Receipt bytes, including the ledger, binary and each proof digest, are
    committed by the 17th input. The worker receives no extra action data.
    """
    folder = root / "visibility"
    path = root / RECEIPT
    require(not folder.is_symlink() and not path.is_symlink() and path.is_file()
            and sha(path) == REPORT, "missing or changed visibility report")
    require(binding["reference/pairs.jsonl"] == PAIRS and binding["reference/first.jsonl"] == EVENTS
            and causes.digest(sorted(specs)) == causes.PARALLEL_REFERENCE,
            "visibility proof belongs to another panel")
    original = causes.reference_check(records)
    require(baseline.digest(compact(original, sort=True) + b"\n") == ORIGINAL,
            "unexpected unresolved reference panel")
    rows = targets(root / "reference/first.jsonl")
    report = verify(folder, rows)
    pending = {(causes.case(item["key"]), item["variant"]) for item in original["blockers"]}
    resolved = {}
    for row, result in zip(rows, report["results"], strict=True):
        slot = (result["seed"], result["seat"], "full")
        for arm in result["arms"]:
            key = (slot, arm)
            require(key in pending and key not in resolved, "unrelated or duplicate visibility proof")
            # The frozen report has no learner decision column. Carry it
            # directly from the joined Task 26 event, keeping the receipt intact.
            resolved[key] = link_proof(records[slot][arm], result, arm, decision=row["decision"])
    require(resolved.keys() == pending and len(pending) == 62, "incomplete visibility evidence")
    for (slot, arm), item in resolved.items():
        records[slot][arm] = item
    binding[RECEIPT] = REPORT


def run(root, rows, commit):
    require(re.fullmatch("[0-9a-f]{40}", commit), "expected a full integration SHA")
    require(not any(k.startswith("CIVVIS_") for k in os.environ), "unset simulator overrides")
    source = baseline.source(baseline.RL, commit)
    root.mkdir()
    with (root / "cargo.jsonl").open("xb") as log:
        subprocess.run(BUILD, cwd=baseline.RL, stdout=log, check=True)
    [binary] = [Path(e["executable"]) for e in causes.lines(root / "cargo.jsonl")
                if e["reason"] == "compiler-artifact" and e["target"]["name"] == "av2_boundary"
                and e["target"]["kind"] == ["example"] and e["executable"]]
    stamp = sha(binary)
    identity = decode(subprocess.check_output([binary, "--identity"]))
    check_stamp(identity, source, stamp)
    require(baseline.source(baseline.RL, commit) == source, "changed build inputs")
    baseline.write_json(root / "build.json", dict(source=source, commit=commit, binary=stamp, stamp=identity, argv=BUILD,
                        cargo_log=sha(root / "cargo.jsonl")))
    custody.prepare(root)
    require(sha(root / "split.json") == SPLIT, "unexpected split")
    baseline.write_json(root / "batches.json", batches(rows))
    observe(root, rows, binary, stamp)
    require(sha(binary) == stamp and source == baseline.source(baseline.RL, commit), "changed source or build")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--first", type=Path, required=True)
    parser.add_argument("--root", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", metavar="CLEAN_COMMIT")
    mode.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    rows = targets(args.first)
    if args.run:
        run(args.root, rows, args.run)
        report = _report(args.root, rows)
        baseline.write_json(args.root / "report.json", report)
    else:
        report = verify(args.root, rows)
    print(json.dumps(report["batches"], sort_keys=True))
    return 2 if report["batches"]["unexplained"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
