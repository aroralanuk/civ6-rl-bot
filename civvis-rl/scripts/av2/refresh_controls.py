"""Reconcile the public Task 28 capped-menu continuations. Engineering only."""
from collections import Counter
import gzip
from hashlib import sha256
from itertools import product

from . import causes, continuations, interventions as iv
from .causes import require, same, uint

REPORT = causes.ROOT / "results/action_v2/screen-receipts-394fdab/report.json"
RESERVE = causes.ROOT / "results/action_v2/attribution-a36ae33f3696/reserve.json"
HISTORIES = causes.ROOT / "tests/fixtures/av2_founding_m.jsonl.gz"
KEY = ("variant", "seed", "seat", "turn", "plan")
ROLES = ("legacy", "zero", "peer")


def _read(path, digest):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == digest, f"wrong public evidence digest for {path.name}")
    return data


def _release():
    """Reconstruct gameplay and reports in memory. The fingerprints omit timings and run IDs."""
    data = _read(HISTORIES, "d0d26ff15929d3867fc7d6ba31e81c851d136da7fdad5d5427d6c5c6ad499f64")
    reserve = causes.decode(_read(RESERVE, "ae30ebe016f2547ea55f4925e376df27707ebecb7f920c27b6d633f895e3ac01"))
    comparison = reserve["comparison"]
    # The last eight lines are older pre-founding controls, outside this panel.
    panel = [causes.decode(line) for line in gzip.decompress(data).splitlines()[:36]]
    require(reserve["scope"] == "engineering" and reserve["promotion"] == comparison["promotion"] == "HOLD"
            and iv.fingerprint(panel) == comparison["previous_sha256"], "wrong predecessor histories")
    cases = {}
    for case in panel:
        row = case["row"]
        cases[row["variant"], row["key"]["seed"], row["key"]["seat"]] = case
    require(len(cases) == len(panel) and cases.keys() == set(product(iv.VARIANTS, iv.SEEDS, range(2))),
            "incomplete engineering controls")
    for change in reserve["differences"]:
        case = cases[tuple(change["case"])]
        for path, before, after in change["differences"]:
            target = case
            for field in path[:-1]:
                target = target[field]
            require(same(target[path[-1]], before), "wrong prior release value")
            if after is None:
                del target[path[-1]]
            else:
                target[path[-1]] = after
    require(iv.fingerprint(panel) == comparison["current_sha256"], "wrong release histories")
    iv.check_origins(cases)
    return cases


def _plans(cases):
    """Account for each extra proposal, even when its first selection did not recover an order."""
    for key, case in cases.items():
        first = {}
        for event in case["events"]:
            turn = event["turn"]
            if event["index"] is not None:
                first.setdefault((turn, event["plan"]), event["decision"])
            if event["status"] == "teacher_turn":
                report = causes.fields(event)["executor"][1]
                for plan in range(2, report["plans"] + 1):
                    recovered = any(d["plan"] == plan and d["status"] in ("exact", "arrival")
                                    for d in report["ledger"])
                    yield (*key, turn, plan), (recovered, first.get((turn, plan)))


def _witness(record):
    first = record["selection"]
    frame = {k: record[k] for k in (*KEY, "recovered")}
    frame.update(decision=first["decision"], action=first["action"])
    for role in ROLES:
        match = record[role]
        detail = {k: match[k] for k in ("relation", "source", "same_after", "action", "reason") if k in match}
        if "proposal" in match:
            detail.update(same_action=same(first["action"], match["action"]),
                          same_proposal=same([r["action"] for r in record["proposal"]],
                                             [r["action"] for r in match["proposal"]]))
        frame[role] = detail
    return frame


