"""Check reporting on synthetic matched plans and counterfactuals."""
import csv
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import runpy
import unittest


def pair():
    order = {"type": "move", "unit": 33, "to": [16, 4]}
    row = dict(branch="blocked", turn=58, mask=7, arm="full", attempts=8, cancelled=3,
               recovered=0, submitted=True, index=8, status="sighting", action=order,
               scout_queued=False, debit=0, birth=None, farm=None, plot=None,
               moved=33, destination=[16, 4])
    ledger = [dict(plan=2, offset=i, action=a, status=status) for i, (a, status) in enumerate([
        ({"type": "propose_deal"}, "prevented"), (order, "sighting"),
        ({"type": "improve", "unit": 33}, "cancelled"), ({"type": "end_turn"}, "synthetic")])]
    path = dict(branch="blocked", turn=58, mask=7, arm="full", control_attempts=7, control_cancelled=4,
                prevented=1, rollbacks=2, commits=0, synthetic=1, automatic=0, origin="x",
                replan="y", ledger=ledger, work=None)
    return dict(rows=[row], pairs=[path])


def panels():
    ledger = dict(center={"production": 1.0}, tiles=[[[0, 1], {"production": 2.0}]])
    row = dict(seed=100139, seat=0, turn=1, indices=[1], closing="city_changed", city=5, center=[0, 0],
               matched=False, projected=5, native=6, observed=6, model=5, correction=1,
               cleared=5, remaining=0, isolated=[[0, 1]], forecast=False, native_ledger=ledger,
               public_ledger=ledger, cleared_ledger=ledger,
               resources=[dict(pos=[0, 1], name="iron", production=2, bare=1, alone=6,
                               without=5, alone_correction=1, without_correction=0)])
    return dict(rows=[row, dict(deepcopy(row), seat=1, matched=True, resources=[], isolated=[])])


class TableTest(unittest.TestCase):
    @staticmethod
    def render(comparison, founding):
        render = runpy.run_path(str(Path(__file__).with_name("tables.py")))["tables"]
        output = render(comparison, founding)
        return {name: list(csv.DictReader(StringIO(body))) for name, body in output.items()}

    def test_movement_is_distinct_from_recovery_and_later_work(self):
        comparison = pair()
        copy = deepcopy(comparison)
        rows = self.render(comparison, panels())
        self.assertEqual(copy, comparison)
        trial, = rows["retry.csv"]
        self.assertEqual((trial["moved"], trial["recovered"], trial["status"]), ("33", "0", "sighting"))
        self.assertEqual(json.loads(trial["destination"]), [16, 4])
        self.assertEqual(trial["farm"], "")
        self.assertEqual([r["status"] for r in rows["requests.csv"]],
                         ["prevented", "sighting", "cancelled", "synthetic"])

    def test_missing_candidate_and_unmatched_path_are_retained(self):
        rows = self.render(pair(), panels())
        left, right = rows["founding.csv"]
        self.assertEqual((left["matched"], left["forecast"]), ("False", "False"))
        self.assertEqual(right["candidates"], "0")
        self.assertEqual(len(rows["resources.csv"]), 1)
        self.assertEqual(rows["resources.csv"][0]["name"], "iron")
        self.assertEqual(self.render(pair(), {"rows": [panels()["rows"][1]]})["resources.csv"], [])

    def test_pair_must_match(self):
        comparison = pair()
        comparison["pairs"][0]["mask"] = 3
        with self.assertRaises(ValueError):
            self.render(comparison, panels())
