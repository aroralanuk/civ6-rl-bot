"""Reconcile the local Warrior experiment with the earlier one-offer histories.

The caller authenticates the signed run and its complete constructor ledger.
Only narrow starts and deployment evidence are consumed here. A fresh plan is
charged even when it proposes EndTurn. The experiment stops before that order.
"""
import hashlib
import re
from itertools import product

from . import boundary, deployment_effects as effects, interventions
from .causes import ROOT, compact, decode, require, same, uint
from .screen_receipts import _replay_action

OPENINGS = ROOT / "results/action_v2/opening-8304a91cc8b6/cases.txt"
COMMITMENT = "ca76308d81b83efd413ded7e3e1e8f1584967c323761f57bab03d568c5b3250c"
KEYS = tuple(product(interventions.SEEDS, (0, 1)))
END = {"type": "end_turn"}
FORECAST = dict(assigned=64, eligible=48, purchased=24, arrived=18,
                binding_attempted=12, replanned=18, decisions=42)


def anchors():
    data = OPENINGS.read_bytes()
    require(hashlib.sha256(data).hexdigest() == COMMITMENT, "opening evidence changed")
    return [decode(line.split(b" ", 2)[2]) for line in data.splitlines() if line.startswith(b"av2_narrow case ")]


def _fields(obj, names):
    require(type(obj) is dict and obj.keys() == set(names.split()), f"expected {names}")


def _hex(value, size):
    return type(value) is str and len(value) == size and re.fullmatch("[0-9a-f]+", value)


def _pos(value):
    return type(value) is list and len(value) == 2 and all(type(n) is int for n in value)


def _state(state, turn):
    _fields(state, "game log length view turn gold faith units")
    require(same(state["turn"], turn) and uint(state["length"])
            and all(_hex(state[k], 16) for k in ("game", "log")) and _hex(state["view"], 64)
            and all(type(state[k]) is float for k in ("gold", "faith")), "invalid deployment state")
    units = state["units"]
    require(type(units) is list, "absent public roster")
    for u in units:
        _fields(u, "id owner kind formation pos moves")
        require(uint(u["id"]) and same(u["owner"], turn["seat"]) and uint(u["formation"])
                and type(u["kind"]) is str and _pos(u["pos"]) and type(u["moves"]) is float,
                "invalid public unit")
    require([u["id"] for u in units] == sorted({u["id"] for u in units}), "duplicate or disordered unit")
    return {u["id"]: u for u in units}


def _step(before, action, after):
    turn = before["turn"]
    roster = _state(after, dict(turn, orders=turn["orders"] + 1))
    log = boundary.log_after(before["log"], [[turn["seat"], _replay_action(action)]])
    require(log == "fnv1a64:" + after["log"] and after["length"] == before["length"] + 1
            and before["game"] != after["game"] and before["view"] != after["view"]
            and same(after["faith"], before["faith"]), "disconnected selected order")
    return roster


def _menu(orders):
    require(type(orders) is list and 1 < len(orders) <= 512 and orders[0] == END
            and all(type(a) is dict and type(a.get("type")) is str for a in orders)
            and len({compact(a, sort=True) for a in orders}) == len(orders), "invalid ordered menu")


def _birth(paid, start, roster, w, expected):
    _fields(paid, "state menu")
    _menu(paid["menu"])
    current = paid["state"]
    units = _step(start, w["buy"], current)
    actor = expected["newborn"]
    require(actor not in roster and actor in units, "no fresh actor")
    unit = units.pop(actor)
    require(same(units, roster) and unit["kind"] == "warrior" and unit["formation"] == 0
            and same(unit["pos"], w["center"]) and unit["moves"] > 0
            and current["gold"] == start["gold"] - w["quote"] == expected["gold_after"],
            "unverified purchase")
    at = expected["deploy_index"]
    require(at < len(paid["menu"]) and same(paid["menu"][at], expected["deploy"]),
            "movement missing from current offers")
    # The independent one-offer control takes this exact move after buying.
    # Even a failed trial must start at its paid prefix. This comparison
    # never counts the reference move as an attempt in the trial.
    seat = current["turn"]["seat"]
    reference = boundary.log_after(current["log"], [[seat, _replay_action(expected["deploy"])]])
    require(reference == "fnv1a64:" + expected["log"], "buy differs from paid reference prefix")


