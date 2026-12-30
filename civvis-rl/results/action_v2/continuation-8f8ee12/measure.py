"""Measure immediate effects directly from indexed orders, independent of status labels."""


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _identity(board, uid):
    unit, = [u for u in board["units"] if u["id"] == uid]
    _check((unit["owner"], unit["kind"], unit["formation"]) == (1, "settler", 0), "wrong paid identity")
    return unit


def _purchase(run):
    # Only the already authenticated historical cut identifies the original purchase.
    # A later replan could otherwise receive credit for a different birth.
    step = run["steps"][2]
    action = step["action"]
    before, after = step["before"], step["after"]
    births = {u["id"] for u in after["units"]} - {u["id"] for u in before["units"]}
    uid, = births
    unit = _identity(after, uid)
    _check(not step["refused"] and action["type"] == "buy" and action["unit"] == "settler"
           and action["currency"] == "gold" and before["gold"] - after["gold"] == 160
           and unit["pos"] == [4, 10] and unit["moves"] == 2, "wrong origin or debit")
    return uid, action["city"]


def _refusal(run):
    submissions = [(i, s) for i, s in enumerate(run["steps"])
                   if s["action"]["type"] == "propose_deal" and s["action"]["peace"]]
    if not submissions:
        return None
    (i, step), = submissions
    _check(step["refused"] and step["before"] == step["after"], "unmatched deal refusal")
    deal = run["proofs"][i]["effect"]
    _check(deal["added"] is None and deal["before"] == deal["after"] and deal["after"]["at_war"],
           "a peace agreement replaced the refusal")
    return i


def _measure(stop, recheck):
    turn = stop["steps"][0]["before"]["turn"]
    variant = stop["variant"]
    paid, city = _purchase(stop)
    i = _refusal(stop)
    _check(_purchase(recheck) == (paid, city) and _refusal(recheck) == i, "different paid unit or submission")
    closing = (recheck["automatic"] or recheck["steps"])[-1]["before"]
    out = dict(turn=turn, variant=variant, paid=paid, available=i is not None, scout_queued=False,
               arrived=False, before_move=None, after_move=None, other_actors=[],
               before_end=next((u["pos"] for u in closing["units"] if u["id"] == paid), None))
    if i is None:
        _check(stop == recheck, "changed choice without a refusal")
        return out
    steps = recheck["steps"]
    plan = steps[i]["selection"]["plan"]
    _check(steps[:i+1] == stop["steps"][:i+1], "different prefix")
    tail = [(n, s) for n, s in enumerate(steps[i+1:], i+1)
            if s["selection"]["plan"] == plan and not s["selection"]["synthetic"]]
    _check(len(tail) <= 2, "extra order on the original plan")
    if not tail:
        return out
    n, scout = tail[0]
    _check(n == i+1 and scout["action"] == {"type": "produce", "city": city, "item": {"unit": "scout"}},
           "expected the next production request")
    effect = recheck["proofs"][n]["effect"]
    out["scout_queued"] = (not scout["refused"] and effect["before"] != effect["after"]
                           and effect["after"] == {"unit": "scout"})
    if len(tail) == 1:
        return out
    k, step = tail[1]
    a = step["action"]
    _check(out["scout_queued"] and k == n+1 and step["before"] == scout["after"]
           and a == {"type": "move", "unit": paid, "to": [3, 10]}
           and step["menu"][step["selection"]["index"]] == a, "wrong actor or submitted step")
    out["other_actors"] = [q["unit"] for q in step["menu"]
                           if q["type"] == "move" and q["to"] == a["to"] and q["unit"] != paid]
    before, after = (_identity(step[side], paid) for side in ("before", "after"))
    out.update(before_move=before["moves"], after_move=after["moves"],
               arrived=(not step["refused"] and before["pos"] == [4, 10] and after["pos"] == a["to"]
                        and 0 <= after["moves"] < before["moves"]))
    return out


def measure(paired):
    return [_measure(left, right) for left, right in paired]
