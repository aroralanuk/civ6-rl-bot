"""Task 29 pre-data check using only the pinned, public purchase receipts."""

import gzip
import json
from hashlib import sha256
from pathlib import Path

RECEIPT = (Path(__file__).resolve().parent.parent /
           "purchase-88fdd96/receipts.txt.gz")
DIGEST = "c2c81c9a47d710d255f064032b0b32eee553c3dbd8a28b6989e7d1e1bd3fdebb"
SCOUT = {"type": "produce", "city": 5, "item": {"unit": "scout"}}
BUILDER = {"type": "buy", "unit": "builder", "city": 5, "currency": "gold", "formation": 0}
END_TURN = {"type": "end_turn"}
PEACE = {"type": "propose_deal", "player": 1, "peace": True, "alliance": None,
         "friendship": False, "open_borders": False, "give_gold": 0.0, "request_gold": 0.0}
# The historical transition is specific to a single empty production queue.
CLOSED_BY_SCOUT = [
    *[dict(SCOUT, item={"unit": u}) for u in ("builder", "scout", "settler", "slinger", "warrior")],
    *[dict(BUILDER, unit=u) for u in ("scout", "slinger", "warrior")],
]


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _read_trials():
    data = RECEIPT.read_bytes()
    _require(sha256(data).hexdigest() == DIGEST, "purchase receipt digest mismatch")
    cases = (json.loads(line.removeprefix(b"av2_purchase case "))
             for line in gzip.decompress(data).splitlines())
    case, = (c for c in cases if (c["seed"], c["seat"]) == (100123, 0))
    return [t for t in case["trials"] if (t["branch"], t["turn"], t["mask"]) == ("blocked", 58, 3)]


def _digest(value):
    # Hash compact JSON with sorted object keys, retaining array order.
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _reduced(menu):
    _require(menu.count(BUILDER) == menu.count(END_TURN) == 1 and menu[0] == END_TURN,
             "expected one Builder and EndTurn at zero")
    index = menu.index(BUILDER)
    return menu[:index] + menu[index + 1:]


def _history(run):
    """Keep all feedback through Scout, stopping before the next index selection."""
    steps, report = run["steps"], run["report"]
    original = report["ledger"][:report["original_requests"]]
    proposal = [row["action"] for row in original]
    _require(len(original) == 10 and proposal[4:6] == [SCOUT, BUILDER] and
             all((r["plan"], r["offset"]) == (1, i) for i, r in enumerate(original)),
             "wrong original proposal")
    _require(len(steps) in (6, 7) and len(steps) == len(run["proofs"]) ==
             len(run["payments"]) == len(report["attempts"]), "incomplete step evidence")
    for i, step in enumerate(steps):
        selection, menu = step["selection"], step["menu"]
        index = selection["index"]
        _require(0 <= index < len(menu) == selection["prefix_len"] and menu[index] == step["action"],
                 "wrong menu selection")
        _require(report["attempts"][i] == {k: step[k] for k in ("action", "selection", "refused")},
                 "attempt feedback mismatch")
        _require((step["before"]["turn"], step["before"]["current"]) == (58, 0) and
                 (i == 0 or step["before"] == steps[i - 1]["after"]), "discontinuous prefix")
        if not selection["synthetic"]:
            _require((selection["plan"], selection["offset"], step["action"]) == (1, i, proposal[i]),
                     "wrong proposal selection")

    refused = steps[3]
    terms = run["proofs"][3]["effect"]
    before_scout = steps[4]["menu"]
    _require([i for i, s in enumerate(steps) if s["refused"]] == [3] and
             refused["action"] == PEACE and refused["before"] == refused["after"] and
             run["proofs"][3]["error"] == "invalid diplomatic deal" and
             terms["added"] is None and terms["before"] == terms["after"] and
             terms["after"]["at_war"] and not terms["after"]["pending_ids"] and
             refused["menu"] == before_scout + [PEACE] and PEACE not in before_scout, "wrong refusal")
    _require(run["proofs"][4]["effect"] == {"kind": "produce", "city": 5, "before": None,
                                           "after": {"unit": "scout"}}, "wrong Scout feedback")
    refreshed = steps[5]["menu"]
    _require([a for a in before_scout if a in CLOSED_BY_SCOUT] == CLOSED_BY_SCOUT and
             [a for a in before_scout if a not in CLOSED_BY_SCOUT] == refreshed, "wrong Scout menu")
    proof = {"base": len(refreshed), "eligible": [], "error": None, "effect": None}
    _require(run["proofs"][5] == proof, "wrong refreshed menu proof")
    prefix = {k: run[k][:5] for k in ("steps", "proofs", "payments")}
    return prefix, proposal, refreshed


