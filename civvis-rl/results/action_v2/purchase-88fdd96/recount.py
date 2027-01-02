"""Independent offline recount of caller-authenticated purchase case lines.

Only the stop arm comes from disk. Reconcile the original proposal, indexed
attempts and immediate effects before assigning any payment to a plan.
"""

import gzip
import hashlib
import json
import math
from pathlib import Path


ACCORD = Path(__file__).resolve().parents[1] / "accord-7cca004" / "receipts.txt.gz"
SHA256 = "c5832f3fc843d027ce51293497fc7410dc1986627fc7b1e64c8c66e76a8920be"
CASES = [(100123, 0), (100123, 1), (100139, 0), (100139, 1)]
DECISIONS = [("blocked", 57), ("blocked", 58), ("open", 57)]
KEYS = [(b, t, m, v) for b, t in DECISIONS for m in (3, 7) for v in ("V0", "V1")]
END = {"type": "end_turn"}
SCOUT = {"type": "produce", "city": 5, "item": {"unit": "scout"}}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def same(left, right):
    # Python equality would accept false as seat 0 or true as index 1.
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def number(value):
    result = float(value)
    require(math.isfinite(result), "non-finite number")
    return result


def controls():
    data = ACCORD.read_bytes()
    require(hashlib.sha256(data).hexdigest() == SHA256, "Accord SHA-256 mismatch")
    line = gzip.decompress(data).split(b"\n", 1)[0]
    case = json.loads(line.removeprefix(b"av2_accord case "))
    require((case["seed"], case["seat"]) == CASES[0], "wrong control case")
    selected = {}
    for branch in case["branches"]:
        for decision in branch["decisions"]:
            for trial in decision["trials"]:
                key = branch["branch"], decision["turn"], trial["mask"], trial["variant"]
                if key in KEYS:
                    require(key not in selected, "duplicate control")
                    selected[key] = trial
    require(list(selected) == KEYS, "incomplete Accord controls")
    return selected


def cases(text):
    prefix = "av2_purchase case "
    lines = text.removesuffix("\n").split("\n")
    require(len(lines) == len(CASES), "expected four purchase cases")
    for i, line in enumerate(lines):
        require(line.startswith(prefix + "{") and line.endswith("}"), "bad case framing")
        case = json.loads(line[len(prefix):], object_pairs_hook=unique,
                          parse_float=number, parse_constant=number)
        require(set(case) == {"seed", "seat", "trials"} and
                same((case["seed"], case["seat"]), CASES[i]), "wrong case or order")
        trials = case["trials"]
        require(isinstance(trials, list) and len(trials) == (0 if i else len(KEYS)),
                "wrong number of trials")
        for key, trial in zip(KEYS, trials):
            fields = ("branch", "turn", "mask", "variant")
            require(set(trial) == {*fields, "scout", "full"} and
                    same([trial[f] for f in fields], key), "wrong trial or order")
            yield key, trial


def natural(n):
    return type(n) is int and n >= 0


# These dispositions are downstream of successful frame-local identity resolution.
BOUND = {"exact", "automatic_change", "roster_changed", "unbound_unit", "missing_unit",
         "unit_changed", "unbound_city", "missing_city", "city_changed", "economy_or_relations_changed"}


def check_movements(steps, report):
    """Rebuild movement memory in observed unit order, including link and point changes."""
    moves = []
    forgotten = 0
    for step in steps:
        if step["refused"] or step["action"] == END:
            continue
        after = {u["id"]: u for u in step["after"]["units"]}
        before = step["before"]
        for old in before["units"]:
            new = after.get(old["id"])
            if not new or new["kind"] != old["kind"] or old["owner"] != 0 or new["owner"] != 0:
                continue
            if all(old[k] == new[k] for k in ("pos", "moves", "linked_to")):
                continue
            moves.append({"turn": before["turn"], "unit": old["id"], "kind": old["kind"],
                          "from": old["pos"], "to": new["pos"], "remaining": new["moves"],
                          "previous_link": old["linked_to"], "linked_to": new["linked_to"]})
            if step["selection"]["plan"] < report["plans"] or not report["commits"]:
                forgotten += old["pos"] != new["pos"]
    require(same(report["movements"], moves) and same(report["forgotten_moves"], forgotten),
            "movement history or rollback mismatch")


