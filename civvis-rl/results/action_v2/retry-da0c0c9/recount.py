"""Recount six caller-authenticated retry lines against the published V1 forks.

Steps, attempts, proofs and payments share the indexed attempt order.
A single work receipt belongs exclusively to the rechecked improvement.
Only the request at plan 2 offset 1 can earn credit. The synthetic or automatic
EndTurn provides the boundary after its immediate feedback.
"""

import gzip
import hashlib
import json
import math
from pathlib import Path


RESULTS = Path(__file__).resolve().parents[1]
# Pinned receipts.txt.gz entries in the two tracked inventory.sha256 files.
ACCORD = "c5832f3fc843d027ce51293497fc7410dc1986627fc7b1e64c8c66e76a8920be"
PURCHASE = "c2c81c9a47d710d255f064032b0b32eee553c3dbd8a28b6989e7d1e1bd3fdebb"
KEYS = [(b, t, m) for b, t in (("blocked", 57), ("blocked", 58), ("open", 57)) for m in (3, 7)]
END = {"type": "end_turn"}
PEACE = dict(type="propose_deal", player=1, peace=True, give_gold=0.0, request_gold=0.0,
             open_borders=False, friendship=False, alliance=None)
# On a Buy, bind() precedes the roster, identity and economy checks. A
# sighting or failure to apply the projection can precede even the binding.
BOUND = {"exact", "automatic_change", "roster_changed", "unbound_unit", "missing_unit",
         "unit_changed", "unbound_city", "missing_city", "city_changed", "economy_or_relations_changed"}
POSTED = BOUND | {"sighting", "projection_changed", "boundary_changed", "ambiguous_buy",
                  "partial", "no_effect"}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def same(actual, expected):
    # JSON integer IDs, floating observations and flags must stay distinct.
    return json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(
        expected, sort_keys=True, allow_nan=False)


def fields(record, **expected):
    return same({k: record[k] for k in expected}, expected)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON key")
    return result


def finite(token):
    value = float(token)
    require(math.isfinite(value), "non-finite number")
    return value


def prior(folder, digest):
    data = (RESULTS / folder / "receipts.txt.gz").read_bytes()
    require(hashlib.sha256(data).hexdigest() == digest, f"{folder} SHA-256 mismatch")
    # Only the first case (100123, seat 0) supplies these decisions.
    first = gzip.decompress(data).split(b"\n", 1)[0]
    prefix = f"av2_{folder.split('-')[0]} case ".encode()
    require(first.startswith(prefix), "wrong historical stream")
    case = json.loads(first[len(prefix):])
    require(fields(case, seed=100123, seat=0), "wrong historical opening")
    return case


def controls():
    accord = prior("accord-7cca004", ACCORD)
    purchase = prior("purchase-88fdd96", PURCHASE)
    stops = {(b["branch"], d["turn"], t["mask"]): t for b in accord["branches"]
             for d in b["decisions"] for t in d["trials"] if t["variant"] == "V1"}
    pairs = {(p["branch"], p["turn"], p["mask"]): p for p in purchase["trials"]
             if p["variant"] == "V1"}
    require(list(pairs) == KEYS, "missing historical assignments")
    return {key: {"stop": stops[key], "scout": pair["scout"], "full": pair["full"]}
            for key, pair in pairs.items()}


def check_prefix(trial, control, cut):
    """Match through the refusal and any released first-plan orders."""
    steps = trial["steps"]
    for k in ("steps", "proofs", "payments"):
        require(same(trial[k][:cut], control[k][:cut]), f"changed {k} prefix")
    require(same(trial["report"]["attempts"][:cut], control["report"]["attempts"][:cut]), "changed indexed prefix")
    boundary = control["steps"][cut]
    require(boundary["selection"]["synthetic"] and
            fields(steps[cut], before=boundary["before"], menu=boundary["menu"]),
            "different replan state or offer")

    peace = steps[3]
    proof = trial["proofs"][3]
    effect = proof["effect"]
    require(fields(peace, action=PEACE, refused=True, after=peace["before"])
            and fields(peace["selection"], plan=1, offset=3, synthetic=False)
            and same(peace["menu"][peace["selection"]["index"]], PEACE)
            and proof["error"] and fields(effect, kind="propose_deal", added=None, after=effect["before"])
            and fields(effect["after"], at_war=True, peace_until=None, pending_ids=[]),
            "missing indexed refusal with continuing war")
    require(all(PEACE not in s["menu"] and s["action"] != PEACE for s in steps[4:]),
            "peace reoffered or resubmitted")