def _purchase(step, payment):
    before, after = step["before"], step["after"]
    _require(payment and payment["city"] == BUILDER["city"] and payment["currency"] == "gold" and
             payment["debit"] == payment["price"] == before["gold"] - after["gold"] > 0,
             "wrong Builder payment")
    old_ids = {unit["id"] for unit in before["units"]}
    born = [unit for unit in after["units"] if unit["id"] not in old_ids]
    _require(len(born) == 1 and born[0]["id"] == payment["birth"] and
             (born[0]["owner"], born[0]["kind"], born[0]["formation"]) == (0, "builder", 0),
             "wrong Builder birth")


def _control(run, variant, arm):
    steps, report, payments = run["steps"], run["report"], run["payments"]
    ledger = report["ledger"]
    submitted = steps[5]["action"] == BUILDER
    _require((run["variant"], run["mask"], run["phase"], report["turn"]) == (variant, 3, "expanded", 58)
             and not run["automatic"], "wrong trial metadata")
    _require(submitted == (arm == "full") and len(steps) == (7 if submitted else 6) and
             steps[-1]["action"] == END_TURN and steps[-1]["selection"]["synthetic"] and
             not any(s["selection"]["synthetic"] for s in steps[:-1]), "wrong control arm")
    statuses = ["refused" if s["refused"] else "exact" for s in steps[:-1]]
    statuses += ["cancelled"] * (10 - len(statuses))
    _require([r["status"] for r in ledger[:10]] == statuses, "wrong original request dispositions")
    _require(payments[:5] == [None] * 5 and payments[-1] is None, "unexpected payment")
    payment = payments[5]
    if submitted:
        _purchase(steps[5], payment)
    else:
        _require(all(steps[5]["before"][k] == steps[5]["after"][k] for k in ("gold", "units")),
                 "unexpected Scout payment or birth")

    # Replanned requests precede the synthetic EndTurn. None were submitted.
    requests = ledger[report["original_requests"]:-1]
    replan = bool(requests)
    masked = [r for r in requests if r["status"] == "prevented"]
    _require(replan == (variant == "V1") and report["plans"] == (2 if replan else 1) and
             report["replan_requests"] == len(requests) and report["replan_decisions"] == 0 and
             report["prevented"] == len(masked) == int(replan), "wrong replan")
    if masked:
        repeat = {"plan": 2, "offset": 0, "action": steps[3]["action"], "status": "prevented"}
        _require(masked[0] == requests[0] == repeat, "wrong masked repeat")
        _require(all(r["plan"] == 2 and r["offset"] == n and r["status"] == "cancelled"
                     for n, r in enumerate(requests[1:], 1)), "unexpected replan disposition")
    return {"variant": variant, "arm": arm, "submitted": submitted,
            "payment": payment and payment["debit"], "birth": payment and payment["birth"],
            "replan": replan, "masked_repeat": bool(masked)}


def _summarize(trials):
    trials = sorted(trials, key=lambda t: t["variant"])
    _require([t["variant"] for t in trials] == ["V0", "V1"], "expected both variants once")
    prefix, proposal, menu = _history(trials[0]["scout"])
    controls, missing = [], []
    for trial in trials:
        for arm in ("scout", "full"):
            run = trial[arm]
            history, requests, refreshed = _history(run)
            _require(history == prefix, "mismatched prefix")
            _require(requests == proposal, "mismatched original proposal")
            _require(refreshed == menu, "mismatched refreshed menu")
            controls.append(_control(run, trial["variant"], arm))
            missing.append({"variant": trial["variant"], "arm": arm, "status": "unrun"})

    reduced = _reduced(menu)
    return {
        "scope": ("Task 29 pre-data eligibility and historical controls only. No evidence of "
                  "alternate behavior, actor binding or learner performance."),
        "receipt_sha256": DIGEST,
        "target": {"seed": 100123, "seat": 0, "branch": "blocked", "turn": 58, "mask": 3},
        "prefix": {"steps": len(prefix["steps"]), "through": proposal[4], "sha256": _digest(prefix),
                   "refused_offset": 3, "refusal": prefix["proofs"][3]["error"]},
        "proposal": {"count": len(proposal), "sha256": _digest(proposal), "builder_offset": 5},
        "scout": {"removed": CLOSED_BY_SCOUT, "builder_index_before": prefix["steps"][4]["menu"].index(BUILDER)},
        "menu": {"removed": proposal[5], "index": menu.index(BUILDER),
                 "original": {"count": len(menu), "sha256": _digest(menu)},
                 "reduced": {"count": len(reduced), "sha256": _digest(reduced)}},
        "controls": controls,
        "missing_offer": missing,
        "matched_L": False,
    }


def verify():
    return _summarize(_read_trials())


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2, sort_keys=True))