def check_ledger(trial, control):
    """Join each indexed submission to its request, including synthetic ends."""
    report, steps = trial["report"], trial["steps"]
    ledger = report["ledger"]
    plans = report["plans"]
    require(natural(plans) and 1 <= plans <= (1 if control["variant"] == "V0" else 2),
            "plan budget exceeded")
    if control["variant"] == "V1" and ledger[-1]["status"] == "synthetic":
        require(plans == 2, "missing replan before synthetic close")
    counts = [0, 0]
    bound = 0
    requests = {}
    for i, row in enumerate(ledger):
        plan, offset = row["plan"], row["offset"]
        require(natural(plan) and natural(offset) and 1 <= plan <= plans and
                (not i or plan >= ledger[i - 1]["plan"]), "unordered plan")
        if row["status"] == "synthetic":
            require(i == len(ledger) - 1 and plan == plans and offset == i and
                    row["action"] == END, "invalid fallback")
        else:
            require(offset == counts[plan - 1], "unordered request")
            counts[plan - 1] += 1
        requests[plan, offset] = row

    original = control["report"]["ledger"][:control["report"]["original_requests"]]
    require(same([r["action"] for r in ledger[:counts[0]]], [r["action"] for r in original])
            and same(ledger[:4], original[:4]), "changed original proposal")
    require(ledger[-1]["plan"] == plans, "missing plan")
    selected = {}
    bindings = {}
    previous = (0, 0)
    for i, step in enumerate(steps):
        choice = step["selection"]
        key = choice["plan"], choice["offset"]
        require(all(map(natural, key)) and key >= previous and key in requests,
                "unmatched attempt")
        row = requests[key]
        status = row["status"]
        require(choice["synthetic"] is (status == "synthetic") and
                step["refused"] is (status == "refused") and
                status not in ("cancelled", "advanced", "prevented", "unoffered"),
                "attempt disagrees with disposition")
        # Projected IDs start afresh for each proposal. Resolve only unit
        # handles and only against an earlier verified birth in this plan.
        if key[0] != previous[0]:
            bindings.clear()
        requested, actual = row["action"], step["action"]
        actor = requested.get("unit")
        if natural(actor) and actor >= 1 << 20:
            require(actor in bindings, "unbound projected unit")
            requested = dict(requested, unit=bindings[actor])
        if choice["expansion"] is True:
            require(key[0] == 2 and requested["type"] == "move_to" and
                    actual["type"] == "move" and requested["unit"] == actual["unit"],
                    "invalid expansion")
        else:
            require(choice["expansion"] is False and key != previous, "repeated request")
            require(same(requested, actual), "wrong submitted action")
        if actual["type"] in ("buy", "found_city") and status in BOUND:
            bound += 1
        if actual["type"] == "buy" and status in BOUND:
            bindings[(1 << 20) + len(bindings)] = trial["payments"][i]["birth"]
        selected[key] = i
        previous = key

    for key, row in requests.items():
        if row["status"] in ("exact", "synthetic", "refused", "sighting", "arrival"):
            require(key in selected, "missing submission")
    statuses = [row["status"] for row in ledger]
    check_movements(steps, report)
    expected = dict(ai_clones=plans, bindings=bound, original_requests=counts[0], replan_requests=counts[1],
                    cancelled=statuses.count("cancelled") + statuses.count("advanced"),
                    prevented=statuses.count("prevented"), synthetic=statuses.count("synthetic"),
                    replan_decisions=sum(s["selection"]["plan"] == 2 and
                                         not s["selection"]["synthetic"] for s in steps))
    require(same({k: report[k] for k in expected}, expected), "report counters disagree")
    # The refused plan cannot commit. Only a completed, separate plan can.
    commits, rollbacks = report["commits"], report["rollbacks"]
    fresh = [r for r in ledger if r["plan"] == 2 and r["status"] != "synthetic"]
    complete = fresh and all(r["status"] in ("exact", "condition_false") for r in fresh)
    require(natural(commits) and natural(rollbacks) and commits + rollbacks == plans
            and rollbacks >= 1 and (not commits or (complete and not bindings)),
            "invalid rollback accounting")
    return selected


def check_state(step, previous, turn):
    before, after = step["before"], step["after"]
    require(previous is None or same(previous, before), "disconnected snapshots")
    require(same([before["turn"], before["current"]], [turn, 0]), "wrong decision")
    if step["refused"]:
        require(same(before, after), "refusal changed state")
    else:
        current = 1 if step["action"] == END else 0
        require(same([after["turn"], after["current"]], [turn, current]) and
                after["length"] == before["length"] + 1 and before["log"] != after["log"],
                "invalid posted order")


