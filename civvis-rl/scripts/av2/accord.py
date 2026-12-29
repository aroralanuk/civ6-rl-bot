"""Verify the frozen Task 29 offer experiment. The caller authenticates the new log."""
from collections import Counter
import gzip
from hashlib import sha256
from itertools import product

from . import accord_pairs, choice, deployment as d, earned
from .causes import ROOT, compact, decode, require, same, uint


TAG = "av2_accord case "
PARENT = ROOT / "results/action_v2/earned-c1a143c/receipts.txt.gz"
COMMITMENT = "fe8ee303e0c4b81505a47792ec87ce5173e1bb87a9fffab7a11eb26156f7a347"
BITS = {"choose_dedication": 1, "propose_deal": 2, "choose_pantheon": 4}
SWITCHES = {"dedication": 1, "peace": 2, "pantheon": 4, "budget": 0}
SETTINGS = tuple(product(range(8), ("V0", "V1")))


def anchors():
    raw = gzip.decompress(PARENT.read_bytes())
    require(sha256(raw).hexdigest() == COMMITMENT, "changed earned controls")
    return [decode(line[len(earned.TAG):]) for line in earned.extract(raw.decode()).splitlines()]


def extract(log):
    lines = [line for line in log.splitlines() if "av2_accord " in line]
    require(len(lines) == len(d.KEYS) and all(line.startswith(TAG) for line in lines), "accord markers")
    return "".join(line + "\n" for line in lines)


def _terms():
    return dict(peace=True, give_gold=0.0, request_gold=0.0, open_borders=False,
                friendship=False, alliance=None)


def _bit(a, seat):
    kind = a["type"]
    if kind == "propose_deal":
        require(same(a, dict(type=kind, player=1-seat, **_terms())), "different peace terms or rival")
    else:
        field = {"choose_dedication": "dedication", "choose_pantheon": "belief"}.get(kind)
        require(field and set(a) == {"type", field} and type(a[field]) is str and a[field],
                "unknown extra choice")
    return BITS[kind]


def check_menu(menu, proof, mask, order, seat, refused):
    """Check public eligibility separately from inclusion under the assigned switches."""
    d._fields(proof, "base eligible effect error")
    d._menu(menu)
    n, eligible = proof["base"], proof["eligible"]
    require(uint(n) and 1 <= n <= len(menu) and type(eligible) is list and
            not any(a["type"] in BITS or a["type"] == "make_peace" for a in menu[:n]),
            "changed expanded offer group")
    require(not eligible or 2 <= order < 64, "extra choices outside activation window")
    bits = [_bit(a, seat) for a in eligible]
    require(bits == sorted(bits) and len({compact(a, sort=True) for a in eligible}) == len(bits)
            and not any(a in refused for a in menu + eligible), "duplicated or refused offer")
    selected = [a for a, bit in zip(eligible, bits) if mask & bit]
    require(same(menu[n:], selected[:512-n]), "wrong added offers or ordering")


def _pending(step, evidence, seat):
    d._fields(evidence, "kind before after duration added")
    old = evidence["before"]
    d._fields(old, "next_deal_id pending_ids at_war peace_until")
    ids, uid = old["pending_ids"], old["next_deal_id"]
    # Online uses the 10-turn duration table (8), not half the price.
    require(old["at_war"] is True and old["peace_until"] is None and uint(uid)
            and type(ids) is list and all(uint(i) and i < uid for i in ids) and len(set(ids)) == len(ids)
            and same(evidence["duration"], 8) and same(step["before"]["gold"], step["after"]["gold"]),
            "invalid war, offer sequence or duration")
    added, state = None, old
    if not step["refused"]:
        added = dict(id=uid, to=1-seat, expires=step["before"]["turn"]+8, defensive_pact=False,
                     joint_war_target=None, promise=None, demand=False, **{"from": seat}, **_terms())
        state = dict(old, next_deal_id=uid+1, pending_ids=ids+[uid])
    require(same(evidence["added"], added) and same(evidence["after"], state),
            "peace proposal did not leave the expected pending deal and war")


