"""Synthetic continuations of the tracked Accord controls. No run inputs."""

import gzip
import json
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from recount import check_payment, recount


END = {"type": "end_turn"}
CASES = [(100123, 0), (100123, 1), (100139, 0), (100139, 1)]


def encode(cases):
    return "".join("av2_purchase case " + json.dumps(c, separators=(",", ":")) + "\n"
                   for c in cases)


def fork(control, arm, outcome="paid", later=False):
    """Replace the control's synthetic close with invented indexed orders."""
    trial = deepcopy(control)
    report = trial["report"]
    ledger = report["ledger"]
    close = ledger.pop()
    menu = trial["steps"].pop()["menu"]
    trial["proofs"].pop()
    trial["payments"].pop()
    report["attempts"].pop()
    scout, purchase = ledger[4]["action"], ledger[5]["action"]

    def append(request, *, effect=None, payment=None, error=None, newborn=None):
        action = request["action"]
        selection = dict(index=menu.index(action), prefix_len=len(menu), expansion=False,
                         plan=request["plan"], offset=request["offset"],
                         synthetic=request["status"] == "synthetic")
        attempt = dict(action=action, selection=selection, refused=error is not None)
        before = trial["steps"][-1]["after"]
        after = deepcopy(before)
        if not error:
            after["length"] += 1
            for key in ("game", "log", "view"):
                after[key] = f'{after["length"]:0{len(before[key])}x}'
            if payment:
                after["gold"] -= payment["debit"]
            if newborn:
                after["units"].append(newborn)
            if action == END:
                after["current"] = 1
        report["attempts"].append(attempt)
        trial["steps"].append(dict(attempt, before=before, after=after, menu=menu.copy()))
        trial["proofs"].append(dict(base=len(menu), eligible=[], effect=effect, error=error))
        trial["payments"].append(payment)
        if error:
            menu.remove(action)

    failed = outcome == "scout_refused"
    ledger[4]["status"] = "refused" if failed else "exact"
    queue = dict(kind="produce", city=5, before=None, after=None if failed else scout["item"])
    append(ledger[4], effect=queue, error="rejected" if failed else None)
    if not failed:
        menu = [a for a in menu if a["type"] != "produce"]
    if outcome == "missing":
        menu.remove(purchase)
        menu.append(dict(purchase, cost=35.0) if purchase["type"] == "buy_plot"
                    else dict(purchase, formation=1))
    if later:
        # A new, successful V1 plan buys the very same item at offset zero.
        del ledger[report["original_requests"]:]
        ledger.extend([dict(plan=2, offset=0, status="exact", action=purchase),
                       dict(plan=2, offset=1, status="exact", action=END)])
        report.update(replan_requests=2, replan_decisions=2, recovered=1, commits=1,
                      rollbacks=1, prevented=0, synthetic=0, unchanged=0, unusable=0)
    if later or (arm == "full" and outcome in ("paid", "refused", "sighting")):
        request = ledger[-2] if later else ledger[5]
        refused = outcome == "refused"
        request["status"] = outcome if outcome != "paid" else "exact"
        is_plot = purchase["type"] == "buy_plot"
        price = purchase.get("cost", 96.0)
        tile = dict(owner_city=[None, None if refused else 5], owned_tiles=[False, not refused])
        birth = None if is_plot or refused else 42
        unit = birth and dict(id=birth, owner=0, kind="builder", formation=0,
                              pos=[16, 5], moves=2.0, linked_to=None)
        charge = dict(city=5, price=price, debit=0.0 if refused else price, currency="gold",
                      plot=tile if is_plot else None, birth=birth, population=[4, 4])
        append(request, payment=charge, newborn=unit, error="rejected" if refused else None)
        if not refused:
            menu.remove(purchase)
        if birth and request["status"] == "exact":
            report["bindings"] = 1
        if later and birth:
            # The second plan has its own projected handle for the actual birth.
            move = dict(type="move", unit=birth, to=[15, 6])
            menu.append(move)
            ledger[-1]["offset"] = 2
            ledger.insert(-1, dict(plan=2, offset=1, status="exact", action=dict(move, unit=1 << 20)))
            append(dict(ledger[-2], action=move))
            trial["steps"][-1]["after"]["units"][-1].update(pos=move["to"], moves=0.0)
            movement = {"turn": trial["steps"][-1]["before"]["turn"], "unit": birth,
                        "kind": "builder", "from": [16, 5], "to": move["to"], "remaining": 0.0,
                        "previous_link": None, "linked_to": None}
            report.update(replan_requests=3, replan_decisions=3, commits=0, rollbacks=2,
                          movements=[movement], forgotten_moves=1)
    if not later:
        ledger.append(close)
    append(ledger[-1])
    report["cancelled"] = sum(r["status"] == "cancelled" for r in ledger)
    return trial