def check_queue(step, effect):
    action = step["action"]
    require(effect["kind"] == "produce" and effect["city"] == action["city"],
            "wrong production city")
    head = effect["before"] if step["refused"] else action["item"]
    require(same(effect["after"], head), "wrong posted queue")
    for state in (step["before"], step["after"]):
        require(same(state["cities"][str(action["city"])][0], 0), "foreign production")
    require(all(same(step["before"][k], step["after"][k]) for k in ("units", "gold", "faith")),
            "production changed units or balances")


def check_payment(step, payment):
    action, old, new = step["action"], step["before"], step["after"]
    plot = action["type"] == "buy_plot"
    city = action["city"]
    currency = "gold" if plot else action["currency"]
    require(natural(city) and same(payment["city"], city) and
            all(same(s["cities"][str(city)][0], 0) for s in (old, new)), "wrong buyer")
    require(currency in ("gold", "faith") and payment["currency"] == currency, "wrong currency")
    other = "faith" if currency == "gold" else "gold"
    price, debit, birth = payment["price"], payment["debit"], payment["birth"]
    paid = not step["refused"]
    require(type(debit) in (int, float) and debit == old[currency] - new[currency] and
            old[other] == new[other], "unreconciled debit")
    if paid:
        require(type(price) in (int, float) and 0 < price <= old[currency] and debit > 0
                and new[currency] == old[currency] - price, "unreconciled price")
    else:
        require(debit == 0 and birth is None, "refused purchase had an effect")
    pop, remaining = payment["population"]
    require(natural(pop) and natural(remaining) and
            (pop == remaining or (paid and action.get("unit") == "settler" and pop == remaining + 1)),
            "wrong purchase population")
    if plot:
        tile = payment["plot"]
        require(birth is None and same(old["units"], new["units"]), "plot created a unit")
        if paid:
            require(action["cost"] == price and same(tile, dict(
                owner_city=[None, city], owned_tiles=[False, True])), "wrong plot acquisition")
        else:
            require(all(len(tile[k]) == 2 and same(*tile[k]) for k in ("owner_city", "owned_tiles")),
                    "refused plot changed ownership")
    elif action["type"] in ("buy_building", "buy_district"):
        # The excerpt has no buildings or districts. Acquisition is checked in the writer.
        require(payment["plot"] is None and birth is None and pop == remaining,
                "unrelated acquisition on city purchase")
    else:
        require(payment["plot"] is None, "unit purchase has plot proof")
        if paid:
            existing = {u["id"] for u in old["units"]}
            added = [u for u in new["units"] if u["id"] not in existing]
            require(natural(birth) and len(existing) == len(old["units"]) and len(added) == 1
                    and same([u for u in new["units"] if u["id"] != birth], old["units"]),
                    "expected one newborn")
            unit = added[0]
            require(same([unit[k] for k in ("id", "owner", "kind", "formation")],
                         [birth, 0, action["unit"], action["formation"]]), "wrong newborn")


def check_steps(trial, turn):
    steps, proofs, payments = trial["steps"], trial["proofs"], trial["payments"]
    attempts = trial["report"]["attempts"]
    require(len(steps) == len(proofs) == len(payments) == len(attempts),
            "unaligned attempt evidence")
    refused = []
    produced = set()
    previous = None
    for i, step in enumerate(steps):
        action, choice, menu = step["action"], step["selection"], step["menu"]
        proof, payment = proofs[i], payments[i]
        require(same(attempts[i], {k: step[k] for k in ("action", "refused", "selection")}),
                "attempt transcript mismatch")
        index = choice["index"]
        require(natural(index) and natural(choice["prefix_len"]) and
                index < len(menu) == choice["prefix_len"] and
                menu[0] == END and same(menu[index], action), "incorrect menu index")
        # After the dedication and rejected deal these controls have no
        # remaining optional groups. A failed action must stay masked.
        if i >= 4:
            require(proof["eligible"] == [] and same(proof["base"], len(menu)),
                    "wrong refreshed menu proof")
        require(all(a not in menu for a in refused), "refused action reoffered")
        require(not any(a["type"] == "produce" and a["city"] in produced for a in menu),
                "stale production menu")
        error = proof["error"]
        require((error is None or isinstance(error, str) and error) and
                step["refused"] is (error is not None), "refusal proof mismatch")
        check_state(step, previous, turn)
        if step["refused"]:
            refused.append(action)
        if action["type"] == "produce":
            check_queue(step, proof["effect"])
            if not step["refused"]:
                produced.add(action["city"])
        elif i >= 4:
            require(proof["effect"] is None, "unrelated action proof")
        if action["type"] in ("buy", "buy_plot", "buy_building", "buy_district"):
            check_payment(step, payment)
        else:
            require(payment is None and not action["type"].startswith("buy"),
                    "unmatched purchase or payment")
        previous = step["after"]
    automatic = trial["automatic"]
    require(isinstance(automatic, list) and len(automatic) <= 1, "invalid automatic orders")
    if automatic:
        end = automatic[0]
        require(end["action"] == END and end["refused"] is False, "invalid automatic close")
        check_state(end, previous, turn)
    else:
        require(steps[-1]["action"] == END and not steps[-1]["refused"], "missing close")
    return len(refused)


