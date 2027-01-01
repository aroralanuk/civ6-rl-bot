"""Audit earned-balance engineering continuations. The caller authenticates the signed log."""
from collections import Counter
import gzip
from hashlib import sha256
from itertools import product
from math import isclose, isfinite

from . import boundary, choice, choice_turn, deployment as d
from .causes import ROOT, compact, decode, require, same, uint
from .choice_effects import PURCHASES
from .screen_receipts import _replay_action
from .turn_receipts import _AUTOPILOT


HISTORICAL = ROOT / "results/action_v2/choice-deb5545/receipts.txt.gz"
CHOICES = "16ac2d97dd72af0afceed893dad4e47950be48dbdf65e945a5b42a28a137aa9f"
TAG = "av2_earned case "


def first_requests(frames):
    """One intervention per distinct first opportunity, even for an unused proposal tail."""
    result = []
    for i, actions in enumerate(frames):
        kinds = {a["type"] for a in actions}
        if "buy" in kinds:
            result.append(i)
            break
        if not result and kinds & PURCHASES:
            result.append(i)
    return result


def payment(step, proof, seat):
    """Return a verified actual newborn ID, never a projected handle."""
    a, before, after = step["action"], step["before"], step["after"]
    kind = a["type"]
    if kind not in PURCHASES:
        require(proof is None, "purchase proof on other order")
        return None
    d._fields(proof, "city price currency debit population birth plot")
    currency = a.get("currency", "gold")
    other = "faith" if currency == "gold" else "gold"
    pop = proof["population"]
    require(same(proof["city"], a["city"]) and proof["currency"] == currency in ("gold", "faith")
            and same(before[other], after[other]) and type(pop) is list and len(pop) == 2
            and all(uint(n) and n > 0 for n in pop), "purchase city or currency")
    if step["refused"]:
        require(same(before, after) and proof["birth"] is None and proof["debit"] == 0
                and pop[0] == pop[1], "refused purchase effect")
        return None
    price = proof["price"]
    require(type(price) in (float, int) and isfinite(price) and price > 0
            and type(proof["debit"]) in (int, float) and isclose(proof["debit"], price, rel_tol=0, abs_tol=1e-8)
            and isclose(before[currency] - price, after[currency], rel_tol=0, abs_tol=1e-8)
            and after[currency] >= 0, "missing quoted debit")
    if kind == "buy_plot":
        require(same(proof["plot"], dict(owner_city=[None, a["city"]], owned_tiles=[False, True]))
                and same(a["cost"], price), "plot quote or acquisition")
    else:
        require(proof["plot"] is None, "plot on other purchase")
    born = proof["birth"]
    if kind != "buy":
        require(born is None and pop[0] == pop[1], "unexpected purchase birth")
        return None
    old = {u["id"] for u in before["units"]}
    new = {u["id"]: u for u in after["units"]}
    require(uint(born) and len(after["units"]) == len(new) and new.keys() - old == {born}
            and old <= new.keys(), "missing or ambiguous newborn")
    u = new[born]
    require(same([u["kind"], u["owner"], u["formation"]], [a["unit"], seat, a["formation"]])
            and pop[0] - pop[1] == int(a["unit"] == "settler"), "wrong actor or population charge")
    return born


def check_panel(panel, view, other):
    d._fields(panel, "view projected_sha256 actual_sha256 fields differences agenda_view")
    fields, diffs, agenda = panel["fields"], panel["differences"], panel["agenda_view"]
    d._fields(agenda, "projected actual")
    require(panel["view"] == view and d._hex(view, 64) and fields == sorted(diffs)
            and all(d._hex(panel[k+"_sha256"], 64) for k in agenda)
            and (panel["projected_sha256"] != panel["actual_sha256"]) == bool(fields),
            "unmatched public player panel")
    for field in fields:
        pair = diffs[field]
        d._fields(pair, "projected actual")
        require(pair["projected"].get("sha256") != pair["actual"].get("sha256"), "equal changed field")
        for arm, part in pair.items():
            if part["present"] is False:
                d._fields(part, "present")
                continue
            n = part["bytes"]
            require(part["present"] is True and uint(n) and n > 0 and d._hex(part["sha256"], 64),
                    "malformed player field")
            d._fields(part, "present bytes sha256" + (" value" if n <= 256 else ""))
            if n <= 256:
                blob = compact(part["value"], sort=True)
                require(len(blob) == n and sha256(blob).hexdigest() == part["sha256"],
                        "different public field content")
                if field == "agenda_view":
                    require(same(agenda[arm], part["value"].get(str(other))), "wrong agenda value")
    require("agenda_view" in fields or same(agenda["projected"], agenda["actual"]), "invented agenda change")