def panel():
    cases = [dict(seat=seat, seed=seed, trials=[]) for seed, seat in CASES]
    path = Path(__file__).resolve().parents[1] / "accord-7cca004" / "receipts.txt.gz"
    with gzip.open(path, "rt") as f:
        original = json.loads(next(f).split(" ", 2)[2])
    controls = []
    for branch in original["branches"]:
        for decision in branch["decisions"]:
            if decision["turn"] not in (57, 58):
                continue
            for i in (6, 7, 14, 15):
                control = decision["trials"][i]
                controls.append(control)
                cases[0]["trials"].append(dict(
                    variant=control["variant"], mask=control["mask"], turn=decision["turn"],
                    branch=branch["branch"], scout=fork(control, "scout"), full=fork(control, "full")))
    return cases, controls


class RecountTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases, cls.controls = panel()

    def test_all_rows_and_control_counts(self):
        rows = recount(encode(self.cases))
        self.assertEqual(len(rows), 36)
        for i, trial in enumerate(self.cases[0]["trials"]):
            plans = 1 if trial["variant"] == "V0" else 2
            for j, arm in enumerate(("stop", "scout", "full")):
                paid = arm == "full"
                plot = paid and trial["turn"] == 57
                self.assertEqual(rows[3 * i + j], dict(
                    seed=100123, seat=0, branch=trial["branch"], turn=trial["turn"],
                    mask=trial["mask"], variant=trial["variant"], arm=arm, attempts=5 + j,
                    plans=plans, refusals=1, commits=0, rollbacks=plans, scout_queued=j > 0,
                    offered=True if j else None, submitted=paid, debit=25 if plot else 96 if paid else 0,
                    birth=42 if paid and not plot else None, plot=plot, later_paid=0))

    def test_absent_exact_item_or_production_refused(self):
        for outcome in ("missing", "scout_refused"):
            cases = deepcopy(self.cases)
            for i in (0, 4):
                for arm in ("scout", "full"):
                    cases[0]["trials"][i][arm] = fork(self.controls[i], arm, outcome)
            rows = recount(encode(cases))
            for i in (1, 2, 13, 14):
                self.assertIs(rows[i]["offered"], False if outcome == "missing" else None)
                self.assertIs(rows[i]["scout_queued"], outcome == "missing")
                self.assertFalse(rows[i]["submitted"])
                self.assertEqual(rows[i]["debit"], 0)

    def test_refusal_and_interrupted_but_paid(self):
        cases = deepcopy(self.cases)
        for i, outcome in [(0, "refused"), (4, "refused"), (8, "sighting")]:
            cases[0]["trials"][i]["full"] = fork(self.controls[i], "full", outcome)
        rows = recount(encode(cases).rstrip("\n"))
        for i in (2, 14):
            self.assertTrue(rows[i]["submitted"])
            self.assertEqual(rows[i]["refusals"], 2)
            self.assertEqual(rows[i]["debit"], 0)
            self.assertFalse(rows[i]["plot"])
            self.assertIsNone(rows[i]["birth"])
        self.assertTrue(rows[26]["plot"])

    def test_fresh_payment_cannot_be_credited_to_refused_plan(self):
        cases = deepcopy(self.cases)
        for arm in ("scout", "full"):
            cases[0]["trials"][1][arm] = fork(self.controls[1], arm, later=True)
        for row in recount(encode(cases))[4:6]:
            self.assertEqual((row["plans"], row["rollbacks"], row["commits"]), (2, 1, 1))
            self.assertTrue(row["offered"])
            self.assertFalse(row["submitted"] or row["plot"] or row["debit"])
            self.assertEqual(row["later_paid"], 1)
        cases[0]["trials"][1]["scout"]["payments"][5]["debit"] = 1
        with self.assertRaises(ValueError):
            recount(encode(cases))

    def test_fresh_builder_handle_is_local_to_its_plan(self):
        cases = deepcopy(self.cases)
        trial = cases[0]["trials"][5]
        trial["scout"] = fork(self.controls[5], "scout", later=True)
        row = recount(encode(cases))[16]
        self.assertEqual(row["later_paid"], 1)
        self.assertIsNone(row["birth"])
        self.assertFalse(row["submitted"])
        trial["scout"]["report"]["ledger"][-2]["action"]["unit"] = 2
        with self.assertRaises(ValueError):
            recount(encode(cases))

    def test_no_decision_after_scout_is_not_a_missing_item(self):
        cases = deepcopy(self.cases)
        for arm in ("scout", "full"):
            trial = cases[0]["trials"][0][arm] = fork(self.controls[0], "scout")
            close = trial["steps"].pop()
            trial["automatic"] = [{k: close[k] for k in ("before", "after", "action", "refused")}]
            trial["payments"].pop()
            trial["proofs"].pop()
            trial["report"]["ledger"].pop()
            trial["report"]["attempts"].pop()
            trial["report"]["synthetic"] = 0
        for row in recount(encode(cases))[1:3]:
            self.assertTrue(row["scout_queued"])
            self.assertIsNone(row["offered"])
            self.assertEqual(row["attempts"], 5)

    def test_integrity_and_panel_order(self):
        text = encode(self.cases)
        with patch.object(Path, "read_bytes", return_value=b"changed"):
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                recount(text)
        trials = self.cases[0]["trials"]
        for bad in (text + "\n", text.replace("purchase", "accord", 1),
                    text.replace('"seat":0', '"seat":1,"seat":0', 1),
                    text.replace('"seat":0', '"seat":false', 1),
                    encode(self.cases[:-1]), encode(self.cases[::-1]),
                    encode([self.cases[0], dict(self.cases[1], trials=trials), *self.cases[2:]]),
                    encode([dict(self.cases[0], trials=trials[::-1]), *self.cases[1:]])):
            with self.assertRaises(ValueError):
                recount(bad)

    def test_city_purchase_records_debit_without_a_unit_or_plot(self):
        for kind in ("buy_building", "buy_district"):
            with self.subTest(kind=kind):
                trial = self.cases[0]["trials"][4]["full"]
                step, payment = deepcopy((trial["steps"][5], trial["payments"][5]))
                step["action"] = dict(type=kind, city=5, currency="gold")
                step["after"]["units"] = deepcopy(step["before"]["units"])
                payment["birth"] = None
                check_payment(step, payment)
                for key, value in [("birth", 42), ("plot", {}), ("debit", 0)]:
                    with self.assertRaises(ValueError):
                        check_payment(step, {**payment, key: value})

    def test_missing_replan_with_synthetic_close(self):
        cases = deepcopy(self.cases)
        for arm in ("scout", "full"):
            trial = deepcopy(cases[0]["trials"][0][arm])
            trial["variant"] = "V1"
            cases[0]["trials"][1][arm] = trial
        with self.assertRaisesRegex(ValueError, "replan"):
            recount(encode(cases))

    def test_released_scout_requires_empty_queue(self):
        cases = deepcopy(self.cases)
        for arm in ("scout", "full"):
            cases[0]["trials"][0][arm]["proofs"][4]["effect"]["before"] = {"unit": "builder"}
        with self.assertRaisesRegex(ValueError, "empty queue"):
            recount(encode(cases))

    def test_later_move_has_its_own_history_and_rollback(self):
        for field, replacement in [("movements", []), ("forgotten_moves", 0), ("bindings", 0)]:
            with self.subTest(field=field):
                cases = deepcopy(self.cases)
                trial = fork(self.controls[5], "scout", later=True)
                trial["report"][field] = replacement
                cases[0]["trials"][5]["scout"] = trial
                with self.assertRaises(ValueError):
                    recount(encode(cases))

    def test_paid_birth_can_precede_binding(self):
        cases = deepcopy(self.cases)
        trial = fork(self.controls[4], "full", "sighting")
        cases[0]["trials"][4]["full"] = trial
        self.assertEqual(recount(encode(cases))[14]["birth"], 42)
        trial["report"]["bindings"] = 1
        with self.assertRaises(ValueError):
            recount(encode(cases))

    def test_tampering(self):
        for index, path, value in [
            (0, "mask", 7), (0, "phase", "stock"), (0, "variant", "V1"),
            (0, "report.ledger.7.action.unit", 17), (0, "steps.3.refused", False),
            (0, "proofs.3.error", None), (0, "steps.3.menu.1.unit", 17),
            (0, "steps.4.menu.1.unit", 17), (0, "proofs.4.effect.after.unit", "builder"),
            (0, "proofs.4.effect.city", 6), (0, "steps.4.after.view", "disconnected"),
            (0, "steps.5.selection.index", -1), (0, "report.attempts.5.selection.offset", 6),
            (0, "report.ledger.5.status", "cancelled"), (0, "report.ledger.6.status", "exact"),
            (0, "report.plans", 2), (0, "report.rollbacks", 0), (0, "report.commits", 1),
            (1, "report.ledger.9.plan", 1), (1, "report.replan_requests", 0),
            (0, "proofs.5.base", 0), (0, "payments.4", {}), (0, "payments.5.price", 11),
            (0, "payments.5.plot.owner_city.1", 6), (0, "payments.5.plot.owned_tiles.0", True),
            (0, "payments.5.birth", 7), (0, "steps.5.after.gold", 276.5),
            (4, "report.bindings", 0), (4, "payments.5.birth", 2), (4, "steps.5.after.units.1.owner", 1),
            (4, "steps.5.after.units.1.kind", "scout"), (4, "payments.5.currency", "faith"),
        ]:
            with self.subTest(path=path):
                cases = deepcopy(self.cases)
                target = cases[0]["trials"][index]["full"]
                *keys, last = [int(k) if k.isdigit() else k for k in path.split(".")]
                for key in keys:
                    target = target[key]
                target[last] = value
                with self.assertRaises(ValueError):
                    recount(encode(cases))

    def test_arm_and_menu_cannot_be_substituted(self):
        for change in ("extra", "other_control", "different_menu"):
            cases = deepcopy(self.cases)
            trial = cases[0]["trials"][0]
            if change == "extra":
                trial["scout"] = trial["full"]
            elif change == "other_control":
                trial.update(cases[0]["trials"][8], branch="blocked")
            else:
                trial["scout"]["steps"][5]["menu"][1]["unit"] = 99
            with self.subTest(change=change), self.assertRaises(ValueError):
                recount(encode(cases))

    def test_mask_availability_and_unique_birth(self):
        for change in ("unmasked", "false_absence", "two_births", "invalid_commit"):
            cases = deepcopy(self.cases)
            trials = cases[0]["trials"]
            if change == "unmasked":
                for arm in ("scout", "full"):
                    steps = trials[0][arm]["steps"]
                    steps[5]["menu"][1] = steps[3]["action"]
            elif change == "false_absence":
                full = trials[0]["full"] = fork(self.controls[0], "scout")
                full["report"]["ledger"][5]["status"] = "unoffered"
                full["report"]["cancelled"] -= 1
            elif change == "two_births":
                units = trials[4]["full"]["steps"][5]["after"]["units"]
                units.append(dict(units[-1], id=43))
            else:
                trials[1]["full"]["report"].update(commits=1, rollbacks=1)
            with self.subTest(change=change), self.assertRaises(ValueError):
                recount(encode(cases))