def _arrival(paid, after, comparison, expected):
    start = paid["state"]
    units = _step(start, expected["deploy"], after)
    actor = expected["newborn"]
    prior = {u["id"]: u for u in start["units"]}
    require(actor in units and 0 <= units[actor]["moves"] < prior[actor]["moves"],
            "missing movement debit")
    prior[actor] = dict(prior[actor], pos=expected["arrival"], moves=units[actor]["moves"])
    require(same(units, prior) and after["gold"] == start["gold"]
            and after["game"] == comparison["after"] and after["log"] == expected["log"],
            "arrival differs from earlier deployment")


def _compare(trial, row, branch, failures):
    _fields(trial, "before stock restored inputs target buy quote cells")
    w = row["evidence"]["witness"]
    expected = w[branch]
    comparison = row["comparisons"][int(branch == "open")]
    before = trial["before"]
    roster = _state(before, dict(seat=row["seat"], turn=w["turn"], refused=[], produced=[],
                                 orders=w["orders"] + (branch == "blocked")))
    for name in (("leave", "other") if branch == "blocked" else ("leave",)):
        step = w[name]
        require(step["unit"] in roster and same(roster[step["unit"]]["pos"], step["to"]),
                "missing setup movement")
    require(comparison["branch"] == branch and before["game"] == comparison["before"]
            and same(before["gold"], w["gold"]) and same(trial["buy"], w["buy"])
            and same(trial["quote"], w["quote"]) and same(trial["target"], w["hills"][0])
            and same(trial["target"], expected["arrival"])
            and all(u["pos"] not in (w["center"], trial["target"]) for u in roster.values()),
            "purchase boundary differs from the opening")
    stock, restored, inputs = trial["stock"], trial["restored"], trial["inputs"]
    _menu(stock)
    _menu(restored)
    require(len(stock) == expected["buy_index"] == comparison["stock_len"]
            and same(restored, stock + [w["buy"]]) and type(inputs) is list and len(inputs) == 2
            and all(_hex(x, 64) for x in inputs) and inputs[0] != inputs[1], "invalid appended offer")

    # The same public Buy has a projection-local handle in every assignment.
    # Never infer the real handle from the projection or vice versa.
    proposed = dict(expected["deploy"], unit=1 << 20)
    live = expected["deploy"]
    purchase = move = None
    binding_results, retry_results = {}, {}
    observations = []
    require(type(trial["cells"]) is list, "expected ordered trials")
    for bits, cell in zip(effects.SETTINGS, trial["cells"], strict=True):
        _fields(cell, "bits proposed paid request retry attempts after binding_error retry_error")
        require(cell["bits"] == bits and same(cell["proposed"], proposed), "changed assignment or proposal")
        bought, bind, retry = (bit == "1" for bit in bits)
        expected_attempts = []
        current, request = before, None
        if bought:
            expected_attempts.append([len(stock), w["buy"]])
            if purchase is None:
                _birth(cell["paid"], before, roster, w, expected)
                purchase = cell["paid"]
                require(proposed not in purchase["menu"], "projected move collides with a live order")
            require(same(cell["paid"], purchase), "paid feedback changed across controls")
            current = purchase["state"]
            request = live if bind else proposed
        else:
            require(cell["paid"] is None, "payment without offer")
        error = cell["binding_error"]
        if error is not None:
            require(bought and bind and error in (
                "ambiguous_buy", "roster_changed", "city_changed", "unbound_unit", "missing_unit",
                "unit_changed", "wrong_unit_owner", "economy_or_relations_changed",
                "purchase did not bind a Warrior", "deployment prefix, seat, turn or city changed"),
                "unexpected binding failure")
            request = None
        require(binding_results.setdefault(bits[:2], error) == error, "binding differs before retry")
        require(same(cell["request"], request), "wrong initial movement choice")
        selected = bought and request in purchase["menu"]
        replacement = None
        replanned = retry and not selected
        failure = cell["retry_error"]
        if failure is not None:
            # The stock decision is unchanged, and the paid menu has a
            # unique live move. Neither can report a missing offer. The
            # planner's independent can_move check is absent from the log.
            require(replanned and bought
                    and failure == "expected one mobile Warrior at the center and the quoted debit",
                    "retry failure contradicts observed purchase or menu")
        elif replanned:
            replacement = live if bought else END
        if replanned:
            # Failed binding makes no submission. Fresh planning sees
            # identical inputs with either binding assignment.
            require(retry_results.setdefault(bought, failure) == failure, "inconsistent retry on the same input")
        if error is not None or failure is not None:
            failures.append(dict(seed=row["seed"], seat=row["seat"], branch=branch, bits=bits,
                                 binding=error, retry=failure))
        require(same(cell["retry"], replacement), "wrong fresh proposal or retry charge")
        arrived = selected or replacement == live
        if arrived:
            expected_attempts.append([expected["deploy_index"], live])
            if move is None:
                _arrival(purchase, cell["after"], comparison, expected)
                move = cell["after"]
            current = move
        require(same(cell["attempts"], expected_attempts) and same(current, cell["after"]),
                "changed selection, extra effect or submitted fallback")
        observations.append(dict(purchased=bought, binding_attempted=bought and bind, arrived=arrived,
                                 replanned=replanned, decisions=len(expected_attempts)))
    witness = dict(seed=row["seed"], seat=row["seat"], branch=branch, before=before["game"],
                   inputs=inputs, quote=w["quote"], projected=proposed["unit"], live=live["unit"],
                   stock=len(stock), deploy_index=expected["deploy_index"], target=trial["target"],
                   paid=purchase["state"]["game"], after=move["game"] if move else None)
    return observations, witness


