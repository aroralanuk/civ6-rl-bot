"""Reconcile only the three registered public movement decisions.

The signed excerpt authenticates fields not present in the compact state.
Recompute everything shared with that state and the prior decisions, including
which comparison actually ran before the executor stopped.
"""
import gzip
from hashlib import sha256
from math import isfinite

from . import accord, continuation, deployment as d, turn_receipts
from .causes import ROOT, decode, require, same, uint

TAG = "av2_step case "
PRIOR = ROOT / "results/action_v2/continuation-8f8ee12/receipts.txt.gz"
COMMITMENT = "8e630de1fd345e0df281d5a1febccc90fc1ad1514ab8386c4e3f926bc834def4"


def extract(log):
    lines = [line for line in log.splitlines() if "av2_step " in line]
    require(len(lines) == len(d.KEYS) and all(line.startswith(TAG) for line in lines),
            "missing or extra step markers")
    return "".join(line + "\n" for line in lines)


def _request(run, step):
    selection = step["selection"]
    entry, = [e for e in run["report"]["ledger"]
              if (e["plan"], e["offset"]) == (selection["plan"], selection["offset"])]
    return entry


def _births(run, records):
    # A sighting stops the frame before the birth projection. Retain the
    # payment in the trial but never infer a binding that did not run.
    expected = []
    for s in run["steps"]:
        if s["action"]["type"] not in ("choose_pantheon", "buy") or s["refused"]:
            continue
        entry = _request(run, s)
        if entry["status"] == "sighting":
            continue
        plan = entry["plan"]
        old = {u["id"] for u in s["before"]["units"]}
        unit, = [u for u in s["after"]["units"] if u["id"] not in old]
        actual = {k: unit[k] for k in ("id", "kind", "pos")}
        # The interrupted first proposal also has a cancelled Settler
        # request. The Builder is the direct Move, the Settler the MoveTo.
        movement = "move" if s["action"]["type"] == "choose_pantheon" else "move_to"
        handles = {e["action"]["unit"] for e in run["report"]["ledger"]
                   if e["plan"] == plan and e["action"]["type"] == movement
                   and e["action"]["unit"] >= 1 << 20 and e["action"]["unit"] not in old}
        handle, = handles
        failure = None if entry["status"] == "exact" else entry["status"]
        expected.append(dict(plan=plan, offset=entry["offset"], projected=[dict(actual, id=handle)],
                             observed=[actual], failure=failure))
    require(same(records, expected), "birth not bound to the recorded plan and actor")


def _ids(ids):
    require(type(ids) is list and all(uint(i) for i in ids) and ids == sorted(set(ids)),
            "invalid or disordered public identities")


def _roster(roster):
    d._fields(roster, "units cities")
    _ids(roster["cities"])
    units = roster["units"]
    require(type(units) is list, "missing public units")
    for u in units:
        d._fields(u, "id owner kind pos moves")
        require(uint(u["owner"]) and u["owner"] <= 2 and type(u["kind"]) is str and u["kind"]
                and d._pos(u["pos"]) and type(u["moves"]) in (int, float) and isfinite(u["moves"]),
                "bad public unit")
    _ids([u["id"] for u in units])
    return {u["id"]: u for u in units}


def _snapshot(snap, state, seat, before=None):
    d._fields(snap, "view roster visible_origins" + ("" if before is None else " failure difference"))
    units = _roster(snap["roster"])
    _ids(snap["visible_origins"])
    origins = units if before is None else before
    own = [{k: u[k] for k in ("id", "kind", "owner", "pos", "moves")} for u in state["units"]]
    require(snap["view"] == state["view"] and d._hex(snap["view"], 64)
            and same(own, [u for u in units.values() if u["owner"] == seat])
            and {int(i) for i in state["cities"]} <= set(snap["roster"]["cities"])
            and set(snap["visible_origins"]) <= origins.keys(), "detached public observation")
    return units


def _presence(u):
    return None if u is None else {k: u[k] for k in ("owner", "kind", "pos")}


