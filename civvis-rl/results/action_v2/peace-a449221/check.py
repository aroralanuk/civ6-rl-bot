"""Small offline regression cases for the proposal ordering analysis."""
import json
from pathlib import Path
import unittest

from audit import classify, counts, summarize


def offer():
    return dict(type="propose_deal", player=1, peace=True, alliance=None, friendship=False,
                give_gold=0.0, request_gold=0.0, open_borders=False)


class OrderTests(unittest.TestCase):
    def test_keep_both_sides_of_the_same_proposal(self):
        actions = [dict(type="buy_plot"), dict(type="choose_dedication"),
                   dict(type="congress_vote"), dict(type="congress_vote"), offer(), dict(type="buy", unit="settler")]
        r = classify(actions, 0)
        self.assertEqual((r["before"], r["after"]), ([0], [5]))
        self.assertEqual(r["peace"], 4)
        self.assertEqual(r["dedication"], 1)
        c = counts(r, actions)
        self.assertEqual((c["before_plot"], c["after_settler"], c["both_sides_frames"]), (1, 1, 1))
        self.assertEqual((c["earlier_dedication"], c["immediately_after_dedication"]), (1, 0))

    def test_do_not_collapse_direct_peace_or_incoming_deals_into_proposals(self):
        actions = [dict(type=k) for k in ("accept_deal", "make_peace", "buy_building", "buy_district")]
        r = classify(actions, 0)
        self.assertIsNone(r["peace"])
        self.assertEqual(r["without"], [2, 3])
        self.assertFalse(r["before"] or r["after"])

    def test_unexpected_terms_would_invalidate_this_specific_recount(self):
        for changed in [dict(peace=False), dict(give_gold=1.0), dict(request_gold=1.0),
                        dict(friendship=True), dict(open_borders=True), dict(alliance="economic"),
                        dict(player=0), dict(player=True), dict(peace=1), dict(extra=0)]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                classify([offer() | changed], 0)
        with self.assertRaises(ValueError):
            classify([offer(), offer()], 0)

    def test_published_records(self):
        r = summarize()
        self.assertEqual(r, json.loads(Path(__file__).with_name("report.json").read_bytes()))
        self.assertEqual((r["selected"]["frames"], r["selected"]["purchases"]), (9, 10))
        self.assertEqual(r["selected"]["trials"], 36)
        self.assertEqual(r["selected"]["submitted_peace"], 0)
        self.assertEqual((r["selected"]["menus"], r["selected"]["offered_peace"]), (112, 0))
        self.assertEqual((r["selected"]["initial_cancelled"], r["selected"]["retry_cancelled"]), (36, 18))
        self.assertEqual((r["passive"]["frames"], r["passive"]["purchases"]), (256, 55))
        self.assertEqual(r["passive"]["peace_frames"], 56)
        self.assertEqual((r["passive"]["earlier_dedication"], r["passive"]["earlier_pantheon"]), (56, 39))
        self.assertEqual(r["passive"]["before"] + r["passive"]["after"], 55)
        self.assertEqual(r["passive"]["both_sides_frames"], 17)


if __name__ == "__main__":
    unittest.main()
