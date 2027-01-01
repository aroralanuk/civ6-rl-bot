"""Reconcile public Task 28 histories or the complete local release. Does not start games."""
import argparse
from collections import Counter
import fcntl
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[2]), str(HERE)]
from scripts.av2 import baseline, causes as c, custody, faith, founding, horizon, interventions as iv, retry
from scripts.av2.causes import require, same
from scripts.av2 import accord, choice, continuation, earned, purchase_recheck, refresh_controls, step_audit
import guard
from parity import compare
from tables import physical, table
from recount import recount

BASE = "a37e68dab948a6e55be1e3b5c9bec2a89b1b6309"
RELEASE = "e53c89c30672a83142106bba8fcebe4c9265fd74"
CHECKS = "f84d2307a44adab5314dbdeac056abf78685dc781ec63a0a8dcbd50790ec5700"
GUARD = "62da48d39a8b8fe3436a0a266f4789359fc30c09fc73776378850a65276eb8aa"
PATCH = "8e626394a3c7d190e351fdbda573b6c641e34e3361978ae002ddfa274cc7b2ed"
PROTOCOL = "a8028934bd8b348108ed5fedef31809383cf1d59edb2450bb22b96fbe1f85fa0"
RECEIPTS = "7b29fa60f3747ba6de571721497bcf6a4567a761cf71b51940a016e00b064e82"
PANEL = "faa25b15765ab836a58817fc85a4f2badbb3145b96fc05a18cbef73e952b7d66"
INVENTORY = "2c0a5155aa798da48ef24e6812bb7df96ff70b635555733c6ba8c6648f4af654"
PREVIOUS = runpy.run_path(str(HERE.parent / "deployment-268b9ce" / "verify.py"))
OLD = PREVIOUS["OLD"]


def regression(root, archive):
    folder = root / "signed-01"
    body = (folder / "fast.json").read_bytes()
    subprocess.run(["ssh-keygen", "-Y", "verify", "-I", "coordinator", "-n", "av2.fast",
                    "-f", folder / "allowed_signers", "-s", folder / "fast.json.sig"],
                   input=body, check=True, stdout=subprocess.DEVNULL)
    require(same(c.decode(body), dict(schema="av2.fast/1", accepted=list(range(20, 27)), task=29)),
            "changed engineering task list")
    plan, seen, done, results = (c.read(folder / (k + ".json"))
                                 for k in ("schedule", "observed", "verified", "results"))
    baseline.check_source(plan["source"], RELEASE)
    require(done["head"] == RELEASE and plan["id"] == "engineering/fast29/" + RELEASE
            and plan["split"] == OLD["ENGINEERING_SPLIT"] and c.sha(root / "signed.py") == plan["guard"] == GUARD
            and plan["workers"] == 3 and plan["test_threads"] == 1
            and plan["pending"] == results["pending"] == [27, 28, *range(30, 50)]
            and done["promotion"] == "HOLD" and seen["exit"] == 0, "unauthenticated run")
    require(c.sha(folder / "checks.log") == seen["checks_sha256"]
            and c.sha(folder / "results.json") == seen["results_sha256"]
            and c.digest(plan["checks"]) == CHECKS
            and same(plan["checks"], [[row["task"], row["command"]] for row in results["checks"]])
            and all(row["passed"] is True for row in results["checks"]), "incomplete signed targets")
    log = (folder / "checks.log").read_text()
    py = list(map(int, re.findall(r"^(\d+) passed(?:, [^\n]+)? in [\d.]+s$", log, re.M)))
    rs = list(map(int, re.findall(r"^test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; "
                                  r"0 filtered out;", log, re.M)))
    require(same(py, done["python"]) and same(rs, done["rust"]) and len(rs) == 11 and len(py) == 49
            and len(py) + len(rs) == done["targets"] == len(plan["checks"])
            and sum(py) + sum(rs) == done["tests"], "inconsistent test totals")
    starts = re.findall(r"av2_[\w.-]+ start [^\n]+", log)
    require(starts == OLD["physical"](archive) == plan["starts"] == seen["starts"]
            and len(starts) == done["starts"] == 188, "different physical start schedule")
    seeds = [int(s.split()[2]) for s in starts]
    OLD["reconcile"](folder / "engineering", plan["id"], seeds, "engineering", done["ledger_sha256"])
    return dict(revision=RELEASE, checks_sha256=seen["checks_sha256"], ledger_sha256=done["ledger_sha256"],
                targets=done["targets"], python=sum(py), rust=sum(rs), tests=done["tests"],
                seconds=results["seconds"], starts=len(starts), by_seed=dict(Counter(map(str, seeds)))), log


