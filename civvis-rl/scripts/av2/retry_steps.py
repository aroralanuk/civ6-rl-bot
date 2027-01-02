"""Score the single order after a masked peace repeat in a matched V1 pair."""
from . import accord, deployment as d, faith, purchase_steps, settler_steps as settler, turn_receipts
from .causes import require, same, uint


def _orders(run, *, treated):
    """Separate the close from real orders, keeping the indexed fallback's menu."""
    d._fields(run, "mask phase variant steps automatic report payments proofs" + (" work" if treated else ""))
    steps, auto, report = run["steps"], run["automatic"], run["report"]
    require(run["phase"] == "expanded" and run["variant"] == "V1"
            and uint(run["mask"]) and run["mask"] in (3, 7)
            and same([report["plans"], report["rollbacks"], report["commits"]], [2, 2, 0]),
            "expected two rolled-back V1 plans")
    require(len(steps) == len(run["proofs"]) == len(run["payments"]) and (not auto or treated and len(auto) == 1),
            "incomplete indexed evidence or changed control close")
    path = steps + auto
    end = path[-1]
    require(end["action"] == d.END and end["refused"] is False
            and all(s["selection"]["synthetic"] is False and s["action"] != d.END for s in path[:-1]),
            "expected one close")
    ledger = report["ledger"]
    if not auto:
        ledger, close = ledger[:-1], ledger[-1]
        fallback = dict(plan=2, offset=len(ledger), index=0, prefix_len=len(end["menu"]),
                        synthetic=True, expansion=False)
        require(same(close, dict(plan=2, offset=len(ledger), action=d.END, status="synthetic"))
                and same(end["selection"], fallback) and end["menu"][0] == d.END and run["payments"][-1] is None,
                "changed fallback end")
    require(all(e["plan"] in (1, 2) and e["status"] != "synthetic" for e in ledger),
            "extra plan or fallback")
    repeat, request, *tail = [e for e in ledger if e["plan"] == 2]
    peace = ledger[3]["action"]
    require(same(repeat, dict(plan=2, offset=0, action=peace, status="prevented"))
            and same(request["offset"], 1) and (treated or request["status"] == "cancelled")
            and all(e["status"] == ("advanced" if auto else "cancelled") for e in tail),
            "changed repeat, control stop or later work")
    require(all(peace not in s["menu"] and peace not in p["eligible"]
                for s, p in zip(steps[4:], run["proofs"][4:], strict=True)), "unmasked peace")
    turn = steps[3]["before"]["turn"]
    for i in range(4, len(path)):
        before = path[i]["before"]
        require(same(before, path[i-1]["after"]) and same([before["turn"], before["current"]], [turn, 0]),
                "detached retry decision")
    return len(path)-1, request


def _refusal(run):
    # Suppressing the original offer can produce the very same next menu.
    # Require the indexed refusal AND exactly that offer's removal.
    step, proof = run["steps"][3], run["proofs"][3]
    entry = run["report"]["ledger"][3]
    peace = entry["action"]
    require(same([entry["plan"], entry["offset"]], [1, 3]) and peace["type"] == "propose_deal"
            and step["refused"] is True and step["menu"].count(peace) == 1 and peace in proof["eligible"]
            and type(proof["error"]) is str and proof["error"].strip(), "missing original peace refusal")
    settler._selected(step, entry, peace)
    accord.effect(step, proof["effect"], 0)
    require(not proof["effect"]["before"]["pending_ids"]
            and same(run["steps"][4]["menu"], [a for a in step["menu"] if a != peace]),
            "pending deal or different refreshed menu")


def _match(control, treated, arm):
    cut, _ = _orders(control, treated=False)
    count, request = _orders(treated, treated=True)
    require(cut == {"stop": 4, "scout": 5, "full": 6}[arm] and count in (cut, cut+1)
            and control["mask"] == treated["mask"], "wrong arm, mask or extra order")
    require(same(settler._proposals(control, 2, 0), settler._proposals(treated, 2, 0)),
            "changed first plan or second proposal")
    require(all(same(control[k][:cut], treated[k][:cut]) for k in ("steps", "proofs", "payments")),
            "changed first-plan history")
    _refusal(control)
    # The repeat consumes no index. The control ends at the same choice
    # where the treatment may submit the next request.
    pending = treated["steps"][cut]
    require(all(same(control["steps"][cut][k], pending[k]) for k in ("before", "menu"))
            and all(same(control["proofs"][cut][k], treated["proofs"][cut][k]) for k in ("base", "eligible")),
            "changed offer at the masked repeat")
    if count == cut:
        require(request["status"] in turn_receipts.DECLINED and same(pending, control["steps"][cut]),
                "missing retry attempt or changed cancellation")
        return request, None
    action = request["action"]
    require(pending["menu"][0] == d.END and pending["menu"].count(action) == 1
            and all(not s["refused"] or s["action"] != action for s in treated["steps"][:cut]),
            "expected one unmasked ordinary offer")
    settler._selected(pending, request, action)
    return request, cut