def check_ledger(report, old, submitted, automatic):
    """The only discretionary disposition is the original P2/1 request."""
    original = old["ledger"]
    target = old["original_requests"] + 1
    ledger = report["ledger"]
    require(len(ledger) == len(original) - int(automatic), "changed proposal length")
    status = ledger[target]["status"]
    require(fields(ledger[target - 1], plan=2, offset=0, action=PEACE, status="prevented")
            and fields(ledger[3], plan=1, offset=3, action=PEACE, status="refused"),
            "unmatched peace repeat")
    for i, entry in enumerate(ledger):
        disposition = original[i]["status"]
        if i == target:
            disposition = status
        elif automatic and i > target:
            disposition = "advanced"
        require(fields(entry, **dict(original[i], status=disposition)), "changed proposal or extra work")
    action = original[target]["action"]
    allowed = POSTED | {"refused"} if submitted else {"cancelled"}
    require(status in allowed, "attempt disagrees with disposition")
    require(status != "ambiguous_buy" or action["type"] == "buy", "ambiguity without purchase")
    require(status not in ("partial", "no_effect") or action["type"] == "move",
            "unexpected incomplete order")
    return action, status


def indexed(trial, i, action, offset, refused):
    step = trial["steps"][i]
    choice, menu, proof = step["selection"], step["menu"], trial["proofs"][i]
    index = choice["index"]
    require(type(index) is int and 0 <= index < len(menu) and menu[0] == END
            and same(menu[index], action) and menu.count(action) == 1
            and fields(choice, plan=2, offset=offset, expansion=False,
                       synthetic=action == END, prefix_len=len(menu)), "wrong exposed selection")
    require(fields(step, action=action, refused=refused)
            and fields(trial["report"]["attempts"][i], action=action, selection=choice, refused=refused),
            "indexed transcript mismatch")
    error = proof["error"]
    require(fields(proof, base=len(menu), eligible=[]) and
            (isinstance(error, str) and error if refused else error is None), "incorrect offer proof")
    return index


def feedback(step, previous, turn):
    old, new = step["before"], step["after"]
    require(same(old, previous) and fields(old, turn=turn, current=0), "disconnected feedback")
    if step["refused"]:
        require(same(new, old), "refusal changed the board")
        return
    kind = step["action"]["type"]
    require(fields(new, turn=turn, current=int(kind == "end_turn"), length=old["length"] + 1,
                   cities=old["cities"], faith=old["faith"]) and new["log"] != old["log"]
            and all(isinstance(new[k], str) and new[k] for k in ("view", "log", "game")),
            "wrong posted order or seat-turn")
    if kind not in ("buy", "buy_plot"):
        require(same(old["gold"], new["gold"]), "unrelated debit")
    if kind in ("produce", "buy_plot", "end_turn"):
        require(same(old["units"], new["units"]), "unexpected roster change")


def check_payment(step, payment, row):
    action, old, new = step["action"], step["before"], step["after"]
    city, plot = action["city"], action["type"] == "buy_plot"
    price, debit = payment["price"], payment["debit"]
    pop, remaining = payment["population"]
    require(fields(payment, city=city, currency=action.get("currency", "gold"))
            and payment["currency"] == "gold" and old["cities"][str(city)][0] == 0
            and type(pop) is int and pop > 0 and same(pop, remaining), "wrong buyer or population")
    require(type(new["gold"]) in (float, int) and type(debit) in (float, int)
            and debit == old["gold"] - new["gold"], "debit disagrees with balances")
    paid = not step["refused"]
    if paid:
        require(type(price) in (float, int) and 0 < price <= old["gold"]
                and new["gold"] == old["gold"] - price and debit > 0, "unreconciled price")
        row["debit"] = debit
    else:
        require(debit == 0 and payment["birth"] is None, "refused payment")
    if plot:
        require(payment["birth"] is None and fields(payment["plot"],
                owner_city=[None, city if paid else None], owned_tiles=[False, paid]),
                "missing ownership change or spurious birth")
        if paid:
            require(price == action["cost"], "wrong plot price")
            row["plot"] = action["pos"]
        return
    require(payment["plot"] is None, "plot proof on unit purchase")
    if paid:
        prior_ids = {u["id"] for u in old["units"]}
        born, = [u for u in new["units"] if u["id"] not in prior_ids]
        uid = born["id"]
        require(type(uid) is int and uid >= 0 and same(uid, payment["birth"])
                and same([u for u in new["units"] if u["id"] != uid], old["units"])
                and fields(born, owner=0, kind=action["unit"], formation=action["formation"], linked_to=None)
                and len(born["pos"]) == 2 and all(type(n) is int for n in born["pos"])
                and type(born["moves"]) in (float, int) and born["moves"] > 0, "wrong newborn")
        row["birth"] = uid


