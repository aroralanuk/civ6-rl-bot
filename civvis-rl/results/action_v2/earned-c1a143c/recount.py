"""Recount the published observations with just the Python standard library."""
from collections import Counter
import gzip
from hashlib import sha256
from itertools import product
import json
from math import isclose
from pathlib import Path


HERE = Path(__file__).resolve().parent
CHOICES = "16ac2d97dd72af0afceed893dad4e47950be48dbdf65e945a5b42a28a137aa9f"
BUY = {"buy", "buy_plot", "buy_building", "buy_district"}
END = {"type": "end_turn"}


def check(condition, name):
    if not condition:
        raise ValueError(name)


def read(path, tag, digest):
    lines = gzip.decompress(path.read_bytes())
    check(sha256(lines).hexdigest() == digest, "different excerpt")
    items = []
    for line in lines.splitlines():
        check(line.startswith(tag), "different record label")
        items.append(json.loads(line[len(tag):]))
    return items


def _roster(state):
    return {unit["id"]: unit for unit in state["units"]}


def interruptions(key, branch, row, orders):
    """Post-run check specific to these nine decisions, separate from the forecast."""
    stock, retry_stock, expanded, retry = row["trials"]
    for arm, repeat in ((stock, retry_stock), (expanded, retry)):
        # A replan can change selection metadata without changing a submitted order.
        def choices(t):
            return [{k: step[k] for k in ("before", "after", "menu", "action", "refused")} |
                    {"index": step["selection"]["index"]} for step in t["steps"]]

        check(choices(arm) == choices(repeat) and not arm["automatic"] and not repeat["automatic"],
              "extra call changed execution")
        for trial in (arm, repeat):
            check([s["action"] for s in trial["steps"][:2]] == orders[:2] ==
                  [{"type": "research", "tech": "mining"}, {"type": "civic", "civic": "code_of_laws"}]
                  and trial["steps"][-1]["selection"]["synthetic"] and trial["steps"][-1]["action"] == END,
                  "different opening or closure")
    left, right = stock["steps"][2], expanded["steps"][2]
    check(left["before"] == right["before"] and right["menu"][:len(left["menu"])] == left["menu"],
          "unmatched third menu")
    offered = right["menu"]
    requests = [a for a in orders if a["type"] in BUY]
    check(all(a not in left["menu"] and offered.count(a) == 1 for a in requests), "missing purchase offer")
    check(orders[2] not in left["menu"], "stock offered third request")
    result = dict(seed=key[0], seat=key[1], branch=branch, turn=row["state"]["turn"],
                  before=left["before"]["view"], third_request=orders[2],
                  stock_size=len(left["menu"]), expanded_size=len(offered),
                  purchases=[dict(action=a, index=offered.index(a)) for a in requests],
                  expanded_ledger=expanded["report"]["ledger"][2]["status"])
    deals = [a for a in orders if a["type"] == "propose_deal"]
    check(len(deals) == 1 and deals[0]["peace"] and deals[0] not in offered, "unexpected deal at third menu")
    result["peace_offset"] = orders.index(deals[0])
    if right["action"] == END:
        check(orders[2] not in offered and result["expanded_ledger"] == "unoffered", "different interruption")
        return result
    check(right["action"] == orders[2] and not right["refused"], "unexpected submitted purchase")
    actor = expanded["payments"][2]["birth"]
    last = retry["steps"][-1]
    check(last["before"] == right["after"] and len(retry["steps"]) == 4, "intervening order")
    second = [e for e in retry["report"]["ledger"] if e["plan"] == 2 and e["status"] != "synthetic"]
    check(second[0]["action"] == orders[3] and orders[3]["type"] == "choose_dedication"
          and orders[3] not in last["menu"] and deals[0] not in last["menu"], "different post-buy menu")
    [goal] = [e for e in second if e["action"]["type"] == "move_to" and e["action"]["unit"] == actor]
    check(second[1]["action"] == deals[0] and second[2]["action"] == orders[5] ==
          {"type": "produce", "city": right["action"]["city"], "item": {"unit": "scout"}}
          and orders[5] in last["menu"] and second[3] == goal and goal["status"] == "cancelled",
          "changed requests before the cancelled move")
    direct = dict(goal["action"], type="move")
    check(last["menu"].count(direct) == 1 and goal["action"] not in last["menu"],
          "unexpected movement representation")
    legal = [a for a in last["menu"] if a["type"] == "move" and a["unit"] == actor]
    result["post_purchase"] = dict(birth=actor, position=_roster(right["after"])[actor]["pos"],
                                   binding=expanded["report"]["bindings"], retry_opener=second[0],
                                   peace_offered=deals[0] in last["menu"], scout_index=last["menu"].index(orders[5]),
                                   moves_left=_roster(right["after"])[actor]["moves"], move_count=len(legal),
                                   cancelled=goal, offered_move_index=last["menu"].index(direct))
    return result


