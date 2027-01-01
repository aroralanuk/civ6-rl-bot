"""Public records only. No simulation, profile changes or new commitments."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import sys
import unittest

from boundaries import audit, can_recheck

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts.av2.continuation import controls


class TestBoundaries(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = controls()
        cls.trials = cls.cases[0]["branches"][0]["decisions"][0]["trials"]

    def test_historical_denominators(self):
        panel = audit(self.cases)
        self.assertEqual((panel["trials"], panel["submissions"]), (144, 24))
        self.assertEqual((panel["decisions"], panel["qualifying_decisions"]), (9, 6))
        self.assertEqual(panel["eligible"], 19)
        rows = panel["examples"]
        self.assertEqual(len(rows), 24)
        self.assertEqual(Counter(row["next_kind"] for row in rows if row["eligible"]),
                         {"buy_plot": 8, "buy": 4, "move_to": 7})
        self.assertEqual(sum(row["plan"] == 2 and row["eligible"] for row in rows), 3)
        self.assertTrue(all(row["same_refreshed_menu"] and row["same_proposals"] and
                            row["alternative"] == "unoffered" for row in rows))
        self.assertTrue(all(row["empty_deal_evidence"] == row["refused"] for row in rows))
        self.assertTrue(all(row["same_view"] == row["eligible"] == row["refused"]
                            for row in rows))

    def test_neither_an_unsubmitted_request_nor_menu_removal_is_enough(self):
        stop, refused = self.trials[2], self.trials[6]
        self.assertEqual(stop["steps"][3]["menu"], refused["steps"][4]["menu"])
        self.assertTrue(can_recheck(refused, 0, 3))
        self.assertFalse(can_recheck(stop, 0, 3))

    def test_gate_uses_current_feedback_and_the_very_next_request(self):
        for edit in (
            lambda t: t["steps"][3].update(refused=False),
            lambda t: t["steps"][3]["selection"].update(synthetic=True),
            lambda t: t["steps"][3]["action"].update(give_gold=1.),
            lambda t: t["steps"][3]["after"].update(view="other"),
            lambda t: t["steps"][4]["before"].update(current=1),
            lambda t: t["steps"][4]["before"].update(view="other"),
            lambda t: t["proofs"][3]["effect"]["after"].update(at_war=False),
            lambda t: t["report"]["ledger"][4].update(plan=2),
            lambda t: t["report"]["ledger"][4].update(action={"type": "end_turn"}),
            lambda t: t["steps"][4]["menu"].append(t["steps"][3]["action"]),
            lambda t: t["steps"][4]["menu"].reverse(),
        ):
            trial = deepcopy(self.trials[6])
            edit(trial)
            self.assertFalse(can_recheck(trial, 0, 3))

    def test_gate_ignores_post_decision_choices_and_private_log(self):
        trial = deepcopy(self.trials[6])
        trial["steps"][4].update(action={}, after={}, selection={})
        trial["steps"][3]["before"].pop("game")
        trial["steps"][3]["after"].pop("log")
        for side in ("before", "after"):
            trial["proofs"][3]["effect"][side].pop("pending_ids")
        trial["report"]["ledger"] = trial["report"]["ledger"][:5]
        self.assertTrue(can_recheck(trial, 0, 3))
