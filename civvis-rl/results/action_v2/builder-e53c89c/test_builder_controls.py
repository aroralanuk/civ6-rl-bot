"""Focused checks for the historical controls. No games or alternate outcomes."""

import json
from unittest import TestCase, mock

if __package__:
    from . import builder_controls as controls
else:
    import builder_controls as controls


class BuilderControlsTest(TestCase):
    def test_historical_controls_only(self):
        result = controls.verify()
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertFalse(result["matched_L"])
        self.assertEqual(result["prefix"]["steps"], 5)
        self.assertEqual(result["prefix"]["refusal"], "invalid diplomatic deal")
        self.assertEqual(result["proposal"]["count"], 10)
        self.assertEqual(result["menu"]["original"], {
            "count": 25, "sha256": "0ba1d6f29f0e91a3aaf43076237af74729a6078b4ac1cded48523f95d35f69c3",
        })
        self.assertEqual(result["menu"]["reduced"], {
            "count": 24, "sha256": "1c5180c2ca739a056ae75d964e33f262093dd9f058109fd2e51cc1cd792a1ed2",
        })
        self.assertEqual(result["menu"]["index"], 23)
        settings = [{"variant": v, "arm": a} for v in ("V0", "V1") for a in ("scout", "full")]
        self.assertEqual(result["missing_offer"], [dict(s, status="unrun") for s in settings])
        self.assertEqual(len(result["controls"]), 4)
        for setting, row in zip(settings, result["controls"]):
            full, v1 = setting["arm"] == "full", setting["variant"] == "V1"
            self.assertEqual(row, dict(setting, submitted=full, payment=108.0 if full else None,
                                       birth=33 if full else None, replan=v1, masked_repeat=v1))

    def test_pin_before_decompression(self):
        with mock.patch.object(controls.Path, "read_bytes", return_value=b"wrong receipt"):
            with self.assertRaisesRegex(ValueError, "digest"):
                controls.verify()

    def test_only_exact_builder_removed_in_order(self):
        menu = controls._read_trials()[0]["full"]["steps"][5]["menu"]
        original = menu.copy()
        self.assertEqual(controls._reduced(menu), original[:23] + original[24:])
        self.assertEqual(menu, original)
        self.assertEqual(menu[0], {"type": "end_turn"})
        self.assertEqual(menu[24]["unit"], "settler")
        other = dict(menu[23], formation=1)
        self.assertEqual(controls._reduced(menu + [other]), original[:23] + [menu[24], other])
        for bad in (menu[1:], menu + [menu[23]], menu[:23] + [other, menu[24]]):
            with self.assertRaises(ValueError):
                controls._reduced(bad)

    def test_refreshed_menu_order(self):
        trials = controls._read_trials()
        menu = trials[1]["scout"]["steps"][5]["menu"]
        menu[1], menu[2] = menu[2], menu[1]
        with self.assertRaisesRegex(ValueError, "menu"):
            controls._summarize(trials)

    def test_refreshed_proof_is_for_the_entire_menu(self):
        trials = controls._read_trials()
        trials[0]["full"]["proofs"][5]["base"] -= 1
        with self.assertRaisesRegex(ValueError, "menu"):
            controls._summarize(trials)

    def test_masked_repeat_matches_refused_deal(self):
        trials = controls._read_trials()
        repeat = trials[1]["scout"]["report"]["ledger"][10]
        repeat["action"]["peace"] = False
        with self.assertRaisesRegex(ValueError, "masked repeat"):
            controls._summarize(trials)

    def test_payer_and_birth(self):
        for field, value in (("city", 6), ("currency", "faith"), ("debit", 0), ("birth", 2)):
            with self.subTest(field=field):
                trials = controls._read_trials()
                trials[0]["full"]["payments"][5][field] = value
                with self.assertRaisesRegex(ValueError, "payment|birth"):
                    controls._summarize(trials)

    def test_mismatched_history_or_original_proposal(self):
        for field in ("state", "proof", "proposal"):
            with self.subTest(field=field):
                trials = controls._read_trials()
                run = trials[1]["full"]
                if field == "state":
                    run["steps"][0]["before"]["view"] = "different"
                elif field == "proof":
                    run["proofs"][3]["error"] = "different refusal"
                else:
                    run["report"]["ledger"][7]["action"]["improvement"] = "mine"
                with self.assertRaisesRegex(ValueError, "prefix|refusal|proposal"):
                    controls._summarize(trials)

    def test_wrong_arm_or_variant(self):
        trials = controls._read_trials()
        trial = trials[0]
        trial["full"], trial["scout"] = trial["scout"], trial["full"]
        with self.assertRaisesRegex(ValueError, "arm"):
            controls._summarize(trials)
        with self.assertRaisesRegex(ValueError, "variant"):
            controls._summarize([trials[1], trials[1]])

    def test_swap_changes_end_turn_position(self):
        menu = controls._read_trials()[0]["full"]["steps"][5]["menu"]
        menu[0], menu[1] = menu[1], menu[0]
        with self.assertRaisesRegex(ValueError, "EndTurn"):
            controls._reduced(menu)

    def test_agreeing_controls_cannot_change_the_offers_lost_to_scout(self):
        trials = controls._read_trials()
        for t in trials:
            for arm in ("scout", "full"):
                for step in t[arm]["steps"][3:5]:
                    military = next(a for a in step["menu"] if a.get("unit") == "warrior")
                    military["unit"] = "settler"
        with self.assertRaisesRegex(ValueError, "Scout menu"):
            controls._summarize(trials)

    def test_refusal_must_remove_only_the_submitted_deal(self):
        trials = controls._read_trials()
        for t in trials:
            for arm in ("scout", "full"):
                menu = t[arm]["steps"][3]["menu"]
                menu[1], menu[2] = menu[2], menu[1]
        with self.assertRaisesRegex(ValueError, "refusal"):
            controls._summarize(trials)

    def test_unclaimed_diplomatic_effect(self):
        trials = controls._read_trials()
        for t in trials:
            for arm in ("scout", "full"):
                t[arm]["proofs"][3]["effect"]["added"] = {"id": 1}
        with self.assertRaisesRegex(ValueError, "refusal"):
            controls._summarize(trials)

    def test_cannot_claim_effect_for_an_unsubmitted_replan(self):
        trials = controls._read_trials()
        run = next(t for t in trials if t["variant"] == "V1")["scout"]
        run["report"]["ledger"][11]["status"] = "exact"
        with self.assertRaisesRegex(ValueError, "replan"):
            controls._summarize(trials)
