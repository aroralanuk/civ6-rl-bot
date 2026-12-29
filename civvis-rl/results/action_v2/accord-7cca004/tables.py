"""Decision-level evidence, with no extrapolation across unmatched prefixes."""
from collections import Counter
import csv
from io import StringIO
import json

from scripts.av2 import accord


def _csv(rows, columns=None):
    buf = StringIO()
    writer = csv.DictWriter(buf, columns or list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _text(a):
    return json.dumps(a, sort_keys=True, separators=(",", ":")) if a is not None else ""


def _kind(a):
    return "buy_" + a["unit"] if a["type"] == "buy" else a["type"]


def _name(obj):
    return _kind(obj["action"]) if obj else ""


def _break(e):
    return f'{_name(e)} {e["status"]}' if e else ""


def _peace_frames():
    """Date the passive logs after collection, outside the public offer path.

    A chunk starts just before the teacher ends a turn. The rival in seat
    zero acts after the wrap. Seat one acts before it. This identifies the
    ordinary age floor only, never eligibility or an observed submission.
    """
    for row in accord.anchors():
        for b in row["branches"]:
            search = b["search"]
            if not search:
                continue
            seat, previous, declaration = row["seat"], search["origin"], None
            for o in search["observations"]:
                state = o["state"]
                accord.earned.advance(previous, o, seat)
                for other, order in json.loads(o["history"]):
                    kind = order["type"]
                    if kind.startswith("declare_war"):
                        if (declaration is not None or other != 1-seat or order !=
                                dict(type="declare_war_with_casus_belli", player=seat, casus_belli="formal_war")):
                            raise ValueError("ambiguous war in frozen passive history")
                        declaration = previous["turn"] + int(other < seat)
                    if kind in ("make_peace", "accept_deal", "accept_diplomatic_deal"):
                        raise ValueError("review settlement history")
                previous = state
                if o["frame"] is None:
                    continue
                orders = [r["action"] for r in o["frame"]["requests"]]
                proposals = [i for i, a in enumerate(orders) if a["type"] == "propose_deal"]
                if not proposals:
                    continue
                offset, = proposals
                accord._bit(orders[offset], seat)
                if declaration is None or declaration > state["turn"]:
                    raise ValueError("proposal without a dated declaration")
                age = state["turn"] - declaration
                kinds = [_kind(a) for a in orders]
                before = [a for a in kinds[:offset] if a.startswith("buy_")]
                after = [a for a in kinds[offset+1:] if a.startswith("buy_")]
                yield dict(seed=row["seed"], seat=seat, branch=b["branch"], turn=state["turn"],
                           selected=bool(o["trials"]), declared=declaration, earliest_by_age=declaration+8,
                           war_age=age, too_early=age < 8, peace_offset=offset,
                           earlier_belief="choose_pantheon" in kinds[:offset],
                           earlier_dedication="choose_dedication" in kinds[:offset],
                           earlier_votes=kinds[:offset].count("congress_vote"),
                           buys_before=" ".join(before), buys_after=" ".join(after))


def _comparisons(pairs, turns):
    """Effects use the two assigned turns. Prefix counts stop at the first changed order."""
    lookup = {(t["seed"], t["seat"], t["branch"], t["turn"], t["mask"], t["variant"]): t
              for t in turns}
    if len(lookup) != 144:
        raise ValueError("missing or repeated turn")
    for pair in pairs:
        key = {k: pair[k] for k in ("seed", "seat", "branch", "turn", "mask", "variant", "switch")}
        origin = (pair["seed"], pair["seat"], pair["branch"], pair["turn"])
        bit = accord.SWITCHES[pair["switch"]]
        off = lookup[(*origin, pair["mask"], pair["variant"])]
        on = lookup[(*origin, pair["mask"] | bit, pair["variant"] if bit else "V1")]
        deltas = {"delta_" + name: on[name] - off[name] for name in
                  ("plans", "indexed", "refused", "dedications", "pantheons", "free_births", "pending",
                   "production", "paid", "paid_settlers", "paid_moves", "visits")}
        offers = pair["added"]
        first = pair["first_source"] or {}
        split = pair["split"] or {}
        yield dict(key, on_mask=on["mask"], on_variant=on["variant"],
                   common=pair["common"], added_choices=len(offers),
                   first_offer=offers[0]["order"] if offers else None,
                   menus_with_additions=len({e["order"] for e in offers}),
                   first_index_change=next((e["order"] for e in pair["index_changes"]), None),
                   first_source_change=first.get("order"), split=split.get("order"),
                   left=_name(split.get("left")), right=_name(split.get("right")),
                   left_index=split.get("left", {}).get("index"), right_index=split.get("right", {}).get("index"),
                   left_source=first.get("left", {}).get("source"),
                   right_source=first.get("right", {}).get("source"), **deltas)


def tables(comparison):
    frames = list(_peace_frames())
    dates = {(r["seed"], r["seat"], r["branch"], r["turn"]): r["declared"] for r in frames if r["selected"]}
    if len(frames) != 56 or len(dates) != 9:
        raise ValueError("unexpected historical peace panel")
    turns, effects, purchases, requests = [], [], [], []
    for t in comparison["trials"]:
        key = {k: t[k] for k in ("seed", "seat", "branch", "turn", "mask", "variant")}
        declared = dates[t["seed"], t["seat"], t["branch"], t["turn"]]
        if declared > t["turn"]:
            raise ValueError("later declaration")
        accepted = Counter()
        refused = Counter()
        grants = []
        for r in t["ledger"]:
            requests.append(dict(key, plan=r["plan"], offset=r["offset"], request=_name(r),
                                 status=r["status"], action=_text(r["action"]),
                                 indexed=len(r["submissions"]), submissions=_text(r["submissions"])))
        for action in t["effects"]:
            effect = action["effect"] or {}
            kind = _name(action)
            (refused if action["error"] else accepted)[kind] += 1
            grants.extend(effect.get("free_births", []))
            effects.append(dict(key, step=action["step"], order=kind, error=action["error"],
                                action=_text(action["action"]), before=_text(effect.get("before")),
                                after=_text(effect.get("after")), pending_deal=_text(effect.get("added")),
                                free_births=_text(effect.get("free_births"))))
        attempts = {(a["selection"]["plan"], a["selection"]["offset"]): a for a in t["purchases"]}
        for r in t["requests"]:
            item = attempts.pop((r["plan"], r["offset"]), {})
            proof = item.get("payment", {})
            actor = proof.get("birth")
            moves = [m for m in t["paid_moves"] if m["actor"] == actor and m["step"] > item["step"]]
            purchases.append(dict(key, plan=r["plan"], offset=r["offset"], request=_name(r),
                                  status=r["status"], index=item.get("selection", {}).get("index"),
                                  step=item.get("step"), refused=item.get("refused"), price=proof.get("price"),
                                  currency=proof.get("currency"), debit=proof.get("debit"), birth=actor,
                                  moved_steps=len(moves) if actor is not None else None,
                                  destinations=_text([x["to"] for x in moves]) if moves else "",
                                  arrivals=sum(x["arrived"] for x in moves) if actor is not None else None))
        if attempts:
            raise ValueError("unmatched payment")
        turns.append(dict(key, declared=declared, earliest_by_age=declared+8,
                          too_early=t["turn"] < declared+8, plans=t["plans"], indexed=t["indexed"],
                          automatic=t["automatic"], fallback=t["synthetic"], refused=t["refusals"],
                          cancelled=t["cancellations"], dedications=accepted["choose_dedication"],
                          pantheons=accepted["choose_pantheon"], free_births=len(grants),
                          peace_menu_count=t["offers"].get("propose_deal", 0),
                          pending=accepted["propose_deal"], refused_peace=refused["propose_deal"],
                          production=accepted["produce"], paid=t["paid"], paid_settlers=t["paid_settlers"],
                          paid_moves=len(t["paid_moves"]), visits=t["target_visits"], bindings=t["bindings"],
                          first_break=_break(t["breaks"][0]),
                          next_break=_break(t["breaks"][1]) if len(t["breaks"]) > 1 else ""))
    # None of the supplemental offers needs to be taken for the study to be complete.
    effect_fields = ("seed seat branch turn mask variant step order error action "
                     "before after pending_deal free_births").split()
    return {"peace_age.csv": _csv(frames), "trials.csv": _csv(turns),
            "settlers.csv": _csv([dict(p, missed=" ".join(p["missed"])) for p in comparison["primary"]]),
            "pairs.csv": _csv(list(_comparisons(comparison["pairs"], turns))),
            "effects.csv": _csv(effects, effect_fields), "purchases.csv": _csv(purchases),
            "requests.csv": _csv(requests)}
