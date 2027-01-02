"""Recount an authenticated step excerpt from indexed orders and public observations."""
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path


def _check(ok, message):
    if not ok:
        raise ValueError(message)


def _cases(text, tag):
    prefix = f"av2_{tag} case "
    cases = {}
    for key, line in zip(product((100123, 100139), (0, 1)), text.splitlines(), strict=True):
        _check(line.startswith(prefix), "wrong case marker")
        case = json.loads(line[len(prefix):])
        _check((case["seed"], case["seat"]) == key, "wrong case order")
        cases[key] = case
    return cases


def _prior(folder, digest):
    raw = gzip.decompress((Path(__file__).resolve().parent.parent / folder / "receipts.txt.gz").read_bytes())
    _check(sha256(raw).hexdigest() == digest, f"changed {folder} receipts")
    return _cases(raw.decode(), folder.split("-")[0])


def _units(board):
    units = {u["id"]: u for u in board["units"]}
    _check(len(units) == len(board["units"]), "duplicate actor")
    return units


def _birth(step, kind, seat, pos):
    after = _units(step["after"])
    uid, = after.keys() - _units(step["before"]).keys()
    unit = after[uid]
    _check(not step["refused"] and (unit["owner"], unit["kind"], unit["formation"], unit["pos"])
           == (seat, kind, 0, pos), "wrong birth or placement")
    return unit


def _guard(audit, move, seat):
    if audit is None:  # A sighting can interrupt even an applied move before verification.
        return None, [], []
    _check(move and not move["refused"] and audit["selection"] == move["selection"]
           and audit["action"] == move["action"], "detached movement check")
    before, now = audit["before"], audit["immediate"]
    for view, board in ((before, move["before"]), (now, move["after"])):
        owned = {i: u for i, u in _units(view["roster"]).items() if u["owner"] == seat}
        observed = {i: {k: u[k] for k in ("id", "owner", "kind", "pos", "moves")}
                    for i, u in _units(board).items()}
        _check(view["view"] == board["view"] and owned == observed, "detached observed actors")
    if audit["apply_error"] is not None:
        return "apply", [], []
    projected = audit["projected"]
    original, projected_units = _units(before["roster"]), _units(projected)
    missing = projected_units.keys() - _units(now["roster"]).keys()
    disappeared = set(before["visible_origins"]) - set(now["visible_origins"])
    lost = [i for i in missing & disappeared if i in original and original[i]["owner"] != seat
            and original[i]["pos"] == projected_units[i]["pos"]]
    # A difference may concern a field outside the compact rosters.
    for stage in ("immediate", "pending"):
        row = audit[stage]
        if row and (row["roster"] != projected or row["difference"] is not None):
            return stage, sorted(missing), sorted(lost)
    return None, [], []


def _actors(trial, records, seat, cut):
    steps = trial["steps"]
    buy, = [i for i, s in enumerate(steps) if s["action"]["type"] == "buy"]
    purchase = steps[buy]
    paid = _birth(purchase, "settler", seat, [4, 10] if seat else [5, 8])
    uid, city = paid["id"], purchase["action"]["city"]
    _check(trial["payments"][buy]["birth"] == uid and purchase["before"]["gold"]
           - purchase["after"]["gold"] == 160, "wrong paid actor")
    free = None
    # The old blocked purchase stops at a sighting. A replan names the live ID.
    same_plan = cut is not None and steps[cut]["selection"]["plan"] == purchase["selection"]["plan"]
    births = [(purchase, paid)] if same_plan else []
    if seat == 0:
        grant, = [s for s in steps if s["action"]["type"] == "choose_pantheon"]
        builder = _birth(grant, "builder", seat, [4, 8])
        free = builder["id"]
        births.insert(0, (grant, builder))
        _check(all(_units(s["before"]).get(free) == builder and
                   (s["action"]["type"] == "end_turn" or _units(s["after"]).get(free) == builder)
                   for s in steps[buy:]), "Builder displaced")
    for (attempt, unit), record in zip(births, records, strict=True):
        observed = {k: unit[k] for k in ("id", "kind", "pos")}
        _check(all(record[k] == attempt["selection"][k] for k in ("plan", "offset"))
               and record["observed"] == [observed] and record["projected"] == [dict(observed, id=1 << 20)],
               "wrong plan-local birth")
    handle = records[-1]["projected"][0]["id"] if same_plan else uid
    return paid, free, city, handle