def _belief(step, evidence, seat):
    d._fields(evidence, "kind before after cost free_births")
    before, after = step["before"], step["after"]
    old, belief = evidence["before"], step["action"]["belief"]
    d._fields(old, "faith pantheon")
    require(same(evidence["cost"], 12.5) and same(old["faith"], before["faith"])
            and same(evidence["after"]["faith"], after["faith"]), "incorrect pantheon cost or balance")
    state = old
    if not step["refused"]:
        require(old["pantheon"] is None and old["faith"] >= 12.5, "invalid initial pantheon")
        state = dict(pantheon=belief, faith=old["faith"]-12.5)
    require(same(evidence["after"], state), "belief or faith charge mismatch")
    ids = {u["id"] for u in before["units"]}
    grants = {"fertility_rites": "builder", "religious_settlements": "settler"}
    born = []
    for u in after["units"]:
        if u["id"] not in ids:
            require(not step["refused"] and u["kind"] == grants.get(belief)
                    and same([u["owner"], u["formation"]], [seat, 0]), "wrong free unit")
            born.append({k: u[k] for k in ("id", "owner", "kind", "pos")})
    require(len(born) <= 1 and same(born, evidence["free_births"])
            and ids <= {u["id"] for u in after["units"]}, "incorrect free births")


def effect(step, evidence, seat):
    """An applied order can still interrupt the plan. Use its immediate board."""
    a = step["action"]
    kind = a["type"]
    if kind not in BITS and kind != "produce":
        require(evidence is None, "unexpected effect")
        return
    require(type(evidence) is dict and evidence.get("kind") == kind, "missing or wrong immediate effect")
    if kind in BITS:
        _bit(a, seat)
    if kind == "propose_deal":
        _pending(step, evidence, seat)
    elif kind == "choose_pantheon":
        _belief(step, evidence, seat)
    elif kind == "produce":
        d._fields(evidence, "kind city before after")
        require(same(a["city"], evidence["city"]) and
                same(evidence["after"], evidence["before"] if step["refused"] else a["item"]),
                "incorrect city queue")
    else:
        d._fields(evidence, "kind before after")
        old = evidence["before"]
        d._fields(old, "dedications dedication_choices")
        items, count = old["dedications"], old["dedication_choices"]
        require(uint(count) and type(items) is list and all(type(v) is str for v in items)
                and items == sorted(set(items)), "invalid dedications")
        state = old
        if not step["refused"]:
            require(count and a["dedication"] not in items, "unavailable dedication")
            state = dict(dedications=sorted(items+[a["dedication"]]), dedication_choices=count-1)
        require(same(evidence["after"], state), "dedication not applied exactly")


def _audit_steps(run, seat, public):
    """Require the same reconstructed options and effects along identical paths."""
    refused, offers, applied = [], Counter(), []
    prefix = []
    for i, (step, proof) in enumerate(zip(run["steps"], run["proofs"], strict=True)):
        menu, a = step["menu"], step["action"]
        check_menu(menu, proof, run["mask"], i, seat, refused)
        error = proof["error"]
        if step["refused"]:
            require(type(error) is str and error, "missing refusal reason")
            refused.append(a)
        else:
            require(error is None, "error on accepted order")
        effect(step, proof["effect"], seat)
        key = tuple(prefix)
        observed = [menu[:proof["base"]], proof["eligible"]]
        require(same(public.setdefault(key, observed), observed), "different offers on matched prefix")
        prefix.append(compact([a, step["refused"]], sort=True))
        evidence = [step["after"], proof["effect"], run["payments"][i], error]
        require(same(public.setdefault(("after", *prefix), evidence), evidence), "different matched effect")
        offers.update(x["type"] for x in menu[proof["base"]:])
        if proof["effect"] is not None or error:
            applied.append(dict(step=i, action=a, error=error, effect=proof["effect"]))
    return dict(offers), applied


def _trial(row, key, trial, setting, public):
    mask, variant = setting
    require(same([trial["mask"], trial["variant"]], setting), "wrong mask or budget")
    run = {k: v for k, v in trial.items() if k not in ("mask", "proofs")}
    control = row["trials"][2 + int(variant[1])]
    if not mask:
        require(same(run, control), "expanded control changed")
    require(same(run["steps"][:2], control["steps"][:2]), "changed pre-activation choices")
    orders = choice._check_frame(row["frame"], row["state"]["gold"])
    result = earned._turn(run, row["state"], key["seat"], "expanded", variant, orders)
    offers, effects = _audit_steps(trial, key["seat"], public)
    report = run["report"]
    ledger = report["ledger"]
    breaks = [earned.first_break(e for e in ledger if e["plan"] == plan)
              for plan in range(1, report["plans"]+1)]
    paid = [p for p in result["purchases"] if not p["refused"]]
    settlers = [p["payment"]["birth"] for p in paid if p["order"].get("unit") == "settler"]
    moves = result.pop("moves")
    visits = [m for m in moves if m["actor"] in settlers and m["to"] == [3, 10]]
    return dict(key, **result, mask=mask, offers=offers, effects=effects, breaks=breaks,
                cancellations=report["cancelled"], refusals=sum(s["refused"] for s in run["steps"]),
                commits=report["commits"], rollbacks=report["rollbacks"], paid=len(paid),
                paid_settlers=len(settlers), paid_moves=moves, target_visits=len(visits),
                statuses=dict(Counter(e["status"] for e in ledger)),
                optional_requests=[e for e in ledger if e["action"]["type"] in BITS])


