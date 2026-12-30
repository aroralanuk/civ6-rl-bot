"""Compare matched, independently audited Accord trials at the peace refusal."""
from . import accord, deployment, earned, faith, turn_receipts
from .causes import require, same, uint


def _proposals(run, plan, offset):
    # Keep the whole final proposal, even the cancelled tail. Only dispositions
    # *after* the refusal and the contents of later plans can differ.
    return [(e["plan"], e["offset"], e["action"],
             e["status"] if (e["plan"], e["offset"]) <= (plan, offset) else None)
            for e in run["report"]["ledger"] if e["plan"] <= plan and e["status"] != "synthetic"]


def _index(step, action):
    return next((i for i, a in enumerate(step["menu"]) if same(a, action)), None)


def _selected(step, entry, action, *, expansion=False):
    index = _index(step, action)
    expected = dict(plan=entry["plan"], offset=entry["offset"], index=index,
                    prefix_len=len(step["menu"]), synthetic=False, expansion=expansion)
    require(index is not None and same(step["selection"], expected) and same(step["action"], action),
            "wrong continuation request or index")
    if step["refused"]:
        require(entry["status"] == "refused" and same(step["before"], step["after"]),
                "inconsistent refusal")
    else:
        statuses = {"arrival", "sighting", "step_changed"} if expansion else turn_receipts.APPLIED
        require(entry["status"] in statuses, "inconsistent application")


def _unit(state, uid):
    unit, = [u for u in state["units"] if u["id"] == uid]
    return unit


def _purchase(run, first_post_refusal, plan, scout, route):
    steps = run["steps"]
    i, = [j for j, s in enumerate(steps[:first_post_refusal]) if not s["refused"]
          and s["action"]["type"] == "buy" and s["action"]["unit"] == "settler"]
    buy = steps[i]
    uid = earned.payment(buy, run["payments"][i], buy["before"]["current"])
    newborn = _unit(buy["after"], uid)
    # In the original plan this is the sole projected birth. A replan starts
    # from the real roster, even when the purchase caused a sighting.
    handle = 1 << 20 if buy["selection"]["plan"] == plan else uid
    goal = route["action"]["to"]
    require(same(scout["action"], dict(type="produce", city=buy["action"]["city"], item={"unit": "scout"}))
            and same(route["action"], dict(type="move_to", unit=handle, to=goal)),
            "wrong planned Scout or Settler")
    faith._tiles([newborn["pos"], goal])
    for step in steps[i+1:first_post_refusal+1]:
        require(same(_unit(step["before"], uid), newborn), "paid Settler changed before production")
    return newborn, dict(type="move", unit=uid, to=goal)


def _positions(step, newborn):
    before, after = (_unit(step[k], newborn["id"]) for k in ("before", "after"))
    require(all(same(u, dict(newborn, pos=u["pos"], moves=u["moves"])) for u in (before, after)),
            "changed paid actor")
    action = step["action"]
    if action["type"] == "move":
        require(faith._neighbor(before["pos"], action["to"]), "nonadjacent Settler step")
        if not step["refused"]:
            require(same(after["pos"], action["to"]) and 0 <= after["moves"] < before["moves"],
                    "unverified Settler arrival")
    return before["pos"], after["pos"]


def _later_moves(steps, plan, newborn):
    uid = newborn["id"]
    moves = []
    for i, step in enumerate(steps):
        s, a = step["selection"], step["action"]
        if (s["plan"] <= plan or step["refused"] or a["type"] not in ("move", "move_to")
                or a["unit"] != uid):
            continue
        origin, to = _positions(step, newborn)
        if origin != to:
            moves.append(dict(step=i, plan=s["plan"], index=s["index"], origin=origin, to=to))
    return moves


