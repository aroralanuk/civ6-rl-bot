"""Synthetic classifications on the frozen proposal keys, without game observations."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import timing


def proposal(seed, seat, branch, turn, start):
    age = turn - start
    return dict(seed=seed, seat=seat, branch=branch, turn=turn, earliest=start, latest=start,
                age_min=age, age_max=age, status="young" if age < 8 else "elapsed",
                corroborated=True, first_seen=start + 1 - seat)


def panel():
    # Deliberately wrong dates on four histories, with the right side of the age floor.
    histories = [(100123, 0, "blocked", 54, 58, 51), (100123, 0, "open", 54, 62, 53),
                 (100123, 1, "blocked", 56, 56, 55), (100123, 1, "open", 50, 51, 49),
                 (100139, 0, "blocked", 47, 51, 45), (100139, 0, "open", 47, 80, 46)]
    return [proposal(seed, seat, branch, t, start)
            for seed, seat, branch, lo, hi, start in histories for t in range(lo, hi + 1)]


class TestTiming(unittest.TestCase):
    def test_decisions_and_actual_submissions_have_different_denominators(self):
        rows = panel()
        result = timing.compare(rows[::-1])
        self.assertEqual(json.loads(json.dumps(result)), timing.compare(rows))
        self.assertEqual(result["disposition"], "HOLD")
        for key, n in dict(assignments=8, terrain_excluded=2, histories=6, proposals=56,
                           unselected=47, selected=9, attempted_decisions=8, no_attempt_decisions=1,
                           refused_decisions=6, queued_decisions=2,
                           trials=144, no_attempt_trials=120, submissions=24, refused=19, queued=5).items():
            self.assertEqual(result[key], n, key)
        public = result["public"]
        self.assertEqual(public["dates"]["outside"], 13)
        self.assertEqual(public["agreed"], 56)
        self.assertEqual(public["refused"]["young"], 19)
        self.assertEqual(public["queued"]["elapsed"], 5)
        self.assertTrue(public["forecast_met"])
        self.assertEqual(len(result["decisions"]), 9)
        self.assertEqual(result["decisions"][-1]["no_attempt"], 16)
        blocked = next(r for r in result["decisions"] if r["turn"] == 56)
        self.assertEqual(blocked["refused"], [[3, "V1"], [7, "V1"]])

    def test_first_wartime_observation_misses_two_boundaries_but_only_one_submission(self):
        result = timing.compare(panel())
        naive = result["first_seen"]
        self.assertEqual(naive["counterexamples"], 2)
        self.assertEqual(naive["queued"]["young"], 1)
        self.assertFalse(naive["forecast_met"])
        queue = next(r for r in result["decisions"] if r["turn"] == 54)
        self.assertEqual(queue["queued"], [[7, "V1"]])
        self.assertEqual((queue["war_age"], queue["first_seen_age"]), (8, 7))
        self.assertIn(61, [r["turn"] for r in result["unselected_exceptions"]])

    def test_earlier_sighting_changes_the_first_seen_forecast(self):
        rows = panel()
        for r in rows:
            if r["seed"] == 100139 and r["branch"] == "open":
                r.update(proposal(100139, 0, "open", r["turn"], 45))
        naive = timing.compare(rows)["first_seen"]
        self.assertEqual(naive["counterexamples"], 1)  # Only the unselected T61 remains.
        self.assertEqual(naive["queued"]["elapsed"], 5)
        self.assertTrue(naive["forecast_met"])

    def test_offsetting_errors_still_fail_the_aligned_forecast(self):
        rows = panel()
        rows[3] = proposal(100123, 0, "blocked", 57, 48)
        rows[13] = proposal(100123, 0, "open", 62, 61)
        public = timing.compare(rows)["public"]
        self.assertEqual(public["counterexamples"], 2)
        self.assertEqual(public["refused"]["elapsed"], 4)
        self.assertEqual(public["queued"]["young"], 4)
        self.assertFalse(public["forecast_met"])

    def test_straddling_interval_keeps_the_queue_unknown(self):
        rows = panel()
        boundary = next(r for r in rows if r["seed"] == 100139 and r["turn"] == 54)
        boundary.update(latest=47, age_min=7, status="unknown", corroborated=False)
        public = timing.compare(rows)["public"]
        self.assertEqual(public["dates"]["interval"], 1)
        self.assertEqual(public["queued"]["unknown"], 1)
        self.assertEqual(public["counterexamples"], 0)
        self.assertFalse(public["forecast_met"])

    def test_unobserved_start_cannot_be_filled_from_archive_or_score_a_nonattempt(self):
        rows = panel()
        rows[-1].update(earliest=None, latest=None, age_min=None, age_max=None,
                        first_seen=None, status="unknown", corroborated=False)
        result = timing.compare(rows)
        for method in ("public", "first_seen"):
            self.assertEqual(result[method]["unknown"], 1)
            self.assertEqual(result[method]["queued"]["unknown"], 0)
        self.assertTrue(result["public"]["forecast_met"])

    def test_exact_panel_and_no_retrospective_inputs(self):
        rows = panel()
        for bad in (rows[:-1], rows[1:] + [rows[-1]]):
            with self.assertRaises(ValueError):
                timing.compare(bad)
        for change in (dict(turn=53), dict(seat=False), dict(declared=53), dict(age_min=0),
                       dict(status="elapsed"), dict(first_seen=55), dict(corroborated=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                timing.compare([dict(rows[0], **change)] + rows[1:])

    def test_both_published_tables_authenticated_before_decoding(self):
        read = Path.read_bytes
        for name in ("peace_age.csv", "trials.csv"):
            with self.subTest(name=name), patch.object(
                    Path, "read_bytes", lambda p: b"\xff" if p.name == name else read(p)):
                with self.assertRaisesRegex(ValueError, name + ".*SHA-256"):
                    timing.compare(panel())
