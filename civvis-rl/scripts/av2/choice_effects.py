"""Descriptive Task 29 comparisons on verified one-turn planner receipts."""
from collections import Counter
from itertools import product, zip_longest

from .causes import require, same, uint
from .deployment_effects import PREFIXES


PHASES = ("stock", "one", "paid")
VARIANTS = ("L", "R0", "R1", "R2", "V0", "V1", "V2")
PURCHASES = {"buy", "buy_plot", "buy_building", "buy_district"}
MEASURES = ("decisions", "fresh_calls", "recovered", "buy_requested", "buy_requests", "buy_cancelled",
            "buy_submitted", "buy_applied", "other_buy_requests", "other_buys_applied", "moved", "hill")
CHANGES = ("changed_actions", "changed_indices", "changed_outcomes")


def _trials(row, key):
    require(type(row) is dict and row.keys() == {"seed", "seat", "branch", "reason", "buy",
                                                 "newborn", "target", "trials"}
            and same([row["seed"], row["seat"], row["branch"]], key)
            and type(row["trials"]) is list, f"expected choice prefix {key}")
    buy, target = row["buy"], row["target"]
    if key[:2] == (100139, 1):
        require(row["reason"] == "terrain" and buy is row["newborn"] is target is None
                and not row["trials"], "invalid terrain exclusion")
        return {}
    require(row["reason"] is None and uint(row["newborn"]) and type(target) is list
            and len(target) == 2 and all(type(n) is int for n in target)
            and type(buy) is dict and uint(buy.get("city"))
            and same(buy, dict(type="buy", city=buy["city"], unit="warrior", currency="gold", formation=0)),
            "invalid Warrior opening")
    trials = {}
    for trial, assignment in zip(row["trials"], product(PHASES, VARIANTS), strict=True):
        require(type(trial) is dict and trial.keys() == {"phase", "variant", "report", "steps"}
                and (trial["phase"], trial["variant"]) == assignment, f"expected choice trial {assignment}")
        trials[assignment] = trial
    return trials


def _warrior(unit, seat):
    return unit["owner"] == seat and unit["kind"] == "warrior" and unit["formation"] == 0


def _birth(step, seat):
    before, after = step["before"], step["after"]
    prior = {u["id"] for u in before["units"]}
    new = [u for u in after["units"] if u["id"] not in prior]
    require(len(new) == 1 and _warrior(new[0], seat) and after["gold"] < before["gold"],
            "missing unique Warrior birth or gold debit")
    return new[0]["id"]


def _arrived(step, seat):
    action = step["action"]
    before, after = (next((u for u in step[k]["units"] if u["id"] == action["unit"]), None)
                     for k in ("before", "after"))
    return (before is not None and after is not None and _warrior(before, seat) and _warrior(after, seat)
            and before["pos"] != after["pos"] == action["to"])


def _observe(row, trial):
    report, steps = trial["report"], trial["steps"]
    requests = [d for d in report["ledger"] if d["status"] != "synthetic"]
    purchases = [d for d in requests if d["action"]["type"] in PURCHASES]
    exact = [d for d in purchases if same(d["action"], row["buy"])]
    # Expanded arrival stops an R/V frame even though it earns recovery.
    nonblocking = {"applied", "exact", "condition_false", "cancelled"}
    if trial["variant"] == "L":
        nonblocking.add("arrival")
    block = next((d for d in requests if d["status"] not in nonblocking), None)

    paid = trial["phase"] == "paid"
    actors = [row["newborn"]] if paid else []
    submitted = applied = other = 0
    arrivals = []
    for step in steps:
        action = step["action"]
        kind = action["type"]
        if kind == "buy" and same(action, row["buy"]):
            submitted += 1
            if step["refused"]:
                continue
            actor = _birth(step, row["seat"])
            if not paid:
                actors.append(actor)
            applied += 1
        elif kind in PURCHASES and not step["refused"]:
            other += 1
        elif (not step["refused"] and kind in ("move", "move_to")
              and action["unit"] in actors and _arrived(step, row["seat"])):
            arrivals.append(action)
    return dict(first_requested=requests[0]["action"] if requests else None,
                first_submitted=steps[0]["action"] if steps else None,
                first_synthetic=steps[0]["selection"]["synthetic"] if steps else None, first_block=block,
                decisions=len(steps), fresh_calls=report["plans"] - 1, recovered=report["recovered"],
                purchases=purchases, buy_requested=bool(exact), buy_requests=len(exact),
                buy_cancelled=sum(d["status"] == "cancelled" for d in exact),
                buy_submitted=submitted, buy_applied=applied, other_buy_requests=len(purchases) - len(exact),
                other_buys_applied=other, actors=actors, arrivals=arrivals, moved=bool(arrivals),
                hill=any(a["to"] == row["target"] for a in arrivals))


