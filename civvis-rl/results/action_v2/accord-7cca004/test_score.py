"""Synthetic counterexamples for the publication score. No simulation or archive needed."""
import unittest

import score


def example(branch="blocked", variant="V1", mask=3):
    buy = dict(step=2, selection=dict(plan=1, offset=2), order=dict(type="buy", unit="settler"),
               payment=dict(birth=27), refused=False)
    move = dict(step=6, actor=27, to=[3, 10], arrived=True,
                requested=dict(type="move_to", to=[3, 10], unit=1048576))
    return dict(branch=branch, variant=variant, mask=mask, purchases=[buy], paid_moves=[move],
                ledger=[dict(plan=1, offset=2, status="sighting" if branch == "blocked" else "exact")])


class TestProtocol(unittest.TestCase):
    def test_projected_actor_can_be_resolved_to_paid_actor(self):
        self.assertTrue(score.primary(example())["met"])

    def test_sighting_is_a_separate_prediction(self):
        t = example()
        t["ledger"][0]["status"] = "exact"
        self.assertFalse(score.primary(t)["met"])

    def test_unrelated_move_cannot_earn_arrival(self):
        for change in [dict(arrived=False), dict(actor=7), dict(to=[4, 9]), dict(step=1),
                       dict(requested=dict(type="move_to", unit=27, to=[3, 9]))]:
            with self.subTest(change=change):
                t = example()
                t["paid_moves"][0].update(change)
                self.assertFalse(score.primary(t)["met"])

    def test_other_unit_displacement_does_not_break_zero_prediction(self):
        t = example(mask=1)
        self.assertFalse(score.primary(t)["met"])
        t["paid_moves"][0]["actor"] = 99
        self.assertTrue(score.primary(t)["met"])

    def test_payment_is_required_even_when_arrival_is_not(self):
        t = example(variant="V0")
        t["paid_moves"].clear()
        self.assertTrue(score.primary(t)["met"])
        t["purchases"][0]["refused"] = True
        self.assertFalse(score.primary(t)["met"])

    def test_later_buy_does_not_replace_the_original(self):
        t = example(branch="open", variant="V0")
        self.assertTrue(score.primary(t)["met"])
        t["purchases"][0]["selection"]["plan"] = 2
        self.assertFalse(score.primary(t)["met"])

    def test_ledger_keeps_unused_and_expanded_requests(self):
        entries = [dict(plan=1, offset=i, status=v) for i, v in enumerate(("arrival", "cancelled"))]
        steps = [dict(selection=dict(plan=1, offset=0, index=i), refused=False, action={"type":"move"})
                 for i in [4, 3]]
        observed = score.ledger(dict(report=dict(ledger=entries), steps=steps))
        self.assertEqual([s["index"] for s in observed[0]["submissions"]], [4, 3])
        self.assertEqual(observed[1], dict(entries[1], submissions=[]))
        steps[0]["selection"]["offset"] = 2
        with self.assertRaises(ValueError):
            score.ledger(dict(report=dict(ledger=entries), steps=steps))


if __name__ == "__main__":
    unittest.main()