def _unit_order(expected, actual, bound, reason, uid, field):
    # Bindings::check walks projected units by ID. An unrecorded field can
    # fail earlier, but it cannot excuse a known difference on a prior unit.
    unit = reason in ("unbound_unit", "missing_unit", "unit_changed")
    if unit:
        require(uint(uid) and uid in expected and (uid not in bound) == (reason == "unbound_unit"),
                "incorrect unit binding")
    for i, projected in expected.items():
        if unit and i == uid:
            if reason != "unit_changed":
                return
            require(i in actual, "missing changed unit")
            # hp and the two combat counters precede moves_left. The link
            # resolution itself precedes the comparison of normalized fields.
            for key in ("kind", "owner", "pos", "hp", "damage_dealt", "production_cost", "moves_left"):
                if field in ("units.linked_to.binding", "units." + key):
                    return
                name = "moves" if key == "moves_left" else key
                if name in projected:
                    require(same(projected[name], actual[i][name]), "earlier unit field differs")
            return
        require(i in bound and i in actual and same(projected, actual[i]), "earlier unit differs")


def _difference(snap, projected, expected, actual, before):
    reason, diff = snap["failure"], snap["difference"]
    cities, seen = projected["cities"], snap["roster"]["cities"]
    resized = len(expected) != len(actual) or len(cities) != len(seen)
    require((reason == "roster_changed") == resized, "incorrect roster verdict")
    if reason is None:
        require(diff is None and same(projected, snap["roster"]) and expected.keys() <= before.keys(),
                "successful comparison disagrees")
        return
    d._fields(diff, "field id expected observed")
    field, uid = diff["field"], diff["id"]
    require(reason in turn_receipts.CHECK and type(field) is str
            and not same(diff["expected"], diff["observed"]), "unexplained difference")
    if not resized:
        _unit_order(expected, actual, before, reason, uid, field)
    if len(expected) != len(actual) or reason == "missing_unit":
        i = min(expected.keys() ^ actual.keys()) if resized else min(expected.keys() - actual.keys())
        require(same(diff, dict(id=i, field="units.present", expected=_presence(expected.get(i)),
                                observed=_presence(actual.get(i)))), "wrong missing unit")
    elif resized or reason == "missing_city":
        i = min(set(cities) ^ set(seen)) if resized else min(set(cities) - set(seen))
        require(same(uid, i) and field == "cities.present"
                and (diff["expected"] is None) == (i not in cities)
                and (diff["observed"] is None) == (i not in seen), "wrong missing city")
    elif reason == "unit_changed":
        require(uint(uid) and uid in expected and uid in actual and field.startswith("units."),
                "unknown changed unit")
        key = field.removeprefix("units.")
        key = "moves" if key == "moves_left" else key
        if key in expected[uid]:
            require(same([diff["expected"], diff["observed"]], [expected[uid][key], actual[uid][key]]),
                    "inconsistent public unit field")
    elif reason in ("unbound_unit", "unbound_city"):
        require(field == ("units.binding" if reason == "unbound_unit" else "cities.binding")
                and uint(uid) and same(uid, diff["expected"]) and diff["observed"] is None,
                "invalid binding failure")
    elif reason == "city_changed":
        require(field.startswith(("cities.", "map.tiles.")), "unrelated city difference")
    else:
        require(cities == seen and uid is None and (field.startswith("players.") or field in ("at_war", "spies")),
                "unrelated player difference")


def projection(run, audit, index):
    """After complete turn verification, join the audit to the paid move, if any."""
    d._fields(audit, "births step")
    _births(run, audit["births"])
    out = dict(births=audit["births"], applied=None, first_failure=None, pending_checked=False,
               missing=[], lost_sight=[], difference=None)
    proof = audit["step"]
    steps = run["steps"]
    entry = _request(run, steps[index]) if index is not None else None
    if entry is None or entry["status"] in ("sighting", "refused"):
        require(proof is None, "projection after a skipped check")
        return out
    d._fields(proof, "selection action before apply_error projected immediate pending first_failure")
    action = steps[index]
    require(all(same(proof[k], action[k]) for k in ("action", "selection"))
            and action["selection"]["expansion"] and not action["refused"], "wrong submitted step")
    seat = action["before"]["current"]
    start = _snapshot(proof["before"], action["before"], seat)
    immediate, pending = proof["immediate"], proof["pending"]
    error = proof["apply_error"]
    require(error is None or type(error) is str and error.strip(), "invalid application error")
    expected = None if error is not None else _roster(proof["projected"])
    require((proof["projected"] is None) == (error is not None), "failed application has projection")
    first = "apply" if error is not None else None
    require((pending is not None) == (index + 1 < len(steps)), "wrong pending decision")
    for stage, panel in [("immediate", immediate), ("pending", pending)]:
        if stage == "pending" and pending is None:
            continue
        state = action["after"] if stage == "immediate" else steps[index+1]["before"]
        actual = _snapshot(panel, state, seat, start)
        if stage == "pending" and panel["view"] == immediate["view"]:
            require(same(panel, immediate), "same observation with different checks")
        if expected is None:
            require(panel["failure"] is None and panel["difference"] is None, "check after failed apply")
            continue
        _difference(panel, proof["projected"], expected, actual, start)
        if first is None and panel["failure"] is not None:
            first = stage
        if stage == "immediate":
            out["missing"] = sorted(expected.keys() - actual.keys())
            out["lost_sight"] = [i for i in out["missing"] if i in start and start[i]["owner"] != seat
                                 and start[i]["pos"] == expected[i]["pos"]
                                 and i in proof["before"]["visible_origins"] and i not in panel["visible_origins"]]
    require(proof["first_failure"] == first and (first is not None) == (entry["status"] == "step_changed"),
            "mismatched first failure or stopping status")
    if first in ("immediate", "pending"):
        out.update(reason=proof[first]["failure"], difference=proof[first]["difference"])
    return dict(out, applied=error is None, apply_error=error, first_failure=first,
                pending_checked=pending is not None and first not in ("apply", "immediate"))


