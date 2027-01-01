"""Check the interpretation of the first selection in an extra plan."""
import unittest
from tables import record


def sample():
    scout, stop = ({"type": "produce"}, {"type": "end_turn"})
    def branch():
        return dict(relation="different_choice", action=stop, proposal=[dict(action=stop)], index=0,
                    menu=[stop, scout], same_after=False, source="fallback")
    return dict(variant="M-V-2-checkpoint", seed=100123, seat=0, turn=1, plan=2, recovered=True,
                selection=dict(decision=4, action=scout, index=1, menu=[stop, scout]),
                proposal=[dict(action=scout)], controls=dict(legacy="M-L-0-legacy", zero="M-V-0-checkpoint"),
                legacy=branch(), zero=branch(), zero_matched_memory=True)


class TestTables(unittest.TestCase):
    def test_selection_differs(self):
        row = record(sample())
        self.assertTrue(row["paired"])
        self.assertFalse(row["legacy_same_proposal"])
        self.assertTrue(row["zero_same_menu"])
        self.assertEqual(row["legacy"], "different_choice")

    def test_missing_control_remains_outside_even_if_same_choice(self):
        trial = sample()
        trial.update(variant="M-V-2-fresh", zero_matched_memory=False)
        trial["zero"]["relation"] = "same_choice"
        row = record(trial)
        self.assertFalse(row["paired"])
        self.assertEqual(row["zero"], "missing_fresh_zero")
        self.assertIsNone(row["zero_same_proposal"])
        self.assertIsNone(row["zero_action"])

    def test_common_proposal_does_not_rescue_different_offers(self):
        trial = sample()
        trial["legacy"].update(relation="different_menu", menu=[dict(type="end_turn")],
                               proposal=trial["proposal"])
        row = record(trial)
        self.assertTrue(row["legacy_same_proposal"])
        self.assertFalse(row["legacy_same_menu"])
        self.assertFalse(row["paired"])

    def test_earlier_divergence_never_inherits_recovery(self):
        trial = sample()
        trial["legacy"] = dict(relation="unmatched", reason="earlier_transition", first=2)
        row = record(trial)
        self.assertTrue(row["recovered"])
        self.assertFalse(row["paired"])
        self.assertEqual(row["legacy"], "earlier_transition")
        self.assertEqual(row["legacy_split"], 2)
        self.assertIsNone(row["legacy_same_menu"])

    def test_no_recovery_keeps_selection(self):
        trial = sample()
        trial["recovered"] = False
        row = record(trial)
        self.assertTrue(row["paired"])
        self.assertEqual(row["action"], trial["selection"]["action"])
        self.assertFalse(row["recovered"])
