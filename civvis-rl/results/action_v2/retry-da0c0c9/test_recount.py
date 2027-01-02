"""Synthetic retry outcomes on the published first plans and offers."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from recount import recount


DECISIONS = [("blocked", 57), ("blocked", 58), ("open", 57)]
ARMS = ("stop", "scout", "full")
END = {"type": "end_turn"}


def encode(cases):
    return "".join("av2_retry case " + json.dumps(case, separators=(",", ":")) + "\n"
                   for case in cases)


def historical_cases():
    def first(folder):
        path = Path(__file__).resolve().parents[1] / folder / "receipts.txt.gz"
        with gzip.open(path, "rt") as stream:
            return json.loads(next(stream).split(" ", 2)[2])

    accord = first("accord-7cca004")
    purchase = first("purchase-88fdd96")
    cases = []
    for pair in purchase["trials"]:
        if pair["variant"] != "V1":
            continue
        branch, turn, mask = (pair[k] for k in ("branch", "turn", "mask"))
        stop, = [t for b in accord["branches"] if b["branch"] == branch
                 for d in b["decisions"] if d["turn"] == turn
                 for t in d["trials"] if t["mask"] == mask and t["variant"] == "V1"]
        case = dict(turn=turn, mask=mask, view=stop["steps"][0]["before"]["view"],
                    stop=stop, scout=pair["scout"], full=pair["full"])
        for arm in ARMS:
            run = case[arm]
            run["work"] = None
            run["frames"] = [
                dict(view=run["steps"][idx]["before"]["view"], overflow=False,
                     requests=[dict(action=deepcopy(e["action"]), target=None) for e in run["report"]["ledger"]
                               if e["plan"] == number and e["status"] != "synthetic"])
                for number, idx in ((1, 0), (2, -1))
            ]
        cases.append(case)
    return cases


def post(before, **changes):
    after = deepcopy(before)
    after.update(length=before["length"] + 1, **changes)
    for key in ("log", "game", "view"):
        after[key] = f'{after["length"]:0{len(before[key])}x}'
    return after


def retry(control, status="exact", *, automatic=False, last_charge=False):
    """Replace the indexed close with one invented action and a new close."""
    t = deepcopy(control)
    report = t["report"]
    ledger = report["ledger"]
    target = ledger[report["original_requests"] + 1]
    target["status"] = status
    action = target["action"]
    kind = action["type"]
    failed = status == "refused"
    frame = t["steps"].pop()
    before, menu = frame["before"], frame["menu"]
    after = deepcopy(before) if failed else post(before)
    for records in (t["payments"], t["proofs"], report["attempts"]):
        records.pop()

    def add(request, old, new, error=None, effect=None, payment=None, work=None):
        choice = dict(index=menu.index(request["action"]), prefix_len=len(menu), plan=2,
                      offset=request["offset"], synthetic=request["action"] == END, expansion=False)
        attempt = dict(selection=choice, action=request["action"], refused=error is not None)
        report["attempts"].append(attempt)
        t["steps"].append(dict(attempt, before=old, after=new, menu=menu))
        t["proofs"].append(dict(base=len(menu), eligible=[], error=error, effect=effect))
        t["payments"].append(payment)
        if work is not None:
            t["work"] = work

    effect = payment = work = None
    report.update(replan_decisions=1, unusable=0, recovered=int(status == "exact"),
                  cancelled=report["cancelled"] - 1, unchanged=int(failed and not automatic))
    if kind == "produce":
        effect = dict(kind=kind, city=5, before=None, after=None if failed else action["item"])
    if kind in ("buy", "buy_plot"):
        plot = kind == "buy_plot"
        price = 25.0 if plot else 108.0
        debit = 0.0 if failed else price
        after["gold"] -= debit
        tile = dict(owned_tiles=[False, not failed], owner_city=[None, None if failed else 5])
        payment = dict(price=price, city=5, currency="gold", debit=debit, population=[5, 5],
                       plot=tile if plot else None, birth=None)
        if not plot and not failed:
            payment["birth"] = 71
            after["units"].append(dict(id=71, owner=0, kind="builder", pos=[16, 5],
                                       formation=0, linked_to=None, moves=2.0))
            report["bindings"] = int(status in ("exact", "roster_changed"))
            report["ambiguous"] = int(status == "ambiguous_buy")
    if kind in ("move", "improve"):
        actor = after["units"][-1]
        origin = actor["pos"]
        if kind == "improve":
            start = dict(improvement=None, charges=1 if last_charge else 3)
            finish = dict(improvement="farm", charges=None if last_charge else 2)
            work = dict(unit=7, pos=origin, owner_city=5, before=start,
                        after=start if failed else finish)
        if not failed:
            if kind == "improve" and last_charge:
                after["units"].pop()
            else:
                actor.update(pos=action.get("to", origin), moves=1.0 if kind == "move" else 0.0)
                report["movements"] = [{
                    "turn": before["turn"], "unit": actor["id"], "kind": "builder",
                    "from": origin, "to": actor["pos"], "remaining": actor["moves"],
                    "previous_link": None, "linked_to": None,
                }]
                report["forgotten_moves"] = int(kind == "move")
    add(target, before, after, "refused" if failed else None, effect, payment, work)
    closed = post(after, current=1)
    if automatic:
        ledger.pop()
        report["synthetic"] = 0
        for entry in ledger[report["original_requests"] + 2:]:
            entry["status"] = "advanced"
        t["automatic"] = [dict(action=END, refused=False, before=after, after=closed)]
    else:
        menu = [a for a in menu if a != action and not (kind == "produce" and not failed
                                                        and a["type"] == "produce")]
        add(ledger[-1], after, closed)
    return t


class RecountTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.controls = historical_cases()
        cases = deepcopy(cls.controls)
        for case in cases:
            for arm in ARMS:
                case[arm] = retry(case[arm])
        cls.text = encode(cases)

    def test_order_and_exact_rows(self):
        rows = recount(self.text.rstrip("\n"))
        expected = []
        for branch, turn in DECISIONS:
            t58 = turn == 58
            for mask in (3, 7):
                for j, arm in enumerate(ARMS):
                    buy = arm == "scout"
                    full = arm == "full"
                    target = self.controls[len(expected) // 3][arm]["report"]
                    action = target["ledger"][target["original_requests"] + 1]["action"]
                    expected.append(dict(
                        branch=branch, turn=turn, mask=mask, arm=arm, attempts=6+j,
                        cancelled=(11 if t58 else 9) - 2*j, recovered=1, submitted=True,
                        index=([8, 23, 8] if t58 else [15, 28, 13])[j], status="exact",
                        action=action, scout_queued=arm == "stop", debit=(108 if t58 else 25) if buy else 0,
                        plot=[18, 4] if buy and not t58 else None, birth=71 if buy and t58 else None,
                        farm=[13 if branch == "blocked" else 14, 5] if full and not t58 else None,
                        moved=33 if full and t58 else None, destination=[16, 4] if full and t58 else None))
        self.assertEqual(rows, expected)

    def test_cancellation_and_refusal_keep_all_histories_without_prefix_credit(self):
        for submitted in (False, True):
            cases = deepcopy(self.controls)
            if submitted:
                for case in cases:
                    for arm in ARMS:
                        case[arm] = retry(case[arm], "refused")
            rows = recount(encode(cases))
            self.assertEqual(len(rows), 18)
            for i, row in enumerate(rows):
                self.assertIs(row["submitted"], submitted)
                self.assertEqual(row["status"], "refused" if submitted else "cancelled")
                self.assertEqual(row["attempts"], 5 + i % 3 + int(submitted))
                self.assertIs(row["index"] is not None, submitted)
                self.assertEqual((row["recovered"], row["debit"], row["scout_queued"]), (0, 0, False))
                for field in ("plot", "birth", "farm", "moved", "destination"):
                    self.assertIsNone(row[field])

    def test_failed_projection_keeps_real_effects_and_automatic_close_is_not_indexed(self):
        cases = deepcopy(self.controls)
        for i, arm, status in [(0, "stop", "city_changed"), (0, "scout", "projection_changed"),
                               (0, "full", "sighting"), (2, "scout", "ambiguous_buy"),
                               (2, "full", "roster_changed"), (3, "scout", "roster_changed")]:
            cases[i][arm] = retry(cases[i][arm], status, automatic=True, last_charge=True)
        cases[0]["full"]["work"]["after"]["extra"] = 1
        cases[0]["scout"]["extra"] = {"debit": 999}
        rows = recount(encode(cases))
        for i in (0, 1, 2, 7, 8, 10):
            self.assertEqual((rows[i]["attempts"], rows[i]["recovered"]), (5+i % 3, 0))
        self.assertTrue(rows[0]["scout_queued"])
        self.assertEqual(rows[1]["plot"], [18, 4])
        self.assertEqual(rows[2]["farm"], [13, 5])
        for i in (7, 10):
            self.assertEqual((rows[i]["birth"], rows[i]["debit"]), (71, 108))
        self.assertEqual((rows[8]["moved"], rows[8]["destination"]), (33, [16, 4]))

    def test_no_effect_cannot_hide_spent_movement_points(self):
        cases = deepcopy(self.controls)
        t = cases[2]["full"] = retry(cases[2]["full"], "no_effect")
        step, close = t["steps"][-2:]
        step["after"]["view"] = step["before"]["view"]
        step["after"]["units"] = deepcopy(step["before"]["units"])
        close["after"]["units"] = deepcopy(step["after"]["units"])
        report = t["report"]
        report.update(unchanged=1, forgotten_moves=0, movements=[])
        row = recount(encode(cases))[8]
        self.assertTrue(row["submitted"])
        self.assertIsNone(row["moved"])
        self.assertIsNone(row["destination"])
        for state in (step["after"], close["after"]):
            state["units"][-1]["moves"] = 1.0
        report["movements"] = [{"turn": 58, "unit": 33, "kind": "builder",
                                "from": [16, 5], "to": [16, 5], "remaining": 1.0,
                                "previous_link": None, "linked_to": None}]
        with self.assertRaises(ValueError):
            recount(encode(cases))

    def test_aligned_but_wrong_physical_effects(self):
        for change in ("extra birth", "wrong mover", "missing actor", "unpaid", "refused charge"):
            cases = deepcopy(self.controls)
            i = 0 if change in ("missing actor", "refused charge") else 2
            arm = "scout" if change in ("extra birth", "unpaid") else "full"
            status = "refused" if change == "refused charge" else "exact"
            t = cases[i][arm] = retry(cases[i][arm], status)
            step, close = t["steps"][-2:]
            new = step["after"]
            if change == "extra birth":
                new["units"].append(dict(new["units"][-1], id=72))
            elif change == "wrong mover":
                new["units"][1] = deepcopy(step["before"]["units"][1])
                new["units"][0].update(pos=[16, 4], moves=1.0)
                t["report"]["movements"][0].update({"from": [15, 5], "unit": 2, "kind": "warrior"})
            elif change == "missing actor":
                new["units"].pop()
                t["report"]["movements"] = []
            elif change == "unpaid":
                new["gold"] = step["before"]["gold"]
                t["payments"][-2].update(price=0.0, debit=0.0)
            else:
                t["work"]["after"] = dict(improvement=None, charges=2)
            close["after"] = post(new, current=1)
            with self.subTest(change=change), self.assertRaises(ValueError):
                recount(encode(cases))

    def test_both_tracked_streams_are_authenticated(self):
        read = Path.read_bytes
        for name in ("accord-7cca004", "purchase-88fdd96"):
            def change(path):
                return b"changed" if path.parent.name == name else read(path)
            with self.subTest(name=name), patch.object(Path, "read_bytes", change):
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    recount(self.text)

    def test_framing_and_identity(self):
        lines = self.text.splitlines()
        for text in (self.text + "\n", "\n".join(lines[:-1]), "\n".join(lines[::-1]),
                     self.text.replace("av2_retry", "av2_purchase", 1),
                     self.text.replace('"mask":3', '"mask":7,"mask":3', 1),
                     self.text.replace('"mask":3', '"mask":3.0', 1),
                     self.text.replace('"turn":57', '"turn":NaN', 1),
                     self.text.replace('"turn":57', '"turn":1e999', 1),
                     self.text.replace('"view":"', '"view":"bad', 1)):
            with self.assertRaises(ValueError):
                recount(text)

    def test_fresh_proposal_metadata_and_cancelled_tail(self):
        for key in ("absent", "overflow", "reused", "conditional", "changed tail"):
            cases = deepcopy(self.controls)
            run = cases[0]["full"]
            first, second = run["frames"]
            if key == "absent":
                del run["frames"]
            elif key == "overflow":
                second["overflow"] = True
            elif key == "reused":
                second["view"] = first["view"]
            elif key == "conditional":
                second["requests"][1]["target"] = 3
            else:
                second["requests"].pop()
            with self.subTest(change=key), self.assertRaises(ValueError):
                recount(encode(cases))

    def test_tampering(self):
        for i, arm, path, bad in [
            (0, "stop", "mask", 7), (0, "stop", "phase", "stock"), (0, "scout", "variant", "V0"),
            (0, "full", "steps.3.refused", False), (0, "scout", "proofs.3.effect.after.at_war", False),
            (0, "full", "report.attempts.3.selection.index", 0), (0, "stop", "proofs.3.error", None),
            (0, "full", "payments.5.debit", 0), (0, "full", "work", {}),
            (0, "scout", "steps.5.before.view", "wrong"), (0, "stop", "steps.4.menu.0", {}),
            (0, "stop", "report.ledger.9.status", "refused"), (0, "full", "report.ledger.7.action.unit", 8),
            (0, "full", "report.ledger.11.action.unit", 8), (0, "full", "report.ledger.11.status", "exact"),
            (0, "full", "report.ledger.10.status", "cancelled"), (0, "stop", "report.plans", 3),
            (0, "stop", "report.commits", 1), (0, "stop", "report.rollbacks", 1),
            (0, "stop", "report.prevented", 2), (0, "stop", "report.recovered", True),
            (0, "stop", "report.cancelled", 10), (0, "stop", "report.replan_decisions", 2),
            (0, "stop", "report.replan_requests", 5), (0, "stop", "steps.4.selection.index", -1),
            (0, "stop", "report.attempts.4.selection.offset", 0), (0, "stop", "proofs.4.base", 0),
            (0, "stop", "proofs.4.effect.after.unit", "builder"), (0, "stop", "proofs.4.effect.city", 6),
            (0, "stop", "proofs.4.effect.before", {"unit": "scout"}), (0, "stop", "steps.4.after.gold", 0),
            (0, "scout", "payments.5.price", 1), (0, "scout", "payments.5.plot.owned_tiles.1", 1),
            (0, "scout", "payments.5.plot.owner_city.1", 4), (0, "scout", "payments.5.birth", 7),
            (0, "scout", "steps.5.after.faith", 1), (0, "scout", "payments.5.currency", "faith"),
            (0, "full", "work.before.charges", True), (0, "full", "work.after.charges", None),
            (0, "full", "work.after.improvement", "mine"), (0, "full", "work.owner_city", 6),
            (0, "full", "work.unit", 2), (0, "full", "work.pos", [14, 5]),
            (0, "full", "report.movements", []), (0, "full", "report.forgotten_moves", 1),
            (2, "scout", "payments.5.birth", 2), (2, "scout", "report.bindings", 0),
            (2, "scout", "steps.5.after.units.1.owner", 1), (2, "scout", "steps.5.after.units.1.kind", "scout"),
            (2, "full", "report.movements.0.unit", 2), (2, "full", "report.forgotten_moves", 0),
            (2, "full", "steps.6.after.units.1.pos", [16, 5]), (2, "full", "steps.6.action.unit", 1048576),
            (2, "full", "steps.7.before.log", "wrong"), (2, "full", "steps.7.after.units.1.pos", [16, 5]),
            (2, "full", "payments.7", {}), (2, "full", "proofs.7.effect", {}), (2, "full", "work", {}),
        ]:
            with self.subTest(arm=arm, path=path):
                cases = [json.loads(line.split(" ", 2)[2]) for line in self.text.splitlines()]
                node = cases[i][arm]
                *keys, field = [int(k) if k.isdigit() else k for k in path.split(".")]
                for key in keys:
                    node = node[key]
                node[field] = bad
                with self.assertRaises(ValueError):
                    recount(encode(cases))

    def test_work_must_belong_to_an_indexed_improvement(self):
        cases = deepcopy(self.controls)
        cases[0]["full"]["work"] = retry(cases[0]["full"])["work"]
        with self.assertRaises(ValueError):
            recount(encode(cases))

    def test_extra_attempt_or_second_close(self):
        for change in ("retry", "automatic", "peace", "mask"):
            cases = deepcopy(self.controls)
            t = cases[2]["scout"] = retry(cases[2]["scout"])
            if change == "retry":
                for records in (t["steps"], t["payments"], t["proofs"], t["report"]["attempts"]):
                    records.insert(-1, records[-2])
            elif change == "automatic":
                t["automatic"].append(t["steps"][-1])
            else:
                t["steps"][-1]["menu"][1] = t["steps"][3 if change == "peace" else 4]["action"]
            with self.subTest(change=change), self.assertRaises(ValueError):
                recount(encode(cases))
