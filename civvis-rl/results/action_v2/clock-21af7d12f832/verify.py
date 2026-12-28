"""Reconcile the short turn-clock rehearsal without executing a producer."""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import re
import runpy
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from scripts.av2 import (baseline, causes as c, custody, engineering_pairs, interventions as iv,
                         menu_trials, screen_cadence, screen_receipts)
from scripts.av2.causes import require, same

PREVIOUS = runpy.run_path(str(HERE.parent / "effects-a13d728" / "verify.py"))
CONTROL = "21af7d12f83247a4dbd70f853ed626add3a31ed5"
REGRESSION = "1963cd9e8a0f885110e8da54c48b98d382faeb1c"
READER = "ebaf12e51a952b9ed115fdfa2dff37542b254b36"
FINAL = "9e15cd32e3539c4451ba7b3d8972b07897807326"
INVENTORY = "5e482ddc4b66f2a1a42eac22c8ea270e9fc5050d524335d713260b202518301a"
# Recovered before the run from the unclocked signed pairs and the six separate N controls.
BASELINE = {
    "menu": "71e64edad3a2a929003278b92acd1367cdb9fe1ab8237ca93cdfe0a795ddeab9",
    "replay": "44b0b29e6b4f1451ca342d88d56627907bc28198a93a5e8a8507d439325ed0ec",
    "controls": "f1366aa503f8baae9c8e3ea98742f9fa2c7a29b08810b158b1f2a0a78659e387",
}
ALIVE = [True, True, False]


def project(group, cases):
    """Check the forecast on short openings, then compare the old wire form.

    The three-turn fixtures have no eliminations. These stronger conditions
    apply only to this forecast and must never be imposed on the live study.
    """
    stable = PREVIOUS["stable"](cases)
    statuses = Counter()
    clocks = []
    closures = 0
    for case in stable:
        for event in case["events"]:
            status = event["status"]
            statuses[status] += 1
            entry = screen_cadence.clock(event)
            if status in ("terminal", "teacher_turn"):
                require(entry is None, "clock attached to a report")
                continue
            require(entry is not None, "missing observed clock")
            turn, seat = event["turn"], event["seat"]
            end = (status in ("ai_batch", "replay_batch") or
                   event["action"] == {"type": "end_turn"} and not event["refused"])
            before = dict(turn=turn, seat=seat, alive=ALIVE, finished=False)
            after = dict(before, turn=turn+seat, seat=1-seat) if end else before
            require(same(entry, dict(field="seat_clock", before=before, after=after)),
                    "unexpected transition on a short opening")
            clocks.append(event["resources"].pop())
            if status == "replay_batch":
                replay, = event["resources"]
                require(replay["field"] == "replay" and same(replay["after"].pop("end_turn_alive", None), ALIVE),
                        "changed eligibility before upkeep")
                closures += 1
    digest = c.digest(stable)
    require(digest == BASELINE[group], f"changed {group} history")
    return dict(cases=len(stable), events=sum(statuses.values()), statuses=dict(statuses),
                clocks=len(clocks), selection_records=closures, clocks_sha256=c.digest(clocks),
                historical_sha256=digest)


def pairs(log):
    text = PREVIOUS["segment"](log, menu_trials.TEST)
    replay = PREVIOUS["segment"](log, "pair_real_native_and_replay_on_each_opponent_stream")
    return text, menu_trials.parse(text), PREVIOUS["OLD"]["replay"](replay)