def measure(run, orders, state, seat, counts):
    steps, report = run["steps"], run["report"]
    counts["runs"] += 1
    counts["indexed"] += len(steps)
    counts["automatic"] += len(run["automatic"])
    counts["extra_plans"] += report["plans"] - 1
    counts["bindings"] += report["bindings"]
    counts["commits"] += report["commits"]
    counts["rollbacks"] += report["rollbacks"]
    counts["synthetic"] += report["synthetic"]
    ledger = report["ledger"]
    check(orders == [r["action"] for r in ledger if r["plan"] == 1 and r["status"] != "synthetic"],
          "changed first plan")
    for entry in ledger:
        if entry["action"]["type"] in BUY:
            counts["proposal_" + entry["status"]] += 1
    fresh, moved = set(), set()
    for step, proof in zip(steps, run["payments"], strict=True):
        a, after, selection = step["action"], step["after"], step["selection"]
        check(step["before"] == state and step["menu"][selection["index"]] == a, "broken indexed step")
        counts["refused"] += step["refused"]
        if a["type"] in BUY and not step["refused"]:
            check(run["phase"] == "expanded" and not selection["synthetic"], "purchase source")
            currency = a.get("currency", "gold")
            debit = state[currency] - after[currency]
            check(debit == proof["debit"] > 0 and currency == proof["currency"] and
                  isclose(debit, proof["price"], rel_tol=0, abs_tol=1e-8), "missing debit")
            counts[currency] += debit
            counts["paid"] += 1
            if a["type"] == "buy":
                born = _roster(after).keys() - _roster(state).keys()
                check(born == {proof["birth"]}, "non-unique birth")
                unit = _roster(after)[proof["birth"]]
                check(unit["kind"] == a["unit"] and unit["owner"] == seat and
                      unit["formation"] == a["formation"], "wrong purchase")
                check(proof["population"][0] - proof["population"][1] == int(unit["kind"] == "settler"),
                      "wrong population charge")
                counts["unit_" + unit["kind"]] += 1
                fresh.update(born)
            elif a["type"] == "buy_plot":
                check(proof["plot"] == {"owned_tiles": [False, True], "owner_city": [None, a["city"]]}
                      and a["cost"] == proof["price"], "wrong plot")
                counts["plots"] += 1
        if a["type"] in ("move", "move_to") and a["unit"] in fresh and not step["refused"]:
            uid = a["unit"]
            if _roster(state)[uid]["pos"] != _roster(after)[uid]["pos"]:
                moved.add(uid)
                counts["newborn_steps"] += 1
        state = after
    counts["distinct_newborns_moved_in_run"] += len(moved)