def check_builder(step, work, purchase, row):
    """A Farm can use the last charge. A direct move must use the paid actor."""
    old, new = step["before"]["units"], step["after"]["units"]
    action = step["action"]
    actor, = [u for u in old if u["id"] == action["unit"]]
    uid, pos = actor["id"], actor["pos"]
    require(fields(actor, kind="builder", owner=0, linked_to=None) and actor["moves"] > 0,
            "wrong Builder")
    if action["type"] == "improve":
        start, finish = work["before"], work["after"]
        count = start["charges"]
        require(fields(work, unit=uid, pos=pos) and type(work["owner_city"]) is int
                and step["before"]["cities"][str(work["owner_city"])][0] == 0
                and type(count) is int and count > 0 and start["improvement"] is None,
                "wrong tile or Builder charge")
        if step["refused"]:
            require(fields(finish, improvement=None, charges=count), "refused work changed tile or charge")
            return
        require(fields(finish, improvement=action["improvement"], charges=count - 1 if count > 1 else None),
                "incorrect improvement or charge")
        if count == 1:
            require(same(new, [u for u in old if u["id"] != uid]), "last charge did not remove Builder")
        else:
            require(same(new, [dict(u, moves=0.0) if u["id"] == uid else u for u in old]),
                    "unexpected Builder state after work")
        row["farm"] = pos
        return

    require(same(purchase["birth"], uid) and purchase["debit"] > 0, "move by unpaid actor")
    if step["refused"] or row["status"] == "no_effect":
        require(same(new, old), "unchanged feedback with changed units")
        return
    moved, = [u for u in new if u["id"] == uid]
    points = moved["moves"]
    require(type(points) in (int, float) and 0 <= points <= actor["moves"]
            and same(new, [dict(u, pos=moved["pos"], moves=points) if u["id"] == uid else u for u in old]),
            "actor substitution or unrelated movement")
    if row["status"] == "partial":
        require(same(pos, moved["pos"]), "unexpected destination for incomplete move")
    else:
        require(pos != moved["pos"] and same(moved["pos"], action["to"])
                and points < actor["moves"], "missing paid step")
        row.update(moved=uid, destination=moved["pos"])


def effects(trial, i, row):
    step, proof = trial["steps"][i], trial["proofs"][i]
    payment, work = trial["payments"][i], trial["work"]
    action = row["action"]
    kind = action["type"]
    require((payment is not None) == (kind in ("buy", "buy_plot"))
            and (work is not None) == (kind == "improve")
            and (proof["effect"] is not None) == (kind == "produce"), "unrelated effect")
    if kind == "produce":
        posted = None if step["refused"] else action["item"]
        require(fields(proof["effect"], kind=kind, city=action["city"], before=None, after=posted)
                and step["before"]["cities"][str(action["city"])][0] == 0, "wrong Scout queue")
        row["scout_queued"] = posted is not None
    elif payment is not None:
        check_payment(step, payment, row)
    else:
        check_builder(step, work, trial["payments"][i - 1], row)


def check_close(trial, previous, turn, automatic):
    if automatic:
        close, = trial["automatic"]
        require(fields(close, action=END, refused=False), "unexpected automatic order")
    else:
        close = trial["steps"][-1]
        indexed(trial, -1, END, len(trial["report"]["ledger"]) - 1, False)
        require(trial["proofs"][-1]["effect"] is None and trial["payments"][-1] is None, "effect on synthetic close")
        for step in trial["steps"][3:-1]:
            action = step["action"]
            if step["refused"]:
                require(action not in close["menu"], "refused order reoffered")
            elif action["type"] == "produce":
                require(not any(a["type"] == "produce" and a["city"] == action["city"]
                                for a in close["menu"]), "stale production offer")
    feedback(close, previous, turn)


