"""Offline parity checks using only the reviewed public engineering fixtures."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from scripts.av2 import interventions as iv, refresh_controls

from parity import compare


REVIEWED = "18c462cd45604e9977ddcf9a895b725ae928e69d5ec0824552b4ddc65fadb1b9"


class Parity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = refresh_controls._release()
        cls.direct = list(iv.native_paths().values())

    def setUp(self):
        self.cases = deepcopy(self.original)
        self.paths = deepcopy(self.direct)
        self.keys = sorted(self.cases)

    def test_reviewed_panel_ignores_only_run_identity_and_timers(self):
        case = self.cases[self.keys[0]]
        case["row"]["run_sha256"] = "a" * 64
        case["row"]["native_detail"]["cpu_ns"] += 1
        case["row"]["ttm_detail"]["wall_ns"] += 1
        for name in ("planning_ns", "replan_ns", "wall_ns"):
            case["events"][-1]["resources"][0]["after"][name] += 1
            case["row"]["ttm_detail"]["counters"][name] += 1
        result = compare(dict(reversed(self.cases.items())), self.paths[::-1])
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertEqual((result["scope"], result["promotion"]), ("engineering", "HOLD"))
        self.assertIs(result["parity"], True)
        self.assertEqual(result["previous_sha256"], REVIEWED)
        self.assertEqual(result["current_sha256"], REVIEWED)
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["direct"], dict(paths=4, joined=36, mismatches=[]))
        self.assertEqual(result["counts"], dict(
            cases=36, events=890, native_transitions=252, choices=337, automatic=49,
            fallback=14, reports=108, turns=108, plans=146, choice_plans=140,
            replans=38, commits=14, rollbacks=132, recoveries=32, legacy_cases=4,
            legacy_choices=37))
        self.assertEqual(result["matching_cases"], dict(
            normalized=36, native=36, executor_events=36, choices=36, automatic=36,
            fallback=36, reports=36, turn_plans=36, choice_plans=36, rollbacks=36,
            recoveries=36, counters=36, legacy=4))

    def test_all_changes_in_key_order_including_legacy_and_final_report(self):
        events = self.cases[self.keys[0]]["events"]
        next(e for e in events if e["source"] == "automatic")["refused"] = 0
        events[-1]["resources"][0]["after"]["ledger"][-1]["status"] = "changed"
        other = self.cases[self.keys[4]]["events"]
        next(e for e in other if e["source"] == "fallback")["action"]["type"] = "changed"
        self.cases[self.keys[5]]["row"]["ttm_detail"]["counters"]["unchanged"] += 1
        self.cases[self.keys[6]]["row"]["ttm"]["score"][0] += 1
        self.cases[self.keys[7]]["row"]["ttm_detail"]["snapshots"][-1]["growth"][0] += 1
        self.cases[self.keys[-1]]["events"][-1]["resources"][0]["after"]["rollbacks"] += 1
        result = compare(dict(reversed(self.cases.items())), self.paths)
        self.assertIs(result["parity"], False)
        self.assertNotEqual(result["current_sha256"], REVIEWED)
        self.assertEqual(result["changes"], [
            dict(case=list(self.keys[i]), first_difference=category)
            for i, category in [(0, "automatic"), (4, "fallback"), (5, "counters"),
                                (6, "summary"), (7, "detail"), (-1, "report")]])
        matches = result["matching_cases"]
        self.assertEqual((matches["normalized"], matches["legacy"], matches["reports"]), (30, 3, 34))
        self.assertEqual((matches["automatic"], matches["fallback"], matches["choices"]), (35, 35, 35))
        self.assertEqual((matches["counters"], matches["rollbacks"]), (35, 35))

    def test_reversing_reviewed_corrections_preserves_choices_but_fails_parity(self):
        # Undo the public reserve's two disposition changes and one coverage deletion.
        for seat, (event, order, status) in enumerate(((17, 2, "exact"), (14, 4, "unit_changed"))):
            case = self.cases["M-V-0-checkpoint", 100139, seat]
            case["events"][event]["resources"][0]["after"]["ledger"][order]["status"] = status
        self.cases["M-V-0-checkpoint", 100139, 0]["row"]["coverage"]["covered"]["end_turn"] = 1
        result = compare(self.cases, self.paths)
        self.assertIs(result["parity"], False)
        self.assertEqual(result["current_sha256"], "dbccd9bf07ba41e8ece0022657ebf4f5906d6a970a2fdcb183658e0a668a9286")
        self.assertEqual(result["matching_cases"]["choices"], 36)
        self.assertEqual(result["changes"], [dict(case=["M-V-0-checkpoint", 100139, seat],
                                                 first_difference="report") for seat in (0, 1)])

    def test_plans_and_recoveries_do_not_cancel_across_turns(self):
        events = self.cases["M-R-1-checkpoint", 100123, 0]["events"]
        reports = [e["resources"][0]["after"] for e in events if e["status"] == "teacher_turn"]
        for field in ("plans", "recovered"):
            reports[0][field] -= 1
            reports[-1][field] += 1
        choice = next(e for e in events if e["index"] is not None and e["plan"] == 2)
        choice["plan"] = 1
        result = compare(self.cases, self.paths)
        self.assertIs(result["parity"], False)
        self.assertEqual(result["changes"][0]["first_difference"], "choice")
        for part in ("choices", "reports", "turn_plans", "choice_plans", "recoveries"):
            self.assertEqual(result["matching_cases"][part], 35, part)

    def test_direct_reset_batch_finalizer_and_summary_each_join_all_variants(self):
        for i, state in enumerate((0, 3, 7)):
            self.paths[i]["states"][state]["game"] = "fnv1a64:0000000000000000"
        self.paths[3]["summary"]["cities"][1] += 1
        result = compare(self.cases, self.paths)
        self.assertIs(result["parity"], False)
        self.assertEqual(result["changes"], [])
        self.assertEqual(result["direct"], dict(paths=4, joined=0, mismatches=list(map(list, self.keys))))

    def test_native_detail_and_only_one_variant_transition_change(self):
        self.cases[self.keys[0]]["row"]["native_detail"]["counters"]["ai_fallbacks"] += 1
        self.cases[self.keys[-1]]["events"][6]["before"]["visible"] = "0" * 64
        result = compare(self.cases, self.paths)
        self.assertIs(result["parity"], False)
        self.assertEqual(result["changes"], [dict(case=list(self.keys[i]), first_difference="native")
                                             for i in (0, -1)])
        self.assertEqual(result["matching_cases"]["native"], 34)
        self.assertEqual(result["direct"], dict(paths=4, joined=35, mismatches=[list(self.keys[-1])]))

    def test_reject_incomplete_duplicate_or_malformed_inputs(self):
        for paths in (self.paths[:-1], self.paths + self.paths[:1], [None] + self.paths[1:],
                      [dict(self.paths[0], seat=False)] + self.paths[1:],
                      [dict(self.paths[0], states=[])] + self.paths[1:]):
            with self.assertRaises(ValueError):
                compare(self.cases, paths)
        self.cases.pop(self.keys[0])
        with self.assertRaises(ValueError):
            compare(self.cases, self.paths)
        self.cases[self.keys[0]] = self.cases[self.keys[1]]
        with self.assertRaises(ValueError):
            compare(self.cases, self.paths)

    def test_reviewed_digest_is_pinned_even_if_both_inputs_agree(self):
        self.cases[self.keys[0]]["row"]["ttm"]["turn"] += 1
        with patch.object(refresh_controls, "_release", return_value=self.cases):
            with self.assertRaisesRegex(ValueError, "reviewed"):
                compare(self.cases, self.paths)
