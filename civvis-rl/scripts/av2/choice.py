"""Verify one-turn teacher choices on the six public deployment histories.

The caller authenticates the signed transcript. Only the four choice records
belong in verify(). The scripted controls are independently pinned here.
"""
from collections import Counter
import hashlib
from itertools import product

from . import boundary, choice_effects as effects, choice_turn, deployment as d
from .causes import ROOT, decode, require, same, uint
from .screen_receipts import _replay_action

PARENT = ROOT / "results/action_v2/deployment-268b9ce/receipts.txt"
COMMITMENT = "9e723d9cb481b1f68350b1730a20e9278a07e59ea29df9716ba99ff429043c71"
BANKS = (80, 129, 130, 179, 180, 204, 205, 279, 280, 379, 380, 404, 405, 454, 455, 800)
TAG = "av2_choice case "


def extract(log):
    lines = [line for line in log.splitlines() if "av2_choice" in line]
    require(len(lines) == len(d.KEYS) and all(line.startswith(TAG) for line in lines), "choice markers")
    return "".join(line + "\n" for line in lines)


def _controls():
    data = PARENT.read_bytes()
    require(hashlib.sha256(data).hexdigest() == COMMITMENT, "deployment evidence changed")
    require(d.verify(data.decode())["forecast_met"], "incomplete control grid")
    return [decode(line.split(b" ", 2)[2]) for line in data.splitlines()
            if line.startswith(b"av2_deployment case ")]


def _project(state, clock):
    """Retain the original turn state only for the historical comparison."""
    units = []
    for u in state["units"]:
        d._fields(u, "id owner kind formation pos moves linked_to")
        require(u["linked_to"] is None, "unexpected link in single-unit opening")
        units.append({k: v for k, v in u.items() if k != "linked_to"})
    value = {k: state[k] for k in ("game", "log", "length", "view", "gold", "faith")}
    return dict(value, units=units, turn=clock)


def _check_state(state, seat, turn, city, closed):
    d._fields(state, "game log length view gold faith units turn current cities")
    require(same(state["cities"], {str(city): [seat, None]})
            and same((state["turn"], state["current"]),
                     (turn+seat, 1-seat) if closed else (turn, seat)), "wrong city or turn boundary")
    # Keep the teacher's own roster even on an immediate EndTurn observation.
    placeholder = dict(turn=state["turn"], seat=seat)
    d._state(_project(state, placeholder), placeholder)
    return {u["id"]: u for u in state["units"]}


def _transition(step, before, w, seat, turn, actor, final):
    require(same(step["before"], before) and type(step["refused"]) is bool, "detached step")
    a, after = step["action"], step["after"]
    require((a == d.END) == final and not (final and step["refused"]), "incomplete teacher turn")
    roster = _check_state(after, seat, turn, w["buy"]["city"], final)
    if step["refused"]:
        require(same(before, after), "refusal mutated state")
        return after
    log = boundary.log_after(before["log"], [[seat, _replay_action(a)]])
    require(log == "fnv1a64:" + after["log"] and after["length"] == before["length"] + 1,
            "broken teacher log")
    previous = {u["id"]: u for u in before["units"]}
    if same(a, w["buy"]):
        birth = roster.get(actor)
        require(roster.keys() - previous.keys() == {actor} and all(same(roster.get(k), u) for k, u in previous.items())
                and birth["pos"] == w["center"] and birth["kind"] == "warrior"
                and birth["formation"] == 0 and birth["moves"] > 0
                and same(after["gold"], before["gold"] - w["quote"]) and after["gold"] >= 0
                and same(after["faith"], before["faith"]), "missing quoted payment or birth")
    if a["type"] in ("move", "move_to"):
        uid = a["unit"]
        require(uid in previous and uid in roster and previous[uid]["kind"] == roster[uid]["kind"]
                and (a["type"] == "move_to" or previous[uid]["pos"] != roster[uid]["pos"] == a["to"]),
                "movement without its actor or arrival")
    return after


def _check_frame(frame, gold):
    d._fields(frame, "gold view requests overflow strategy")
    require(same(frame["gold"], float(gold)) and d._hex(frame["view"], 64)
            and type(frame["overflow"]) is bool and type(frame["requests"]) is list
            and len(frame["requests"]) <= 256 and (not frame["overflow"] or len(frame["requests"]) == 256),
            "invalid observed planner frame")
    strategy = frame["strategy"]
    if strategy is not None:
        d._fields(strategy, "strategy victory_target rush target_player target_city threatened_city "
                            "desired_cities assessed_turn peace_offers peace_routed peace_asks_city forces war")
        require(type(strategy["strategy"]) is str and type(strategy["rush"]) is bool
                and uint(strategy["assessed_turn"]) and uint(strategy["desired_cities"])
                and all(strategy[k] is None or uint(strategy[k])
                        for k in ("threatened_city", "target_player", "target_city"))
                and all(strategy[k] is None or type(strategy[k]) is str for k in ("war", "victory_target"))
                and all(type(strategy[k]) is list and all(uint(i) for i in strategy[k])
                        for k in ("peace_offers", "peace_routed", "peace_asks_city"))
                and type(strategy["forces"]) is list, "invalid planner assessment")
        for force in strategy["forces"]:
            d._fields(force, "domain posture units objective readiness strength_ratio")
    for r in frame["requests"]:
        d._fields(r, "target action")
        require((r["target"] is None or uint(r["target"])) and type(r["action"]["type"]) is str,
                "invalid conditional order")
    return [r["action"] for r in frame["requests"]]


def _first(report):
    return [r["action"] for r in report["ledger"] if r["plan"] == 1 and r["status"] != "synthetic"]


