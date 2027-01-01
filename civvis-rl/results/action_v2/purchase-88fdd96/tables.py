"""Render the 36 histories, both post-production menus and every plan entry."""
import csv
import io
import json
from pathlib import Path
import runpy


def _csv(rows):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: json.dumps(v, sort_keys=True, separators=(",", ":"))
                         if isinstance(v, (list, dict)) else v for k, v in row.items()})
    return buf.getvalue()


def _path(run):
    """Keep planner attribution independent of the physical path."""
    return [dict(action=s["action"], refused=s["refused"], before=s["before"], after=s["after"])
            for s in run["steps"] + run["automatic"]]


def _first(left, right):
    """First differing position, including a missing tail. A blank means identical."""
    for i, (a, b) in enumerate(zip(left, right)):
        if a != b:
            return i
    return min(len(left), len(right)) if len(left) != len(right) else None


def _comparisons(cases):
    # Stop comes from the authenticated historical trials. Re-read them here
    # because the new raw records intentionally omit those repeated arms.
    controls = runpy.run_path(str(Path(__file__).with_name("recount.py")))["controls"]()
    runs = {}
    for c in cases:
        key = c["branch"], c["turn"], c["mask"], c["variant"]
        runs[key] = {"stop": controls[key], "scout": c["scout"], "full": c["full"]}
    rows = []
    for (branch, turn, mask, budget), arms in runs.items():
        # Each edge changes exactly one setting on the same decision.
        other = []
        if mask == 3:
            other.append(("mask", 7, budget))
        if budget == "V0":
            other.append(("budget", mask, "V1"))
        for switch, m, v in other:
            for arm, left in arms.items():
                right = runs[branch, turn, m, v][arm]
                a, b = _path(left), _path(right)
                rows.append(dict(seed=100123, seat=0, branch=branch, turn=turn, arm=arm,
                                 switch=switch, left_mask=mask, right_mask=m,
                                 left_budget=budget, right_budget=v,
                                 left_orders=len(a), right_orders=len(b),
                                 first_effect_difference=_first(a, b),
                                 first_menu_difference=_first([s["menu"] for s in left["steps"]],
                                                              [s["menu"] for s in right["steps"]]),
                                 same_payments=left["payments"] == right["payments"],
                                 same_attempts=left["report"]["attempts"] == right["report"]["attempts"],
                                 same_ledger=left["report"]["ledger"] == right["report"]["ledger"]))
    return rows


def tables(comparison, text):
    # Do not use serialized object order to select columns.
    cases = [t for line in text.splitlines()
             for t in json.loads(line.split(" ", 2)[2])["trials"]]
    histories, menus, requests, keys = [], [], [], ("seed", "seat", "branch", "turn", "mask", "variant")
    columns = ("attempts plans refusals commits rollbacks scout_queued offered submitted "
               "debit birth plot later_paid").split()
    rows = iter(comparison["rows"])
    for trial, assignment in zip(cases, comparison["assignments"], strict=True):
        for arm in ("stop", "scout", "full"):
            key = {k: assignment[k] for k in keys}
            key["arm"] = arm
            row, run = next(rows), assignment[arm]
            score = run["score"]
            if not all(row[k] == value for k, value in key.items()):
                raise ValueError("wrong arm order")
            payment = next((p["payment"] for p in run["purchases"]
                            if p["step"] == score["purchase_step"]), None)
            actor, before, after = {}, {}, {}
            if score["purchase_step"] is not None:
                step = trial[arm]["steps"][score["purchase_step"]]
                before, after = step["before"], step["after"]
                if row["birth"] is not None:
                    actor, = [u for u in after["units"] if u["id"] == row["birth"]]
            histories.append(dict(key, **{k: row[k] for k in columns},
                gold_before=before.get("gold"), gold_after=after.get("gold"),
                quote=payment and payment["price"], plot_pos=score["plot"], birth_pos=actor.get("pos"),
                scout_status=score["scout_status"], purchase_status=score["purchase_status"],
                automatic=run["automatic"], synthetic=run["synthetic"], cancelled=run["cancelled"],
                prevented=run["prevented"], later=score["later_purchases"], paid_unit_moves=run["moves"]))
            if arm != "stop":
                change = run["menu"] or {}
                decision = trial[arm]["steps"][score["scout_step"]+1] if change else None
                menus.append(dict(key, view=assignment["view"], scout_index=score["scout_index"],
                    purchase=score["purchase"], before=score["purchase_index_before"],
                    after=score["purchase_index_after"], count_before=change.get("before"),
                    count_after=change.get("after"), removed=change.get("removed"),
                    added=change.get("added"), stable_order=change.get("stable_order"),
                    post_scout_view=decision and decision["before"]["view"]))
            for entry in run["ledger"]:
                requests.append(dict(key, plan=entry["plan"], offset=entry["offset"],
                    kind=entry["action"]["type"], action=entry["action"], status=entry["status"]))
    return {"histories.csv": _csv(histories), "menus.csv": _csv(menus), "requests.csv": _csv(requests),
            "comparisons.csv": _csv(_comparisons(cases))}
