"""Synthetic public observations only. No run data or executor labels."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from recount import _measure, recount


def fixture():
    free = dict(id=81, owner=0, kind="builder", pos=[4, 8], moves=2, formation=0)
    paid = dict(free, id=82, kind="settler", pos=[5, 8])
    goal = [4, 9]
    boards = [dict(turn=51, view=str(i), units=units, gold=200 if i < 2 else 40)
              for i, units in enumerate([[], [free], [free, paid], [free, paid],
                                         [free, dict(paid, pos=goal, moves=0)]])]
    move = dict(type="move", unit=82, to=goal)
    scout = dict(type="produce", city=5, item={"unit": "scout"})
    steps = []
    for plan, offset, action, start, end in [
        (1, 0, dict(type="choose_pantheon", belief="fertility_rites"), 0, 1),
        (2, 0, dict(type="buy", unit="settler", city=5, currency="gold", formation=0), 1, 2),
        (2, 1, dict(type="propose_deal", peace=True), 2, 2),
        (2, 2, scout, 2, 3), (2, 3, move, 3, 4),
    ]:
        menu = [dict(move, unit=81), move] if action == move else [action]
        selection = dict(plan=plan, offset=offset, index=menu.index(action), prefix_len=len(menu),
                         expansion=action == move, synthetic=False)
        steps.append(dict(action=action, menu=menu, selection=selection, refused=start == end,
                          before=boards[start], after=boards[end]))
    queue = dict(kind="produce", city=5, before=None, after=scout["item"])
    ledger = [dict(plan=2, offset=3, action=dict(move, type="move_to", unit=1 << 20))]
    trial = dict(steps=steps, mask=7, variant="V1", report=dict(ledger=ledger),
                 proofs=[{}, {}, {}, dict(effect=queue), {}],
                 payments=[None, dict(birth=82, debit=160, population=[3, 2]), None, None, None])
    control = deepcopy({k: v[:3] if isinstance(v, list) else v for k, v in trial.items()})
    births = []
    for plan, unit in enumerate((free, paid), 1):
        birth = {k: unit[k] for k in ("kind", "pos", "id")}
        births.append(dict(plan=plan, offset=0, projected=[dict(birth, id=1 << 20)], observed=[birth]))

    def snapshot(board):
        return dict(view=board["view"], visible_origins=[81, 82, 9], difference=None,
                    roster=dict(cities=[5], units=[{k: v for k, v in u.items() if k != "formation"}
                                                   for u in board["units"]]))

    before, after = map(snapshot, boards[3:])
    guard = dict(action=move, selection=deepcopy(steps[-1]["selection"]), before=before,
                 immediate=after, pending=deepcopy(after), projected=deepcopy(after["roster"]),
                 apply_error=None, first_failure="ignore")
    return control, dict(branch="blocked", turn=51, variant="V1", mask=7, trial=trial,
                         projection=dict(births=births, step=guard))


class Recount(unittest.TestCase):
    def setUp(self):
        self.control, self.check = fixture()
        self.step = self.check["projection"]["step"]
        self.move = self.check["trial"]["steps"][-1]

    def score(self):
        return _measure(100139, 0, "blocked", self.control, self.check)

    def test_reused_handle_and_shared_destination(self):
        self.assertEqual(self.score(), dict(seed=100139, seat=0, branch="blocked", turn=51, variant="V1",
                                            paid=82, free=81, scout_queued=True, arrived=True,
                                            applied=True, first_failure=None, missing=[], lost_sight=[]))

    def test_order_and_empty_cases(self):
        buy = deepcopy(self.control["steps"][1])
        buy["before"].update(turn=56, units=[])
        buy["after"].update(turn=56, units=[dict(buy["after"]["units"][1], owner=1, pos=[4, 10])])
        trials = [dict(mask=3, variant=v, steps=[buy], payments=[dict(birth=82)]) for v in ("V0", "V1")]
        branches = [dict(branch=b, trials=trials) for b in ("blocked", "open")]
        old = {(100123, 1): dict(branches=branches)}
        decision = dict(turn=51, trials=[self.control])
        accord = {(100139, 0): dict(branches=[dict(branch="blocked", decisions=[decision])])}
        checks = [dict(branch=b["branch"], variant=t["variant"], mask=3, turn=56,
                       projection=dict(births=[], step=None)) for b in branches for t in trials]
        text = "".join("av2_step case " + json.dumps(dict(seed=seed, seat=seat, checks=rows)) + "\n"
                       for seed, seat, rows in [(100123, 0, []), (100123, 1, checks),
                                                (100139, 0, [self.check]), (100139, 1, [])])
        with patch("recount._prior", side_effect=[old, accord]):
            rows = recount(text)
        self.assertEqual([r["arrived"] for r in rows], [False] * 4 + [True])
        self.assertEqual([r["variant"] for r in rows], ["V0", "V1", "V0", "V1", "V1"])

    def test_visibility_is_at_the_origin_and_immediate_wins(self):
        for uid in (9, 11, 13):
            rival = dict(id=uid, owner=1, kind="warrior", pos=[uid, 2], moves=2)
            self.step["before"]["roster"]["units"].append(rival)
            self.step["projected"]["units"].append(rival)
        self.step["before"]["visible_origins"].append(11)
        self.step["immediate"]["visible_origins"] = [81, 82, 11]
        out = self.score()
        self.assertEqual((out["first_failure"], out["missing"], out["lost_sight"]),
                         ("immediate", [9, 11, 13], [9]))
        self.assertTrue(out["arrived"])

    def test_disappearance_requires_an_unchanged_rival_origin(self):
        before = dict(id=9, owner=1, pos=[6, 7], kind="warrior", moves=1)
        self.step["before"]["roster"]["units"].append(before)
        self.step["projected"]["units"].append(dict(before, pos=[7, 7]))
        self.step["immediate"]["visible_origins"] = [81, 82]
        out = self.score()
        self.assertEqual(out["missing"], [9])
        self.assertEqual(out["lost_sight"], [])

    def test_pending_then_apply_failure(self):
        self.step["pending"]["difference"] = dict(field="players.gold", expected=40, observed=39)
        self.assertEqual(self.score()["first_failure"], "pending")
        self.step.update(apply_error="failed", projected=None)
        self.assertEqual(self.score()["first_failure"], "apply")
        self.assertIs(self.score()["applied"], False)

    def test_skipped_guard_and_refused_move(self):
        self.check["projection"]["step"] = None
        self.assertTrue(self.score()["arrived"])
        self.assertIsNone(self.score()["applied"])
        self.move.update(refused=True, after=self.move["before"])
        self.assertFalse(self.score()["arrived"])
        self.check["trial"]["steps"].pop()
        self.assertTrue(self.score()["scout_queued"])
        self.check["trial"]["steps"].pop()
        self.assertFalse(self.score()["scout_queued"])

    def test_wrong_menu_index(self):
        self.move["selection"]["index"] = self.step["selection"]["index"] = 0
        self.assertRaises(ValueError, self.score)

    def test_displaced_builder(self):
        self.move["after"]["units"][0] = dict(self.move["after"]["units"][0], pos=[4, 9])
        self.check["projection"]["step"] = None
        self.assertRaises(ValueError, self.score)

    def test_wrong_arriving_unit(self):
        self.move["after"]["units"][1]["kind"] = "builder"
        self.check["projection"]["step"] = None
        self.assertRaises(ValueError, self.score)

    def test_cancelled_plan(self):
        self.check["projection"]["births"][1]["plan"] = 1
        self.assertRaises(ValueError, self.score)
