"""Re-score the stated forecast on the original paid actor and retain every request.

Run only on a complete, already verified comparison and its authenticated excerpt.
No inferred successes from a menu, projected identity, or cancelled suffix.
"""
from collections import defaultdict
import json
from pathlib import Path
import runpy


def ledger(run):
    steps = defaultdict(list)
    for i, s in enumerate(run["steps"]):
        sel = s["selection"]
        steps[sel["plan"], sel["offset"]].append(
            dict(step=i, index=sel["index"], action=s["action"], refused=s["refused"]))
    result = [dict(e, submissions=steps.pop((e["plan"], e["offset"]), []))
              for e in run["report"]["ledger"]]
    if steps:
        raise ValueError("indexed order without parent")
    return result


def primary(t):
    """Follow only the Settler requested at offset two of the first plan."""
    key = {k: t[k] for k in ("branch", "mask", "variant")}
    buys = [p for p in t["purchases"] if (p["selection"]["plan"], p["selection"]["offset"]) == (1, 2)
            and not p["refused"] and p["order"]["type"] == "buy" and p["order"]["unit"] == "settler"]
    paid = len(buys) == 1
    uid = buys[0]["payment"]["birth"] if paid else None
    status = next(r["status"] for r in t["ledger"] if (r["plan"], r["offset"]) == (1, 2))
    moves = [m for m in t["paid_moves"] if uid is not None and m["actor"] == uid and m["step"] > buys[0]["step"]]
    reached = any(m["arrived"] and m["to"] == m["requested"]["to"] == [3, 10] for m in moves)
    joint, blocked = t["mask"] == 3, t["branch"] == "blocked"
    expected = joint and (not blocked or t["variant"] == "V1")
    causes = []
    if uid is None:
        causes.append("missing_original_payment")
    if joint and blocked and status != "sighting":
        causes.append("missing_sighting")
    if not joint and moves:
        causes.append("unexpected_displacement")
    if reached != expected:
        causes.append("missing_arrival" if expected else "unexpected_arrival")
    return dict(key, birth=uid, purchase_status=status, moved_steps=len(moves), expected_arrival=expected,
                arrived=reached, missed=causes, met=not causes)


def raw_trials(text):
    for line in text.splitlines():
        case = json.loads(line.removeprefix("av2_accord case "))
        for branch in case["branches"]:
            for decision in branch["decisions"]:
                for run in decision["trials"]:
                    yield (case["seed"], case["seat"], branch["branch"], decision["turn"],
                           run["mask"], run["variant"]), run


def audit(comparison, text):
    """Supplement the signed reader. Keep its initial summary separately for comparison."""
    check = runpy.run_path(str(Path(__file__).with_name("repeats.py")))["check"]
    forecasts = []
    extra = 0
    for t, (identity, run) in zip(comparison["trials"], raw_trials(text), strict=True):
        if identity != tuple(t[k] for k in ("seed", "seat", "branch", "turn", "mask", "variant")):
            raise ValueError("order of scored trials changed")
        check(run)
        t["ledger"] = ledger(run)
        if identity[:2] == (100123, 1):
            if t["mask"] < 4:
                forecasts.append(primary(t))
        elif t["mask"] == 3:
            extra += t["paid"]
    peace_only = [p for p in comparison["pairs"] if p["switch"] == "peace" and p["mask"] == 0]
    if len(peace_only) != 18 or len(forecasts) != 16:
        raise ValueError("wrong primary comparison grid")
    splits = sum(p["split"] is not None for p in peace_only)
    misses = [r for r in forecasts if not r["met"]]
    comparison["first_pass"] = comparison["forecast"]
    comparison["primary"] = forecasts
    comparison["forecast"] = dict(
        original_payments=sum(r["birth"] is not None for r in forecasts),
        movements_without_both=sum(bool(r["moved_steps"]) for r in forecasts if r["mask"] != 3),
        blocked_joint_sightings=sum(r["purchase_status"] == "sighting" for r in forecasts
                                    if r["branch"] == "blocked" and r["mask"] == 3),
        joint_arrivals=sum(r["arrived"] for r in forecasts if r["mask"] == 3),
        exceptions=misses, peace_only_splits=splits, new_joint_payments=extra,
        met=not misses and splits == 0 and extra > 0)
    return comparison