def _audit(report, cases, diagnosis):
    require(report["scope"] == diagnosis["scope"] == "engineering"
            and report["promotion"] == diagnosis["promotion"] == "HOLD", "wrong comparison scope")
    plans = causes.unique(_plans(cases))
    records = causes.unique((tuple(r[k] for k in KEY), r) for r in diagnosis["records"])
    require(records.keys() == plans.keys(), "wrong extra plan keys")
    totals = dict(cases=len(cases), extra_plans=len(plans), recovered=sum(ok for ok, _ in plans.values()))
    dispatcher = report["counts"]["dispatcher"]
    require(totals == dict(cases=36, extra_plans=38, recovered=32)
            and same(totals, {k: diagnosis[k] for k in totals})
            and same([dispatcher["cases"], dispatcher["replans"]], [len(cases), len(plans)]),
            "wrong engineering totals")

    # The full contrast design has a fresh zero. The actual engineering grid
    # has just one zero-budget control per planner. Check its registered settings.
    variants = iv.contrast_plan()["variants"]
    zeros = causes.unique((variants[n]["mode"], n) for n in iv.VARIANTS - {iv.LEGACY} if not variants[n]["extra"])
    frames, missing, blocked = [], [], []
    counts = Counter()
    by_control = {role: Counter() for role in ROLES}
    for key, r in sorted(records.items()):
        name, seed, seat = key[:3]
        recovered, decision = plans[key]
        require(all(uint(n) for n in key[1:]) and r["recovered"] is recovered and uint(decision)
                and r["selection"] and same(r["selection"]["decision"], decision), "wrong plan recovery or decision")
        settings = variants[name]
        ideal = continuations.controls(name)
        zero = zeros[settings["mode"]]
        refs = dict(legacy=iv.LEGACY, zero=zero, peer=ideal["peer"])
        require(same(r["controls"], refs) and all((v, seed, seat) in cases for v in refs.values()),
                "wrong engineering continuation")
        eligible = settings["fresh_per_turn"] is variants[zero]["fresh_per_turn"]
        require(eligible == (ideal["zero"] == zero) and r.get("zero_matched_memory") is eligible,
                "wrong memory match")
        identity = dict(zip(KEY, key), recovered=recovered, decision=decision)
        if not eligible:
            missing.append(dict(identity, zero=zero, required_zero=ideal["zero"], reason="missing_fresh_zero"))
            continue

        frame = _witness(r)
        frames.append(frame)
        reasons = {role: frame[role]["reason"] for role in ROLES if frame[role]["relation"] == "unmatched"}
        if reasons:
            blocked.append(dict(identity, reasons=reasons))
        if not recovered:
            continue
        for role in ROLES:
            by_control[role][frame[role]["relation"]] += 1
        if "legacy" in reasons or "zero" in reasons:
            counts["unmatched_prefix"] += 1
        else:
            legacy = frame["legacy"]["relation"]
            require(legacy in ("same_choice", "different_choice") and frame["zero"]["relation"] == "different_choice",
                    "unexpected first-choice comparison")
            counts["different_from_both" if legacy == "different_choice" else "same_legacy_different_zero"] += 1

    excluded = dict(extra=len(missing), recovered=sum(r["recovered"] for r in missing))
    included = dict(extra=len(frames), recovered=sum(r["recovered"] for r in frames))
    require(same(report["menu"], dict(frames=frames, missing_matched_memory=excluded))
            and excluded == dict(extra=13, recovered=11), "detached public continuation summary")
    return dict(scope="engineering", promotion="HOLD", **totals, same_memory=included,
                missing_matched_memory=excluded, unmatched_memory=missing, unmatched_prefix=blocked,
                recovered_relations=dict(counts),
                matched_recoveries=included["recovered"] - counts["unmatched_prefix"],
                by_control={role: dict(c) for role, c in by_control.items()})


def verify() -> dict:
    """Verify pinned public evidence only. A shared memory policy does not establish a shared prefix."""
    report = causes.decode(_read(REPORT, "2afd53779a442e320e508996e9b9e4db3812c18651cc7798dc5ee294ebe2e377"))
    cases = _release()
    return _audit(report, cases, iv.diagnose(cases))
