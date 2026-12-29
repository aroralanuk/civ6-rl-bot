"""Recount indexed orders and immediate effects from the two raw excerpts."""
from collections import Counter
import gzip
from hashlib import sha256
from itertools import product
import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
EARNED = "fe8ee303e0c4b81505a47792ec87ce5173e1bb87a9fffab7a11eb26156f7a347"
ASSIGNMENTS = tuple(product(range(8), ("V0", "V1")))
BUY = {"buy": "unit", "buy_plot": "plot", "buy_building": "building", "buy_district": "district"}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def cases(folder, prefix, digest):
    raw = gzip.decompress((folder / "receipts.txt.gz").read_bytes())
    check(sha256(raw).hexdigest() == digest, f"wrong digest for {folder.name}")
    lines = raw.splitlines()
    check(len(lines) == 4 and all(line.startswith(prefix) for line in lines), "wrong case lines")
    return [json.loads(line[len(prefix):]) for line in lines]


def pending(action, effect, seat, turn, refused):
    old, new = effect["before"], effect["after"]
    terms = dict(peace=True, give_gold=0, request_gold=0, open_borders=False, friendship=False, alliance=None)
    rival, deal = action["player"], old["next_deal_id"]
    check(rival != seat and action == dict(terms, type="propose_deal", player=rival), "peace terms")
    if refused:
        check(effect["added"] is None and new == old, "refused peace changed state")
        return False
    expected = {**terms, "from": seat, "to": rival, "id": deal, "expires": turn + effect["duration"],
                "defensive_pact": False, "joint_war_target": None, "promise": None, "demand": False}
    check(effect["added"] == expected and deal not in old["pending_ids"]
          and new["pending_ids"] == old["pending_ids"] + [deal] and new["next_deal_id"] == deal + 1
          and old["at_war"] and new["at_war"] and new["peace_until"] is None, "pending peace at war")
    return True


def roster(state):
    units = {u["id"]: u for u in state["units"]}
    check(len(units) == len(state["units"]), "duplicate unit")
    return units


def purchase(step, payment, seat, paid, counts):
    action, before, after = step["action"], step["before"], step["after"]
    currency = action.get("currency", "gold")
    check(payment["city"] == action["city"] and currency == payment["currency"] in ("gold", "faith")
          and before[currency] - after[currency] == payment["debit"] > 0
          and before[currency] - payment["price"] == after[currency], "purchase debit")
    field = BUY[action["type"]]
    if field == "unit":
        units = roster(after)
        uid = payment["birth"]
        check(units.keys() - roster(before).keys() == {uid} and uid not in paid, "paid birth")
        unit = units[uid]
        check(unit["owner"] == seat and unit["kind"] == action["unit"]
              and unit["formation"] == action["formation"], "paid unit")
        paid[uid] = unit
    elif field == "plot":
        check(payment["price"] == action["cost"] and payment["plot"] == {
            "owner_city": [None, action["city"]], "owned_tiles": [False, True]}, "plot acquisition")
    # Building and district ownership checks are internal to the Rust writer.
    item = "plot" if field == "plot" else action[field]
    counts["paid"] += 1
    counts["paid_" + item] += 1


def pantheon(step, effect, seat, counts):
    before, after = step["before"], step["after"]
    old, new = effect["before"], effect["after"]
    check(old["pantheon"] is None and new["pantheon"] == step["action"]["belief"]
          and old["faith"] == before["faith"] and new["faith"] == after["faith"]
          == before["faith"] - effect["cost"], "pantheon")
    units = roster(after)
    births = sorted(units.keys() - roster(before).keys())
    grants = [{k: units[i][k] for k in ("id", "owner", "kind", "pos")} for i in births]
    check(grants == effect["free_births"] and all(g["owner"] == seat for g in grants), "free births")
    counts["pantheons"] += 1
    counts["free_births"] += len(grants)
    for grant in grants:
        counts["free_" + grant["kind"]] += 1


