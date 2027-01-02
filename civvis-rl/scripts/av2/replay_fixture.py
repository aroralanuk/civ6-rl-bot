"""Compare a completed av2_replay test log with audited native engineering evidence.

This reader checks gameplay evidence. Source, executable, split, reservations
and actual constructors are verified independently by the release guard.
"""
import argparse
import json
from pathlib import Path
import re

from . import causes, faith, interventions
from .causes import require, same, uint

TEST = "same_requests_distinguish_omitted_purchase_stale_actor_and_live_tail"


def parse(text):
    lines = [s for s in text.splitlines() if s]
    require(len(lines) == 8 and lines[0] == "running 1 test"
            and lines[1] == f"test {TEST} ... av2_replay start 100123 fixture"
            and lines[6] == "ok" and re.fullmatch(
                r"test result: ok\. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in [0-9]+(?:\.[0-9]+)?s",
                lines[7]), "incomplete, filtered or repeated engineering run")

    def tagged(i, tag):
        prefix = f"av2_replay {tag} "
        require(lines[i].startswith(prefix), "wrong fixture record")
        return causes.decode(lines[i][len(prefix):])

    parity = tagged(4, "parity")
    require(isinstance(parity, list) and len(parity) == 2, "expected both seats")
    return parity, [tagged(i, "verdict") for i in (2, 3)], tagged(5, "deployment")


def check_deployment(d):
    # This check is specific to the staged warrior. Never use the fixed
    # amount, action operands or expected labels to generate learner choices.
    require(set(d) == {"staged_gold", "gold_before", "gold_after", "quote", "leave",
                       "birth", "deploy", "origin", "arrival", "purchase", "skipped_purchase_refusal"},
            "unexpected deployment fields")
    guard, unit = d["leave"]["unit"], d["birth"]
    city = d["purchase"]["city"]
    origin, leave, arrival = faith._tiles([d["origin"], d["leave"]["to"], d["arrival"]])
    require(all(uint(x) for x in (guard, unit, city)) and guard != unit
            and same(d["leave"], dict(type="move", unit=guard, to=leave))
            and same(d["deploy"], dict(type="move", unit=unit, to=arrival))
            and leave != arrival and all(faith._neighbor(origin, p) for p in (leave, arrival)),
            "unmatched guard, birth or deployment")
    require(same(d["purchase"], dict(city=city, type="buy", currency="gold", formation=0, unit="warrior"))
            and d["staged_gold"] is True and same(d["gold_before"], 100000.)
            and same(d["quote"], 80.) and same(d["gold_after"], d["gold_before"] - d["quote"])
            and d["skipped_purchase_refusal"] == "not your unit", "invalid purchase control")


def check_native(p, v, case, *, seat):
    require(set(p) == {"seat", "game", "log", "log_len", "requests", "progress", "turns"}
            and set(v) == {"seat", "game", "judge_batches", "spend", "summary", "turns"},
            "unexpected replay fields")
    detail = case["row"]["native_detail"]
    counts = detail["counters"]
    native = [e for e in case["events"] if e["arm"] == "N" and e["status"] == "terminal"]
    require(len(native) == 1 and native[0]["source"] == "boundary"
            and native[0]["end_cause"] == "turn_cap", "missing native finalizer")
    require(all(same(x["seat"], seat) and same(x["turns"], detail["turns"]) for x in (p, v))
            and same(v["summary"], case["row"]["native"]) and same(v["spend"], detail["spend"])
            and same(v["judge_batches"], counts["judge_batches"])
            and same(p["log_len"], counts["successful_orders"])
            and uint(p["progress"]) and uint(p["requests"])
            and 0 < p["progress"] <= p["requests"] <= p["log_len"],
            "different native outcome, costs or cadence")
    for k, x in (("before", p),("after", v)):
        state = native[0][k]
        require(state["log"] == "fnv1a64:" + p["log"] and state["game"] == "fnv1a64:" + x["game"],
                "replay differs at native " + k + " boundary")


def report(root, log):
    parity, verdicts, deployment = parse(log.read_text())
    check_deployment(deployment)
    cases = interventions.audited_cases(root)
    for variant in sorted(interventions.VARIANTS):
        for seat in range(2):
            check_native(parity[seat], verdicts[seat], cases[variant, 100123, seat], seat=seat)
    return dict(schema="av2.replay-fixture/1", scope="engineering", seed=100123, unique_keys=2,
                native_repeats_per_key=len(interventions.VARIANTS), parity=parity, verdicts=verdicts,
                deployment=deployment, natural_support="unmeasured", learnability="unmeasured",
                promotion="HOLD")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="audited Task 28 engineering root")
    parser.add_argument("--log", type=Path, required=True, help="av2_replay --test-threads=1 --nocapture log")
    args = parser.parse_args()
    print(json.dumps(report(args.root, args.log), sort_keys=True, allow_nan=False, indent=2))