def closing(audit, trial, seat):
    d._fields(audit, "seat other_major steps first_difference closing_status phase variant")
    require(same([audit["seat"], audit["other_major"]], [seat, 1-seat])
            and (audit["phase"], audit["variant"]) == (trial["phase"], trial["variant"]), "wrong V audit")
    first = previous = None
    for i, (row, step) in enumerate(zip(audit["steps"], trial["steps"], strict=True)):
        d._fields(row, "step index action before after")
        require(same([row["step"], row["index"], row["action"]], [i, step["selection"]["index"], step["action"]])
                and (same(previous, row["before"]) if i else not row["before"]["fields"]), "detached V step")
        for side in ("before", "after"):
            panel = row[side]
            check_panel(panel, step[side]["view"], 1-seat)
            if first is None and panel["fields"]:
                first = dict(step=i, side=side, fields=panel["fields"])
        previous = row["after"]
    expected = None if trial["automatic"] else trial["report"]["ledger"][-1]["status"]
    require(audit["closing_status"] == expected and same(first, audit["first_difference"])
            and (expected is None or (expected == "closing_player_changed") == bool(previous["fields"])),
            "wrong first difference or closing status")
    return dict(phase=audit["phase"], variant=audit["variant"], closing=expected, first=first,
                steps=len(audit["steps"]), fields=previous["fields"], agenda=previous["agenda_view"])


def _board(state, seat):
    d._fields(state, "game log length view turn current gold faith cities units")
    require(uint(state["turn"]) and uint(state["current"]) and state["current"] < 3
            and type(state["cities"]) is dict and all(same(c[0], seat) for c in state["cities"].values()),
            "invalid public clock or cities")
    clock = dict(turn=state["turn"], seat=seat)
    return d._state(choice._project(state, clock), clock)


def _passive(before, row, seat, *, terminal=False):
    state = row["state"]
    _board(state, seat)
    orders = decode(row["history"])
    require(type(orders) is list and orders and same(orders[0], [seat, d.END])
            and all(uint(actor) and actor < 3 and type(a.get("type")) is str for actor, a in orders)
            and state["length"] == before["length"] + len(orders)
            and boundary.log_after(before["log"], orders) == "fnv1a64:" + state["log"], "broken passive turn")
    # These are pending, research-unset openings. The next learner choice is
    # one round away. Only the normal turn-entry policies may precede it.
    remaining = orders[1:]
    if terminal:
        require(not any(actor == seat for actor, _ in remaining), "extra teacher turn before terminal")
        return
    for actor in ((1, 2) if seat == 0 else (2, 0)):
        if actor == 2 and (not remaining or remaining[0][0] != actor):
            continue
        end = next((i for i, (_, action) in enumerate(remaining) if action == d.END), None)
        require(end is not None and all(pid == actor for pid, _ in remaining[:end+1]),
                "missing or out-of-order opposing turn")
        remaining = remaining[end+1:]
    cursor = 0
    for actor, action in remaining:
        require(actor == seat and action in _AUTOPILOT[cursor:], "unexpected passive teacher action")
        cursor = _AUTOPILOT.index(action) + 1


def advance(before, row, seat):
    d._fields(row, "state history frame trials")
    _passive(before, row, seat)
    state, frame = row["state"], row["frame"]
    require(state["current"] == seat and state["turn"] == before["turn"] + 1
            and type(row["trials"]) is list, "passive turn did not advance")
    if state["turn"] <= 17:
        require(frame is None, "early projection")
        return []
    require(frame is not None and frame["view"] == state["view"], "missing or detached treasury view")
    return choice._check_frame(frame, state["gold"])


def first_break(ledger):
    """Expanded arrival stops the frame, while an unused conditional leaves it active."""
    nonblocking = {"exact", "applied", "cancelled", "condition_false", "synthetic"}
    return next((e for e in ledger if e["status"] not in nonblocking), None)


