"""Synthetic fragments of the already verified Accord ledger and indexed steps."""
import unittest

if __package__:
    from .repeats import check
else:
    from repeats import check


PEACE = dict(type="propose_deal", player=0, peace=True, give_gold=0.0, request_gold=0.0,
             friendship=False, open_borders=False, alliance=None)
DEDICATION = dict(type="choose_dedication", dedication="free_inquiry")
PANTHEON = dict(type="choose_pantheon", belief="fertility_rites")
TECH = dict(type="research", tech="mining")
END = dict(type="end_turn")


def entry(plan, offset, action, status):
    return dict(plan=plan, offset=offset, action=action, status=status)


def step(plan, offset, action, view="a", *, refused=False):
    return dict(selection=dict(plan=plan, offset=offset), action=action, refused=refused,
                before=dict(turn=51, view=view))


def trial(ledger, *steps, view="a"):
    # The indexed fallback still sees the offer at an unsubmitted request.
    plan, offset = ledger[-1]["plan"], len(ledger)
    end = entry(plan, offset, END, "synthetic")
    return dict(report=dict(turn=51, ledger=[*ledger, end]),
                steps=[*steps, step(plan, offset, END, view)], automatic=[])


class RepeatTests(unittest.TestCase):
    def test_first_request_cannot_be_prevented(self):
        for action in (DEDICATION, PANTHEON, PEACE):
            with self.subTest(action=action), self.assertRaises(ValueError):
                check(trial([entry(1, 0, action, "prevented")]))

    def test_unoffered_failure_blocks_the_identical_request_before_menu_lookup(self):
        for status in ("unoffered", "mandatory"):
            repeat = entry(2, 0, dict(reversed(DEDICATION.items())), "prevented")
            run = trial([entry(1, 0, DEDICATION, status), repeat])
            self.assertIsNone(check(run))
            repeat["status"] = status
            with self.subTest(status=status), self.assertRaises(ValueError):
                check(run)

    def test_refused_peace_stays_blocked_after_view_change_but_not_in_cancelled_tail(self):
        repeat = entry(2, 1, PEACE, "prevented")
        run = trial([entry(1, 0, PEACE, "refused"), entry(1, 1, PEACE, "cancelled"),
                     entry(2, 0, TECH, "exact"), repeat],
                    step(1, 0, PEACE, refused=True), step(2, 0, TECH), view="b")
        self.assertIsNone(check(run))
        repeat["status"] = "unoffered"
        with self.assertRaises(ValueError):
            check(run)

    def test_next_turn_does_not_inherit_a_refusal(self):
        check(trial([entry(1, 0, PEACE, "refused")], step(1, 0, PEACE, refused=True)))
        later = trial([entry(1, 0, PEACE, "unoffered")], view="b")
        later["report"]["turn"] = later["steps"][0]["before"]["turn"] = 52
        self.assertIsNone(check(later))
        later["report"]["ledger"][0]["status"] = "prevented"
        with self.assertRaises(ValueError):
            check(later)

    def test_earlier_success_does_not_justify_prevention(self):
        run = trial([entry(1, 0, DEDICATION, "exact"), entry(1, 1, TECH, "exact"),
                     entry(1, 2, PEACE, "unoffered"), entry(2, 0, DEDICATION, "prevented")],
                    step(1, 0, DEDICATION), step(1, 1, TECH, view="b"), view="a")
        with self.assertRaises(ValueError):
            check(run)

    def test_request_identity_includes_all_operands(self):
        for first, other in ((PEACE, dict(PEACE, request_gold=1.0)),
                             (PANTHEON, dict(PANTHEON, belief="religious_settlements")),
                             (DEDICATION, dict(DEDICATION, dedication="exodus"))):
            with self.subTest(other=other), self.assertRaises(ValueError):
                check(trial([entry(1, 0, first, "unoffered"), entry(2, 0, other, "prevented")]))

    def test_changed_view_reopens_unoffered_request(self):
        repeat = entry(2, 1, PANTHEON, "unoffered")
        run = trial([entry(1, 0, PANTHEON, "unoffered"), entry(2, 0, TECH, "exact"), repeat],
                    step(2, 0, TECH), view="b")
        self.assertIsNone(check(run))
        repeat["status"] = "prevented"
        with self.assertRaises(ValueError):
            check(run)

    def test_submitted_failure_uses_its_pre_action_view(self):
        repeat = entry(2, 0, PANTHEON, "unoffered")
        run = trial([entry(1, 0, PANTHEON, "roster_changed"), repeat],
                    step(1, 0, PANTHEON), view="b")
        self.assertIsNone(check(run))
        run["steps"][-1]["before"]["view"] = "a"
        with self.assertRaises(ValueError):
            check(run)

    def test_repeat_cannot_be_submitted_on_unchanged_view(self):
        run = trial([entry(1, 0, PANTHEON, "unoffered"), entry(2, 0, PANTHEON, "exact")],
                    step(2, 0, PANTHEON), view="b")
        with self.assertRaises(ValueError):
            check(run)

    def test_pre_execution_failure_and_cancelled_suffix_do_not_block(self):
        for status in ("roster_changed", "invalid_target"):
            run = trial([entry(1, 0, DEDICATION, status), entry(1, 1, PANTHEON, "cancelled"),
                         entry(2, 0, DEDICATION, "unoffered")])
            self.assertIsNone(check(run))
            run["report"]["ledger"][2]["action"] = PANTHEON
            self.assertIsNone(check(run))

    def test_automatic_end_leaves_only_advanced_requests_after_last_index(self):
        ledger = [entry(1, 0, TECH, "exact"), entry(1, 1, DEDICATION, "advanced")]
        run = dict(report=dict(turn=51, ledger=ledger),
                   steps=[step(1, 0, TECH)], automatic=[dict(action=END)])
        self.assertIsNone(check(run))
        ledger[-1]["status"] = "prevented"
        with self.assertRaises(ValueError):
            check(run)

    def test_other_families_are_out_of_scope(self):
        self.assertIsNone(check(trial([entry(1, 0, TECH, "prevented")])))


if __name__ == "__main__":
    unittest.main()
