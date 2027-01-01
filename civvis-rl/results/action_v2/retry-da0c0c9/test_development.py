"""Public Task 27 review. All changes to the evidence stay in memory."""
import csv
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

import development as review


class DevelopmentReview(unittest.TestCase):
    def test_closed_review(self):
        verify = runpy.run_path(str(Path(__file__).with_name("development.py")))["verify"]
        result = verify()
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertEqual((result["starts"], result["pairs"]), (600, 200))
        self.assertEqual(result["upstream_clearance"], "unverified")
        for field in ("acceptance", "promotion", "confirmation"):
            self.assertEqual(result[field], "HOLD")
        self.assertEqual(result["strategic_causality"], "unproven")
        self.assertEqual(result["chains_sha256"],
                         "a8c9ede75c37307684eab70df3f8d613c2e2b020bb6ace6a24e7b99c9d3aab31")
        ref = result["reference"]
        self.assertEqual((ref["joins"], ref["comparisons"], ref["batches"]), (1800, 62, 26))
        self.assertEqual(ref["later"], {"executable_unlisted": 56, "view_unavailable": 6})
        self.assertEqual(ref["timing"], "excluded")
        self.assertEqual((ref["decisions"], ref["orders"]), (12542240, 404))
        self.assertEqual([result["coverage"][mode]["requested"] for mode in ("full", "fog")],
                         [1034961, 1323085])
        self.assertEqual(result["interventions"], dict(move_to=145, government=55,
                                                       changed_summaries=8, changed_winners=0))
        self.assertEqual(result["retention"]["zero_misses"], 8)
        gaps = result["residuals"]
        self.assertEqual(gaps["missing_purchase_probes"], {"full": 26, "fog": 214})
        self.assertEqual(gaps["standalone_purchase_probes"], {"full": 242, "fog": 460})
        self.assertEqual(gaps["nonpurchase_without_recorded_consumer"], {"full": 16, "fog": 7})
        self.assertEqual({r["unit_id"]: r["later_actor"] for r in gaps["absent_move_origins"]},
                         {67: 65, 72: 70, 197: None, 148: None})
        self.assertEqual(gaps["collision"], dict(seed=10039, seat=0, turn=185, unit_id=140,
                                                 planned_unit="cuirassier", observed_unit="builder"))

    def test_untrusted_bytes(self):
        read = Path.read_bytes
        for file in (review.REF / "unresolved.json", review.VIS / "report.json",
                     review.CLOSED / "matrix.json", review.PRIOR):
            with self.subTest(file=file), patch.object(
                    Path, "read_bytes", lambda path: read(path) + (b" " if path == file else b"")):
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    review.verify()

    def test_cannot_upgrade_the_prior_review(self):
        prior = review.diagnosis_controls.verify()
        prior["upstream_clearance"] = "verified"
        with patch.object(review.diagnosis_controls, "verify", return_value=prior):
            with self.assertRaisesRegex(ValueError, "prior development review"):
                review.verify()

    def test_balancing_errors_across_request_kinds_fail(self):
        fog = json.loads((review.CLOSED / "matrix.json").read_bytes())["modes"]["fog"]
        fog["kind.attack.partial"] -= 1
        fog["kind.produce.partial"] += 1
        with self.assertRaisesRegex(ValueError, "request"):
            review._coverage(fog)

    def test_visibility_must_match_the_original_batch_once(self):
        blockers = json.loads((review.REF / "unresolved.json").read_bytes())["blockers"]
        for mutate in (lambda rows: rows[0].update(orders=16),
                       lambda rows: rows[1].update(rows[0]),
                       lambda rows: rows[3].update(gameplay=["/players/0/explored"]),
                       lambda rows: rows[0]["later"]["E+-exact"].update(turn=36)):
            report = json.loads((review.VIS / "report.json").read_bytes())
            mutate(report["results"])
            with self.assertRaises(ValueError):
                review._visibility(blockers, report)

    def test_invalidated_consumer_and_birth(self):
        with (review.CLOSED / "melee.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        buy = next(r for r in rows if r["origin"] == "buy")
        collision = next(r for r in rows if r["primary"] == "id_collision")
        move = next(r for r in rows if r["later_actor"])
        for row, change in ((buy, dict(first_invalidated_step=buy["producer"])),
                            (move, dict(later_step=move["step"])),
                            (collision, dict(observed_unit=collision["planned_unit"]))):
            with patch.dict(row, change), self.assertRaises(ValueError):
                review._residuals(rows)