def _turn(run, state, seat, phase, variant, orders, *, after_peace=None, after_repeat=False):
    d._fields(run, "variant phase steps automatic report payments")
    require((phase, variant) == (run["phase"], run["variant"]), "wrong trial")
    steps, report, auto = run["steps"], run["report"], run["automatic"]
    turn = state["turn"]
    choice_turn.validate(report, steps, seat=seat, turn=turn, variant=variant,
                         after_peace=after_peace, after_repeat=after_repeat)
    require(same(choice._first(report), orders), "proposal changed before execution")
    require(type(auto) is list and len(auto) <= 1, "invalid automatic count")
    if auto:
        d._fields(auto[0], "before after action refused")
        require(auto[0]["action"] == d.END and auto[0]["refused"] is False, "wrong automatic end")
    bodies, purchases, moves = {}, [], []
    path = steps + auto
    for i, (step, proof) in enumerate(zip(path, run["payments"] + [None]*len(auto), strict=True)):
        if i < len(steps):
            d._menu(step["menu"])
            if phase == "stock":
                require(not any(a["type"] in PURCHASES for a in step["menu"]), "stock contains purchase")
        a, after = step["action"], step["after"]
        require(same(state, step["before"]) and (a == d.END) == (i == len(path)-1)
                and (a != d.END or not step["refused"]), "detached or incomplete turn")
        roster = _board(after, seat)
        if a == d.END:
            require(after["turn"] == turn + int(after["current"] <= seat)
                    and (after["current"] != seat or after["turn"] > turn), "EndTurn did not advance")
        else:
            require((after["turn"], after["current"]) == (turn, seat), "premature turn transition")
        if step["refused"]:
            require(same(after, state), "refusal mutated game")
        else:
            require(after["length"] == state["length"] + 1 and
                    boundary.log_after(state["log"], [[seat, _replay_action(a)]]) == "fnv1a64:" + after["log"],
                    "incorrect applied order log")
        born = payment(step, proof, seat)
        if proof is not None:
            purchases.append(dict(step=i, order=a, refused=step["refused"], payment=proof,
                                  selection=step["selection"]))
        if born is not None:
            bodies[born] = roster[born]["pos"]
        if a["type"] in ("move", "move_to") and not step["refused"]:
            uid = a["unit"]
            prior = {u["id"]: u for u in state["units"]}[uid]
            # Only the registered retry scorer may report an attempted,
            # stationary paid step. It checks the actor and movement budget.
            incomplete = (after_repeat and a["type"] == "move" and uid in bodies
                          and (step["selection"]["plan"], step["selection"]["offset"]) == (2, 1)
                          and any((e["plan"], e["offset"]) == (2, 1) and e["status"] in ("partial", "no_effect")
                                  for e in report["ledger"]))
            require(uid in roster and prior["kind"] == roster[uid]["kind"]
                    and (a["type"] == "move_to" or prior["pos"] != roster[uid]["pos"] == a["to"]
                         or incomplete and prior["pos"] == roster[uid]["pos"]),
                    "unverified movement")
            if uid in bodies and prior["pos"] != roster[uid]["pos"]:
                proposal = next(e["action"] for e in report["ledger"]
                                if (e["plan"], e["offset"]) == (step["selection"]["plan"], step["selection"]["offset"]))
                moves.append(dict(step=i, actor=uid, origin=prior["pos"], to=roster[uid]["pos"],
                                  requested=proposal, arrived=roster[uid]["pos"] == proposal["to"]))
        state = after
    ledger = report["ledger"]
    return dict(phase=phase, variant=variant, plans=report["plans"], bindings=report["bindings"],
                indexed=len(steps), automatic=len(auto), synthetic=report["synthetic"],
                purchases=purchases, moves=moves, first_break=first_break(ledger),
                requests=[e for e in ledger if e["action"]["type"] in PURCHASES])


def _pair(stock, expanded):
    """Compare menus only while both teachers actually face the same history."""
    common = 0
    extras, selections = [], []
    paths = [t["steps"] + t["automatic"] for t in (stock, expanded)]
    for left, right in zip(*paths):
        require(same(left["before"], right["before"]), "unmatched common prefix")
        if "menu" in left and "menu" in right:
            a, b = left["menu"], right["menu"]
            require(same(a, b[:len(a)]) and all(x["type"] in PURCHASES for x in b[len(a):]),
                    "another offer changed")
            extras.append(len(b) - len(a))
        index = [x.get("selection", {}).get("index") for x in (left, right)]
        if index[0] != index[1]:
            selections.append(dict(order=common, stock=index[0], expanded=index[1]))
        if not same([left["action"], left["refused"]], [right["action"], right["refused"]]):
            return dict(common=common, additional_offers=extras, selection_changes=selections,
                        split=[dict(action=x["action"], index=x.get("selection", {}).get("index"))
                               for x in (left, right)])
        require(same(left["after"], right["after"]), "changed common effect")
        common += 1
    require(len(paths[0]) == len(paths[1]), "one-sided choice tail")
    return dict(common=common, additional_offers=extras, selection_changes=selections, split=None)