def _stream(text):
    first = "test narrow::one_appended_offer_closes_the_scripted_gap ... "
    for line in text.splitlines():
        if line.startswith(first):
            line = line[len(first):]
        if "av2_deployment" in line or "av2_narrow " in line:
            yield line


def _read(text):
    lines = _stream(text)
    for (seed, seat), arm in product(KEYS, ("M", "one")):
        require(next(lines, None) == f"av2_narrow start {seed} seat={seat} arm={arm}", "wrong narrow reset")
    rows, witnesses, failures = [], [], []
    for key, anchor in zip(KEYS, anchors(), strict=True):
        line = next(lines, "")
        require(line.startswith("av2_deployment case "), "expected deployment case")
        raw = decode(line.removeprefix("av2_deployment case "))
        _fields(raw, "seed seat prefix branches")
        require(same(key, [raw["seed"], raw["seat"]]) and same(key, [anchor["seed"], anchor["seat"]]),
                "wrong engineering case")
        line = next(lines, "")
        require(line.startswith("av2_narrow case ") and same(decode(line.removeprefix("av2_narrow case ")), anchor),
                "historical control changed")
        prefix = raw["prefix"]
        eligible = anchor["evidence"]["result"] == "deployed"
        require(type(prefix) is list and len(prefix) == anchor["prefix_len"]
                and all(type(x) is list and len(x) == 2 and uint(x[0]) and type(x[1]) is dict
                        and type(x[1].get("type")) is str for x in prefix)
                and (not eligible or same(prefix, anchor["evidence"]["prefix"])), "opening changed")
        require(type(raw["branches"]) is list, "expected ordered branches")
        for branch, item in zip(("blocked", "open"), raw["branches"], strict=True):
            _fields(item, "branch setup trial")
            require(item["branch"] == branch, "wrong clearance control")
            trial = item["trial"]
            if eligible:
                w = anchor["evidence"]["witness"]
                setup = ([[w["setup_indices"][0], w["other"]], [w["blocked_clear_index"], w["leave"]]]
                         if branch == "blocked" else [[w["setup_indices"][1], w["leave"]]])
                require(same(item["setup"], setup), "wrong setup order or index")
                observations, witness = _compare(trial, anchor, branch, failures)
                witnesses.append(witness)
                state = [trial[name] for name in ("before", "stock", "target", "buy")]
            else:
                require(trial is None and item["setup"] == [] and anchor["evidence"]["result"] == "terrain",
                        "unexpected excluded case")
                observations = [dict.fromkeys(effects.MEASURES)] * 8
                state = anchor["evidence"]
            origin = hashlib.sha256(compact([*key, branch, prefix, item["setup"], state], sort=True)).hexdigest()
            for bits, obs in zip(effects.SETTINGS, observations, strict=True):
                rows.append(dict(seed=key[0], seat=key[1], branch=branch, bits=bits,
                                 origin=origin, eligible=eligible, reason=None if eligible else "terrain", **obs))
    require(next(lines, None) is None, "unexpected trailing record")
    return rows, witnesses, failures


def verify(text):
    """Validate all matched paths before reducing. No archive or simulator access."""
    require(type(text) is str, "expected a test transcript")
    rows, witnesses, failures = _read(text)
    result = effects.summarize(rows)
    totals = {k: sum(c[k] for c in result["cells"].values()) for k in FORECAST}
    return dict(result, totals=totals, forecast_met=totals == FORECAST and not failures,
                witnesses=witnesses, failures=failures,
                opening_sha256=COMMITMENT)
