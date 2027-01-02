"""Check the detailed horizon comparison without assuming matching outcomes."""
from copy import deepcopy
from pathlib import Path
import runpy
import unittest

compare = runpy.run_path(str(Path(__file__).with_name("paths.py")))["compare"]


class TestPaths(unittest.TestCase):
    def setUp(self):
        three = {"game":"a", "visible":"b", "log":"c"}
        live = dict(three, game="d", visible="e")
        self.old = dict(turn=1, source="learner", action={"type":"end_turn"}, menu=[{"type":"end_turn"}],
                        index=0, prefix_len=1, before=three.copy(), after=three.copy())
        self.new = dict(deepcopy(self.old), before=live.copy(), after=live.copy(),
                        at_three=[three.copy(), three.copy()])

    def test_raw_differences_do_not_count(self):
        record, = compare([self.new], [self.old])
        self.assertEqual(record["differences"], [])
        self.assertTrue(record["through_step"])
        self.assertEqual(self.new["after"]["game"], "d")

    def test_a_later_match_does_not_undo_earlier_divergence(self):
        end = deepcopy(self.new)
        end["at_three"][1].update(visible="f", game="g")
        first, second = compare([end, self.new], [self.old, self.old])
        self.assertEqual(first["differences"], ["after.game", "after.visible"])
        self.assertEqual(second["differences"], [])
        self.assertFalse(second["through_step"])

    def test_omit_or_add_steps_without_dropping_either_side(self):
        record, = compare([self.new], [])
        self.assertEqual(record["differences"], ["missing_archive"])
        record, = compare([], [self.old])
        self.assertEqual(record["differences"], ["missing_live"])

    def test_distinct_choices_and_clocks(self):
        self.new["turn"] += 1
        self.new["menu"].append({"type": "research"})
        self.new["at_three"][0].update(log="x")
        record, = compare([self.new], [self.old])
        self.assertEqual(record["differences"], ["before.log", "menu", "turn"])
        self.assertFalse(record["through_step"])