def _measure(seed, seat, branch, control, check):
    trial = control if seat == 1 else check["trial"]
    turn, variant = control["steps"][0]["before"]["turn"], control["variant"]
    _check((check["branch"], check["turn"], check["variant"], check["mask"])
           == (branch, turn, variant, control["mask"]) and trial["mask"] == control["mask"]
           and trial["variant"] == variant, "wrong assignment")
    steps, audit = trial["steps"], check["projection"]
    cut = next((i for i, s in enumerate(control["steps"]) if s["refused"]
                and s["action"]["type"] == "propose_deal" and s["action"]["peace"]), None)
    if seat == 0:
        _check(all(trial[k][:cut+1] == control[k][:cut+1] for k in ("steps", "proofs", "payments")),
               "different Accord prefix")
    paid, free, city, handle = _actors(trial, audit["births"], seat, cut)
    uid = paid["id"]
    out = dict(seed=seed, seat=seat, branch=branch, turn=turn, variant=variant, paid=uid, free=free,
               arrived=False, scout_queued=False, applied=None, first_failure=None, missing=[], lost_sight=[])
    if cut is None:
        _check(audit["step"] is None, "step without refusal")
        return out
    refusal = steps[cut]["selection"]
    plan, offset = refusal["plan"], refusal["offset"]
    # Read only the archived request. Dispositions and arrival counters never enter the score.
    route, = [e["action"] for e in control["report"]["ledger"]
              if e["plan"] == plan and e["offset"] == offset + 2]
    goal = [3, 10] if seat else [4, 9]
    _check(route == dict(type="move_to", unit=handle, to=goal), "wrong planned route")
    orders = [dict(type="produce", city=city, item={"unit": "scout"}), dict(type="move", unit=uid, to=goal)]
    tail = [s for s in steps[cut+1:] if s["selection"]["plan"] == plan and not s["selection"]["synthetic"]]
    _check(len(tail) <= 2 and tail == steps[cut+1:cut+1+len(tail)], "nonconsecutive continuation")
    for n, step in enumerate(tail, 1):
        sel, menu = step["selection"], step["menu"]
        _check(sel["offset"] == offset+n and sel["expansion"] == (n == 2)
               and 0 <= sel["index"] < sel["prefix_len"] == len(menu)
               and menu[sel["index"]] == step["action"] == orders[n-1]
               and step["before"] == steps[cut+n-1]["after"] and _units(step["before"])[uid] == paid,
               "wrong indexed continuation or actor")
        if n == 1:
            effect = trial["proofs"][cut+1]["effect"]
            out["scout_queued"] = (not step["refused"] and effect["kind"] == "produce"
                                   and effect["city"] == city and effect["before"] != effect["after"]
                                   and effect["after"] == {"unit": "scout"})
        else:
            before, after = _units(step["before"]), _units(step["after"])
            aliases = {a["unit"] for a in menu if a["type"] == "move" and a["to"] == goal} - {uid}
            _check(out["scout_queued"] and dict(route, unit=uid) not in menu
                   and all(before[i] == after[i] for i in aliases), "invalid expansion or alias moved")
            actor = after.get(uid)
            _check(actor is None or all(actor[k] == paid[k] for k in ("kind", "owner", "formation")),
                   "paid actor changed")
            out["arrived"] = not step["refused"] and actor is not None and paid["pos"] != actor["pos"] == goal
    move = tail[1] if len(tail) == 2 else None
    out["first_failure"], out["missing"], out["lost_sight"] = _guard(audit["step"], move, seat)
    if audit["step"] is not None:
        out["applied"] = audit["step"]["apply_error"] is None
    return out


def recount(text: str) -> list[dict]:
    """Return the five measurements in producer order. The caller authenticates text."""
    old = _prior("continuation-8f8ee12", "8e630de1fd345e0df281d5a1febccc90fc1ad1514ab8386c4e3f926bc834def4")
    accord = _prior("accord-7cca004", "761d5c55018696375577f27e53e88e874c362f2e4a977d5194590ac29aff535c")
    control, = [r for b in accord[100139, 0]["branches"] if b["branch"] == "blocked"
                for d in b["decisions"] if d["turn"] == 51 for r in d["trials"]
                if r["mask"] == 7 and r["variant"] == "V1"]
    sources = {(100123, 1): [(b["branch"], t) for b in old[100123, 1]["branches"] for t in b["trials"]],
               (100139, 0): [("blocked", control)]}
    return [_measure(*key, branch, base, check) for key, case in _cases(text, "step").items()
            for (branch, base), check in zip(sources.get(key, []), case["checks"], strict=True)]
