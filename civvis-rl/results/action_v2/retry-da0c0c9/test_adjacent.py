"""Distinguish literal agreement, mere eligibility and a different source plan."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest


def compared(submit=True):
    move = dict(type="move", unit=33, to=[16, 4])
    menu = [{"type": "end_turn"}, move]
    control = dict(action=move, before={"view": "a"}, after={"view": "b"}, menu=menu,
                   selection=dict(index=1, plan=1, offset=5), refused=False)
    old = dict(steps=[control], payments=[None], proofs=[dict(effect=None)])
    new = deepcopy(old)
    if submit:
        new["steps"][0]["selection"].update(plan=2, offset=1)
    else:
        new["steps"].clear()
    return new, old


class ComparisonTest(unittest.TestCase):
    @staticmethod
    def match(new, old):
        code = runpy.run_path(str(Path(__file__).with_name("adjacent.py")))
        return code["match"](new, old, 0)

    def test_different_origin_same_physical_event(self):
        entry = self.match(*compared())
        self.assertEqual(entry["source_offset"], 5)
        self.assertTrue(entry["same_effect"])
        self.assertTrue(entry["same_offer"])
        self.assertTrue(entry["same_before"])

    def test_absence_is_unknown(self):
        entry = self.match(*compared(False))
        self.assertIsNone(entry["same_effect"])
        self.assertIsNone(entry["same_offer"])
        self.assertIsNone(entry["same_before"])

    def test_different_choice_or_feedback(self):
        for field, value, result in (
            ("before", {"view":"c"}, "same_before"),
            ("menu", [], "same_offer"),
            ("refused", True, "same_effect"),
            ("after", {"view": "c"}, "same_effect"),
            ("action", dict(type="move", unit=2, to=[16,4]), "same_offer")
        ):
            with self.subTest(field=field):
                new, old = compared()
                new["steps"][0][field] = value
                self.assertFalse(self.match(new, old)[result])
        for field in ("payments", "proofs"):
            new, old = compared()
            new[field][0] = {"birth": 99}
            self.assertFalse(self.match(new, old)["same_effect"])

    def test_shifted_index(self):
        new, old = compared()
        new["steps"][0]["selection"]["index"] = 0
        self.assertFalse(self.match(new, old)["same_offer"])

    def test_projected_unit_and_destination_aliases_are_separate(self):
        describe = runpy.run_path(str(Path(__file__).with_name("adjacent.py")))["tail"]
        request = {"type":"move", "unit":1048576, "to":[16, 4]}
        ledger = [dict(plan=2, offset=2, action=request, status="cancelled")]
        menu = [{"type":"end_turn"}, dict(request, unit=2), dict(request, unit=33)]
        trial = dict(report=dict(ledger=ledger, forgotten_moves=0), automatic=[],
                     steps=[dict(menu=menu, selection=dict(synthetic=True))])
        result = describe(trial, dict(birth=33))
        self.assertEqual(result["literal"], [])
        self.assertEqual(result["paid_actor"], [2])
        self.assertEqual(result["same_destination"], [[1, 2], [2, 33]])
        self.assertEqual(request["unit"], 1048576)
        trial["automatic"] = [dict(action={"type":"end_turn"})]
        self.assertIsNone(describe(trial, dict(birth=33))["literal"])

    def test_remaining_order_is_separate_from_executed_work(self):
        describe = runpy.run_path(str(Path(__file__).with_name("adjacent.py")))["tail"]
        farm = {"type":"improve", "unit":33, "improvement":"farm"}
        trial = dict(report=dict(ledger=[dict(plan=2,offset=2,action=farm,status="cancelled")],
                                 forgotten_moves=1), automatic=[],
                     steps=[dict(menu=[{"type":"end_turn"}, farm], selection=dict(synthetic=True))])
        self.assertEqual(describe(trial, dict(birth=None))["literal"], [1])
        self.assertEqual(describe(trial, dict(birth=None))["forgotten_moves"], 1)
        trial["report"]["ledger"] = []
        self.assertIsNone(describe(trial, dict(birth=None))["action"])
