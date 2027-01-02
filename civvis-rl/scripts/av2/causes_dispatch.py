"""Task 27 development guard for a fresh, reviewed parallel preview.

The existing engineering guard must have completed first. No games or writes
without --run. A failed attempt cannot be resumed by this coordinator.
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import repeat
import multiprocessing
import os
from pathlib import Path
import resource
import subprocess as sp
import time

from . import baseline as b, causes as c, custody, reference
from .causes import require
from .workers import worker_count

SCHEDULE = "22f5e7fc17264c3133a97ee9d83d6d098398052a567ec8e58d44f0049e6824fb"
SPLIT = "b27ea41f81635dc7efaed82a86c68cacec6029724af9918773729c7bd318aa75"
PARALLEL = c.WORKERS[1:]


def preflight(trial, preview, workers):
    root = trial / "attempt"
    require(type(workers) is int and workers in PARALLEL,
            "expected 2 to 4 workers, use the serial guard for one worker")
    require(__debug__ and Path.cwd() == c.ROOT and not any(k.startswith("CIVVIS_") for k in os.environ)
            and os.environ.get("RAYON_NUM_THREADS") == "1" and os.environ.get("RUST_MIN_STACK") == "33554432",
            "expected a clean lab shell with one thread per map")
    require(not (trial / "dev").exists() and not (root / "causes").exists() and not root.is_symlink(),
            "expected a fresh development attempt")
    head = (trial / "revision").read_text().strip()
    source = b.source(c.ROOT, head)
    ledger = b.campaign(root)
    rows = list(c.lines(ledger.path))
    engineering = [dict(role="engineering", seed=100123, kind="game", row=None, episode=None)] * 4
    require(c.sha(root / "split.json") == SPLIT and len(rows) == 3
            and all(row["id"] == "task27/engineering" and row["event"] == event and c.same(row["uses"], engineering)
                    for row, event in zip(rows[1:], ("plan", "actual"), strict=True)), "wrong engineering ledger")
    verified = c.read(trial / "engineering/verified.json")
    require(verified["source"] == source and verified["ledger"] == c.sha(ledger.path)
            and verified["log"] == c.sha(trial / "engineering/stdout.log"), "changed engineering release or uses")
    exe = Path(os.environ.get("CARGO_TARGET_DIR", "target")).resolve() / "release/v2lab"
    init = c.read(root / "protocol.json")["initializer"]
    spec = c.read(preview)
    require(init["repo_commit"] == head and init["profile"] == "release" and init["clean"] is True
            and init["submodule_clean"] is True and init["civvis_commit"] == c.PIN and init["features"] == c.FEATURES
            and init["binary_sha256"] == c.sha(exe) and c.same(init, spec["build"])
            and c.same(spec["workers"], workers), "wrong release or preview worker count")
    starts = list(c.schedule())
    require(len(starts) == 600 and b.digest(b"".join(c.compact(s) + b"\n" for s in starts)) == SCHEDULE,
            "changed physical schedule")
    audit = reference.audit(root)
    require(audit["cases"] == 1800 and audit["scripted"] == 200, "incomplete reference panel")
    run = c.check_plan(root, preview, exe, workers=workers)
    args = ["--root", str(root), "--workers", str(workers)]
    fresh = sp.check_output([str(exe), "check-causes", *args, "--format", "json"])
    require(b.digest(fresh) == run and fresh == preview.read_bytes(), "stale preview")
    return ledger, dict(source=source, argv=[str(exe), "causes", *args], binary_sha256=init["binary_sha256"],
                        build_log=c.sha(trial / "build-lab.log"), ledger=verified["ledger"], plan=starts,
                        run_sha256=run, marker_order="map")


def verify_map(directory, spec, seed, historical):
    """Independent read of the four cases, including both historical fog controls."""
    summary = Counter()
    for row, events in c.map_shard(directory, seed):
        c.common(row, events, directory.name, spec)
        result = c.inspect_m(row, events)
        summary.update(pairs=1, events=len(events))
        if row["key"]["fog_honest"]:
            key = c.case(row["key"])
            melee = result["melee"]
            require(not c.historical_difference(row, events[-1]["after"], historical.pop(key), melee),
                    f"incorrect historical effect for {key}")
            summary.update(fog_misses=sum(melee.values()), fog_missing=melee.get("unit_missing", 0))
    require(not historical and summary["pairs"] == 4, f"incomplete map {seed}")
    return summary


def strict_evidence(root, directory, workers):
    # This pool starts only after the game processes exit. Workers read their
    # own files and return small counts. Only the coordinator writes receipts.
    dest = root / "causes"
    matrix = c.read(dest / "matrix.json")
    spec = c.read(directory / "run.json")
    receipt = c.constructor_receipt(root, directory, spec["build"])
    require(matrix["run_sha256"] == directory.name and receipt["workers"] == workers
            and c.same(matrix["constructor_receipt"], receipt) and not matrix["blockers"]
            and not matrix["historical_blockers"] and matrix["chains_sha256"] == c.sha(dest / "chains.jsonl")
            and matrix["integrity"] == "verified" and matrix["acceptance"] == matrix["confirmation"] == "HOLD",
            "blocked or changed Task 27 evidence")
    c.check_maps(directory)
    historical = c.historical_m()
    controls = [{k:historical.pop(k) for k in map(c.case, c.map_keys(seed, fog_only=True))} for seed in c.PANEL]
    summary = Counter()
    with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        for result in pool.map(verify_map, repeat(directory), repeat(spec), c.PANEL, controls):
            summary.update(result)
    require(not historical and summary["pairs"] == 200, "incomplete development replay")
    return dict(summary)


def record_maps(write, run, starts):
    for seed, group in c.by_map(starts).items():
        write(f"task27/dev/{run}/{seed}", [custody.Use(s["role"], s["seed"]) for s in group])


def run(trial, preview, workers=None, *, execute=False):
    workers = worker_count(workers)
    ledger, plan = preflight(trial, preview, workers)
    run_id = plan["run_sha256"]
    if not execute:
        return run_id
    root, entry = trial / "attempt", trial / "dev"
    entry.mkdir()
    b.write_json(entry / "plan.json", plan)
    require(c.sha(ledger.path) == plan["ledger"], "ledger changed during preflight")
    record_maps(ledger.reserve, run_id, plan["plan"])
    out, err = entry / "stdout.log", entry / "stderr.log"
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    start = time.monotonic()
    with out.open("xb") as stdout, err.open("xb") as stderr:
        result = sp.run(plan["argv"], stdout=stdout, stderr=stderr)
    elapsed = time.monotonic() - start
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    observed = dict(exit=result.returncode, elapsed=elapsed, stdout=c.sha(out), stderr=c.sha(err),
                    cpu=after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime)
    if result.returncode:
        b.write_json(entry / "observed.json", observed)
        raise ValueError("worker failed, preserve the open reservations and raw map logs")
    directory = root / "causes" / run_id
    require(c.sha(directory / "run.json") == run_id == c.sha(preview), "published run differs from preview")
    starts, hashes = c.parallel_starts(directory, err)
    b.write_json(entry / "observed.json", dict(observed, starts=starts, map_stderr=hashes))
    require(c.same(starts, plan["plan"]) and c.same(c.read(entry / "plan.json"), plan)
            and c.sha(Path(plan["argv"][0])) == plan["binary_sha256"]
            and b.source(c.ROOT, plan["source"]["head"]) == plan["source"], "changed plan, source or executable")
    c.check_maps(directory)
    c.check_stdout(directory, out)
    record_maps(ledger.actual, run_id, starts)
    ledger.reconcile()
    details = c.report(root)
    require(details["run_sha256"] == run_id and not details["blockers"], "blocked Task 27 report")
    strict = strict_evidence(root, directory, workers)
    b.write_json(entry / "verified.json", dict(source=plan["source"], ledger=c.sha(ledger.path),
                                              log=c.sha(out), details=details, strict=strict))
    return run_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", type=Path, required=True)
    parser.add_argument("--preview", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=PARALLEL, help="map and evidence workers (AV2_WORKERS or 4)")
    parser.add_argument("--run", action="store_true", help="reserve and dispatch the approved panel once")
    args = parser.parse_args()
    # Match the sourced shell on direct CLI calls. Reject conflicting settings
    # in preflight instead of silently changing an existing booking.
    os.environ.setdefault("RAYON_NUM_THREADS", "1")
    os.environ.setdefault("RUST_MIN_STACK", "33554432")
    print(run(args.trial.resolve(), args.preview.resolve(), args.workers, execute=args.run))


if __name__ == "__main__":
    main()