def _match(control, treated, i):
    steps, report = treated["steps"], treated["report"]
    require(all(same(control[k][:i+1], treated[k][:i+1]) for k in ("steps", "proofs", "payments")),
            "history changed through refusal")
    refusal, proof = steps[i], treated["proofs"][i]
    plan, offset = (refusal["selection"][k] for k in ("plan", "offset"))
    require(same(_proposals(control, plan, offset), _proposals(treated, plan, offset)),
            "changed pre-waiver proposals")
    entries = [e for e in report["ledger"] if e["plan"] == plan and e["status"] != "synthetic"]
    peace, scout, route = entries[offset:offset+3]
    _selected(refusal, peace, peace["action"])
    require(isinstance(proof["error"], str) and proof["error"].strip(), "missing peace refusal")
    accord.effect(refusal, proof["effect"], refusal["before"]["current"])
    # Only the last plan can commit. A later successful replan is legitimate.
    require(uint(report["rollbacks"]) and plan <= report["rollbacks"]
            and report["rollbacks"] + report["commits"] == report["plans"], "refused plan committed")
    first = steps[i+1]
    require(same(first["menu"], control["steps"][i+1]["menu"]) and same(first["before"], refusal["after"])
            and all(peace["action"] not in s["menu"] for s in steps[i+1:]), "changed menu or unmasked peace")

    continued = [j for j, step in enumerate(steps[i+1:], i+1)
                 if step["selection"]["plan"] == plan and not step["selection"]["synthetic"]]
    stop = offset + (3 if scout["status"] == "exact" else 2)
    require(continued in ([], [i+1], [i+1, i+2]) and
            all(e["status"] in ("cancelled", "advanced") for e in entries[stop:]),
            "continued past the waiver or an interruption")
    return peace, scout, route, len(continued)


def _analyze(control, treated):
    for run in (control, treated):
        deployment._fields(run, "mask phase variant steps automatic report payments proofs")
        require(same(run["mask"], 3) and run["phase"] == "expanded"
                and run["variant"] == control["variant"] in ("V0", "V1"), "wrong Accord setting")
    result = dict(available=False, refusal_step=None, plan=None, offset=None, birth=None,
                  origin=None, objective=None, scout_index=None, move_index_before=None,
                  scout_status=None, scout_step=None, scout_queued=False, post_scout_menu=False,
                  move_index_after=None, move_status=None, move_step=None, arrived=False, later_moves=[])
    i = next((j for j, s in enumerate(control["steps"]) if s["refused"] is True
              and s["action"]["type"] == "propose_deal" and s["action"]["peace"] is True), None)
    if i is None:
        require(same(control, treated), "changed trial without a peace refusal")
        return result

    peace, scout, route, continued = _match(control, treated, i)
    plan = peace["plan"]
    steps = treated["steps"]
    first = steps[i+1]
    newborn, move = _purchase(treated, i+1, plan, scout, route)
    uid = newborn["id"]
    result.update(available=True, refusal_step=i, plan=plan, offset=peace["offset"], birth=uid,
                  origin=newborn["pos"], objective=move["to"], scout_index=_index(first, scout["action"]),
                  move_index_before=_index(first, move), scout_status=scout["status"], move_status=route["status"],
                  later_moves=_later_moves(steps, plan, newborn))
    if not continued:
        require(scout["status"] in turn_receipts.DECLINED, "missing Scout attempt")
    else:
        _selected(first, scout, scout["action"])
        effect = treated["proofs"][i+1]["effect"]
        accord.effect(first, effect, first["before"]["current"])
        result["scout_step"] = i+1
        result["scout_queued"] = not first["refused"] and not same(effect["before"], effect["after"])
        if result["scout_queued"] and i+2 < len(steps):
            current = steps[i+2]
            require(same(current["before"], first["after"]) and same(_unit(current["before"], uid), newborn),
                    "changed Settler or detached post-production menu")
            result.update(post_scout_menu=True, move_index_after=_index(current, move))

    if continued < 2:
        require(route["status"] in turn_receipts.DECLINED, "missing Settler attempt")
        return result
    require(scout["status"] == "exact" and result["move_index_after"] is not None,
            "unverified Scout or absent step")
    step = steps[i+2]
    _selected(step, route, move, expansion=True)
    origin, to = _positions(step, newborn)
    result.update(move_step=i+2, arrived=origin != to)
    return result


def analyze(control, treated):
    """Score only the refused plan. All step and menu indices are zero-based.

    The caller authenticates the historical control and both complete turns,
    including counters, bindings, proofs and ordinary replan execution.
    Availability means a submitted peace refusal. Plan numbers start at one.
    An index records an offer, a step records a submission, and arrival requires
    physical displacement. Statuses are for the original Scout and MoveTo.
    Later moves list only the paid actor's displacements on fresh plans.
    """
    try:
        return _analyze(control, treated)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed Settler comparison ({exc})") from exc
