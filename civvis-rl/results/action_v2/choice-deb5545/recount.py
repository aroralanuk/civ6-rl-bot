"""Recount this closed experiment from both original excerpts using only the standard library.

The equalities here describe this release. They are not eligibility rules for
future experiments. No project readers, derived tables or reports are used.
"""
from collections import Counter
from copy import deepcopy
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OLD = "9e723d9cb481b1f68350b1730a20e9278a07e59ea29df9716ba99ff429043c71"
NEW = "16ac2d97dd72af0afceed893dad4e47950be48dbdf65e945a5b42a28a137aa9f"
PHASES = ("stock", "one", "paid")
MODES = ("L", "R0", "R1", "R2", "V0", "V1", "V2")
BANKS = [80, 129, 130, 179, 180, 204, 205, 279, 280, 379, 380, 404, 405, 454, 455, 800]
FIRST = [{"type": "research", "tech": "mining"}, {"type": "civic", "civic": "code_of_laws"},
         {"type": "produce", "city": 5, "item": {"unit": "scout"}}]


def check(ok, label):
    if not ok:
        raise ValueError(label)


def cases(raw, tag):
    return [json.loads(line[len(tag):]) for line in raw.splitlines() if line.startswith(tag)]


def trace(run, totals):
    report, steps = run["report"], run["steps"]
    physical = steps + run["automatic"]
    actions = [step["action"] for step in physical]
    check(actions[:3] == FIRST and actions[-1] == {"type": "end_turn"}
          and all(a["type"] in ("move", "improve") for a in actions[3:-1]), "order sequence")
    check(report["plans"] == 1 and report["original_requests"] == len(actions)
          and not report["overflows"] and not report["synthetic"]
          and [d["action"] for d in report["ledger"]] == actions, "proposal or suffix")
    check(all(not s["refused"] and s["after"]["length"] == s["before"]["length"] + 1
              and s["after"]["gold"] == s["before"]["gold"] for s in physical)
          and all(a["after"] == b["before"] for a, b in zip(physical, physical[1:])), "continuity")
    for step, attempt in zip(steps, report["attempts"], strict=True):
        sel = step["selection"]
        check(attempt == {"action": step["action"], "refused": False, "selection": sel}
              and 0 <= sel["index"] < sel["prefix_len"] == len(step["menu"])
              and step["menu"][sel["index"]] == step["action"], "indexed choice")
    mode = run["variant"][0]
    close = report["ledger"][-1]["status"]
    expected = {"L": "applied", "R": "exact", "V": "closing_player_changed"}
    check(close == ("advanced" if run["automatic"] else expected[mode]), "closing disposition")
    # The Env has already applied the lone EndTurn. R and V cancel that
    # remaining request. L records the same advance without a cancellation.
    check(report["cancelled"] == (mode != "L" and close == "advanced"), "automatic tail count")
    check(report["commits"] + report["rollbacks"] == 1, "checkpoint")
    totals[mode].update(turns=1, indexed=len(steps), automatic=len(run["automatic"]), cancelled=report["cancelled"],
                        commits=report["commits"], rollbacks=report["rollbacks"],
                        native_mismatches=report["native_mismatches"])
    totals[mode][close] += 1


def pair(stock, one, purchase, counts):
    # Normalize only the independently measured extra menu entries.
    adjusted = deepcopy(one["report"])
    for i, (a, b) in enumerate(zip(stock["steps"], one["steps"], strict=True)):
        add = int(i < 3)
        check(purchase not in a["menu"] and b["menu"] == a["menu"] + [purchase] * add,
              "extra offer is missing or persists after Scout production")
        for field in ("before", "after", "action", "refused"):
            check(a[field] == b[field], "physical order changed")
        adjusted["attempts"][i]["selection"]["prefix_len"] -= add
        counts["appended" if add else "unchanged"] += 1
    check(adjusted == stock["report"] and one["automatic"] == stock["automatic"], "paired report")
    counts.update(pairs=1, automatic=len(one["automatic"]), unchanged=len(one["automatic"]))