def controls(root):
    """Authenticate the independently run N executable, order, receipt and starts."""
    folder = root / "controls-01"
    build = root / "build-01/build.json"
    bundle = c.read(build)
    plan, seen, done = (c.read(folder / name) for name in ("plan.json", "observed.json", "verified.json"))
    baseline.check_source(plan["source"], CONTROL)
    command = plan["argv"]
    markers = [dict(key=k, arm="N") for k in PREVIOUS["native_keys"]()]
    require(bundle["revision"] == CONTROL and bundle["pin"] == custody.PIN and bundle["profile"] == "release"
            and plan["build"] == c.sha(build) and plan["guard"] == c.sha(root / "guard.py")
            and Path(command[0]).name.startswith("av2_screen_controls-")
            and command[1:] == ["--ignored", "--exact", "engineering_native_controls",
                               "--test-threads=1", "--nocapture"]
            and plan["binary_sha256"] == done["binary_sha256"] == bundle["files"][command[0]]
            and same(done["source"], plan["source"]) and done["confirmation"] == "HOLD",
            "different engineering executable or command")
    require(same(plan["plan"], markers) and same(seen["starts"], markers) and done["starts"] == 6
            and seen["exit"] == 0 and seen["stdout"] == c.sha(folder / "stdout.log")
            and seen["stderr"] == c.sha(folder / "stderr.log")
            and "test result: ok. 1 passed; 0 failed; 0 ignored;" in (folder / "stdout.log").read_text(),
            "control dispatch failed")
    PREVIOUS["reconcile"](folder / "attempt", plan["id"], [100123]*6, "engineering", done["ledger"])
    records = []
    lines = (folder / "stderr.log").read_bytes().splitlines()
    tag = b"av2_screen_controls case "
    for line, case, marker in zip(lines[::2], lines[1::2], markers, strict=True):
        require(line == b"av2_screen_controls start " + c.compact(marker) and case.startswith(tag),
                "bad native marker or case header")
        records.append(c.decode(case[len(tag):]))
    require(same([screen_receipts.native_control(r) for r in records], done["details"]),
            "independent native receipt changed")
    return records


def menu_checks(archive, old, new):
    # The published release predates clocks. Validate the new trials in
    # their own format before comparing decisions to the old M fingerprint.
    ref = PREVIOUS["OLD"]
    path = archive / ref["EXECUTOR"]
    PREVIOUS["inventory"](path, ref["EXECUTOR"])
    cases = iv.audited_cases(path / ref["M"])
    prior = menu_trials.analyze(old, cases)
    current = menu_trials.analyze(new, cases, clocked=True)
    for left, right in zip(prior["receipts"], current["receipts"], strict=True):
        # The evidence fingerprint covers all new clocks. The choice
        # fingerprints and all comparator results must be preserved.
        require(left.pop("evidence") != right.pop("evidence"), "missing change in evidence")
    require(same(prior, current), "changed menu choices, costs or matched continuations")
    return [dict(seat=r["key"]["seat"], variant=r["variant"], extra_plans=r["extra_plans"],
                 recovered=r["recovered"], controls=r["controls"]) for r in current["comparisons"]]


def exercise_rejections(menu, replay, independent):
    """Repeat negative checks on copies of the final events, keeping the raw records intact."""
    def refused(m, r, n, *, clocked=True):
        try:
            engineering_pairs.verify(m, r, n, clocked=clocked)
        except ValueError:
            return
        raise ValueError("contradictory engineering evidence was accepted")

    refused(menu, replay, independent, clocked=False)
    m = deepcopy(menu)
    report = next(e for e in m[-1]["events"] if e["status"] == "teacher_turn")
    report["resources"].append(m[-1]["events"][0]["resources"][-1])
    refused(m, replay, independent)
    n = deepcopy(independent)
    n[-1]["events"][5]["resources"].pop()
    refused(menu, replay, n)
    r = deepcopy(replay)
    batch = next(e for e in r[0]["events"] if e["status"] == "replay_batch")["resources"][0]["after"]
    batch["end_turn_alive"][2] = True
    refused(menu, r, independent)
    del batch["end_turn_alive"]
    refused(menu, r, independent)
    rejected = ["wrong_mode", "clock_on_report", "missing_native_clock",
                "extra_eligible_seat", "missing_eligibility"]
    # There is no following clock to expose a fabricated last handoff.
    for label, stream in (("menu", 0), ("replay", 1), ("control", 2)):
        evidence = [menu, replay, independent]
        evidence[stream] = deepcopy(evidence[stream])
        events = evidence[stream][-1]["events"]
        last = next(e for e in reversed(events) if e["status"] not in ("teacher_turn", "terminal"))
        end = screen_cadence.clock(last)["after"]
        require(end["turn"] == 4 and end["alive"] == ALIVE, "unexpected final playing event")
        end["alive"][2] = True
        refused(*evidence)
        rejected.append("false_final_survival_" + label)
    return rejected


