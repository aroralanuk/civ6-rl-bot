"""Small, sortable indexes into the already verified per-decision histories."""
import csv
from io import StringIO
import json
from pathlib import Path
import runpy

from scripts.av2 import causes, choice, choice_effects as effects

shared = runpy.run_path(str(Path(__file__).with_name("paths.py")))["shared"]


def _csv(rows):
    out = StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def _wire(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _indices(steps, action):
    return " ".join(str(s["menu"].index(action)) if action in s["menu"] else "-" for s in steps)


def _turn(key, run, prefix):
    phase, variant = run["phase"], run["variant"]
    report, steps = run["report"], run["steps"]
    end = (run["automatic"] or steps)[-1]["after"]
    picked = prefix["observations"][phase][variant]
    supplied = phase == "paid"
    actor = prefix["newborn"] if supplied else None
    hill = dict(type="move", unit=actor, to=prefix["target"])
    requests = [d for d in report["ledger"] if supplied and d["action"].get("unit") == actor
                and d["status"] != "synthetic"]
    supplied_orders = [s["action"] for s in steps
                       if supplied and s["action"].get("unit") == actor and not s["refused"]]
    first = picked["first_block"]
    return dict(**key, turn=report["turn"], phase=phase, variant=variant,
                plans=report["plans"], recovered=report["recovered"], commits=report["commits"],
                rollbacks=report["rollbacks"], indexed=len(steps), automatic=len(run["automatic"]),
                synthetic=report["synthetic"], refusals=sum(s["refused"] for s in steps),
                first_block=first["status"] if first else None,
                first_block_offset=first["offset"] if first else None,
                cancelled=report["cancelled"],
                initial_buy_offer=int(prefix["buy"] in steps[0]["menu"]),
                warrior_indices=_indices(steps, prefix["buy"]),
                warrior_requested=picked["buy_requests"], warrior_submitted=picked["buy_submitted"],
                warrior_bought=picked["buy_applied"], supplied_id=actor,
                supplied_hill_indices=_indices(steps, hill) if supplied else None,
                supplied_requests=_wire(requests) if supplied else None,
                supplied_orders=_wire(supplied_orders) if supplied else None,
                moved=int(picked["moved"]), hill=int(picked["hill"]),
                initial_proposal=_wire(choice._first(report)),
                statuses=" ".join(d["status"] for d in report["ledger"]),
                indices=" ".join(str(s["selection"]["index"]) for s in steps),
                submitted=_wire([s["action"] for s in steps]),
                after_game=end["game"], after_log=end["log"])


def _pair(key, variant, stock, one, buy):
    """Include automatic orders in the physical comparison only."""
    def path(run):
        return [(s["action"], s["refused"], s["after"]) for s in run["steps"] + run["automatic"]]

    left, right = path(stock), path(one)
    a, b = stock["report"], one["report"]
    matched = shared((stock, one), buy)
    return dict(**key, variant=variant, turn=a["turn"],
                common_decisions=matched["decisions"], common_actions=matched["same_actions"],
                appended=matched["appended"], same_menu=matched["same"],
                singleton_replaced=matched["singleton_replaced"],
                initial_actions_equal=int(causes.same(choice._first(a), choice._first(b))),
                whole_path_equal=int(causes.same(left, right)),
                final_state_equal=int(causes.same(left[-1][-1], right[-1][-1])),
                indexed_actions_equal=int(causes.same([s["action"] for s in stock["steps"]],
                                                       [s["action"] for s in one["steps"]])),
                indexed_stock=len(stock["steps"]), indexed_one=len(one["steps"]),
                automatic_stock=len(stock["automatic"]), automatic_one=len(one["automatic"]),
                commits_stock=a["commits"], commits_one=b["commits"],
                reports_equal=int(causes.same(a, b)))


def tables(text, comparison):
    turns, pairs, controls = [], [], []
    cases = [causes.decode(line[len(choice.TAG):]) for line in text.splitlines()]
    prefixes = iter(comparison["prefixes"])
    for case in cases:
        for branch in case["branches"]:
            key = dict(seed=case["seed"], seat=case["seat"], branch=branch["branch"])
            prefix = next(prefixes)
            causes.require(all(prefix[k] == v for k, v in key.items()), "detached table")
            runs = {}
            for run in branch["trials"]:
                turns.append(_turn(key, run, prefix))
                runs[run["phase"], run["variant"]] = run
            if runs:
                for v in effects.VARIANTS:
                    pairs.append(_pair(key, v, runs["stock", v], runs["one", v], prefix["buy"]))
            for frame in branch["balances"]:
                requests = [r["action"] for r in frame["requests"]]
                buys = [a for a in requests if a["type"] in effects.PURCHASES]
                plan = frame["strategy"] or {}
                controls.append(dict(**key, gold=frame["gold"], strategy=plan.get("strategy"),
                                     victory_target=plan.get("victory_target"), rush=plan.get("rush"),
                                     threatened_city=plan.get("threatened_city"),
                                     warrior=int(prefix["buy"] in buys), purchases=_wire(buys),
                                     orders=_wire(requests), view=frame["view"]))
    causes.require(next(prefixes, None) is None and len(turns) == 126 and len(controls) == 96 and len(pairs) == 42
                   and sum(p["whole_path_equal"] for p in pairs) == comparison["audit"]["paired_equal_orders"],
                   "incomplete table")
    return {"turns.csv": _csv(turns), "pairs.csv": _csv(pairs), "treasury.csv": _csv(controls)}
