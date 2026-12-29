"""In-memory V comparisons, collected via test_av2_choice."""
import json
import unittest

from scripts.av2.accord_pairs import compare


END = dict(type="end_turn")
MOVE = dict(type="move", unit=3, to=[1, 2])
DEDICATION = dict(type="choose_dedication", dedication="monumentality")
PEACE = dict(type="propose_deal", player=1, peace=True)
PANTHEON = dict(type="choose_pantheon", belief="fertility_rites")


def _step(order, menu, index=0, *, synthetic=False):
    step = dict(before=dict(game=order), after=dict(game=order + 1), refused=False,
                action=END if menu is None else menu[index])
    if menu is not None:
        step.update(menu=menu, selection=dict(index=index, synthetic=synthetic))
    return step


def _trial(mask, *steps, variant="V0"):
    return dict(mask=mask, variant=variant, steps=[s for s in steps if "menu" in s],
                automatic=[s for s in steps if "menu" not in s])


class TestAccordPairs(unittest.TestCase):
    def test_earlier_additions_shift_an_old_index_without_splitting(self):
        other = dict(DEDICATION, dedication="free_inquiry")
        left = _trial(6, _step(0, [END, MOVE, PEACE, PANTHEON], 3), _step(1, [END, MOVE]))
        right = _trial(7, _step(0, [END, MOVE, DEDICATION, other, PEACE, PANTHEON], 5),
                       _step(1, [END, MOVE]))
        result = compare(left, right, "dedication")
        self.assertEqual(json.loads(json.dumps(result)), dict(
            common=2, split=None, first_source=None,
            added=[dict(order=0, index=2, action=DEDICATION), dict(order=0, index=3, action=other)]))

    def test_count_peace_offers_through_the_first_different_order_only(self):
        trade = dict(PEACE, peace=False)
        base = [END, trade, MOVE, PANTHEON]
        expanded = [END, trade, MOVE, PEACE, PANTHEON]
        left = _trial(4, _step(0, base, 2), _step(1, base, 1), _step(2, [END, MOVE]))
        right = _trial(6, _step(0, expanded, 2), _step(1, expanded, 3), _step(2, [END, PEACE]))
        right["steps"][1]["after"] = right["steps"][2]["before"] = dict(game=99)
        result = compare(left, right, "peace")
        self.assertEqual(result["common"], 1)
        self.assertEqual(result["added"], [dict(order=i, index=3, action=PEACE) for i in (0, 1)])
        self.assertIsNone(result["first_source"])
        self.assertEqual(result["split"], dict(
            order=1, left=dict(action=trade, refused=False, source="planner", index=1),
            right=dict(action=PEACE, refused=False, source="planner", index=3)))

    def test_automatic_end_becomes_indexed_at_the_same_physical_order(self):
        start = _step(0, [END, MOVE], 1)
        left = _trial(0, start, _step(1, None))
        right = _trial(4, start, _step(1, [END, PANTHEON]))
        result = compare(left, right, "pantheon")
        self.assertEqual(result["common"], 2)
        self.assertIsNone(result["split"])
        self.assertEqual(result["added"], [dict(order=1, index=1, action=PANTHEON)])
        self.assertEqual(result["first_source"], dict(
            order=1, left=dict(action=END, refused=False, source="automatic", index=None),
            right=dict(action=END, refused=False, source="planner", index=0)))
        with self.assertRaises(ValueError):
            compare(left, _trial(4, start, _step(1, [END, MOVE, PANTHEON])), "pantheon")

    def test_source_and_action_can_both_change_at_the_first_order(self):
        left = _trial(0, _step(0, [END, MOVE], synthetic=True), variant="V1")
        right = _trial(1, _step(0, [END, MOVE, DEDICATION], 2), _step(1, None), variant="V1")
        result = compare(left, right, "dedication")
        self.assertEqual(result["common"], 0)
        self.assertEqual(result["split"]["order"], 0)
        self.assertEqual(result["first_source"], result["split"])
        right["steps"][0]["before"]["view"] = "different"
        with self.assertRaises(ValueError):
            compare(left, right, "dedication")

    def test_budget_source_change_is_separate_from_later_physical_split(self):
        capture = [END, dict(type="keep_city", city=5)]
        menu = [END, MOVE]
        left = _trial(0, _step(0, capture, 1, synthetic=True), _step(1, menu, synthetic=True))
        right = _trial(0, _step(0, capture, 1), _step(1, menu, 1), _step(2, None), variant="V1")
        result = compare(left, right, "budget")
        self.assertEqual(result["added"], [])
        self.assertEqual(result["common"], 1)
        self.assertEqual(result["first_source"]["order"], 0)
        self.assertEqual(result["first_source"]["left"]["source"], "synthetic")
        self.assertEqual(result["first_source"]["right"]["source"], "planner")
        self.assertEqual(result["split"]["order"], 1)
        right["steps"][1]["menu"] = [END, MOVE, dict(MOVE, unit=7)]
        with self.assertRaises(ValueError):
            compare(left, right, "budget")

    def test_no_old_offer_drift_or_misplaced_addition_even_at_split(self):
        left = _trial(5, _step(0, [END, MOVE, DEDICATION, PANTHEON]))
        for menu in ([END, MOVE, PANTHEON],
                     [END, dict(MOVE, unit=4), DEDICATION, PANTHEON],
                     [END, MOVE, DEDICATION, dict(PEACE, peace=False), PANTHEON],
                     [END, MOVE, DEDICATION, dict(PEACE, peace=1), PANTHEON],
                     [END, MOVE, PEACE, DEDICATION, PANTHEON],
                     [END, MOVE, DEDICATION, PANTHEON, PEACE]):
            with self.subTest(menu=menu), self.assertRaises(ValueError):
                compare(left, _trial(7, _step(0, menu, 1)), "peace")

    def test_common_history_requires_identical_snapshots_and_outcomes(self):
        for field, value in (("before", dict(game=False)), ("after", dict(game=8)), ("refused", True)):
            left = _trial(0, _step(0, [END, MOVE], 1), _step(1, None))
            right = _trial(1, _step(0, [END, MOVE], 1), _step(1, None))
            right["steps"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                compare(left, right, "dedication")
        left = _trial(0, _step(0, [END, MOVE], 1))
        with self.assertRaises(ValueError):
            compare(left, _trial(1, _step(0, [END, MOVE], 1), _step(1, None)), "dedication")

    def test_only_the_named_switch_can_change(self):
        step = _step(0, [END, MOVE])
        missing = _trial(0, step)
        del missing["mask"]
        with self.assertRaises(ValueError):
            compare(missing, _trial(1, step), "dedication")
        for switch, a, b, v, w in (
            ("other", 0, 1, "V0", "V0"), ("peace", 2, 2, "V0", "V0"),
            ("dedication", 0, 3, "V0", "V0"), ("pantheon", 4, 0, "V1", "V1"),
            ("peace", 0, 2, "V0", "V1"), ("dedication", 0, 1, "V2", "V2"),
            ("dedication", 0, True, "V0", "V0"), ("peace", 8, 10, "V0", "V0"),
            ("budget", 0, 1, "V0", "V1"), ("budget", 0, 0, "V1", "V0"),
        ):
            with self.subTest(switch=switch, masks=(a, b), variants=(v, w)), self.assertRaises(ValueError):
                compare(_trial(a, step, variant=v), _trial(b, step, variant=w), switch)
