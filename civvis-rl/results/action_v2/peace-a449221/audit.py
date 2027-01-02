"""Recount proposal order in the closed earned-balance study. No game or policy code."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path


INPUT = Path(__file__).resolve().parent.parent / "earned-c1a143c" / "receipts.txt.gz"
SHA256 = "fe8ee303e0c4b81505a47792ec87ce5173e1bb87a9fffab7a11eb26156f7a347"
PURCHASES = {"buy", "buy_building", "buy_district", "buy_plot"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def classify(actions, seat):
    """Use original offsets. A single frame can contain purchases on both sides."""
    def offset(kind):
        indices = [i for i, a in enumerate(actions) if a["type"] == kind]
        require(len(indices) <= 1, f"ambiguous {kind} position")
        return indices[0] if indices else None

    deal = offset("propose_deal")
    if deal is not None:
        expected = dict(type="propose_deal", player=1 - seat, give_gold=0.0, request_gold=0.0,
                        open_borders=False, friendship=False, peace=True, alliance=None)
        require(actions[deal] == expected and
                all(type(actions[deal][k]) is type(v) for k, v in expected.items()), "other diplomatic terms")
    buys = [i for i, a in enumerate(actions) if a["type"] in PURCHASES]
    return dict(peace=deal, dedication=offset("choose_dedication"), pantheon=offset("choose_pantheon"),
                before=[i for i in buys if deal is not None and i < deal],
                after=[i for i in buys if deal is not None and i > deal],
                without=buys if deal is None else [])


def counts(order, actions):
    before, after, without = (len(order[k]) for k in ("before", "after", "without"))
    peace, dedication, pantheon = order["peace"], order["dedication"], order["pantheon"]
    totals = Counter(frames=1, peace_frames=int(peace is not None),
                     dedication_frames=int(dedication is not None), pantheon_frames=int(pantheon is not None),
                     purchase_frames=int(before + after + without > 0), purchases=before + after + without,
                     both_sides_frames=int(before > 0 and after > 0), before=before, after=after, without=without)
    if peace is not None:
        totals["earlier_pantheon"] += int(pantheon is not None and pantheon < peace)
        if dedication is not None and dedication < peace:
            totals["earlier_dedication"] += 1
            totals["immediately_after_dedication"] += int(dedication + 1 == peace)
    for side in ("before", "after"):
        for i in order[side]:
            item = actions[i]
            name = item["unit"] if item["type"] == "buy" else item["type"].removeprefix("buy_")
            totals[f"{side}_{name}"] += 1
    return totals


def check_trials(trials, actions, seat):
    def peace(a):
        return a["type"] == "propose_deal" and a["peace"] is True

    expected = [(menu, variant) for menu in ("stock", "expanded") for variant in ("V0", "V1")]
    require([(r["phase"], r["variant"]) for r in trials] == expected, "different trial order")
    results = Counter(trials=len(trials), submitted_peace=0, offered_peace=0)
    for trial in trials:
        require(not trial["automatic"], "unexamined automatic actions")
        report = trial["report"]
        entries = [e for e in report["ledger"] if e["status"] != "synthetic"]
        require([e["action"] for e in entries if e["plan"] == 1] == actions, "different initial proposal")
        for plan in range(1, report["plans"] + 1):
            frame = [e for e in entries if e["plan"] == plan]
            pos = classify([e["action"] for e in frame], seat)["peace"]
            require(pos is not None and frame[pos]["status"] == "cancelled", "different peace disposition")
            results["initial_cancelled" if plan == 1 else "retry_cancelled"] += 1
        for step in trial["steps"]:
            results["menus"] += 1
            results["offered_peace"] += sum(peace(a) for a in step["menu"])
            results["submitted_peace"] += peace(step["action"])
            for name in ("choose_dedication", "choose_pantheon"):
                results["menus_with_" + name] += int(any(a["type"] == name for a in step["menu"]))
    return results


def summarize():
    data = gzip.decompress(INPUT.read_bytes())
    require(sha256(data).hexdigest() == SHA256, "changed signed excerpt")
    passive, selected, runs, decisions = Counter(), Counter(), [], []
    for line in data.splitlines():
        require(line.startswith(b"av2_earned case "), "unknown record")
        case = json.loads(line.removeprefix(b"av2_earned case "))
        for branch in case["branches"]:
            key = dict(seed=case["seed"], seat=case["seat"], branch=branch["branch"])
            search = branch["search"]
            if search is None:
                runs.append(dict(key, reason="terrain"))
                continue
            history = Counter()
            first = None
            for row in search["observations"]:
                frame, trials = row["frame"], row["trials"]
                if frame is None:
                    require(not trials and row["state"]["turn"] < 18, "unobserved trial")
                    continue
                require(frame["view"] == row["state"]["view"] and not frame["overflow"] and
                        all(req["target"] is None for req in frame["requests"]), "ambiguous frame")
                actions = [req["action"] for req in frame["requests"]]
                order = classify(actions, case["seat"])
                if first is None and order["peace"] is not None:
                    first = row["state"]["turn"]
                summary = counts(order, actions)
                history.update(summary)
                if trials:
                    selected.update(summary)
                    selected.update(check_trials(trials, actions, case["seat"]))
                    decisions.append(dict(key, turn=row["state"]["turn"], **order,
                                          sequence=[a["type"] for a in actions]))
            runs.append(dict(key, first_peace_turn=first, counts=history))
            passive.update(history)
    return dict(scope="retrospective engineering", promotion="HOLD", receipts_sha256=SHA256,
                passive=passive, selected=selected, histories=runs, decisions=decisions)


if __name__ == "__main__":
    print(json.dumps(summarize(), indent=2, sort_keys=True))
