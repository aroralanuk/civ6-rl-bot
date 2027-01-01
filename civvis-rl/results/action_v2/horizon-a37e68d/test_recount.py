"""Synthetic three-turn cases assembled from the two public controls."""

from copy import deepcopy
import gzip
from hashlib import sha256
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from recount import recount


ROOT = Path(__file__).resolve().parents[3]
HISTORY = ROOT / "tests/fixtures/av2_founding_m.jsonl.gz"
RETRY = ROOT / "results/action_v2/retry-da0c0c9/founding.txt.gz"


def encode(cases):
    return "".join("av2_horizon case " + json.dumps(case) + "\n" for case in cases)


def synthetic_cases():
    # Use retry menus, panels and ledgers, but the literal historical stamps.
    history = gzip.decompress(HISTORY.read_bytes())
    retry = gzip.decompress(RETRY.read_bytes())
    if (sha256(history).hexdigest() != "75117ee4912b25e3fd5d9539d7551a2a7b88c1e88d769a320612a03222ecbbd7"
            or sha256(retry).hexdigest() != "2ba0619fb1ef66f1bb32d2eb98a1ecc268ade7c06e95fa30a22a0638fee96b7e"):
        raise ValueError("changed controls")
    original = [r for r in map(json.loads, history.splitlines()) if r["row"]["variant"] == "M-V-0-checkpoint"]
    cases = []
    for line, record in zip(retry.splitlines(), original, strict=True):
        case = json.loads(line.removeprefix(b"av2_founding case "))
        case.update(max_turns=3, wrap={"unchecked": True})
        attempts = (e for e in record["events"] if e["arm"] == "V" and e["index"] is not None)
        for step in case["evidence"]["path"]:
            event = next(attempts)
            del step["at_three"]
            step.update(before=event["before"], after=event["after"])
        cases.append(case)
    return cases