def check_report(report, old, step, status, automatic):
    # Both plans roll back. Spending movement points in place is recorded,
    # but only a displaced actor contributes to forgotten_moves.
    movements = []
    unchanged = True
    if step:
        before, after = step["before"], step["after"]
        unchanged = before["view"] == after["view"]
        require(unchanged == (status in ("refused", "no_effect")), "inconsistent public feedback")
        units = {u["id"]: u for u in after["units"]}
        for u in before["units"]:
            v = units.get(u["id"])
            if v and any(v[k] != u[k] for k in ("pos", "moves", "linked_to")):
                movements.append({"turn": before["turn"], "unit": u["id"], "kind": u["kind"],
                                  "from": u["pos"], "to": v["pos"], "remaining": v["moves"],
                                  "previous_link": u["linked_to"], "linked_to": v["linked_to"]})
    expected = {k: v for k, v in old.items() if k not in ("attempts", "ledger")}
    expected.update(plans=2, commits=0, rollbacks=2, prevented=1,
                    replan_decisions=int(step is not None), recovered=int(status == "exact"),
                    unusable=int(step is None), unchanged=int(unchanged and not automatic),
                    synthetic=int(not automatic), partial=int(status == "partial"),
                    cancelled=sum(e["status"] in ("cancelled", "advanced") for e in report["ledger"]),
                    ambiguous=int(status == "ambiguous_buy"), movements=movements,
                    forgotten_moves=sum(m["from"] != m["to"] for m in movements))
    if step and step["action"]["type"] == "buy" and status in BOUND:
        expected["bindings"] += 1
    require(fields(report, **expected), "inconsistent counters, movement or rollback")


def measure(key, arm, trial, control):
    branch, turn, mask = key
    report, steps = trial["report"], trial["steps"]
    automatic = bool(trial["automatic"])
    cut = len(control["steps"]) - 1
    require(fields(trial, phase="expanded", variant="V1", mask=mask), "wrong treatment")
    require(isinstance(trial["automatic"], list) and len(trial["automatic"]) <= 1 and all(
        isinstance(items, list) and len(items) == len(steps)
        for items in (steps, report["attempts"], trial["proofs"], trial["payments"])
    ), "misaligned indexed evidence")
    extra = len(steps) - cut - int(not automatic)
    require(extra in (0, 1) and (extra or not automatic), "unexpected attempt count")
    require(extra or trial["work"] is None, "work without an indexed order")
    # Derive both frames from the original ledger and its actual decision
    # boundaries, including requests that never reached the board.
    original = control["report"]["ledger"]
    split = control["report"]["original_requests"]
    for start, entries, frame in zip((0, cut), (original[:split], original[split:-1]),
                                     trial["frames"], strict=True):
        expected = [dict(action=e["action"], target=None) for e in entries]
        require(fields(frame, overflow=False, view=control["steps"][start]["before"]["view"],
                       requests=expected), "wrong frame, proposal or condition")
    check_prefix(trial, control, cut)
    action, status = check_ledger(report, control["report"], extra, automatic)
    row = dict(branch=branch, turn=turn, mask=mask, arm=arm, attempts=len(steps),
               cancelled=report["cancelled"], recovered=report["recovered"], submitted=bool(extra),
               index=None, status=status, action=action, scout_queued=False, debit=0,
               plot=None, birth=None, farm=None, moved=None, destination=None)
    previous = steps[cut - 1]["after"]
    step = None
    if extra:
        step = steps[cut]
        row["index"] = indexed(trial, cut, action, 1, status == "refused")
        feedback(step, previous, turn)
        effects(trial, cut, row)
        previous = step["after"]
    check_close(trial, previous, turn, automatic)
    check_report(report, control["report"], step, status, automatic)
    return row


def recount(text: str) -> list[dict]:
    """Return all 18 treatments in registration order, including negative outcomes."""
    lines = text.removesuffix("\n").split("\n")
    require(len(lines) == len(KEYS), "expected six retry cases")
    rows = []
    prefix = "av2_retry case "
    for line, (key, group) in zip(lines, controls().items()):
        context = str(key)
        try:
            require(line.startswith(prefix + "{") and line.endswith("}"), "wrong retry framing")
            case = json.loads(line[len(prefix):], object_pairs_hook=unique,
                              parse_float=finite, parse_constant=finite)
            view = group["stop"]["steps"][0]["before"]["view"]
            require(fields(case, view=view, turn=key[1], mask=key[2]), "wrong opening or case order")
            for arm, control in group.items():
                context = f"{key} {arm}"
                rows.append(measure(key, arm, case[arm], control))
        except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
            raise ValueError(f"{context} ({exc})") from exc
    return rows
