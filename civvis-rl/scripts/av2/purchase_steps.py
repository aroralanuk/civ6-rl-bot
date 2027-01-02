"""Compare the Scout and purchase cancelled by a peace refusal on 100123/0."""
from . import accord, deployment, earned, settler_steps as settler, turn_receipts
from .causes import require, same, uint
from .choice_effects import PURCHASES


def _match(control, treated):
    for run in (control, treated):
        deployment._fields(run, "mask phase variant steps automatic report payments proofs")
        require(uint(run["mask"]) and run["mask"] == control["mask"] in (3, 7)
                and run["phase"] == "expanded" and run["variant"] == control["variant"] in ("V0", "V1"),
                "wrong purchase comparison setting")
        require(len(run["steps"]) == len(run["proofs"]) == len(run["payments"]),
                "incomplete indexed evidence")
    cut, = [i for i, s in enumerate(control["steps"]) if s["refused"] is True
            and s["action"]["type"] == "propose_deal" and s["action"]["peace"] is True]
    peace, scout, purchase, continued = settler._match(control, treated, cut)
    plan, offset = peace["plan"], peace["offset"]
    turn = control["steps"][cut]["before"]["turn"]
    expected = (dict(type="buy_plot", city=5, pos=[18, 4], cost=25.) if turn == 57 else
                dict(type="buy", city=5, unit="builder", currency="gold", formation=0))
    require(same(plan, 1) and uint(turn) and turn in (57, 58)
            and same(scout["action"], dict(type="produce", city=5, item={"unit": "scout"}))
            and same(purchase["action"], expected), "wrong post-refusal proposals")
    require(len(control["steps"]) == cut+2 and control["steps"][-1]["selection"]["synthetic"] is True
            and all(e["status"] == "cancelled" for e in control["report"]["ledger"]
                    if e["plan"] == plan and e["offset"] > offset and e["status"] != "synthetic"),
            "control did not stop at refused peace")
    for run in (control, treated):
        path = run["steps"] + run["automatic"]
        require(path[-1]["action"] == deployment.END and path[-1]["refused"] is False
                and all(s["selection"]["synthetic"] is False and s["action"] != deployment.END
                        for s in path[:-1]), "extra fallback or missing close")
        for i in range(cut, len(path)):
            before = path[i]["before"]
            require(same([before["turn"], before["current"]], [turn, 0])
                    and (i == cut or same(before, path[i-1]["after"])), "detached purchase comparison")
        require(all(peace["action"] not in p["eligible"] for p in run["proofs"][cut+1:]),
                "refused peace still eligible")
    return cut, peace, scout, purchase, continued


def _payment(run, i):
    step, proof = run["steps"][i], run["payments"][i]
    action = step["action"]
    birth = earned.payment(step, proof, 0)
    plot = None
    if step["refused"]:
        if proof["plot"] is not None:
            require(action["type"] == "buy_plot"
                    and all(same(proof["plot"][k][0], proof["plot"][k][1])
                            for k in ("owner_city", "owned_tiles")), "plot changed on refusal")
    else:
        require(proof["debit"] > 0 and step["before"][proof["currency"]] > step["after"][proof["currency"]],
                "missing purchase debit")
        if action["type"] == "buy_plot":
            plot = action["pos"]
    return dict(debit=proof["debit"], birth=birth, plot=plot)


def _purchases(run, result):
    # A replan may buy the very item cancelled in the first plan. Attribute
    # each submission by its selection, never by matching the item alone.
    credited = set()
    for i, step in enumerate(run["steps"]):
        action, selection = step["action"], step["selection"]
        if action["type"] not in PURCHASES:
            require(run["payments"][i] is None, "payment on another order")
            continue
        outcome = _payment(run, i)
        if outcome["plot"] is not None or outcome["birth"] is not None:
            asset = tuple(outcome["plot"]) if outcome["plot"] is not None else outcome["birth"]
            require(asset not in credited, "duplicate acquisition")
            credited.add(asset)
        if i == result["purchase_step"]:
            # The refusal, Scout and this purchase cannot change other units.
            remaining = [u for u in step["after"]["units"] if u["id"] != outcome["birth"]]
            require(same(remaining, step["before"]["units"]), "changed existing roster on purchase")
            result.update(paid=not step["refused"], **outcome)
        else:
            plan = selection["plan"]
            require(plan > result["plan"], "extra purchase on refused plan")
            entry, = [e for e in run["report"]["ledger"]
                      if (e["plan"], e["offset"]) == (plan, selection["offset"])]
            settler._selected(step, entry, entry["action"])
            result["later_purchases"].append(dict(step=i, plan=plan, index=selection["index"],
                                                   action=action, refused=step["refused"], **outcome))


def _analyze(control, treated):
    cut, peace, scout, purchase, continued = _match(control, treated)
    steps, order = treated["steps"], purchase["action"]
    first = steps[cut+1]
    result = dict(available=True, refusal_step=cut, plan=peace["plan"], offset=peace["offset"],
                  scout_index=settler._index(first, scout["action"]), scout_status=scout["status"],
                  scout_step=None, scout_queued=False, post_scout_menu=False, purchase=order,
                  purchase_index_before=settler._index(first, order), purchase_index_after=None,
                  purchase_status=purchase["status"], purchase_step=None, paid=False, debit=0,
                  plot=None, birth=None, later_purchases=[])
    if not continued:
        require(scout["status"] in turn_receipts.DECLINED, "missing Scout attempt")
    else:
        settler._selected(first, scout, scout["action"])
        effect = treated["proofs"][cut+1]["effect"]
        accord.effect(first, effect, 0)
        require(effect["before"] is None, "released Scout requires an empty queue")
        require(all(same(first["before"][k], first["after"][k]) for k in ("units", "gold", "faith")),
                "unexpected roster or balance change during production")
        result["scout_step"] = cut+1
        result["scout_queued"] = not first["refused"] and not same(effect["before"], effect["after"])
        if result["scout_queued"] and cut+2 < len(steps):
            result.update(post_scout_menu=True, purchase_index_after=settler._index(steps[cut+2], order))

    if continued < 2:
        require(purchase["status"] in turn_receipts.DECLINED, "missing purchase attempt")
    else:
        require(scout["status"] == "exact" and result["scout_queued"], "purchase without verified Scout")
        settler._selected(steps[cut+2], purchase, order)
        result["purchase_step"] = cut+2
    _purchases(treated, result)
    return result


def analyze(control, treated):
    """Score a matched pair after the caller authenticates and audits both Accord turns.

    Indices and steps are zero-based. A null index after Scout can mean an
    absent offer or no indexed menu (post_scout_menu is false). Only the next
    same-plan submission can earn paid, debit, plot or birth. Later purchases
    list fresh-plan submissions separately, including refusals.
    """
    try:
        return _analyze(control, treated)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed purchase comparison ({exc})") from exc