def matched(archive, raw, signed_log):
    first = archive / PREVIOUS["INVENTORY"]
    PREVIOUS["inventory"](first, PREVIOUS["INVENTORY"])
    historical, _ = PREVIOUS["controls"](first)
    _, saved = PREVIOUS["regression"](first, archive, PREVIOUS["REGRESSION"])
    old_text, old_menu, old_replays = pairs(saved)
    original = engineering_pairs.verify(old_menu, old_replays, historical)
    for key, records in (("menu", old_menu), ("replay", old_replays), ("controls", historical)):
        require(c.digest(PREVIOUS["stable"](records)) == BASELINE[key], "changed historical commitment")

    text, menu, replay = pairs(signed_log)
    audit = engineering_pairs.verify(menu, replay, raw, clocked=True)
    require(set(original["native_paths"]).isdisjoint(audit["native_paths"])
            and same(dict(original, native_paths=audit["native_paths"]), audit),
            "different paired totals or a clock omitted from native path commitments")
    groups = {name: project(name, records) for name, records in
              (("controls", raw), ("menu", menu), ("replay", replay))}
    counts = {key: sum(item[key] for item in groups.values()) for key in ("events", "clocks", "selection_records")}
    require(counts == dict(events=479, clocks=393, selection_records=30), "wrong audit coverage")
    return dict(**counts, groups=groups, comparison=audit, continuations=menu_checks(archive, old_text, text),
                rejected=exercise_rejections(menu, replay, raw))


def offline(root, label, revision, workers, size):
    log = (root / (label + ".log")).read_text()
    modules = re.findall(r"^Passed all (\d+) AV2 fixture modules$", log, re.M)
    tests = [int(x) for x in re.findall(r"^(\d+) passed(?:, [^\n]+)? in [\d.]+s$", log, re.M)]
    host = (root / (label + ".host")).read_text().splitlines()
    require(modules == [str(size)] and len(tests) == size
            and any(line.split()[:2] == [revision, str(workers)] for line in host),
            "incomplete standalone fixture run " + label)
    return sum(tests)


def checks(root):
    signed_reader = offline(root, "all-python-02", REGRESSION, 3, 35)
    focused = offline(root, "followup-03", READER, 1, 4)
    menus = offline(root, "followup-04", FINAL, 1, 1)
    latest = offline(root, "reader-all-02", FINAL, 1, 35)
    require(signed_reader == 3099 and focused == 683 and menus == 62 and latest == 3126,
            "wrong offline fixture counts")
    red = (root / "followup-01.log").read_text()
    require(red.count("Failed: DID NOT RAISE ValueError") == 24 and red.count("\nFAILED ") == 24,
            "changed negative controls")
    unit = (root / "clock-build-02.log").read_text()
    native = (root / "pure-01.log").read_text()
    require(CONTROL + " 2" in (root / "clock-build-02.host").read_text()
            and "test result: ok. 3 passed; 0 failed;" in unit
            and "test result: ok. 6 passed; 0 failed; 1 ignored;" in native
            and not re.search(r"av2_[\w.-]+ start ", unit + native), "wrong no-start controls")
    return dict(offline_modules=35, original_python=signed_reader, reader_python=latest,
                reader_focused=focused, menu_focused=menus, new_rejections=24, clock_tests=3, native_tests=6)


def evaluate(root, archive):
    require((root / "rev-01").read_text().strip() == CONTROL
            and (root / "regression-revision").read_text().strip() == REGRESSION
            and (root / "reader-revision").read_text().strip() == READER
            and (root / "reader-final-revision").read_text().strip() == FINAL, "wrong releases")
    summary, log = PREVIOUS["regression"](root, archive, REGRESSION)
    fresh = controls(root)
    return dict(scope="engineering", promotion="HOLD", pin=custody.PIN, control_revision=CONTROL,
                reader_revision=FINAL, source_patch_sha256=c.sha(root / "source-final.patch"),
                checks=checks(root), regression=summary, starts=summary["starts"] + len(fresh),
                paired=matched(archive, fresh, log))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Local action_v2 archive parent")
    archive = parser.parse_args().archive.resolve()
    root = archive / INVENTORY
    PREVIOUS["inventory"](root, INVENTORY)
    observed = evaluate(root, archive)
    require(same(observed, c.read(root / "report.json"))
            and c.sha(root / "report.json") == c.sha(HERE / "report.json"), "published report differs")
    print(json.dumps(observed, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
