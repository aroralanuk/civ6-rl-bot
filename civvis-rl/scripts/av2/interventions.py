"""Task 29 paired diagnostics. Read audited engineering evidence without starting games.

python -m scripts.av2.interventions --engineering --root /path/to/task28/attempt-01

This diagnostic never promotes an interface. The trace's authoritative hashes are
offline alignment checks only. Matching them does not prove observation equivalence.
"""
import argparse
from collections import Counter
from itertools import product
import json
from pathlib import Path

from . import baseline, causes
from .causes import require, same, uint

LEGACY = "M-L-0-legacy"
VARIANTS = ({LEGACY} | {f"M-{m}-{n}-checkpoint" for m in "RV" for n in range(3)}
            | {f"M-{m}-2-fresh" for m in "RV"})
SEEDS = (100123, 100139)


def effects(origins, rows):
    """Paired differences at the all-off corner for a preregistered 2×2×2.

    Each row is (case, pre-treatment identity, three binary switches, win).
    A documented unreachable cell has win=None and propagates to each affected
    contrast. A missing cell is an error. Return vectors in assignment order,
    preserving seats, replicates and maps for subsequent clustered inference.
    """
    require(origins and all(origins.values()), "missing pre-treatment roster")
    cells = {}
    for key, origin, bits, win in rows:
        require(key in origins and same(origins[key], origin), "unmatched trial origin")
        bits = tuple(bits)
        require(len(bits) == 3 and all(uint(x) and x <= 1 for x in bits), "invalid factors")
        require(win is None or uint(win) and win <= 1, "invalid win")
        require((key, bits) not in cells, "duplicate trial cell")
        cells[key, bits] = win
    require(len(cells) == len(origins) * 8, "incomplete trial assignment")
    result = {}
    for mask in product((0, 1), repeat=3):
        if not any(mask):
            continue
        # Inclusion-exclusion on the face with all other switches fixed off.
        face = list(product(*(range(bit + 1) for bit in mask)))
        values = []
        for key in origins:
            if any(cells[key, bits] is None for bits in face):
                values.append(None)
            else:
                values.append(sum((-1) ** (sum(mask) - sum(bits)) * cells[key, bits] for bits in face))
        result["".join(map(str, mask))] = values
    return result


def menu(event):
    """Read the exact ordered K-limited pre-step prefix, never the post-state."""
    entries = [r for r in event["resources"] if r["field"] == "offered_prefix"]
    i = event["index"]
    if i is None:
        require(not entries, "unexpected offer on a non-choice")
        return None
    require(len(entries) == 1 and entries[0]["after"] is None, "missing or duplicate offered prefix")
    actions = entries[0]["before"]
    require(isinstance(actions, list) and uint(i) and uint(event["prefix_len"])
            and i < len(actions) == event["prefix_len"] <= 512
            and all(isinstance(a, dict) and isinstance(a.get("type"), str) for a in actions)
            and same(actions[i], event["action"]), "incorrect index or stale menu")
    return actions


def compare(actual, control, i):
    """Compare at the same choice offset only if the full prior prefix agrees."""
    require(uint(i) and i < len(actual), "bad decision offset")
    if i >= len(control):
        return {"relation": "unmatched", "reason": "control_ended"}
    for j in range(i + 1):
        a, b = actual[j], control[j]
        if (not all(same(a[k], b[k]) for k in ("decision", "turn", "before"))
                or not same(a.get("automatic_before", []), b.get("automatic_before", []))):
            return {"relation": "unmatched", "reason": "state", "first": j}
        left, right = menu(a), menu(b)
        if j == i:
            relation = "same_choice" if a["index"] == b["index"] else "different_choice"
            if not same(left, right):
                relation = "different_menu"
            return dict(relation=relation,
                        offered_by_control=any(same(a["action"], entry) for entry in right),
                        action=b["action"], index=b["index"], source=b["source"], menu=right,
                        refused=b["refused"], same_after=same(a["after"], b["after"]))
        if not same(left, right) or not all(same(a[k], b[k]) for k in ("index", "refused", "after")):
            return {"relation": "unmatched", "reason": "earlier_transition", "first": j}


def proposal(reports, turn, plan):
    return [d for d in reports[turn]["ledger"] if d["plan"] == plan and d["status"] != "synthetic"]