def measure(key, arm, trial, control):
    branch, turn, mask, variant = key
    report, steps = trial["report"], trial["steps"]
    require(same([trial["phase"], trial["variant"], trial["mask"], report["turn"]],
                 ["expanded", variant, mask, turn]), "wrong trial assignment")
    # All twelve authenticated controls refuse peace at offset three.
    for field in ("steps", "proofs", "payments"):
        require(same(trial[field][:4], control[field][:4]), "different refusal prefix")
    peace = steps[3]
    require(peace["action"]["type"] == "propose_deal" and peace["action"]["peace"] is True
            and peace["refused"] is True and same(steps[4]["menu"], control["steps"][4]["menu"]),
            "missing refusal or different masked menu")
    refusals = check_steps(trial, turn)
    selected = check_ledger(trial, control)
    ledger = report["ledger"]
    target = ledger[5]["action"]
    require(ledger[4]["action"] == SCOUT and target["type"] in ("buy", "buy_plot"),
            "unexpected proposal")
    require(ledger[4]["status"] != "unoffered" or SCOUT not in steps[4]["menu"],
            "Scout marked absent on an available menu")
    limit = {"stop": 4, "scout": 5, "full": 6}[arm]
    require(all(r["status"] in ("cancelled", "advanced")
                for r in ledger[limit:report["original_requests"]]), "continued past arm limit")
    scout = selected.get((1, 4))
    purchase = selected.get((1, 5))
    require(scout is None or scout == 4, "out-of-order Scout")
    queued = scout is not None and not steps[scout]["refused"]
    offered = None
    if scout is not None:
        require(trial["proofs"][scout]["effect"]["before"] is None,
                "released Scout requires an empty queue")
    if queued:
        if len(steps) > scout + 1:
            matches = sum(same(a, target) for a in steps[scout + 1]["menu"])
            require(matches <= 1, "duplicate purchase offer")
            offered = bool(matches)
    if ledger[5]["status"] == "unoffered":
        require(offered is False, "purchase absence not supported by the refreshed menu")
    submitted = purchase is not None
    if submitted:
        require(arm == "full" and offered and ledger[4]["status"] == "exact" and purchase == 5,
                "purchase without immediate verified Scout and exact offer")
    paid = trial["payments"][purchase] if submitted and not steps[purchase]["refused"] else None
    later = sum(s["selection"]["plan"] > 1 and not s["refused"] and p is not None
                for s, p in zip(steps, trial["payments"]))
    return dict(seed=100123, seat=0, branch=branch, turn=turn, mask=mask, variant=variant,
                arm=arm, attempts=len(steps), plans=report["plans"], refusals=refusals,
                commits=report["commits"], rollbacks=report["rollbacks"], scout_queued=queued,
                offered=offered, submitted=submitted, debit=paid["debit"] if paid else 0,
                birth=paid["birth"] if paid else None, plot=bool(paid and paid["plot"]),
                later_paid=later)


def recount(text: str) -> list[dict]:
    """Return stop, scout, full for each assignment, or reject inconsistent evidence."""
    baseline = controls()
    rows = []
    context = "purchase cases"
    try:
        for key, pair in cases(text):
            stop = baseline[key]
            for arm in ("stop", "scout", "full"):
                context = f"{key} {arm}"
                trial = stop if arm == "stop" else pair[arm]
                rows.append(measure(key, arm, trial, stop))
            scout, full = pair["scout"], pair["full"]
            context = f"{key} paired comparison"
            if any(t["steps"][4]["selection"]["plan"] == 1 and
                   t["steps"][4]["action"] == SCOUT for t in (scout, full)):
                require(same(scout["steps"][4], full["steps"][4]) and
                        same(scout["proofs"][4], full["proofs"][4]) and
                        same(scout["report"]["ledger"][4], full["report"]["ledger"][4]),
                        "different Scout attempts")
                for field in ("before", "menu"):
                    require(same([s[field] for s in scout["steps"][5:6]],
                                 [s[field] for s in full["steps"][5:6]]),
                            "different refreshed decisions")
            context = "purchase cases"
    except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(f"{context} ({exc})") from exc
    return rows