def recount(digest):
    old = read(HERE.parent / "choice-deb5545/receipts.txt.gz", b"av2_choice case ", CHOICES)
    new = read(HERE / "receipts.txt.gz", b"av2_earned case ", digest)
    totals, panels = Counter(), Counter()
    stops = []
    paths, closed = set(), set()
    cells = {(m, v): Counter() for m, v in product(("stock", "expanded"), ("V0", "V1"))}
    for key, base, current in zip(product((100123, 100139), (0, 1)), old, new, strict=True):
        check((base["seed"], base["seat"]) == key == (current["seed"], current["seat"]), "wrong case")
        for branch, a, b in zip(("blocked", "open"), base["branches"], current["branches"], strict=True):
            check(branch == a["branch"] == b["branch"], "wrong branch")
            if a["reason"] == "terrain":
                check(b["search"] is None and not b["audits"], "missing exclusion")
                totals["excluded"] += 1
                continue
            search = b["search"]
            totals["eligible"] += 1
            check(search["origin"] == a["trials"][0]["steps"][0]["before"], "different start")
            plots, units = [], []
            seen = set()
            last_turn = search["origin"]["turn"]
            for row in search["observations"]:
                totals["pending"] += 1
                turn = row["state"]["turn"]
                check(turn == last_turn + 1 and not units, "missing decision or late stop")
                last_turn = turn
                check(json.loads(row["history"])[0] == [key[1], END], "passive action")
                if turn < 18:
                    check(row["frame"] is None and not row["trials"], "early decision")
                    continue
                totals["frames"] += 1
                check(row["frame"]["view"] == row["state"]["view"], "detached proposal")
                orders = [r["action"] for r in row["frame"]["requests"]]
                buys = [o for o in orders if o["type"] in BUY]
                levels = set()
                if buys:
                    levels.add("any")
                for order in buys:
                    if order["type"] == "buy_plot":
                        plots.append(turn)
                    elif order["type"] == "buy":
                        levels.add("unit")
                        units.append((turn, order["unit"]))
                if levels - seen:
                    totals["boundaries"] += 1
                    for (m, v), run in zip(cells, row["trials"], strict=True):
                        check((m, v) == (run["phase"], run["variant"]), "wrong cell")
                        measure(run, orders, row["state"], key[1], cells[m, v])
                    stops.append(interruptions(key, branch, row, orders))
                else:
                    check(not row["trials"], "extra boundary")
                seen.update(levels)
            totals["plot_before_settler"] += any(p < t and u == "settler" for t, u in units for p in plots)
            totals["unit_histories"] += bool(units)
            totals["request_histories"] += bool(seen)
            trials = [r for r in a["trials"] if r["variant"].startswith("V")]
            for prior, audit in zip(trials, b["audits"], strict=True):
                panels["runs"] += 1
                path = tuple((s["before"]["view"], s["after"]["view"]) for s in audit["steps"])
                paths.add(path)
                first = None
                for n, (step, saved) in enumerate(zip(prior["steps"], audit["steps"], strict=True)):
                    panels["steps"] += 1
                    panels["moves"] += saved["action"]["type"] == "move"
                    check(saved["action"] == step["action"] and saved["index"] == step["selection"]["index"],
                          "changed action")
                    for side in ("before", "after"):
                        diff = saved[side]
                        check(step[side]["view"] == diff["view"], "different observed board")
                        check(sorted(diff["differences"]) == diff["fields"] and
                              (diff["projected_sha256"] == diff["actual_sha256"]) == (not diff["fields"]),
                              "inconsistent player comparison")
                        if "agenda_view" in diff["differences"]:
                            for arm, field in diff["differences"]["agenda_view"].items():
                                check(field["value"].get(str(1-key[1])) == diff["agenda_view"][arm],
                                      "different stance for the other major")
                        if diff["differences"] and first is None:
                            first = dict(step=n, side=side, fields=sorted(diff["differences"]))
                check(first == audit["first_difference"], "wrong timing")
                status = audit["closing_status"]
                if prior["automatic"]:
                    check(status is None, "automatic end projected")
                    panels["automatic"] += 1
                else:
                    closed.add(path)
                    check(saved["action"] == END and status == prior["report"]["ledger"][-1]["status"],
                          "closing mismatch")
                    panels["indexed_closes"] += 1
                    if (saved["before"]["agenda_view"] == {"projected": 0, "actual": 0} and
                            saved["after"]["agenda_view"] == {"projected": -1, "actual": 0}):
                        panels["neutral_to_projected_disapproval"] += 1
                    if first and first["step"] == n and first["side"] == "after":
                        panels["first_at_close"] += 1
                        if "agenda_view" in first["fields"]:
                            panels["agenda_at_close"] += 1
                if first:
                    panels["first_fields_" + ",".join(first["fields"])] += 1
    panels.update(distinct_view_paths=len(paths), distinct_indexed_close_paths=len(closed))
    return dict(search=totals, panels=panels, cells={m + "_" + v: c for (m, v), c in cells.items()},
                interruptions=stops)


if __name__ == "__main__":
    report = json.loads((HERE / "report.json").read_bytes())
    print(json.dumps(recount(report["receipts_sha256"]), sort_keys=True, indent=2))