def first_split(left, right):
    """Inspect the whole continuation. A replan can agree for several choices first."""
    a, b = left[0], right[0]

    def witness(side, i):
        if i >= len(side[0]):
            return None
        e = side[0][i]
        return dict(turn=e["turn"], before=e["before"], plan=e["plan"], index=e["index"],
                    source=e["source"], action=e["action"], refused=e["refused"], menu=menu(e),
                    proposal=proposal(side[1], e["turn"], e["plan"]))

    for i in range(max(len(a), len(b))):
        if i >= min(len(a), len(b)):
            relation = "unmatched"
        else:
            pair = compare(a, b, i)
            relation = pair["relation"]
            if relation == "same_choice":
                if pair["same_after"] and a[i]["refused"] == b[i]["refused"]:
                    continue
                relation = "different_result"
        return dict(relation=relation, decision=i, left=witness(left, i), right=witness(right, i))
    return dict(relation="matched_choices", decisions=len(a))


def frames(case, controls):
    """One record per additional proposal, including empty and fallback-only frames."""
    decisions, reports = case
    results = []
    for turn, report in reports.items():
        recovered = 0
        for plan in range(2, report["plans"] + 1):
            orders = proposal(reports, turn, plan)
            success = any(d["status"] in ("exact", "arrival") for d in orders)
            recovered += success
            item = dict(turn=turn, plan=plan, recovered=success, proposal=orders,
                        initial=proposal(reports, turn, 1), selection=None)
            results.append(item)
            selection = next((e for e in decisions if e["turn"] == turn and e["plan"] == plan), None)
            if selection is None:
                require(not success, "recovered proposal without an attempt")
                for name in controls:
                    item[name] = {"relation": "no_selection"}
                continue
            i = selection["decision"]
            item["selection"] = dict(action=selection["action"], index=selection["index"],
                                     menu=menu(selection), source=selection["source"], decision=i,
                                     refused=selection["refused"], before=selection["before"])
            for name, (other, other_reports) in controls.items():
                comparison = compare(decisions, other, i)
                if comparison["relation"] != "unmatched":
                    comparison["proposal"] = proposal(other_reports, turn, other[i]["plan"])
                item[name] = comparison
        require(uint(report["recovered"]) and recovered == report["recovered"], "incorrect recovery total")
    return results


def fingerprint(cases):
    """Match the Task 28 coordinator's timing-independent audit commitment."""
    omit = {"planning_ns", "replan_ns", "wall_ns", "cpu_ns", "run_sha256"}

    def normalized(value):
        if isinstance(value, dict):
            return {k: normalized(v) for k, v in value.items() if k not in omit}
        if isinstance(value, list):
            return list(map(normalized, value))
        return value

    return baseline.digest(baseline.encode(normalized(cases)))


def verify_design(d):
    require(d["settings"].get("executor_diagnostics") == 3, "need ordered-menu diagnostics")
    require(d["study"] == "engineering" and d["variant"] in VARIANTS
            and d["arms"] == ["N", d["executor"]] and d["executor"] == d["variant"][2]
            and d["config"]["k_max"] == 512 and d["config"]["max_turns"] == 3,
            "unexpected executor design")
    _, mode, budget, memory = d["variant"].split("-")
    expected = dict(mode=mode, extra=int(budget), fresh_per_turn=memory == "fresh")
    require(same(d["settings"]["teacher"], expected), "mislabelled executor control")


