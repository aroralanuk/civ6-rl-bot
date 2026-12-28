"""Reproduce the closed diagnostic receipts without starting a game or writing to the archive."""
import argparse
from collections import Counter
import fcntl
import json
from pathlib import Path
import re
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from scripts.av2 import (baseline, causes as c, custody, faith_attack, interventions as iv,
                         menu_trials, refresh, retention, screen_receipts)
from scripts.av2.causes import require, same

INVENTORY = "5862fd68f1a7876a4b911e813a5dff1cc9244a80c343321beafbe06fbe791a9a"
CLOCK_BUILD = "ed1d2335bb6149b31c22a9e953add8076cd6ef4c"
CLOCK_READER = "b93345753060104678690db04109e13642c1fb1c"
REGRESSION = "5ef6fec32a42d000a689b9a8db3d9fe0913d71a9"
FIRST_READER = "5fbb2e3744ef5b6f60d9f88b000b66c75e506f85"
RELEASE = "a13d7289133e649d52166b9ced821348653ae59c"
CHECKS = "d47cd98f3384be836b670920b6f9dbb07e899d4cdd3ad9681d2c36ce4fde8386"
ENGINEERING_SPLIT = "b275ef37cce1e32d8e181f08d6924278b83ca64c3b2aff7c4ef5b1c3ca6728d2"
REPLAY = "25df87924de83b9742dac72d8c97734b50a4f3dd763b27803e89e6a319e4a249"
PREVIOUS = "1364f370f5ade2576a3eadcf4f0ba272ddc400b425edf089936935f2e8987eb4"
SHORT = HERE.parent / "screen-receipts-394fdab"
OLD = runpy.run_path(str(SHORT / "verify.py"))
REFRESHES = [(100123, 0, 0, 2, 6), (100123, 1, 0, 3, 8), (100123, 1, 1, 1, 5),
             (100139, 0, 0, 2, 6), (100139, 1, 0, 1, 4)]


