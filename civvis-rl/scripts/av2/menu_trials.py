"""Reconcile the short av2_menu_trials log with the audited Task 28 release.

Only the release guard checks binaries, the split and physical reservations.
This offline reader accepts no screen key and emits no learning samples.
"""
import argparse
from itertools import product
import json
from pathlib import Path
import re

from . import causes, continuations, execution, interventions as iv, turn_receipts
from .causes import require, same

TEST = "both_seats_share_a_native_trace_across_legacy_full_and_observed_menus"
PLANNERS = ("F-V-2-checkpoint", "F-R-2-checkpoint")
LABELS = ("M", "F", PLANNERS[0], "F-V-0-checkpoint", PLANNERS[1], "F-R-0-checkpoint")


def engineering_key(seat):
    return dict(study="engineering", seed=100123, opp="Basic", max_turns=3, free_cities="Basic",
                fog_honest=True, seat=seat, replicate=0, opponent_seed_salt=0)


def parse(text):
    """Verify every constructor before reading any of the comparisons."""
    variants = iv.contrast_plan()["variants"]
    starts = [f"av2_controls start 100123 {role} seat={seat} fog=true"
              for seat, name in product(range(2), LABELS) for role in ("N", variants[name]["mode"])]
    starts[0] = f"test {TEST} ... " + starts[0]
    lines = [line for line in text.splitlines() if line]
    prefix = ["running 1 test", *starts]
    require(len(lines) == len(prefix) + 2*len(LABELS) + 2 and lines[:len(prefix)] == prefix
            and lines[-2] == "ok" and re.fullmatch(
                r"test result: ok\. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in [0-9]+(?:\.[0-9]+)?s",
                lines[-1]), "expected the complete menu trial in constructor order")
    tag = "av2_menu_trials case "
    rows = lines[len(prefix):-2]
    require(all(line.startswith(tag) for line in rows), "missing menu trial case")
    return [causes.decode(line[len(tag):]) for line in rows]


def check_identity(row, seat, label):
    require(label in LABELS and same(row["key"], engineering_key(seat))
            and row["schema"] == "av2.outcome/1" and row["variant"] == label
            and row["executor"] == iv.contrast_plan()["variants"][label]["mode"]
            and row["run_sha256"] == "engineering-fixture", "wrong menu trial identity")


def _trial(case, seat, label, reference):
    row, events = case["row"], case["events"]
    check_identity(row, seat, label)
    native = reference["row"]
    before = [e for e in reference["events"] if e["arm"] == "N"]
    require(same(row["key"], native["key"]) and same(row["native"], native["native"])
            and iv.fingerprint(row["native_detail"]) == iv.fingerprint(native["native_detail"])
            and same(events[:len(before)], before)
            and all(e["arm"] == row["executor"] for e in events[len(before):]),
            "native trace differs from the release")
    if label == "M":
        # Variant labels are different in the two studies. Preserve every
        # decision, including its menu, automatic steps and finalizer.
        require(iv.fingerprint(dict(row=dict(row, variant=iv.LEGACY), events=events)) == iv.fingerprint(reference),
                "legacy M differs from the release")
    settings = iv.contrast_plan()["variants"][label]
    turn_receipts.validate_path(row, events)
    decisions, reports = iv.transcript(case)
    execution.validate_reports(row, settings, reports)
    turn_receipts.validate(row, decisions, reports, settings)
    return decisions, reports


def analyze(text, reference):
    cases = dict(zip(product(range(2), LABELS), parse(text), strict=True))
    histories, comparisons, receipts = {}, [], []
    for (seat, name), case in cases.items():
        history = _trial(case, seat, name, reference[iv.LEGACY, 100123, seat])
        histories[seat, name] = history
        choices, turns = history
        receipts.append(dict(seat=seat, variant=name, plans=sum(r["plans"] for r in turns.values()),
                             commits=sum(r["commits"] for r in turns.values()),
                             rollbacks=sum(r["rollbacks"] for r in turns.values()),
                             choices=iv.fingerprint([d["action"] for d in choices]),
                             evidence=iv.fingerprint(case)))

    def read_history(case):
        row = case["row"]
        return histories[row["key"]["seat"], row["variant"]]

    for seat in range(2):
        key = engineering_key(seat)
        continuations._read("M", cases[seat, "M"], key, read_history)
        for name in PLANNERS:
            subset = {n: cases[seat, n] for n in (name, *continuations.controls(name).values())}
            comparisons.append(continuations._paired(name, subset, key, read_history))
    variants = iv.contrast_plan()["variants"]
    costs = {name: execution.summarize([cases[seat, name]["row"] for seat in range(2)], variants[name])
             for name in LABELS}
    return dict(schema="av2.menu_trials/1", scope="engineering", promotion="HOLD", starts=len(cases)*2,
                receipts=receipts, execution=costs, comparisons=comparisons)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path, help="Audited Task 28 engineering attempt")
    parser.add_argument("--log", required=True, type=Path, help="Guarded menu trial output")
    args = parser.parse_args()
    report = analyze(args.log.read_text(), iv.audited_cases(args.root))
    print(json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    main()