def _run(raw, phase, variant, w, anchor, expected):
    d._fields(raw, "phase variant report steps automatic" + (" observed" if variant == "V0" else ""))
    require((raw["phase"], raw["variant"]) == (phase, variant), "wrong planner or phase")
    steps, extra, report = raw["steps"], raw["automatic"], raw["report"]
    paid = anchor["cells"][4]["paid"]
    start, menu = ((paid["state"], paid["menu"]) if phase == "paid" else
                   (anchor["before"], anchor["stock" if phase == "stock" else "restored"]))
    seat, turn = start["turn"]["seat"], start["turn"]["turn"]
    choice_turn.validate(report, steps, seat=seat, turn=turn, variant=variant)
    before = steps[0]["before"]
    _check_state(before, seat, turn, w["buy"]["city"], False)
    require(same(start, _project(before, start["turn"])) and same(menu, steps[0]["menu"]),
            "unmatched decision or offer")
    require(type(extra) is list and len(extra) <= 1, "invalid automatic tail")
    if extra:
        d._fields(extra[0], "before after action refused")
        require(extra[0]["action"] == d.END, "unexpected automatic order")
    for i, step in enumerate(steps + extra):
        if i < len(steps):
            d._menu(step["menu"])
            if phase == "stock":
                require(w["buy"] not in step["menu"], "restored offer in stock")
        before = _transition(step, before, w, seat, turn, expected["newborn"], i + 1 == len(steps) + len(extra))
    if variant == "V0":
        frame = raw["observed"]
        require(frame["view"] == start["view"] and same(_check_frame(frame, start["gold"]), _first(report))
                and int(frame["overflow"]) == report["overflows"], "wrong initial observation or plan")


def _branch(item, control, w, totals, banks):
    active = {}
    anchor, name = control["trial"], item["branch"]
    for raw, (phase, variant) in zip(item["trials"], product(effects.PHASES, effects.VARIANTS), strict=True):
        _run(raw, phase, variant, w, anchor, w[name])
        active[phase, variant] = raw
        totals["indexed"] += len(raw["steps"])
        totals["automatic"] += len(raw["automatic"])
        totals["plans"] += raw["report"]["plans"]
        totals["refusals"] += sum(s["refused"] for s in raw["steps"])
    for phase in effects.PHASES:
        for mode in ("R", "V"):
            original = _first(active[phase, mode+"0"]["report"])
            for extra in ("1", "2"):
                require(same(original, _first(active[phase, mode+extra]["report"])),
                        "budget changed the original proposal")
    observed = active["stock", "V0"]["observed"]
    require(same(observed, active["one", "V0"]["observed"]), "extra offer changed observed frame")
    for v in effects.VARIANTS:
        def path(p):
            x = active[p, v]
            return [[s["action"], s["refused"], s["after"]] for s in x["steps"] + x["automatic"]]
        totals["paired_equal_orders"] += same(path("stock"), path("one"))
    require(type(item["balances"]) is list and same(item["balances"][0], observed), "missing initial frame")
    views = set()
    for bank, frame, acc in zip(BANKS, item["balances"], banks, strict=True):
        actions = _check_frame(frame, bank)
        require(frame["view"] not in views, "duplicate treasury observation")
        views.add(frame["view"])
        buys = [a for a in actions if a["type"] in effects.PURCHASES]
        acc["frames"] += 1
        acc["strategies"][(frame["strategy"] or {}).get("strategy", "unknown")] += 1
        acc["purchasing"] += bool(buys)
        acc["warrior"] += w["buy"] in buys
        for a in buys:
            acc["requests"][a.get("unit", a.get("building", a.get("district", a["type"])))] += 1
    return [{k: raw[k] for k in ("phase", "variant", "steps", "report")} for raw in active.values()]


def _verify(text):
    require(type(text) is str and text == extract(text), "unexpected material in choice excerpt")
    cases = [decode(line[len(TAG):]) for line in text.splitlines()]
    totals = dict.fromkeys(("indexed", "automatic", "plans", "refusals", "paired_equal_orders"), 0)
    banks = [dict(gold=g, frames=0, purchasing=0, warrior=0, requests=Counter(), strategies=Counter())
             for g in BANKS]
    rows = []
    for key, raw, prior, source in zip(d.KEYS, cases, _controls(), d.anchors(), strict=True):
        d._fields(raw, "seed seat branches")
        require(same(key, (raw["seed"], raw["seat"])) and type(raw["branches"]) is list, "wrong case")
        for item, control in zip(raw["branches"], prior["branches"], strict=True):
            d._fields(item, "branch trials balances reason")
            name = control["branch"]
            require(name == item["branch"] and type(item["trials"]) is list, "wrong setup")
            w = source["evidence"].get("witness")
            if control["trial"] is None:
                require(same(item, dict(branch=name, trials=[], balances=[], reason="terrain")), "terrain changed")
                buy = target = actor = None
                trials = []
            else:
                require(item["reason"] is None, "lost eligible setup")
                buy, target, actor = w["buy"], w["hills"][0], w[name]["newborn"]
                trials = _branch(item, control, w, totals, banks)
            rows.append(dict(seed=key[0], seat=key[1], branch=name, reason=item["reason"],
                             buy=buy, target=target, newborn=actor, trials=trials))
    result = effects.summarize(rows)
    totals["forecast_met"] = not any(result["cells"]["one"][v]["buy_submitted"] for v in ("V0", "V1", "V2"))
    return dict(result, audit=totals, treasury=banks, controls_sha256=COMMITMENT)


def verify(text):
    """Fail closed on detached observations before exposing comparisons."""
    try:
        return _verify(text)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed choice receipt ({exc})") from exc