def _pairs(key, turns):
    for (mask, variant), left in turns.items():
        for switch, bit in SWITCHES.items():
            if (mask & bit) or (not bit and variant != "V0"):
                continue
            right = turns[mask | bit, variant if bit else "V1"]
            comparison = accord_pairs.compare(left, right, switch)
            # Also retain index shifts before the first physical split.
            steps = zip(left["steps"] + left["automatic"], right["steps"] + right["automatic"])
            changed = []
            for i, (a, b) in enumerate(steps):
                if i == comparison["common"]:
                    break
                ix = [s.get("selection", {}).get("index") for s in (a, b)]
                if ix[0] != ix[1]:
                    changed.append(dict(order=i, left=ix[0], right=ix[1]))
            yield dict(key, mask=mask, variant=variant, switch=switch, index_changes=changed, **comparison)


def _forecast(trials, pairs):
    def primary(t):
        return (t["seed"], t["seat"]) == (100123, 1)

    selected = [t for t in trials if primary(t) and t["mask"] < 4]
    require(len(selected) == 16, "missing original Settler assignments")
    misses = []
    for t in selected:
        predicted = t["mask"] == 3 and (t["branch"] == "open" or t["variant"] == "V1")
        if t["paid_settlers"] != 1 or bool(t["target_visits"]) != predicted or (
                t["mask"] != 3 and t["paid_moves"]):
            misses.append(dict(branch=t["branch"], mask=t["mask"], variant=t["variant"],
                               expected_visit=predicted, visited=bool(t["target_visits"]),
                               paid=t["paid_settlers"], moves=len(t["paid_moves"])))
    splits = sum(p["split"] is not None for p in pairs if p["switch"] == "peace" and not p["mask"])
    added = sum(t["paid"] for t in trials if t["mask"] == 3 and not primary(t))
    return dict(original_payments=sum(t["paid_settlers"] for t in selected),
                movements_without_both=sum(bool(t["paid_moves"]) for t in selected if t["mask"] != 3),
                joint_visits=sum(bool(t["target_visits"]) for t in selected if t["mask"] == 3),
                exceptions=misses, peace_only_splits=splits, new_joint_payments=added,
                met=not misses and splits == 0 and added > 0)


def _verify(text):
    require(extract(text) == text, "unrelated or incomplete transcript")
    trials, pairs, excluded = [], [], []
    for line, parent in zip(text.splitlines(), anchors(), strict=True):
        raw = decode(line[len(TAG):])
        d._fields(raw, "seed seat branches")
        identity = dict(seed=parent["seed"], seat=parent["seat"])
        require(same([raw["seed"], raw["seat"]], list(identity.values())), "changed engineering case")
        for branch, prior in zip(raw["branches"], parent["branches"], strict=True):
            d._fields(branch, "branch decisions")
            require(branch["branch"] == prior["branch"] and type(branch["decisions"]) is list, "wrong branch")
            opening = dict(identity, branch=branch["branch"])
            if prior["search"] is None:
                excluded.append(opening)
            anchors_here = [o for o in (prior["search"] or {}).get("observations", []) if o["trials"]]
            for record, row in zip(branch["decisions"], anchors_here, strict=True):
                d._fields(record, "turn trials")
                require(same(record["turn"], row["state"]["turn"]), "wrong purchase turn")
                key = dict(opening, turn=record["turn"])
                public = {}
                turns = dict(zip(SETTINGS, record["trials"], strict=True))
                for setting, trial in turns.items():
                    trials.append(_trial(row, key, trial, setting, public))
                pairs.extend(_pairs(key, turns))
    require(len(excluded) == 2 and len(trials) == 144 and len(pairs) == 288, "incomplete comparison grid")
    return dict(scope="engineering", promotion="HOLD", anchors_sha256=COMMITMENT,
                excluded=excluded, forecast=_forecast(trials, pairs), trials=trials, pairs=pairs)


def verify(text):
    """Audit all nine decisions before returning any observations or comparisons."""
    try:
        return _verify(text)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed accord receipt ({exc})") from exc