def _earlier():
    raw = gzip.decompress(PRIOR.read_bytes())
    require(sha256(raw).hexdigest() == COMMITMENT, "changed continuation controls")
    controls = continuation.verify(raw.decode())["trials"]
    case = decode(raw.splitlines()[1][len(continuation.TAG):])
    return [(trial, result) for trial, result in zip(
        [run for branch in case["branches"] for run in branch["trials"]], controls, strict=True)]


def _additional(trial):
    branch = accord.anchors()[2]["branches"][0]
    row, = [r for r in branch["search"]["observations"] if r["trials"]]
    control = continuation.controls()[2]["branches"][0]["decisions"][0]["trials"][15]
    require(branch["branch"] == "blocked" and row["state"]["turn"] == 51, "wrong two-birth origin")
    key = dict(seed=100139, seat=0, branch="blocked", turn=51, variant="V1")
    return continuation._trial(control, trial, key, row, {})


def _forecast(rows):
    absent, blocked, open0, open1, extra = rows
    first = blocked["difference"] or {}
    movement = (absent["applied"] is None and blocked["applied"] is True
                and blocked["first_failure"] == "immediate" and blocked["reason"] == "roster_changed"
                and first.get("field") == "units.present" and first.get("id") in blocked["lost_sight"]
                and all(r["applied"] and r["first_failure"] is None for r in (open0, open1)))
    two = (extra["scout_queued"] and extra["arrived"] and extra["rollbacks"] == 2
           and [b["projected"][0]["id"] for b in extra["births"]] == [1 << 20] * 2)
    return dict(movement=movement, births=two)


def _verify(text):
    require(text == extract(text), "unrelated lines in step receipt")
    rows = []
    earlier = _earlier()
    for line, (seed, seat), n in zip(text.splitlines(), d.KEYS, (0, 4, 1, 0), strict=True):
        case = decode(line[len(TAG):])
        d._fields(case, "seed seat checks")
        require(same([case["seed"], case["seat"]], [seed, seat]) and type(case["checks"]) is list
                and len(case["checks"]) == n, "changed step assignment")
        for j, check in enumerate(case["checks"]):
            d._fields(check, "branch turn mask variant projection" + (" trial" if seat == 0 else ""))
            if seat == 1:
                run, result = earlier[j]
            else:
                run = check["trial"]
                result = _additional(run)
            key = {k: result[k] for k in ("branch", "turn", "variant")}
            require(same([check[k] for k in key], list(key.values())) and same(check["mask"], run["mask"]),
                    "projection assigned to different decision")
            score = result["comparison"]
            comparison = projection(run, check["projection"], score["move_step"])
            paid, = [p["birth"] for p in run["payments"] if p is not None and p["birth"] is not None]
            report = run["report"]
            rows.append(dict(key, seed=seed, seat=seat, mask=run["mask"], paid=paid, free=score.get("free_birth"),
                             scout_queued=score["scout_queued"], arrived=score["arrived"],
                             move_status=score["move_status"], partial=report["partial"],
                             rollbacks=report["rollbacks"], commits=report["commits"], **comparison))
    return dict(scope="engineering", promotion="HOLD", prior_sha256=COMMITMENT,
                assignments=rows, birth_comparison=result, forecast=_forecast(rows))


def verify(text):
    """Verify the extracted receipt. The caller authenticates the signed log."""
    try:
        return _verify(text)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed public step receipt ({exc})") from exc