def audited_cases(root):
    """Require a prior release audit. Never accept the debug or v2 histories."""
    audit = causes.read(root / "coordinator-audit.json")
    require(audit["report"]["profile"] == "release" and audit["resume_starts"] == 0
            and audit["ledger"] == causes.sha(root / "ledger.jsonl"), "missing release audit")
    cases = {}
    for manifest in sorted((root / "executor").glob("*/run.json")):
        name = manifest.parent.name
        spec = causes.read(manifest)
        d = spec["design"]
        verify_design(d)
        require(name == causes.sha(manifest) and spec["command"] == "executor" and spec["workers"] == 1
                and same(spec["seeds"], list(SEEDS)) and same(spec["build"], audit["release"])
                and spec["build"]["civvis_commit"] == causes.PIN, "unbound engineering run")
        for seed in SEEDS:
            folder = manifest.parent / str(seed)
            expected = {f: causes.sha(folder / f) for f in
                        ("events.jsonl", "outcomes.jsonl", "uses.jsonl", "samples.jsonl")}
            require(same(causes.read(folder / "sha256.json"), expected)
                    and not (folder / "samples.jsonl").stat().st_size, "corrupt executor shard")
            events = list(causes.lines(folder / "events.jsonl"))
            rows = list(causes.lines(folder / "outcomes.jsonl"))
            keys = [r["key"] for r in rows]
            require(len(rows) == 2 and same(keys, list(causes.lines(folder / "uses.jsonl")))
                    and all(any(same(e["key"], k) for k in keys) for e in events), "detached evidence")
            for seat, r in enumerate(rows):
                key = r["key"]
                ident = (d["variant"], seed, seat)
                require(ident not in cases and same(ident, (r["variant"], key["seed"], key["seat"]))
                        and key["study"] == "engineering" and key["fog_honest"] is True
                        and key["max_turns"] == 3 and r["executor"] == d["executor"]
                        and r["run_sha256"] == name, "invalid case identity")
                cases[ident] = dict(row=r, events=[e for e in events if same(e["key"], key)])
    require(fingerprint([cases[k] for k in sorted(cases)]) == audit["report"]["gameplay_and_reports_sha256"],
            "executor evidence changed since audit")
    return cases


def transcript(case):
    r = case["row"]
    ordered = [e for e in case["events"] if e["arm"] == r["executor"]]
    causes.check_events(r["key"], r["executor"], ordered)
    choices, reports, automatic = [], {}, []
    for event in ordered:
        if menu(event) is not None:
            require(event["decision"] == len(choices), "nonsequential choice")
            choices.append(dict(event, automatic_before=automatic))
            automatic = []
        elif event["status"] == "teacher_turn":
            report = causes.fields(event)["executor"][1]
            turn = event["turn"]
            require(turn not in reports and report["turn"] == turn, "report join")
            reports[turn] = report
        elif event["status"] != "terminal":
            automatic.append({k: event[k] for k in
                              ("turn", "seat", "action", "before", "after", "source", "refused")})
    require(len(choices) == r["coverage"]["decisions"] and len(reports) == r["coverage"]["turns"]
            and sum(t["plans"] - 1 for t in reports.values()) == r["ttm_detail"]["replans"],
            "incomplete executor history")
    return choices, reports


def diagnose(cases):
    require(set(cases) == set(product(VARIANTS, SEEDS, range(2))), "incomplete engineering grid")
    records, splits = [], []
    counts = {arm: Counter() for arm in ("legacy", "zero", "peer")}
    histories = {k: transcript(case) for k, case in cases.items()}
    for (variant, seed, seat), history in sorted(histories.items()):
        if variant == LEGACY:
            continue
        mode = variant[2]
        peer = "V" if mode == "R" else "R"
        refs = {"legacy": LEGACY, "zero": f"M-{mode}-0-checkpoint",
                "peer": variant.replace(f"M-{mode}-", f"M-{peer}-")}
        controls = {}
        row = cases[variant, seed, seat]["row"]
        for arm, name in refs.items():
            other = cases[name, seed, seat]["row"]
            require(same(row["key"], other["key"]) and same(row["native"], other["native"]),
                    "unmatched native control")
            controls[arm] = histories[name, seed, seat]
        if mode == "R":
            splits.append(dict(left_variant=variant, right_variant=refs["peer"], seed=seed, seat=seat,
                               **first_split(history, controls["peer"])))
        for record in frames(history, controls):
            for arm in refs:
                counts[arm][record[arm]["relation"]] += 1
            records.append(dict(variant=variant, seed=seed, seat=seat, controls=refs,
                                zero_matched_memory=not variant.endswith("-fresh"), **record))
    return dict(scope="engineering", promotion="HOLD", cases=len(cases), extra_plans=len(records),
                recovered=sum(r["recovered"] for r in records), relations=counts, records=records,
                peer_splits=splits)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--engineering", action="store_true", required=True,
                        help="Task 28 engineering only. Fresh vs zero also changes planner memory.")
    args = parser.parse_args()
    result = diagnose(audited_cases(args.root))
    result["audit_sha256"] = causes.sha(args.root / "coordinator-audit.json")
    print(json.dumps(result, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