def join(cases, paths, text):
    release = compare(cases, paths)
    evidence = horizon.verify(text, cases)
    require(release["parity"], "unexpected changes against reviewed histories")
    matched = refresh_controls.verify()
    independent = recount(text)
    for row, check in zip(evidence["rows"], independent, strict=True):
        require(same({k: row[k] for k in check}, check), "independent founding comparison failed")
    return dict(scope="engineering", promotion="HOLD", confirmation="HOLD", base=BASE,
                revision=RELEASE, pin=custody.PIN, protocol_sha256=PROTOCOL, source_patch_sha256=PATCH,
                parity=release, recoveries={k: matched[k] for k in (
                    "same_memory", "missing_matched_memory", "matched_recoveries", "recovered_relations")},
                founding=evidence, independent=independent)


def public():
    require(c.sha(HERE / "protocol.md") == PROTOCOL, "changed protocol")
    text = gzip.decompress((HERE / "receipts.txt.gz").read_bytes())
    body = gzip.decompress((HERE / "executor/cases.jsonl.gz").read_bytes())
    require(sha256(text).hexdigest() == RECEIPTS and sha256(body).hexdigest() == PANEL,
            "different public excerpts")
    cases = {}
    for line in body.splitlines():
        case = c.decode(line)
        row = case["row"]
        key = row["variant"], row["key"]["seed"], row["key"]["seat"]
        require(key not in cases, "duplicate history")
        cases[key] = case
    path = HERE / "executor/direct.json"
    require(c.sha(path) == "964772d7e149d8ff59a712f354150b0c164547f4e3a49304b4ed6c5c43d440e3",
            "wrong direct histories")
    result = join(cases, c.read(path), text.decode())
    bounds = c.read(HERE / "executor/bounds.json")
    expect = result["parity"]["counts"]
    require(bounds["head"] == RELEASE and bounds["pin"] == custody.PIN
            and bounds["fixtures_sha256"] == c.sha(HERE / "executor/fixtures.jsonl")
            and bounds["confirmation"] == "HOLD" and bounds["workers"] == 1
            and bounds["events"] == expect["events"] and bounds["cases"] == expect["cases"],
            "unbound fixtures")
    plans = iv.diagnose(cases)["records"]
    rows, matched = table(plans)
    require(len(plans) == expect["replans"] and matched == result["recoveries"]["matched_recoveries"]
            and rows.encode() == (HERE / "recoveries.csv").read_bytes(), "wrong recovery table")
    movement = physical(cases)
    require(movement["indexed"] == expect["choices"] - expect["legacy_choices"], "wrong R/V total")
    require(same(sorted(cases), sorted((r["variant"], r["key"]["seed"], r["key"]["seat"])
                                        for r in c.lines(HERE / "executor/fixtures.jsonl")))
            and all(same(r, cases[r["variant"], r["key"]["seed"], r["key"]["seat"]]["row"])
                    for r in c.lines(HERE / "executor/fixtures.jsonl"))
            and bounds["verified_shards"] == 18 and bounds["physical_start_count"] == 72
            and same(bounds["seeds"], list(iv.SEEDS)) and set(bounds["variants"]) == iv.VARIANTS
            and all(bounds["totals"][k] == expect[name] for k, name in (
                ("plans", "plans"), ("turns", "turns"), ("recovered", "recoveries"), ("decisions", "choices"),
                ("rollbacks", "rollbacks"), ("commits", "commits"), ("extra_plans", "replans"))),
            "inconsistent published outcomes or bounds")
    return dict(result, physical=movement, excerpts=dict(receipts=RECEIPTS, cases=PANEL, bounds=c.sha(HERE / "executor/bounds.json"),
                                     fixtures=bounds["fixtures_sha256"]))


def match(path, expected, filename):
    require(c.sha(path / filename) == c.sha(expected / filename), "changed " + filename)


