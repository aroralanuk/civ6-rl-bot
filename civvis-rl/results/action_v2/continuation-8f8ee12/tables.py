"""Public comparison tables. Render only after the control and treatment audits."""
import csv
from io import StringIO
import json


def _csv(rows):
    out = StringIO()
    writer = csv.DictWriter(out, list(rows[0]), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: (json.dumps(v, separators=(",", ":"), sort_keys=True, allow_nan=False)
                             if isinstance(v, (dict, list)) else v) for k, v in row.items()})
    return out.getvalue()


def _same_prefix(a, b):
    # Compare complete submitted decisions, not just request names. An
    # identical history ending in EndTurn still includes that last action.
    n = 0
    for left, right in zip(a["steps"], b["steps"]):
        if left != right:
            break
        n += 1
    return n


def _summarize(key, result, raw):
    payment = next(p for p in result["purchases"]
                   if p["order"].get("unit") == "settler" and not p["refused"])
    uid = payment["payment"]["birth"]
    origin = raw["steps"][payment["step"]]["after"]
    # Record the last state before handing control to another seat.
    closing = (raw["automatic"] or raw["steps"])[-1]["before"]

    def unit(state):
        return next((u for u in state["units"] if u["id"] == uid), {})

    return dict(key, plans=result["plans"], indexed=result["indexed"], automatic=result["automatic"],
                synthetic=result["synthetic"], bindings=result["bindings"], cancelled=result["cancelled"],
                refused=result["refused"], prevented=result["prevented"], commits=result["commits"],
                rollbacks=result["rollbacks"], birth=uid, debit=payment["payment"]["debit"],
                origin=unit(origin).get("pos"), endpoint=unit(closing).get("pos"),
                remaining_moves=unit(closing).get("moves"), stops=[
                    None if e is None else [e["offset"], e["action"]["type"], e["status"]]
                    for e in result["stops"]])


def tables(comparison, paired):
    pairs, turns, ledger = [], [], []
    for trial, passed, (left, right) in zip(comparison["trials"], comparison["forecast"]["by_assignment"],
                                             paired, strict=True):
        key = {k: trial[k] for k in ("seed", "seat", "branch", "turn", "variant")}
        pairs.append(dict(key, common_indexed=_same_prefix(left, right),
                          **trial["comparison"], forecast_met=passed))
        for arm, raw in (("stop", left), ("recheck", right)):
            identity = dict(key, arm=arm)
            turns.append(_summarize(identity, trial[arm], raw))
            for e in trial[arm]["ledger"]:
                submitted = []
                for i, step in enumerate(raw["steps"]):
                    sel = step["selection"]
                    if (e["plan"], e["offset"]) == (sel["plan"], sel["offset"]):
                        submitted.append(dict(step=i, index=sel["index"], size=sel["prefix_len"],
                                              action=step["action"], refused=step["refused"],
                                              error=raw["proofs"][i]["error"]))
                ledger.append(dict(identity, plan=e["plan"], offset=e["offset"], kind=e["action"]["type"],
                                   request=e["action"], status=e["status"], indexed=len(submitted),
                                   submissions=submitted))
    if sum(t["indexed"] for t in turns) != sum(e["indexed"] for e in ledger):
        raise ValueError("unreconciled indexed orders")
    return {"pairs.csv": _csv(pairs), "turns.csv": _csv(turns), "requests.csv": _csv(ledger),
            "timing.csv": _csv(comparison["proposals"])}


def refusals(controls):
    """Describe the earlier cancellations without simulating the next menu.

    The menu recorded by the next submitted decision is at the unchanged
    post-refusal board. No order has yet altered the queue. Multiple units
    can have a direct step to the same tile, including the wrong unit.
    """
    rows = []
    for case in controls:
        for branch in case["branches"]:
            for decision in branch["decisions"]:
                for run in decision["trials"]:
                    steps = run["steps"]
                    for n, s in enumerate(steps):
                        if not s["refused"] or not s["action"].get("peace"):
                            continue
                        next_step = steps[n + 1]
                        if next_step["before"] != s["after"] or s["action"] in next_step["menu"]:
                            raise ValueError("unmatched or unmasked post-refusal choice")
                        menu = next_step["menu"]
                        disabled, = [t for t in decision["trials"] if t["variant"] == run["variant"]
                                     and t["mask"] == run["mask"] - 2]
                        # A missing offer and a charged refusal can reach the same
                        # menu. Only the latter supplies a legitimate intervention.
                        sibling = disabled["steps"][-1]
                        same_closing = (sibling["action"] == next_step["action"] == {"type": "end_turn"}
                                        and sibling["menu"] == menu and sibling["before"] == next_step["before"]
                                        and sibling["after"] == next_step["after"])
                        plan, offset = (s["selection"][key] for key in ("plan", "offset"))
                        tail = [e for e in run["report"]["ledger"] if e["plan"] == plan
                                and e["offset"] > offset and e["status"] == "cancelled"]
                        if [e["offset"] for e in tail[:2]] != [offset+1, offset+2]:
                            raise ValueError("expected two immediately cancelled requests")
                        first, second = [e["action"] for e in tail[:2]]
                        goal = second.get("to") if second["type"] in ("move", "move_to") else None
                        paid = [p["birth"] for p in run["payments"][:n] if p and p["birth"] is not None]
                        by_step = {a["unit"]: j for j, a in enumerate(menu)
                                   if a["type"] == "move" and a["to"] == goal}
                        actors = list(by_step)
                        free = [u["id"] for e in run["proofs"][:n]
                                for u in (e["effect"] or {}).get("free_births", [])]
                        rows.append(dict(seed=case["seed"], seat=case["seat"], branch=branch["branch"],
                                         turn=decision["turn"], mask=run["mask"], variant=run["variant"],
                                         plan=plan, refusal_offset=offset, birth_ids=paid,
                                         first=first, first_index=menu.index(first) if first in menu else None,
                                         second=second, second_index=menu.index(second) if second in menu else None,
                                         free_birth_ids=free, units_with_step_to_goal=actors,
                                         paid_step_indices=[by_step[uid] for uid in paid if uid in by_step],
                                         other_unit_indices=[j for uid, j in by_step.items() if uid not in paid],
                                         same_close_without_peace=same_closing))
    if len(rows) != 19:
        raise ValueError("unexpected historical refusal count")
    return _csv(rows)
