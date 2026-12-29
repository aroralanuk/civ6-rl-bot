"""Small tables from the authenticated earned-balance cases. No simulator."""
import csv
from io import StringIO
import json


def _csv(rows):
    out = StringIO()
    writer = csv.DictWriter(out, list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def _kind(action):
    if action["type"] == "buy":
        return "buy_" + action["unit"]
    return action["type"]


def _names(actions):
    return " ".join(map(_kind, actions))


def _fmt(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def _purchases(key, decision, run):
    """Keep proposals that never reached an index alongside submitted orders."""
    paid = {(p["selection"]["plan"], p["selection"]["offset"]): p for p in run["purchases"]}
    if len(paid) != len(run["purchases"]):
        raise ValueError("two attempts for the same purchase request")
    for r in run["requests"]:
        coord = r["plan"], r["offset"]
        attempt = paid.pop(coord, None)
        payment = attempt["payment"] if attempt else {}
        actor = payment.get("birth")
        moves = [m for m in run["moves"] if m["actor"] == actor]
        yield dict(key, turn=decision["turn"], menu=run["phase"], planner=run["variant"],
                   plan=coord[0], offset=coord[1], request=_fmt(r["action"]), status=r["status"],
                   step=attempt["step"] if attempt else None,
                   index=attempt["selection"]["index"] if attempt else None,
                   submitted=_fmt(attempt["order"]) if attempt else "",
                   refused=attempt["refused"] if attempt else None,
                   currency=payment.get("currency"), price=payment.get("price"), debit=payment.get("debit"),
                   population=_fmt(payment["population"]) if payment else "",
                   plot=_fmt(payment["plot"]) if payment.get("plot") else "",
                   birth=actor, steps_by_new_unit=len(moves) if actor is not None else None,
                   arrivals=sum(m["arrived"] for m in moves) if actor is not None else None)
    if paid:
        raise ValueError("unmatched purchase attempts")


def tables(comparison):
    cases, turns, purchases, audits = [], [], [], []
    for case in comparison["cases"]:
        key = {name: case[name] for name in ("seed", "seat", "branch")}
        row = dict(key, stop=case["stop"], waits=case.get("waits"), frames=case.get("frames"),
                   last_turn=case.get("last_turn"), last_gold=case.get("last_gold"),
                   first_request_turn=None, first_requests="", first_unit_turn=None, first_unit="")
        cases.append(row)
        for i, decision in enumerate(case.get("choices", [])):
            proposals = [a for a in decision["orders"] if a["type"].startswith("buy")]
            if i == 0:
                row.update(first_request_turn=decision["turn"], first_requests=_names(proposals))
            units = [a for a in proposals if a["type"] == "buy"]
            if units:
                row.update(first_unit_turn=decision["turn"], first_unit=_names(units))
            for n, run in enumerate(decision["trials"]):
                purchases.extend(_purchases(key, decision, run))
                split = decision["pairs"][n % 2]
                different = split["split"]
                first = run["first_break"]
                successes = [p for p in run["purchases"] if not p["refused"]]
                turns.append(dict(
                    key, turn=decision["turn"], gold=decision["gold"], strategy=decision["strategy"],
                    menu=run["phase"], planner=run["variant"], plan_one=_names(decision["orders"]),
                    matching_orders=split["common"], extra_options_by_index=_fmt(split["additional_offers"]),
                    selection_changes=_fmt(split["selection_changes"]),
                    first_different_order=_kind(different[n // 2]["action"]) if different else "",
                    first_break=_kind(first["action"]) + "/" + first["status"] if first else "",
                    requests=" ".join(f'{r["plan"]}.{r["offset"]} {_kind(r["action"])} {r["status"]}'
                                      for r in run["requests"]),
                    plans=run["plans"], indexed=run["indexed"], automatic=run["automatic"],
                    synthetic=run["synthetic"], bindings=run["bindings"], paid=_names(p["order"] for p in successes),
                    debits=_fmt([[p["payment"]["currency"], p["payment"]["debit"]] for p in successes]),
                    births=_fmt([p["payment"]["birth"] for p in successes if p["payment"]["birth"] is not None]),
                    newborn_moves=_fmt(run["moves"]), refused=sum(p["refused"] for p in run["purchases"]),
                    view=decision["view"]))
        for audit in case.get("closures", []):
            first = audit["first"]
            audits.append(dict(key, menu=audit["phase"], planner=audit["variant"], steps=audit["steps"],
                               closing=audit["closing"] or "automatic", first_step=first["step"] if first else None,
                               first_side=first["side"] if first else "", first_fields=" ".join(first["fields"]) if first else "",
                               final_fields=" ".join(audit["fields"]),
                               projected_agenda=_fmt(audit["agenda"]["projected"]),
                               actual_agenda=_fmt(audit["agenda"]["actual"])))
    output = {"search.csv": _csv(cases), "player.csv": _csv(audits)}
    if turns:
        output["turns.csv"] = _csv(turns)
    if purchases:
        output["purchases.csv"] = _csv(purchases)
    return output