def ledger_check(root, schedules):
    ledger = baseline.campaign(root)
    require(c.sha(root / "split.json") == guard.CURRENT[0], "changed public allocation")
    with ledger.path.open("rb") as f:
        fcntl.flock(f, fcntl.LOCK_SH)
        _, reserved, actual = custody._replay_ledger(f, ledger.roster)
    uses = {key: [dict(seed=s, role="engineering", kind="game", row=None, episode=None)
                  for s in seeds] for key, seeds in schedules.items()}
    require(actual == set(uses) and same(reserved, uses), "physical ledger mismatch")
    return c.sha(ledger.path)


def release_checks(root, archive):
    run = root / "release-01"
    target = run / "attempt-01"
    direct = run / "direct-01"
    tests = target / "tests"
    guard.confirm(run)
    for name, text in guard.sources(archive).items():
        require((run / "guards" / name).read_text() == text, "different release guard")
    require("Reproduced the 36-case report and rejected 108 incomplete turn reports."
            in (run / "archive-rehearsal.log").read_text(), "missing rehearsal")
    build = c.read(run / "build.json")
    require(build["revision"] == RELEASE and build["profile"] == "release" and build["pin"] == custody.PIN,
            "unverified compiler receipt")
    hashes = build["files"]
    def built(binary):
        # Test plans may use Cargo's relative path or a resolved one.
        found = [value for key, value in hashes.items() if key == binary or key.endswith("/" + binary)]
        require(len(found) == 1, "unbound binary " + binary)
        return found[0]

    for name, count in (("av2_protocol", 25), ("av2_executor", 16)):
        plan = c.read(tests / (name + "-plan.json"))
        baseline.check_source(plan["source"], RELEASE)
        actual = c.read(tests / (name + "-actual.json"))
        log = tests / (name + ".log")
        require(actual["exit"] == 0 and actual["log_sha256"] == c.sha(log)
                and same(plan["ordered"], actual["observed"])
                and plan["binary_sha256"] == built(plan["argv"][0])
                and plan["argv"][1:] == ["--test-threads=1", "--nocapture"]
                and len(plan["tests"]) == count
                and f"test result: ok. {count} passed; 0 failed; 0 ignored; 0 measured; 0 filtered out" in log.read_text(),
                "wrong engineering tests")
    old = archive / guard.RELEASE / "engineering/release-01-28"
    ref = old / "inputs/source"
    guard.approve(target, ref)
    guard.approve(direct / "attempt", ref)
    order = c.read(ref / "task28/task28-handoff26/constructor-schedule.json")["test_order"]
    starts = sum(order.values(), [])
    require(same(starts, plan["ordered"]) and len(starts) == 22, "changed executor start schedule")
    watchdog = c.read(tests / "watchdog.json")
    raw = (tests / "av2_executor.log").read_text()
    samples = list(map(int, re.findall(r"teacher turn [LRV] [1-3] (\d+) ns", raw)))
    require(same(watchdog["ns"], samples) and len(samples) == 9 and 0 < max(samples) == watchdog["p99_ns"]
            and max(samples) * 10 <= 60_000_000_000 and watchdog["seconds"] == 60, "invalid watchdog")
    actual = [[int(seed), role] for seed, role in
              re.findall(r"av2_\w+ start (\d+) ([\w-]+)", raw)]
    require(same(actual, starts) and raw.count(" start 100") == len(starts), "wrong test markers")
    require(same(plan["tests"], list(order)), "changed executor tests")
    branches = faith.engineering_fixture(target, continuations=True)
    require(same(branches, c.read(run / "report.json")) and len(branches["continuations"]) == 6
            and (run / "branches.txt").read_bytes() == (old / "branches.txt").read_bytes(),
            "different faith branches")
    schedule, observed, audit = [c.read(target / (f + ".json")) for f in ("schedule", "actual", "coordinator-audit")]
    expected = [[seed, arm, seat] for _, variant in sorted(schedule["variants"].items())
                for seed in (100123, 100139) for seat in range(2) for arm in ("N", variant[2])]
    markers = [[int(s), a, int(i)] for s, a, i in re.findall(
        r"^av2_controls start (\d+) ([NLRV]) seat=([01]) fog=true$", (target / "test.log").read_text(), re.M)]
    require(len(expected) == 72 and same(markers, expected) and same(expected, schedule["plan"])
            and same(expected, observed["starts"]) and observed["ordered_match"] is True and observed["exit"] == 0
            and set(schedule["variants"].values()) == set(iv.VARIANTS)
            and schedule["runner_sha256"] == c.sha(run / "guards/release28.py")
            and observed["log_sha256"] == c.sha(target / "test.log")
            and observed["stdout_sha256"] == c.sha(target / "stdout.jsonl")
            and schedule["exe_sha256"] == audit["release"]["binary_sha256"] == (run / "binary.sha256").read_text().strip()
            and schedule["head"] == audit["release"]["repo_commit"] == RELEASE
            and schedule["exe_sha256"] in hashes.values(), "wrong dispatcher receipt")
    ledger = ledger_check(target, {"task28/tests": [s for s, _ in starts],
                                   "task28/dispatcher": [s for s, _, _ in expected]})
    require((target / "reconciled.sha256").read_text() == ledger + "  ledger.jsonl\n"
            and same(schedule["release"], audit["release"]) and observed["count"] == len(expected)
            and schedule["pin"] == custody.PIN and audit["release"]["civvis_commit"] == custody.PIN,
            "wrong release identity or ledger")
    cases = iv.audited_cases(target)
    require(ledger == audit["ledger"] and audit["resume_starts"] == 0
            and audit["confirmation"] == "HOLD", "incomplete dispatcher closure")
    original = c.read(old / "attempt-01/coordinator-audit.json")["report"]["review_deltas"]
    changes = audit["report"]["review_deltas"]
    key = lambda row: row["case"]
    require(len(original) == 30 and same(sorted(changes, key=key), sorted(original, key=key)),
            "undispositioned differences from the debug run")
    require("RuntimeError: HOLD pending diagnosis of the R/V differences in coordinator-audit.json"
            in (run / "verify.log").read_text(), "missing debug comparison warning")
    direct_plan = c.read(direct / "plan.json")
    verify = c.read(direct / "verified.json")
    baseline.check_source(direct_plan["source"], RELEASE)
    native = [dict(seed=seed, role="engineering", stage=f"seat{seat}")
              for seed in (100123, 100139) for seat in range(2)]
    receipt = c.read(direct / "observed.json")
    native_ledger = ledger_check(direct / "attempt", {"av2_native_paths/engineering": [r["seed"] for r in native]})
    raw = (direct / "stdout.log").read_text()
    markers = [dict(seed=int(s), role="engineering", stage=t) for s, t in re.findall(
        r"av2_native_paths start (\d+) (\w+)", raw)]
    require(same(markers, native) and direct_plan["argv"][1:] == ["--test-threads=1", "--nocapture"]
            and direct_plan["build_log"] == c.sha(run / "build.log")
            and verify["details"]["paths"] == c.sha(HERE / "executor/direct.json")
            and "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out" in raw,
            "wrong native verification")
    require(same(direct_plan["plan"], native) and same(receipt["starts"], native)
            and direct_plan["binary_sha256"] == built(direct_plan["argv"][0])
            and receipt["exit"] == 0 and native_ledger == verify["ledger"]
            and c.sha(direct / "stdout.log") == verify["log"] == receipt["stdout"]
            and raw.count("av2_native_paths start ") == len(native), "wrong independent starts")
    paths = [c.decode(line) for line in re.findall("^direct_native (.*)$", raw, re.M)]
    require(same(paths, c.read(HERE / "executor/direct.json")), "direct path mismatch")
    for name in ("fixtures.jsonl", "bounds.json"):
        match(target / "executor", HERE / "executor", name)
    text = "".join((run / f"horizon/{s}-{i}.jsonl").read_text() for s in (100123, 100139) for i in (0, 1))
    result = join(cases, paths, text)
    require(sha256(text.encode()).hexdigest() == RECEIPTS and sha256(panel_bytes(cases)).hexdigest() == PANEL,
            "different archived or public content")
    require(result["parity"]["parity"], "reconcile fresh changes")
    return dict(executor_tests=41, faith_branches=18, test_starts=len(starts), dispatch_starts=len(expected),
                direct_starts=len(native), native_tests=1, resume_starts=0, historical_debug_deltas=len(changes),
                new_deltas=0, binary_sha256=schedule["exe_sha256"], ledger_sha256=ledger, direct_ledger=native_ledger,
                guards=c.sha(run / "guard.log"), audit=c.sha(target / "coordinator-audit.json"),
                dispatcher_seconds=observed["elapsed_seconds"], watchdog_p99_ns=max(samples),
                dispatcher_cpu_seconds=observed["cpu_user_seconds"] + observed["cpu_system_seconds"])