class TestRecount(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.controls = synthetic_cases()

    def setUp(self):
        self.cases = deepcopy(self.controls)
        self.evidence = self.cases[-1]["evidence"]
        self.panels = self.evidence["panels"]

    def test_all_assignments_and_effects(self):
        expected = [
            (100123, 0, 5, 5, [], "exact"),
            (100123, 1, 6, 6, [], "closing_player_changed"),
            (100139, 0, 6, 5, [[3, 9]], "city_changed"),
            (100139, 1, 6, 5, [[19, 7]], "city_changed"),
        ]
        self.assertEqual(recount(encode(self.cases)), [
            dict(seed=seed, seat=seat, matched=True, same_panels=True, native=native,
                 model=model, projected=model, correction=native - model, cleared=model,
                 remaining=0, isolated=sites, closing=status)
            for seed, seat, native, model, sites, status in expected
        ])

    def test_literal_stamps_include_both_logs_and_visible_states(self):
        for side in ("before", "after"):
            for field in ("game", "log", "visible"):
                with self.subTest(side=side, field=field):
                    cases = deepcopy(self.cases)
                    first = cases[-1]["evidence"]["path"][0]
                    first[side][field] = "0" * 64 if field == "visible" else "fnv1a64:" + "0" * 16
                    rows = recount(encode(cases))
                    self.assertEqual([r["matched"] for r in rows], [True, True, True, False])
                    self.assertTrue(rows[-1]["same_panels"])

    def test_choice_provenance_order_and_length_are_independent_of_panels(self):
        paths = [c["evidence"]["path"] for c in self.cases]
        paths[0][3]["source"] = "learner_attempt"
        menu = paths[1][0]["menu"]
        menu[1], menu[2] = menu[2], menu[1]
        paths[2].pop(0)
        for step in paths[3]:
            step["turn"] = 2
        rows = recount(encode(self.cases))
        self.assertEqual([r["matched"] for r in rows], [False] * 4)
        self.assertTrue(all(r["same_panels"] for r in rows))

    def test_null_effect_and_changed_closing_are_retained(self):
        self.panels.update(candidates=[], cleared=self.panels["baseline"])
        self.evidence["closing"][-1]["status"] = "exact"
        row = recount(encode(self.cases))[-1]
        self.assertTrue(row["matched"])
        self.assertFalse(row["same_panels"])
        self.assertEqual((row["isolated"], row["cleared"], row["remaining"], row["closing"]),
                         ([], 6, 1, "exact"))

    def test_projection_model_and_residual_can_differ(self):
        for field in ("total", "model"):
            self.panels["projected"][field]["production"] = 7.0
        candidate, = self.panels["candidates"]
        for original, intervention, delta in (("baseline", "alone", 1), ("cleared", "without", 3)):
            public = self.panels[original]["public"]
            public["model"]["production"] -= delta
            public["adjustment"]["production"] += delta
            candidate[intervention] = self.panels[original]
        row = recount(encode(self.cases))[-1]
        self.assertEqual([row[k] for k in ("native", "model", "projected", "correction", "cleared", "remaining")],
                         [6, 4, 7, 2, 5, 3])
        self.assertEqual(row["isolated"], [[19, 7]])

    def test_internally_consistent_wrong_city_at_archived_center(self):
        candidate, = self.panels["candidates"]
        for pair in (self.panels["baseline"], self.panels["cleared"], candidate["alone"], candidate["without"]):
            for view in pair.values():
                view["city"] = 6
        with self.assertRaises(ValueError):
            recount(encode(self.cases))

    def test_isolation_needs_both_counterfactuals_and_both_corrections(self):
        candidate, = self.panels["candidates"]
        other = dict(deepcopy(candidate), pos=[20, 7], resource="iron")
        self.panels["candidates"].append(other)
        other["without"] = self.panels["baseline"]
        row = recount(encode(self.cases))[-1]
        self.assertEqual(row["isolated"], [[19, 7]])
        self.assertFalse(row["same_panels"])
        public = candidate["alone"]["public"]
        public["model"]["production"] += 1
        public["adjustment"]["production"] -= 1
        self.assertEqual(recount(encode(self.cases))[-1]["isolated"], [])

    def test_same_panels_compares_even_nonproduction_fields(self):
        self.panels["candidates"][0]["bare_tile"]["food"] += 1
        row = recount(encode(self.cases))[-1]
        self.assertFalse(row["same_panels"])
        self.assertEqual(row["isolated"], [[19, 7]])

    def test_framing_keys_and_horizon(self):
        text = encode(self.cases)
        for bad in (text[:-1], text + "\n", text.replace("\n", "\r\n"),
                    text.replace("av2_horizon", "av2_founding", 1), encode(self.cases[1:]),
                    encode(self.cases[::-1]), encode([self.cases[0], *self.cases[:3]]),
                    text.replace('{"', '{"seat":0,"', 1), text.replace('"seat": 0', '"seat": false', 1),
                    text.replace('"max_turns": 3', '"max_turns": 250', 1)):
            with self.assertRaises(ValueError):
                recount(bad)

    def test_malformed_evidence(self):
        def repeat_tile(e):
            tiles = e["panels"]["projected"]["ledger"]["tiles"]
            tiles.append(tiles[0])

        for change in (
            lambda e: e.update(commits=False),
            lambda e: e.update(rollbacks=0, commits=1),
            lambda e: e["closing"][0].update(plan=2),
            lambda e: e["closing"].pop(2),
            lambda e: e["closing"][2]["action"].update(unit=9),
            lambda e: e["closing"][-1].update(status=None),
            lambda e: e["path"][0].update(at_three=[]),
            lambda e: e["path"][0].update(index=-1),
            lambda e: e["path"][0].update(prefix_len=1),
            lambda e: e["path"][0]["before"].update(log="bad"),
            lambda e: e["path"][0]["menu"][1].update(unit=True),
            lambda e: e["path"][0]["menu"].reverse(),
            lambda e: e["path"].pop(),
            lambda e: e.update(panels=self.cases[2]["evidence"]["panels"]),
            lambda e: e["panels"]["projected"].update(city=5),
            lambda e: e["panels"]["baseline"]["public"]["adjustment"].update(production=0),
            lambda e: e["panels"]["baseline"].update(public=e["panels"]["cleared"]["public"]),
            lambda e: e["panels"]["cleared"]["native"]["ledger"]["center"].update(food=float("nan")),
            repeat_tile,
            lambda e: e["panels"]["candidates"].append(e["panels"]["candidates"][0]),
            lambda e: e["panels"]["candidates"][0].update(alone=e["panels"]["cleared"]),
            lambda e: e["panels"]["candidates"][0]["without"]["public"].update(city=6),
            lambda e: e["panels"].update(candidates=[]),
        ):
            cases = deepcopy(self.cases)
            change(cases[-1]["evidence"])
            with self.subTest(line=change.__code__.co_firstlineno), self.assertRaises(ValueError):
                recount(encode(cases))

    def test_each_control_authenticated_before_json_decode(self):
        read = Path.read_bytes
        for target in (HISTORY, RETRY):
            with self.subTest(target=target), patch.object(
                    Path, "read_bytes", lambda path: gzip.compress(b"broken") if path == target else read(path)):
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    recount(encode(self.cases))
