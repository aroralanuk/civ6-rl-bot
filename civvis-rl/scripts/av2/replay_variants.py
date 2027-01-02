"""Measure where a replay treatment first changes an engineering game.

The release guard establishes binary and start provenance. This comparison
uses one initial position and both seats. It supplies no learner examples.
"""
import argparse
import json
from pathlib import Path
import re

from . import causes, interventions as iv, menu_trials, replay_receipts
from .causes import require, same

TEST = "filters_retain_the_original_first_changed_proposal"


def first_change(control, trial):
    """Only requests after the first *batch* with a change may be replanned."""
    require(len(control) == len(trial), "missing engineering turn")
    for turn, (left, right) in enumerate(zip(control, trial)):
        a, b = left["requests"], right["requests"]
        require(same(left["before"], right["before"]) and same(left["proposal"], right["proposal"])
                and same([x["requested"] for x in a], [x["requested"] for x in b]),
                "treatment changed the initial plan or dropped its tail")
        for i, (x, y) in enumerate(zip(a, b)):
            if not same(x, y):
                return [turn, i]
        require(same(left, right), "unexplained batch drift")
    return None


def check_native(row, path):
    """Check all six seat transitions and the finalizer against direct play.

    The raw view includes AI notes. Only compare it before the planners act.
    """
    states = path["states"]
    require(same(row["ttm"], path["summary"]) and len(row["batches"]) == 3,
            "control differs from direct native summary")
    boundaries = [(row["initial"], 0), (row["before_finalization"], 6), (row["terminal"], 7)]
    for turn, batch in enumerate(row["batches"]):
        i = 2*turn + path["seat"]
        boundaries.extend([(batch["before"], i), (batch["after"], i+1)])
    require({i for _, i in boundaries} == set(range(8)), "missing seat boundary")
    for actual, i in boundaries:
        fields = ("game", "log") if i else ("game", "log", "visible")
        require(all(actual[k] == states[i][k] for k in fields), f"native drift at boundary {i}")


def parse(text):
    lines = [line for line in text.splitlines() if line]
    prefix = "av2_replay_variants case "
    require(lines[:2] == ["running 1 test", f"test {TEST} ... av2_replay_variants start 100123 fixture"]
            and len(lines) == 44 and lines[-2] == "ok" and re.fullmatch(
                r"test result: ok\. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in [0-9]+(?:\.[0-9]+)?s",
                lines[-1]) and all(line.startswith(prefix) for line in lines[2:-2]),
            "missing or repeated replay engineering run")
    return [causes.decode(line[len(prefix):]) for line in lines[2:-2]]


def _check_boundaries(row, seat):
    begin, end, terminal = row["initial"], row["before_finalization"], row["terminal"]
    for state in begin, end, terminal:
        causes.validate_state(state)
    batches = row["batches"]
    require(same(begin["log_len"], 0) and len(batches) == 3
            and same(end["log_len"], row["ttm_detail"]["counters"]["successful_orders"])
            and end["log_len"] == terminal["log_len"] and end["log"] == terminal["log"]
            and (same(batches[-1]["after"], end) if seat else same(batches[0]["before"], begin)),
            "disconnected replay boundaries")
    for i, batch in enumerate(batches):
        causes.validate_state(batch["before"])
        causes.validate_state(batch["after"])
        require(same(batch["history"]["turn"], 1+i) and same(batch["history"]["seat"], seat),
                "incorrect teacher turn")
        if i:
            require(batch["before"]["log_len"] > batches[i-1]["after"]["log_len"],
                    "missing intervening opponent turn")


def analyze(rows):
    plan = iv.contrast_plan()
    names = sorted(k for k, v in plan["variants"].items() if v["profile"] == "U")
    require(names[0] == "U" and len(names) == 20 and len(rows) == 40, "incomplete replay grid")
    paths = iv.native_paths()
    changes = []
    for index, row in enumerate(rows):
        seat, j = divmod(index, len(names))
        name = names[j]
        require(row["schema"] == "task29.replay-engineering/1" and row["variant"] == name
                and row["executor"] == row["ttm_detail"]["id"] == "U"
                and same(row["key"], menu_trials.engineering_key(seat))
                and row["plan_sha256"] == plan["design_sha256"], "unexpected replay treatment")
        _check_boundaries(row, seat)
        replay_receipts.validate(row, plan["variants"][name], row["batches"])
        base = rows[index-j]
        if j == 0:
            check_native(row, paths[100123, seat])
        change = first_change(base["batches"], row["batches"])
        require(same(base["initial"], row["initial"]) and same(row["first_change"], change),
                "incorrect replay origin or first change")
        if change is None:
            require(iv.fingerprint(dict(row, variant="U")) == iv.fingerprint(base),
                    "unmodified replay drifted from U")
            continue
        i, k = change
        req = row["batches"][i]["requests"][k]
        counts = row["ttm_detail"]["counters"]
        changes.append(dict(seat=seat, variant=name, turn=i+1, offset=k, request=req["requested"],
                            reason=req["reason"], attempts=req["attempts"],
                            skipped=counts["replay_skips"], requested=counts["replay_requested"],
                            decisions=row["coverage"]["decisions"],
                            changed_terminal_fields=sorted(field for field, v in row["terminal"].items()
                                                           if v != base["terminal"][field]),
                            summary_changed=not same(row["ttm"], base["ttm"])))
    return dict(schema="task29.replay-comparison/1", seed=100123, seats=[0,1], turns=3,
                cases=len(rows), batches=sum(len(r["batches"]) for r in rows),
                plan_sha256=plan["design_sha256"], gameplay_sha256=iv.fingerprint(rows),
                changes=changes, promotion="HOLD")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(analyze(parse(args.log.read_text())), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
