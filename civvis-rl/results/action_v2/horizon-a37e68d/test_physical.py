"""Adversarial examples for the offline engineering motion audit."""
import unittest
from tables import physical


def event():
    unit = dict(id=3, owner=0, pos=[2, 2], moves_left=2)
    return dict(turn=1, arm="V", index=3, status="expansion_applied", refused=False,
                action=dict(type="move", unit=3, to=[2, 1]), before={"visible": "A"}, after={"visible": "B"},
                units=[dict(field="3", before=unit, after=dict(unit, pos=[2, 1], moves_left=0))])


def check(*events):
    return physical({("M-V-0-checkpoint", 100123, 0): dict(events=list(events), row={"executor": "V"})})


class TestPhysical(unittest.TestCase):
    def test_expanded_alias_cannot_become_direct_repeat(self):
        first = event()
        again = dict(first, index=1, status="applied", action=dict(reversed(list(first["action"].items()))))
        with self.assertRaisesRegex(ValueError, "repeated"):
            check(first, again)

    def test_expansion_cannot_report_success_with_no_progress(self):
        for changed in (dict(units=[]), dict(after={"visible": "A"})):
            with self.assertRaises(ValueError):
                check(dict(event(), **changed))

    def test_exact_mover_required(self):
        for fields in (dict(pos=[2, 2]), dict(owner=1), dict(id=4), dict(moves_left=2)):
            step = event()
            step["units"][0]["after"].update(fields)
            with self.assertRaises(ValueError):
                check(step)

    def test_refused_does_not_need_displacement(self):
        step = dict(event(), status="expansion_refused", refused=True, units=[], after={"visible": "A"})
        self.assertEqual(check(step)["refused"], 1)
        with self.assertRaisesRegex(ValueError, "refusal"):
            check(step, dict(event(), before={"visible": "C"}))

    def test_next_turn_has_fresh_state_and_mask(self):
        step = event()
        self.assertEqual(check(step, dict(step, turn=2))["expanded_moves"], 2)

    def test_automatic_or_other_arm_is_not_a_retry(self):
        step = event()
        self.assertEqual(check(step, dict(step, arm="N"), dict(step, index=None))["indexed"], 1)
