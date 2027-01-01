"""Score the two plan-local births in the blocked 100139/0 T51 comparison."""
from . import accord, deployment, settler_steps as settler, turn_receipts
from .causes import require, same


def _orders(run):
    """Separate the close from the real submissions, preserving its menu if indexed."""
    deployment._fields(run, "mask phase variant steps automatic report payments proofs")
    steps, auto, report = run["steps"], run["automatic"], run["report"]
    require(same([run["mask"], run["phase"], run["variant"]], [7, "expanded", "V1"])
            and same([report["plans"], report["rollbacks"], report["commits"]], [2, 2, 0]),
            "expected two rolled-back V1 plans with all offers")
    require(len(steps) == len(run["payments"]) == len(run["proofs"]) and len(auto) <= 1,
            "incomplete indexed evidence")
    path = steps + auto
    end = path[-1]
    require(end["action"] == deployment.END and end["refused"] is False
            and all(s["selection"]["synthetic"] is False and s["action"] != deployment.END
                    for s in path[:-1]), "expected one synthetic or automatic close")
    # The shared matcher omits synthetic rows and allows later replans. This
    # refusal uses the last plan, so only its indexed EndTurn can be omitted.
    ledger = report["ledger"]
    if not auto:
        ledger, close = ledger[:-1], ledger[-1]
        require(same(close, dict(plan=2, offset=len(ledger), action=deployment.END, status="synthetic"))
                and end["selection"]["synthetic"] is True, "changed fallback end")
    require(all(e["plan"] in (1, 2) and e["status"] != "synthetic" for e in ledger),
            "extra plan or fallback")
    for i, step in enumerate(path):
        before, after, kind = step["before"], step["after"], step["action"]["type"]
        require(same([before["turn"], before["current"]], [51, 0])
                and (not i or same(before, path[i-1]["after"])), "detached birth comparison")
        if kind != "buy":
            require((i == len(steps) or run["payments"][i] is None)
                    and same(before["gold"], after["gold"]), "extra payment or gold change")
        if kind != "choose_pantheon":
            require(same(before["faith"], after["faith"]), "extra faith charge")
        if kind not in ("choose_pantheon", "buy", "move"):
            require(same(before["units"], after["units"]), "unexpected roster change")
    return path[:-1]


def _births(run, cut, scout, route):
    steps, ledger = run["steps"], run["report"]["ledger"]
    free, buy = [i for i, s in enumerate(steps) if s["action"]["type"] in ("choose_pantheon", "buy")]
    grant, purchase = steps[free], steps[buy]
    rites, = [e for e in ledger if e["action"]["type"] == "choose_pantheon"]
    paid, = [e for e in ledger if e["plan"] == 2 and e["action"]["type"] == "buy"]
    require(free < buy < cut and rites["plan"] == 1 and rites["status"] == "unexpected_creation"
            and all(e["status"] == "cancelled" for e in ledger
                    if e["plan"] == 1 and e["offset"] > rites["offset"])
            and same(rites["action"], dict(type="choose_pantheon", belief="fertility_rites")),
            "expected interrupted Fertility Rites plan")
    settler._selected(grant, rites, rites["action"])
    effect = run["proofs"][free]["effect"]
    accord.effect(grant, effect, 0)
    builder = settler._unit(grant["after"], 27)
    require(same(effect["free_births"], [dict(id=27, owner=0, kind="builder", pos=[4, 8])])
            and all(same(settler._unit(s["after"], 27), builder) for s in steps[free+1:]),
            "missing or changed free Builder")

    # Handle 1048576 belonged to the projected Builder in plan 1. Resolve the
    # route only against the actual purchase and the fresh bindings of plan 2.
    settler._selected(purchase, paid, paid["action"])
    payment = run["payments"][buy]
    expected = dict(type="buy", city=5, currency="gold", unit="settler", formation=0)
    require(paid["status"] == "exact" and same(paid["action"], expected)
            and payment["price"] == payment["debit"] == 160, "wrong Settler purchase")
    newborn, move = settler._purchase(run, cut+1, 2, scout, route)
    require(same([newborn["id"], newborn["pos"], move["to"]], [28, [5, 8], [4, 9]])
            and newborn["linked_to"] is None and newborn["moves"] > 0, "wrong paid birth or route")
    return newborn, move, dict(free_step=free, free_birth=builder["id"], free_origin=builder["pos"],
                              buy_step=buy, birth=newborn["id"], debit=payment["debit"],
                              handle=route["action"]["unit"], origin=newborn["pos"], objective=move["to"])


def _analyze(control, treated):
    stopped, orders = _orders(control), _orders(treated)
    cut = len(stopped)-1
    require(stopped[cut]["refused"] is True and stopped[cut]["action"]["type"] == "propose_deal"
            and stopped[cut]["selection"]["plan"] == 2, "control did not stop at the refused peace deal")
    peace, scout, route, continued = settler._match(control, treated, cut)
    tail = [e for e in control["report"]["ledger"] if e["plan"] == 2 and e["offset"] > peace["offset"]
            and e["status"] != "synthetic"]
    require(len(orders) == cut+1+continued and all(e["status"] == "cancelled" for e in tail),
            "changed control stop or extra submission")
    for run in (control, treated):
        require(all(peace["action"] not in p["eligible"] for p in run["proofs"][cut+1:]),
                "refused deal still eligible")
    newborn, move, result = _births(treated, cut, scout, route)
    builder_move = dict(move, unit=result["free_birth"])
    steps = treated["steps"]
    first = steps[cut+1]
    result.update(available=True, refusal_step=cut, plan=peace["plan"], offset=peace["offset"],
                  scout_index=settler._index(first, scout["action"]), scout_status=scout["status"],
                  scout_step=None, scout_queued=False, post_scout_menu=False,
                  builder_index_before=settler._index(first, builder_move), builder_index_after=None,
                  move_index_before=settler._index(first, move), move_index_after=None,
                  move_status=route["status"], move_step=None, arrived=False)
    if not continued:
        require(scout["status"] in turn_receipts.DECLINED, "missing Scout submission")
    else:
        settler._selected(first, scout, scout["action"])
        effect = treated["proofs"][cut+1]["effect"]
        accord.effect(first, effect, 0)
        result["scout_step"] = cut+1
        result["scout_queued"] = not first["refused"] and not same(effect["before"], effect["after"])
        if result["scout_queued"] and cut+2 < len(steps):
            current = steps[cut+2]
            result.update(post_scout_menu=True, move_index_after=settler._index(current, move),
                          builder_index_after=settler._index(current, builder_move))

    if continued < 2:
        require(route["status"] in turn_receipts.DECLINED, "missing paid move")
        return result
    step = steps[cut+2]
    require(scout["status"] == "exact" and result["scout_queued"]
            and dict(route["action"], unit=newborn["id"]) not in step["menu"],
            "expansion without a changed Scout queue or with a direct route")
    settler._selected(step, route, move, expansion=True)
    origin, to = settler._positions(step, newborn)
    result.update(move_step=cut+2, arrived=origin != to)
    return result


def analyze(control, treated):
    """Compare authenticated Accord trials after the caller's full turn audits.

    Steps and offer indices are zero-based, plans start at one. Missing indices
    distinguish absent offers from missing menus via post_scout_menu. Arrival
    records immediate paid displacement independently of the route status.
    """
    try:
        return _analyze(control, treated)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed birth comparison ({exc})") from exc