def _builder(step):
    actor = settler._unit(step["before"], step["action"]["unit"])
    require(same([actor["id"], actor["owner"], actor["kind"]], [step["action"]["unit"], 0, "builder"])
            and actor["moves"] > 0, "wrong Builder")
    return actor


def _farm(step, work):
    d._fields(work, "unit pos owner_city before after")
    actor = _builder(step)
    old, new = work["before"], work["after"]
    d._fields(old, "improvement charges")
    d._fields(new, "improvement charges")
    city, charges = work["owner_city"], old["charges"]
    require(same([work["unit"], work["pos"]], [actor["id"], actor["pos"]]) and uint(city)
            and same(step["before"]["cities"][str(city)][0], 0) and step["action"]["improvement"] == "farm"
            and (old["improvement"] is None or type(old["improvement"]) is str)
            and uint(charges) and charges > 0, "wrong Builder, tile or initial charge")
    if step["refused"]:
        require(same(old, new), "refused work changed the tile or charge")
        return None
    require(old["improvement"] != "farm" and same(new, dict(improvement="farm", charges=charges-1 or None)),
            "unverified Farm or charge")
    expected = [dict(u, moves=0.) if u == actor else u for u in step["before"]["units"]
                if u != actor or charges > 1]
    require(same(step["after"]["units"], expected), "wrong surviving Builder or roster")
    return work["pos"]


def _move(run, i, status):
    step, purchase = run["steps"][i], run["steps"][i-1]
    actor = _builder(step)
    dest = step["action"]["to"]
    faith._tiles([actor["pos"], dest])
    # The original plan may use a projected handle. The replan must name
    # the actual newborn, even if another Builder can reach this tile.
    require(purchase["action"]["type"] == "buy" and purchase["action"]["unit"] == "builder"
            and same(purchase_steps._payment(run, i-1)["birth"], actor["id"])
            and faith._neighbor(actor["pos"], dest),
            "move does not name the paid Builder or an adjacent tile")
    if step["refused"]:
        return None, None
    moved = settler._unit(step["after"], actor["id"])
    if status in ("partial", "no_effect"):
        expected = [dict(u, moves=moved["moves"]) if u == actor else u for u in step["before"]["units"]]
        require(same(step["after"]["units"], expected) and 0 <= moved["moves"] <= actor["moves"]
                and (status != "no_effect" or same(moved, actor)), "inconsistent incomplete Builder move")
        return None, None
    expected = [dict(u, moves=moved["moves"], pos=dest) if u == actor else u for u in step["before"]["units"]]
    require(0 <= moved["moves"] < actor["moves"] and same(step["after"]["units"], expected),
            "unverified paid Builder move")
    return actor["id"], moved["pos"]


def _analyze(control, treated, arm):
    request, i = _match(control, treated, arm)
    action = request["action"]
    kind = action["type"]
    require(kind in {"stop": ("produce",), "scout": ("buy_plot", "buy"), "full": ("improve", "move")}[arm],
            "wrong retry order")
    require((treated["work"] is not None) == (i is not None and kind == "improve"), "misplaced work evidence")
    result = dict(submitted=i is not None, index=None, status=request["status"], action=action,
                  scout_queued=False, debit=0, plot=None, birth=None, farm=None, moved=None, destination=None)
    if i is None:
        return result

    step = treated["steps"][i]
    result["index"] = step["selection"]["index"]
    before, after = step["before"], step["after"]
    if kind in ("buy_plot", "buy"):
        require(kind == "buy_plot" or action["unit"] == "builder", "wrong purchase")
        result.update(purchase_steps._payment(treated, i))
        require(same(before["units"], [u for u in after["units"] if u["id"] != result["birth"]]),
                "purchase changed existing units")
        return result
    require(treated["payments"][i] is None and all(same(before[k], after[k]) for k in ("gold", "faith")),
            "unexpected retry payment")
    if kind == "produce":
        effect = treated["proofs"][i]["effect"]
        accord.effect(step, effect, 0)
        require(action["item"] == {"unit": "scout"} and same(before["units"], after["units"]),
                "wrong Scout or production effect")
        result["scout_queued"] = not step["refused"] and not same(effect["before"], effect["after"])
    elif kind == "improve":
        result["farm"] = _farm(step, treated["work"])
    else:
        result["moved"], result["destination"] = _move(treated, i, request["status"])
    return result


def analyze(control, treated, arm):
    """Compare authenticated Accord runs after the caller's full turn and offer audits.

    Only an indexed plan 2 offset 1 submission has an index. Its immediate
    physical effects count independently of the recorded verification status.
    """
    try:
        return _analyze(control, treated, arm)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed retry comparison ({exc})") from exc