def supplied(run, old, target, seat, totals):
    first = run["steps"][0]
    paid = old["cells"][4]["paid"]
    check(first["menu"] == paid["menu"] and all(first["before"][k] == paid["state"][k]
          for k in ("game", "view", "log", "length", "gold", "faith")), "paid decision")
    old_ids = {u["id"] for u in old["before"]["units"]}
    births = [u for u in first["before"]["units"] if u["id"] not in old_ids]
    uid = target["newborn"]
    check(len(births) == 1 and births[0]["id"] == uid and births[0]["kind"] == "warrior"
          and births[0]["owner"] == seat and old["before"]["gold"] - first["before"]["gold"] == 80
          and old["target"] == target["arrival"] == target["deploy"]["to"]
          and target["deploy"]["unit"] == uid and first["menu"][target["deploy_index"]] == target["deploy"],
          "birth or price")
    route = [births[0]["pos"]]
    for step in run["steps"]:
        a = step["action"]
        if a.get("unit") != uid:
            continue
        if len(route) == 1:
            totals["hill_offered_at_first_move"] += int(target["deploy"] in step["menu"])
        start = [u["pos"] for u in step["before"]["units"] if u["id"] == uid and u["owner"] == seat]
        after = [u["pos"] for u in step["after"]["units"] if u["id"] == uid and u["owner"] == seat]
        check(a["type"] == "move" and start == [route[-1]] and after == [a["to"]] and start != after,
              "newborn position")
        route.append(a["to"])
    totals.update(turns=1, actor_moves=len(route)-1, hill_visited=int(target["arrival"] in route[1:]))
    return route


def treasury(frames, reference, totals):
    check([f["gold"] for f in frames] == BANKS and frames[0] == reference, "gold control")
    for f in frames:
        actions = [order["action"] for order in f["requests"]]
        check(f["strategy"]["strategy"] == "expansion" and not f["overflow"]
              and [a for a in actions if a["type"] in ("research", "civic", "produce")] == FIRST,
              "opening plan")
        sequence = []
        for a in actions:
            kind = a["type"]
            if kind == "produce":
                sequence.append("produce")
            elif kind.startswith("buy"):
                name = "plot" if kind == "buy_plot" else a.get("unit", kind)
                sequence.append(name)
                totals["requests"][name] += 1
        totals["frames"] += 1
        totals["purchase_order"][" ".join(sequence)] += 1
        totals["by_balance"][int(f["gold"])][" ".join(x for x in sequence if x != "produce") or "none"] += 1


def recount(rows):
    previous = (HERE.parent / "deployment-268b9ce" / "receipts.txt").read_bytes()
    check(sha256(previous).hexdigest() == OLD, "deployment digest")
    narrow = cases(previous, b"av2_narrow case ")
    trials = cases(previous, b"av2_deployment case ")
    matches, paid = Counter(), Counter()
    plans = {k: Counter() for k in "LRV"}
    gold = dict(frames=0, purchase_order=Counter(), requests=Counter(), by_balance={b: Counter() for b in BANKS})
    paths, excluded = [], 0
    keys = product((100123, 100139), (0, 1))
    for key, row, witness, trial in zip(keys, rows, narrow, trials, strict=True):
        check(all((r["seed"], r["seat"]) == key for r in (row, witness, trial)), "opening order")
        for name, branch, before in zip(("blocked", "open"), row["branches"], trial["branches"], strict=True):
            check(branch["branch"] == name == before["branch"], "setup")
            runs = branch["trials"]
            control = before["trial"]
            if control is None:
                check(branch["reason"] == witness["evidence"]["result"] == "terrain"
                      and not runs and not branch["balances"], "terrain exclusion")
                excluded += len(PHASES) * len(MODES)
                continue
            check(branch["reason"] is None, "missing history")
            target = witness["evidence"]["witness"][name]
            grouped = {}
            for label, entry in zip(product(PHASES, MODES), runs, strict=True):
                check((entry["phase"], entry["variant"]) == label, "variant")
                grouped[label] = entry
                trace(entry, plans)
                base = grouped[label[0], "L"]
                check(entry["steps"] == base["steps"] and entry["automatic"] == base["automatic"],
                      "different decisions across planner settings")
            routes = []
            for mode in MODES:
                stock, one = grouped["stock", mode], grouped["one", mode]
                start = stock["steps"][0]
                check(all(start["before"][k] == control["before"][k]
                          for k in ("game", "view", "log", "length", "gold", "faith"))
                      and start["menu"] == control["stock"] and one["steps"][0]["menu"] == control["restored"],
                      "historical start")
                pair(stock, one, control["buy"], matches)
                routes.append(supplied(grouped["paid", mode], control, target, key[1], paid))
            check(all(r == routes[0] for r in routes), "different routes")
            observation = grouped["stock", "V0"]["observed"]
            check(observation == grouped["one", "V0"]["observed"], "different observed plan")
            treasury(branch["balances"], observation, gold)
            paths.append(dict(seed=key[0], seat=key[1], branch=name, actor=target["newborn"],
                              hill=target["arrival"], route=routes[0]))
    return dict(matches=matches, plans=plans, supplied=paid, paths=paths, gold=gold, excluded=excluded)


if __name__ == "__main__":
    raw = gzip.decompress((HERE / "receipts.txt.gz").read_bytes())
    check(sha256(raw).hexdigest() == NEW, "choices digest")
    print(json.dumps(recount(cases(raw, b"av2_choice case ")), indent=2, sort_keys=True))