def _pair(stock, one):
    """Compare all indexed submissions, ignoring the menu length change itself."""
    def proposal(trial):
        return [d["action"] for d in trial["report"]["ledger"] if d["plan"] == 1 and d["status"] != "synthetic"]

    def choices(trial):
        return [dict(action=s["action"], index=s["selection"]["index"], refused=s["refused"],
                     after=s["after"].get("game", s["after"])) for s in trial["steps"]]

    first = proposal(stock)
    require(same(first, proposal(one)), f"unmatched first plan for {stock['variant']}")
    left, right = choices(stock), choices(one)
    differences = [dict(decision=i, stock=a, one=b) for i, (a, b) in enumerate(zip_longest(left, right))
                   if not same(a, b)]
    return dict(first_plan=first, differences=differences,
                changed_actions=[a["action"] for a in left] != [a["action"] for a in right],
                changed_indices=[a["index"] for a in left] != [a["index"] for a in right],
                changed_outcomes=[(a["refused"], a["after"]) for a in left] !=
                                 [(a["refused"], a["after"]) for a in right])


def _cell(observations):
    def counts(name, field):
        return dict(Counter(o[name][field] if o[name] else "none" for o in observations))

    return dict(assigned=len(PREFIXES), eligible=len(observations),
                first_requested=counts("first_requested", "type"),
                first_submitted=counts("first_submitted", "type"),
                first_block=counts("first_block", "status"),
                **{k: sum(o[k] for o in observations) for k in MEASURES})


def _delta(left, right):
    return {k: left[k] - right[k] for k in MEASURES}


def summarize(rows):
    """Compare one minus stock and each extra budget minus its own planner's zero.

    The caller authenticates the openings, reports and indexed steps. Paid
    follows the scripted actor. Its setup contributes no request or decision.
    buy_requested counts trials and buy_requests counts orders, including tails.
    """
    require(type(rows) is list, "expected ordered choice prefixes")
    prefixes = []
    for row, key in zip(rows, PREFIXES, strict=True):
        trials = _trials(row, key)
        prefix = {k: v for k, v in row.items() if k != "trials"}
        prefix.update(observations={}, stock_vs_one={})
        prefixes.append(prefix)
        if trials:
            prefix["stock_vs_one"] = {v: _pair(trials["stock", v], trials["one", v]) for v in VARIANTS}
            prefix["observations"] = {p: {v: _observe(row, trials[p, v]) for v in VARIANTS} for p in PHASES}

    eligible = [r for r in prefixes if r["reason"] is None]
    cells = {p: {v: _cell([r["observations"][p][v] for r in eligible]) for v in VARIANTS} for p in PHASES}
    pairs = {}
    for v in VARIANTS:
        changes = {k: sum(r["stock_vs_one"][v][k] for r in eligible) for k in CHANGES}
        pairs[v] = dict(matched=len(eligible), delta=_delta(cells["one"][v], cells["stock"][v]), **changes)
    budgets = {p: {f"{v}-{v[0]}0": _delta(c[v], c[v[0] + "0"]) for v in ("R1", "R2", "V1", "V2")}
               for p, c in cells.items()}
    return dict(scope="engineering", promotion="HOLD", prefixes=prefixes, cells=cells,
                stock_vs_one=pairs, budgets=budgets)