def measure(run, state, seat, counts):
    paid, moves = {}, {}
    # An expanded MoveTo can submit several indexed moves for one request.
    goals = {(e["plan"], e["offset"]): e["action"]["to"] for e in run["report"]["ledger"]
             if e["action"]["type"] in ("move", "move_to")}
    counts["runs"] += 1
    for step, proof, payment in zip(run["steps"], run["proofs"], run["payments"], strict=True):
        action, before, after = step["action"], step["before"], step["after"]
        selection = step["selection"]
        kind, index = action["type"], selection["index"]
        check(before == state and 0 <= index < selection["prefix_len"] == len(step["menu"])
              and step["menu"][index] == action, "indexed order")
        refused = step["refused"]
        check(refused == (proof["error"] is not None) and after["length"] == state["length"] + 1 - refused,
              "application record")
        counts["indexed"] += 1
        counts["refused"] += refused
        state = after
        effect = proof["effect"]
        if kind in ("propose_deal", "choose_dedication", "choose_pantheon", "produce"):
            check(effect["kind"] == kind, "wrong effect")
        if kind == "propose_deal":
            counts["peace_submitted"] += 1
            counts["peace_pending"] += pending(action, effect, seat, before["turn"], refused)
        elif refused:
            continue
        elif kind == "choose_dedication":
            old, new = effect["before"], effect["after"]
            check(action["dedication"] not in old["dedications"]
                  and sorted(new["dedications"]) == sorted(old["dedications"] + [action["dedication"]])
                  and new["dedication_choices"] == old["dedication_choices"] - 1, "dedication")
            counts["dedications"] += 1
        elif kind == "choose_pantheon":
            pantheon(step, effect, seat, counts)
        elif kind == "produce":
            check(effect["city"] == action["city"] and effect["after"] == action["item"], "production front")
        elif kind in BUY:
            purchase(step, payment, seat, paid, counts)
        elif kind in ("move", "move_to") and action["unit"] in paid:
            uid = action["unit"]
            start, end = roster(before)[uid], roster(after).get(uid)
            if end and start["owner"] == end["owner"] == seat and end["pos"] != start["pos"]:
                moves.setdefault(uid, []).append(end["pos"])
                counts["paid_moves"] += 1
                counts["paid_goals"] += end["pos"] == goals[selection["plan"], selection["offset"]]
                counts["moves_" + paid[uid]["kind"]] += 1
    counts["moved_units"] += len(moves)
    # Close the observation before any turn advance, including automatic EndTurn.
    last = run["steps"][-1]
    final = last["before"] if last["action"]["type"] == "end_turn" else last["after"]
    uid = next((i for i, u in paid.items() if u["kind"] == "settler"), None)
    path = moves.get(uid, [])
    endpoint = roster(final).get(uid, {}).get("pos")
    return dict(id=uid, birth=paid.get(uid, {}).get("pos"), moves=len(path), endpoint=endpoint,
                arrived=bool(path) and path[-1] == endpoint == [3, 10])


def assignments(anchor, decision):
    check(anchor["state"]["turn"] == decision["turn"], "decision order")
    controls = {r["variant"]: r for r in anchor["trials"] if r["phase"] == "expanded"}
    orders = [r["action"] for r in anchor["frame"]["requests"]]
    for (mask, variant), run in zip(ASSIGNMENTS, decision["trials"], strict=True):
        check((run["mask"], run["variant"], run["phase"]) == (mask, variant, "expanded"), "assignment order")
        control = controls[variant]
        first = [e["action"] for e in run["report"]["ledger"]
                 if e["plan"] == 1 and e["status"] != "synthetic"]
        check(first == orders and run["steps"][0]["menu"] == control["steps"][0]["menu"], "initial decision")
        if mask == 0:
            original = {k: v for k, v in run.items() if k not in ("mask", "proofs")}
            check(json.dumps(original, sort_keys=True) == json.dumps(control, sort_keys=True),
                  "changed Expanded control")
        yield mask, variant, run


def recount(expected_sha256):
    old = cases(HERE.parent / "earned-c1a143c", b"av2_earned case ", EARNED)
    new = cases(HERE, b"av2_accord case ", expected_sha256)
    empty = Counter(runs=0, indexed=0, refused=0, peace_submitted=0, peace_pending=0, dedications=0,
                    pantheons=0, free_births=0, paid=0, paid_moves=0, paid_goals=0, moved_units=0)
    cells = {f"{mask}_{variant}": empty.copy() for mask, variant in ASSIGNMENTS}
    decisions = excluded = 0
    settlers = []
    for key, prior, case in zip(product((100123, 100139), (0, 1)), old, new, strict=True):
        check((prior["seed"], prior["seat"]) == key == (case["seed"], case["seat"]), "case order")
        for name, a, b in zip(("blocked", "open"), prior["branches"], case["branches"], strict=True):
            check(a["branch"] == name == b["branch"], "branch order")
            if a["search"] is None:
                check(b["decisions"] == [], "terrain exclusion")
                excluded += 1
                continue
            anchors = [row for row in a["search"]["observations"] if row["trials"]]
            for anchor, decision in zip(anchors, b["decisions"], strict=True):
                decisions += 1
                for mask, variant, run in assignments(anchor, decision):
                    result = measure(run, anchor["state"], key[1], cells[f"{mask}_{variant}"])
                    if key == (100123, 1):
                        settlers.append(dict(branch=name, turn=decision["turn"], mask=mask,
                                             variant=variant, **result))
    check(decisions == 9 and excluded == 2, "assignment coverage")
    totals = Counter()
    for counts in cells.values():
        totals.update(counts)
    return dict(decisions=decisions, excluded=excluded, totals=totals, cells=cells, settlers=settlers)


if __name__ == "__main__":
    report = json.loads((HERE / "report.json").read_bytes())
    print(json.dumps(recount(report["receipts_sha256"]), sort_keys=True, indent=2))