def panel_bytes(cases):
    return b"".join(c.compact(cases[k]) + b"\n" for k in sorted(cases))


def evaluate(root, archive):
    for name, value in [("revision", RELEASE), ("base", BASE), ("pin", custody.PIN)]:
        require((root / name).read_text().strip() == value, f"wrong {name}")
    require(c.sha(root / "protocol.md") == PROTOCOL and c.sha(root / "source.patch") == PATCH,
            "changed input or source patch")
    signed, log = regression(root, archive)
    require(PREVIOUS["extract"](log).encode() == choice.PARENT.read_bytes(), "changed scripted controls")
    require(choice.extract(log).encode() == gzip.decompress(earned.HISTORICAL.read_bytes()),
            "changed teacher choices")
    controls = PREVIOUS["history"](log, archive)
    offline = PREVIOUS["CLOCK"]["offline"](root, "final-python", RELEASE, 4, 54)
    require(earned.extract(log).encode() == gzip.decompress(accord.PARENT.read_bytes()),
            "changed passive choices and earned purchases")
    require(accord.extract(log).encode() == gzip.decompress(continuation.CONTROLS.read_bytes()),
            "changed matched public offer controls")
    require(continuation.extract(log).encode() == gzip.decompress(step_audit.PRIOR.read_bytes()),
            "changed earlier post-refusal continuations")
    steps = gzip.decompress((HERE.parent / "step-c6d2908" / "receipts.txt.gz").read_bytes())
    require(sha256(steps).hexdigest() == "81a6d18eab44ebd16ee097be9a6be148cef552e5f973e3dd5483b7eba6272aa1"
            and step_audit.extract(log).encode() == steps, "changed public movement checks")
    require(purchase_recheck.extract(log).encode() == gzip.decompress(retry.HISTORY.read_bytes()),
            "changed historical purchase trials")
    text, cities = retry.extract(log), founding.extract(log)
    prior = HERE.parent / "retry-da0c0c9"
    for data, name in ((text, "receipts"), (cities, "founding")):
        require(data.encode() == gzip.decompress((prior / (name + ".txt.gz")).read_bytes()),
                "earlier retry or long-cap founding evidence changed")
    return dict(public(), signed=signed, controls=controls, offline_python=offline,
                release=release_checks(root, archive))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path, help="Local action_v2 archive parent")
    archive = parser.parse_args().archive
    expected = c.read(HERE / "report.json")
    if archive is None:
        observed = public()
        require(same(observed, {k: expected[k] for k in observed}), "public observations changed")
    else:
        root = archive / INVENTORY
        OLD["inventory"](root, INVENTORY)
        template = Path(__file__).read_text().replace(f'INVENTORY = "{INVENTORY}"', 'INVENTORY = "PENDING"')
        require(template == (root / "verify.template").read_text(), "different verification code")
        for name in ("protocol.md", "report.json", "receipts.txt.gz", "parity.py", "test_parity.py",
                     "recount.py", "test_recount.py", "tables.py", "test_tables.py", "test_physical.py", "recoveries.csv", "guard.py", "test_guard.py", "release.sh",
                     "executor/direct.json", "executor/cases.jsonl.gz", "executor/bounds.json",
                     "executor/fixtures.jsonl"):
            match(root, HERE, name)
        observed = evaluate(root, archive)
        require(same(observed, expected), "different full report")
    result = observed["founding"]
    print(json.dumps(dict(cases=observed["parity"]["counts"]["cases"], parity=observed["parity"]["parity"],
                          founders=sum(row["matched"] for row in result["rows"]), controls=result["founding_forecast"],
                          meteor=result["wrap"]["forecast"], sufficient=result["wrap"]["sufficient"],
                          archive=archive is not None, promotion="HOLD"), sort_keys=True))


if __name__ == "__main__":
    main()