def _trials(row, orders, seat):
    trials, state = row["trials"], row["state"]
    settings = product(("stock", "expanded"), ("V0", "V1"))
    summaries = [_turn(t, state, seat, phase, variant, orders)
                 for t, (phase, variant) in zip(trials, settings, strict=True)]
    for i in (0, 2):
        require(same(trials[i]["steps"][0]["menu"], trials[i+1]["steps"][0]["menu"]),
                "budget changed the original menu")
    pairs = [_pair(trials[i], trials[i+2]) for i in (0, 1)]
    return dict(turn=state["turn"], gold=state["gold"], view=state["view"], orders=orders,
                strategy=(row["frame"]["strategy"] or {}).get("strategy"), trials=summaries, pairs=pairs)


def search(raw, anchor, seat):
    d._fields(raw, "origin observations exception stop")
    rows, stop, exception = raw["observations"], raw["stop"], raw["exception"]
    require(same(raw["origin"], anchor) and type(rows) is list and len(rows) <= 80,
            "changed search origin or horizon")
    before = anchor
    frames = []
    for row in rows:
        frames.append(advance(before, row, seat))
        before = row["state"]
    selected = first_requests(frames)
    require(selected == [i for i, row in enumerate(rows) if row["trials"]],
            "incomplete or late first-request trials")
    unit = next((i for i, orders in enumerate(frames) if any(a["type"] == "buy" for a in orders)), None)
    if unit is not None:
        require(stop == "unit" and unit == len(rows)-1 and exception is None, "continued past first unit request")
    elif stop == "limit":
        require(len(rows) == 80 and exception is None, "unearned horizon stop")
    elif stop == "no_end":
        d._fields(exception, "stock expanded")
        require(any(menu[:1] != [d.END] for menu in exception.values()), "EndTurn was available")
    elif stop == "terminal":
        d._fields(exception, "history state terminated truncated")
        require(len(rows) < 80 and same([exception["terminated"], exception["truncated"]], [True, False]),
                "missing terminal")
        _passive(before, exception, seat, terminal=True)
    else:
        raise ValueError(f"unmatched search stopped at {stop}, preserve for diagnosis")
    return dict(stop=stop, waits=len(rows) + int(stop == "terminal"),
                frames=sum(r["frame"] is not None for r in rows),
                last_turn=before["turn"], last_gold=before["gold"],
                choices=[_trials(rows[i], frames[i], seat) for i in selected])


def extract(log):
    lines = [line for line in log.splitlines() if "av2_earned " in line]
    require(len(lines) == len(d.KEYS) and all(line.startswith(TAG) for line in lines), "earned markers")
    return "".join(line + "\n" for line in lines)


def _verify(text):
    original = gzip.decompress(HISTORICAL.read_bytes())
    require(sha256(original).hexdigest() == CHOICES and text == extract(text), "changed choice controls or excerpt")
    anchors = [decode(line[len(choice.TAG):]) for line in original.decode().splitlines()]
    cases, totals, closures = [], Counter(), Counter()
    for line, anchor, key in zip(text.splitlines(), anchors, d.KEYS, strict=True):
        row = decode(line[len(TAG):])
        d._fields(row, "seed seat branches")
        seed, seat = key
        require(same([row["seed"], row["seat"]], key), "wrong engineering case")
        for item, old in zip(row["branches"], anchor["branches"], strict=True):
            d._fields(item, "branch search audits")
            require(item["branch"] == old["branch"], "wrong opening branch")
            case = dict(seed=seed, seat=seat, branch=old["branch"])
            cases.append(case)
            if old["reason"] == "terrain":
                require(item["search"] is None and item["audits"] == [], "changed terrain exclusion")
                case["stop"] = "terrain"
                continue
            case.update(search(item["search"], old["trials"][0]["steps"][0]["before"], seat))
            originals = [t for t in old["trials"] if t["variant"].startswith("V")]
            case["closures"] = [closing(a, t, seat) for a, t in zip(item["audits"], originals, strict=True)]
            for check in case["closures"]:
                closures[check["closing"] or "automatic"] += 1
            totals["waits"] += case["waits"]
            totals["frames"] += case["frames"]
            totals["request_histories"] += bool(case["choices"])
            totals["first_unit_histories"] += case["stop"] == "unit"
            for decision in case["choices"]:
                for trial in decision["trials"]:
                    totals["turns"] += 1
                    totals["extra_plans"] += trial["plans"] - 1
                    totals["bindings"] += trial["bindings"]
                    totals["newborn_steps"] += len(trial["moves"])
                    for order in trial["purchases"]:
                        totals["refusals" if order["refused"] else order["order"]["type"]] += 1
    return dict(promotion="HOLD", scope="engineering", choices_sha256=CHOICES, totals=totals,
                closures=closures, cases=cases)


def verify(text):
    """Recompute all matches against the sealed 80-gold choices before exposing results."""
    try:
        return _verify(text)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed earned receipt ({exc})") from exc