def inventory(folder, expected):
    require(c.sha(folder / "SHA256SUMS") == expected, "different archive commitment")
    files = set()
    for line in (folder / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        path = folder / name
        require(not path.is_symlink() and path.is_file() and path.resolve().is_relative_to(folder.resolve())
                and name not in files and c.sha(path) == digest, f"invalid evidence {name}")
        files.add(name)
    require(files == {p.relative_to(folder).as_posix() for p in folder.rglob("*")
                      if p.is_file() and p != folder / "SHA256SUMS"}, "unexpected archive file")


def reconcile(folder, name, seeds, role, digest):
    ledger = baseline.campaign(folder)
    split = faith_attack.SPLIT if role == "dev" else ENGINEERING_SPLIT
    require(c.sha(folder / "split.json") == split and c.sha(ledger.path) == digest,
            "wrong split or ledger")
    with ledger.path.open("rb") as stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        _, plans, actuals = custody._replay_ledger(stream, ledger.roster)
    uses = [dict(seed=s, role=role, kind="game", row=None, episode=None) for s in seeds]
    require(actuals == {name} and same(plans, {name: uses}), "missing or extra physical use")


def allocation_inputs(root, archive):
    """The preflight exited before reserving. Only the ledger reader changed."""
    early = root / "preflight-01/controls-01/attempt"
    check = root / "attack-01/current-public"
    for folder in (early, check):
        ledger = baseline.campaign(folder)
        require(ledger.path.read_bytes() == custody._header(ENGINEERING_SPLIT),
                "unexpected preflight reservation")
    previous = archive / REPLAY / "integrated/attempt"
    used = root / "attack-01/attempt"
    for name in ("split.json", "exclusions.json", "legacy-guard.rs", "legacy-allow.u8",
                 "exposure.md", "custodian.md"):
        require(c.sha(used / name) == c.sha(previous / name), "different replay allocation file")
    old, new = (c.read(d / "exclusions.json") for d in (used, check))
    require(old["sha256"].pop("custody.py") ==
            "13836c8b8311a11204b5cbc7d797fae3cb78ac53c034f8a03744b687660dc8a4"
            and new["sha256"].pop("custody.py") ==
            "18e1aea25cdd1545fbc459639ee33e6c4214890bb0162896fa2e2fc519be54ff"
            and same(old, new), "different allocation evidence")
    previous_split, current_split = (c.read(d / "split.json") for d in (used, check))
    for doc in (previous_split, current_split):
        del doc["exclusions_sha256"]
    require(same(previous_split, current_split), "different split semantics")


def run_receipt(folder, build, label, starts):
    plan = c.read(folder / "plan.json")
    observed = c.read(folder / "observed.json")
    done = c.read(folder / "verified.json")
    baseline.check_source(plan["source"], RELEASE)
    tests = {"screen_controls": "engineering_native_controls", "refresh": "preserved_prefix_production_refresh",
             "faith_attack": "matched_historical_attack"}
    bundle = c.read(build)
    require(bundle["revision"] == RELEASE and bundle["pin"] == custody.PIN and bundle["profile"] == "release"
            and plan["argv"][1:] == ["--ignored", "--exact", tests[label], "--test-threads=1", "--nocapture"]
            and plan["guard"] == c.sha(folder.parent / "guard.py"), "different release command")
    require(same(plan["source"], done["source"]) and done["confirmation"] == "HOLD"
            and plan["build"] == c.sha(build) and plan["binary_sha256"] == done["binary_sha256"]
            and plan["binary_sha256"] == bundle["files"][plan["argv"][0]]
            and Path(plan["argv"][0]).name.startswith("av2_" + label + "-")
            and "--ignored" in plan["argv"] and "--test-threads=1" in plan["argv"],
            "different test identity")
    require(observed["exit"] == 0 and c.sha(folder / "stdout.log") == observed["stdout"]
            and c.sha(folder / "stderr.log") == observed["stderr"]
            and "test result: ok. 1 passed; 0 failed; 0 ignored;" in (folder / "stdout.log").read_text()
            and same(starts, observed["starts"]) and same(starts, plan["plan"]) and done["starts"] == len(starts),
            "different planned or observed starts")
    seeds = [s["key"]["seed"] if isinstance(s, dict) else int(s.split()[2]) for s in starts]
    role = "dev" if label == "faith_attack" else "engineering"
    reconcile(folder / "attempt", plan["id"], seeds, role, done["ledger"])
    return done


def native_keys():
    for opponent in ("Basic", "Random"):
        for seat in range(2):
            for rep in range(1 if opponent == "Basic" else 2):
                key = menu_trials.engineering_key(seat)
                if opponent == "Random":
                    seed = key["seed"]
                    word = (0xB1 << 56) | (seed << 8) | (seat << 4) | rep
                    key.update(opp=opponent, replicate=rep, opponent_seed_salt=word ^ seed ^ (1-seat))
                # Preserve the typed Rust declaration order in the pre-reset marker.
                wire = "study seed seat fog_honest replicate opponent_seed_salt opp free_cities max_turns"
                yield {name: key[name] for name in wire.split()}


def controls(root):
    folder = root / "controls-01"
    markers = [dict(key=k, arm="N") for k in native_keys()]
    done = run_receipt(folder, root / "build-01/build.json", "screen_controls", markers)
    records, assignments = [], []
    lines = (folder / "stderr.log").read_bytes().splitlines()
    require(len(lines) == 12, "wrong control log length")
    for start, line, expected in zip(lines[::2], lines[1::2], markers, strict=True):
        prefix = b"av2_screen_controls case "
        require(start == b"av2_screen_controls start " + c.compact(expected) and line.startswith(prefix),
                "different native reset or record")
        raw = c.decode(line[len(prefix):])
        assignment = screen_receipts.native_control(raw)
        require(same(assignment[0], expected["key"]), "detached native control")
        records.append(raw)
        assignments.append(assignment)
    require(same(assignments, done["details"]) and len({a[-1] for a in assignments}) == 6,
            "repeated or mislabelled native path")
    return records, assignments


def scout(root, archive):
    folder = root / "refresh-01"
    starts = [f"av2_refresh start {seed} {arm} seat={seat} budget={b} turn={t} decision={d}"
              for seed, seat, b, t, d in REFRESHES for arm in ("original", "refresh")]
    run_receipt(folder, root / "build-01/build.json", "refresh", starts)
    original = archive / OLD["EXECUTOR"] / OLD["M"]
    cases = iv.audited_cases(original)
    result = refresh.verify((folder / "stderr.log").read_text(), list(cases.values()))
    require(same(result, c.read(root / "scout.json")) and c.sha(root / "scout.json") ==
            "1b02c97f87ec480761ef6ad34548a5915c706ca2cda11945571748ff1556ac6c",
            "different Scout report")
    return result


def attacks(root, archive):
    folder = root / "attack-01"
    marker = "av2_faith_attack start 10028 1"
    done = run_receipt(folder, root / "build-01/build.json", "faith_attack", [marker])
    require((folder / "stderr.log").read_text() == marker + "\n", "unexpected historical start")
    events = archive / REPLAY / "integrated/attempt/causes" / faith_attack.RUN / "10028/events.jsonl"
    raw = folder / "attempt/attack.json"
    require(c.sha(raw) == "82286392626721dc5b7407219d212ab1c6cfcf0d443b70679b7d54306f33d088",
            "different historical attack receipt")
    row = c.read(raw)
    require(row["reservation"] == c.read(folder / "plan.json")["id"], "wrong historical reservation")
    result = faith_attack.verify(row, events, revision=RELEASE, binary_sha256=done["binary_sha256"])
    require(same(result, done["details"]) and same(result, c.read(root / "attacks.json"))
            and c.sha(root / "attacks.json") == "2eb6f6cc8ca05a631872d5333e142c250de21f73a2bcb068bb20028e58c72457",
            "different attack evidence")
    return result


def cohort(archive):
    base = archive / REPLAY / "integrated"
    require(c.sha(base.parent / "SHA256SUMS") == REPLAY, "wrong historical archive")
    audit = retention.Audit()
    matrix = c.verify_report(base / "attempt", observe=audit.add)
    require(same(matrix, c.read(base / "dev/verified.json")["details"]), "different development replay")
    historical = HERE.parent / "reconciliation-e5fd489a7786/reconciliation.json"
    require(c.sha(historical) == "e5fd489a7786e5d7a6b5061a247cb06567a3488c9a6a6cd9b14ffe09680a0747",
            "different historical commitments")
    reference = c.read(historical)
    cases = archive / reference["task24"] / "baseline/cases.jsonl"
    require(c.sha(cases) == reference["inputs"]["cases.jsonl"], "different historical conditions")
    index = baseline.index_cases(c.lines(cases))
    return dict(retention=audit.result(), history=audit.historical(index))


def stable(record):
    if isinstance(record, list):
        return [stable(value) for value in record]
    if isinstance(record, dict):
        return {key: stable(value) for key, value in record.items()
                if key not in {"cpu_ns", "wall_ns", "planning_ns", "replan_ns"}}
    return record


def segment(log, test):
    start = f"running 1 test\ntest {test} ... "
    require(log.count(start) == 1, "missing or duplicate fixture")
    body = log[log.index(start):]
    end = body.index("\n", body.index("test result: "))
    return body[:end+1]


def historical(archive):
    require(same(OLD["audit"](archive), c.read(SHORT / "report.json")), "changed short histories")
    records = archive / OLD["TRIALS"]
    return (menu_trials.parse((records / OLD["F"]).read_text()),
            OLD["replay"]((records / OLD["U"]).read_text()))


def physical(archive):
    old = archive / PREVIOUS / "checks.log"
    require(c.sha(old) == "2cd23f0ade19edbe7c214c23761ea1fcc1d54ae43319976d029dc370371272d4",
            "wrong regression control")
    starts = re.findall(r"av2_[\w.-]+ start [^\n]+", old.read_text())
    require(len(starts) == 130, "wrong historical reservation")

    def pairs(modes):
        return [f"av2_controls start 100123 {arm} seat={seat} fog=true"
                for seat in range(2) for mode in modes for arm in ("N", mode)]

    keys = [(seed, seat) for seed in (100123, 100139) for seat in range(2)]
    starts.extend(["av2_replay start 100123 fixture", *pairs("LLVVRR")])
    starts.extend(f"av2_opening start {seed} seat={seat}" for seed, seat in keys)
    starts.extend(f"av2_narrow start {seed} seat={seat} arm={arm}" for seed, seat in keys for arm in ("M", "one"))
    starts.extend(["av2_replay_variants start 100123 fixture", *pairs("UUUUU")])
    return starts


def regression(root, archive, revision):
    """Check the signed selection, physical order and command results against the closed log."""
    folder = root / "signed-01"
    signed = (folder / "fast.json").read_bytes()
    subprocess.run(["ssh-keygen", "-Y", "verify", "-I", "coordinator", "-n", "av2.fast",
                    "-f", folder / "allowed_signers", "-s", folder / "fast.json.sig"],
                   input=signed, check=True, stdout=subprocess.DEVNULL)
    require(same(c.decode(signed), dict(schema="av2.fast/1", accepted=list(range(20, 27)), task=29)),
            "wrong engineering selection")
    done = c.read(folder / "verified.json")
    plan = c.read(folder / "schedule.json")
    audit = c.read(folder / "observed.json")
    result = c.read(folder / "results.json")
    baseline.check_source(plan["source"], revision)
    require(done["head"] == revision and done["promotion"] == "HOLD"
            and done["targets"] == len(result["checks"]) and plan["workers"] == 3 and plan["test_threads"] == 1
            and result["pending"] == [27, 28, *range(30, 50)] and audit["exit"] == 0
            and c.sha(folder / "checks.log") == audit["checks_sha256"]
            and c.sha(folder / "results.json") == audit["results_sha256"], "wrong regression records")
    require(c.digest(plan["checks"]) == CHECKS and plan["guard"] == c.sha(root / "signed.py")
            and same(plan["checks"], [[row["task"], row["command"]] for row in result["checks"]])
            and all(row["passed"] is True for row in result["checks"]), "incomplete signed targets")
    log = (folder / "checks.log").read_text()
    py = list(map(int, re.findall(r"^(\d+) passed(?:, [^\n]+)? in [\d.]+s$", log, re.M)))
    rust = list(map(int, re.findall(r"^test result: ok\. (\d+) passed; 0 failed; 0 ignored; 0 measured; "
                                    r"0 filtered out;", log, re.M)))
    require(py == done["python"] and rust == done["rust"] and len(rust) == 11
            and len(py)+len(rust) == done["targets"] and sum(py)+sum(rust) == done["tests"],
            "incomplete regression evidence")
    expected = physical(archive)
    def trace(text):
        return re.findall(r"av2_trace (?:matched|index|start|visible) [^\n]+", text)

    previous = trace((archive / PREVIOUS / "checks.log").read_text())
    require(len(previous) == 52 and trace(log) == previous, "different Env trace")
    starts = re.findall(r"av2_[\w.-]+ start [^\n]+", log)
    require(starts == expected == plan["starts"] == audit["starts"] and len(starts) == done["starts"] == 188,
            "wrong physical start order")
    seeds = [int(item.split()[2]) for item in starts]
    reconcile(folder / "engineering", plan["id"], seeds, "engineering", done["ledger_sha256"])
    return dict(revision=revision, tests=done["tests"], targets=done["targets"], rust=sum(rust), python=sum(py),
                seconds=result["seconds"], starts=len(starts), by_seed={str(k): v for k, v in Counter(seeds).items()}), log


def menu_change(prior, menu):
    """Check the single observed departure from the pre-refresh release."""
    changed = [(a, b) for a, b in zip(prior, menu, strict=True)
               if not same(stable(a), stable(b))]
    require(len(changed) == 1, "unexpected menu history changes")
    (old, new), = changed
    key = new["row"]["key"]
    variant = "F-V-2-checkpoint"
    require(key["seat"] == 1 and key["seed"] == 100123 and new["row"]["variant"] == variant,
            "wrong history changed")
    # Keep both complete normalized records committed, including every tail
    # event. These are descriptive checks recorded after the discrepancy.
    digests = [c.digest(stable(case)) for case in (old, new)]
    require(digests == ["ee822e767592a937b352966cd813470668b4565a31c9ceea8c9722c77dd7e0e9",
                        "742166b1949fef0cda7dc2d3628b02b466d64b4700f5f26b4680cae60af08aa1"],
            "unreviewed menu history")
    a, past = iv.transcript(old)
    b, now = iv.transcript(new)
    end = {"type": "end_turn"}
    scout = {"type": "produce", "city": 5, "item": {"unit": "scout"}}
    queue = [{"field": "5", "before": [], "after": [scout["item"]]}]
    prefix = 13
    require(same(stable(old["events"][:prefix]), stable(new["events"][:prefix]))
            and a[5]["before"] == b[5]["before"] and a[5]["resources"] == b[5]["resources"]
            and a[5]["resources"][-1]["before"][2] == scout
            and a[5]["action"] == b[6]["action"] == end and a[6]["action"] == b[5]["action"] == scout
            and (a[6]["turn"], b[5]["turn"], b[5]["index"]) == (2, 1, 2)
            and a[6]["queues"] == b[5]["queues"] == queue,
            "unmatched Scout opportunity")
    old_plan, new_plan = past[1]["ledger"], now[1]["ledger"]
    require(past[1]["plans"] == 2 and now[1]["plans"] == 3
            and old_plan[:-1] == new_plan[:-3]
            and dict(old_plan[-1], status="production_opened") == new_plan[-3]
            and new_plan[-2]["action"] == scout and new_plan[-2]["status"] == "exact",
            "production refresh not established")

    def choices(steps):
        return [(d["index"], d["action"], d["before"], d["after"]) for d in steps]

    control = next(x for x in menu if x["row"]["key"] == key and x["row"]["variant"] == "F-R-2-checkpoint")
    reference, _ = iv.transcript(control)
    require(len(b) == len(a) == 10 and choices(b) == choices(reference)
            and old["events"][-2]["after"] != new["events"][-2]["after"] == control["events"][-2]["after"]
            and same(old["row"]["ttm"], new["row"]["ttm"]), "unexpected Scout continuation")
    return dict(variant=variant, key=key, decision=5, prefix_events=prefix, choices=len(b),
                original_queue_turn=a[6]["turn"], current_queue_turn=b[5]["turn"],
                matched_control=control["row"]["variant"], summary=new["row"]["ttm"],
                original_sha256=digests[0], current_sha256=digests[1])


def repeated(log, prior, controls):
    from scripts.av2 import engineering_pairs
    menu = menu_trials.parse(segment(log, menu_trials.TEST))
    replay = OLD["replay"](segment(log, "pair_real_native_and_replay_on_each_opponent_stream"))
    observed = engineering_pairs.verify(menu, replay, controls)
    require(same(stable(prior[1]), stable(replay)), "different replay history")
    return observed, menu_change(prior[0], menu)


def engineering(root, archive, revision):
    from scripts.av2 import engineering_pairs
    allocation_inputs(root, archive)
    old = historical(archive)
    raw, assignments = controls(root)
    expected = engineering_pairs.verify(*old, raw)
    test_report, log = regression(root, archive, revision)
    observed, change = repeated(log, old, raw)
    require(expected["menu"]["replans"] == 8 and observed["menu"]["replans"] == 9
            and same(dict(expected, menu=dict(expected["menu"], replans=9)), observed),
            "different independent controls or paired counts")
    return dict(promotion="HOLD", release=RELEASE, initial_reader=FIRST_READER, pin=custody.PIN,
                checks=test_report, pairs=observed, menu_change=change, controls=assignments,
                refresh=scout(root, archive), faith=attacks(root, archive))


def followup(root):
    """The clock changes postdate the signed engineering run."""
    require((root / "followup-revision").read_text().strip() == CLOCK_BUILD
            and (root / "reader-revision").read_text().strip() == CLOCK_READER,
            "wrong follow-up revisions")
    for tag, revision in (("clock-build-01", CLOCK_BUILD), ("clocks-python-02", CLOCK_READER)):
        require(f"{revision} 3" in (root / f"{tag}.host").read_text().splitlines(),
                "unexpected follow-up allocation")
    rust = (root / "clock-build-01.log").read_text()
    require("test result: ok. 2 passed; 0 failed" in rust
            and not re.search(r"av2_\S+ start ", rust)
            and all(f"test lab::controls::tests::{name} ... ok" in rust for name in (
                "screen1_native_clock_keeps_absolute_seats_and_stops_before_finalization",
                "screen1_refusal_keeps_a_clock_after_existing_resources")),
            "missing clock contracts")
    log = (root / "clocks-python-02.log").read_text()
    counts = re.findall(r"^(\d+) passed(?:, [^\n]+)? in [\d.]+s$", log, re.M)
    require("Passed all 35 AV2 fixture modules" in log and len(counts) == 35 and sum(map(int, counts)) == 2981,
            "incomplete follow-up fixtures")


def run(archive):
    root = archive / INVENTORY
    inventory(root, INVENTORY)
    followup(root)
    observed = engineering(root, archive, REGRESSION)
    require(same(observed, c.read(HERE / "report.json")) and same(observed, c.read(root / "report.json")),
            "different engineering report")
    data = cohort(archive)
    require(same(data, c.read(HERE / "retention.json")) and same(data, c.read(root / "matched.json")),
            "different historical joins")
    print("Verified", observed["checks"]["tests"], "signed checks and", observed["pairs"]["pairs"],
          "paired histories against six independent controls.")
    print("Verified five Scout comparisons, two attack branches and",
          data["retention"]["panel"]["pairs"], "fog pairs across all eleven historical conditions.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Local action_v2 archive store")
    run(parser.parse_args().archive.resolve())
