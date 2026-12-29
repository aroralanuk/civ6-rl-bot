"""A destination on the menu can belong to a different unit."""
import unittest

from menus import observe, render


def step():
    return dict(
        before=dict(units=[dict(id=12, kind="settler", owner=1, pos=[4, 10], moves=2)]),
        action=dict(type="end_turn"), refused=False,
        menu=[dict(type="end_turn"), dict(type="move", unit=4, to=[3, 10]),
              dict(type="move", unit=12, to=[4, 9]),
              dict(type="produce", city=5, item=dict(unit="scout"))])


class TestOfferAfterPayment(unittest.TestCase):
    def observed(self, row):
        return observe(row, 12, 1, "settler", 5, [3, 10])

    def test_same_tile_different_unit(self):
        result = self.observed(step())
        self.assertEqual(result["moves"], 1)
        self.assertEqual(result["other_actors"], 1)
        self.assertIsNone(result["direct_index"])
        self.assertEqual(result["scout_index"], 3)

    def test_live_actor_and_projection_are_distinct(self):
        row = step()
        row["menu"].append(dict(type="move", unit=1 << 20, to=[3, 10]))
        self.assertIsNone(self.observed(row)["direct_index"])
        row["menu"].append(dict(type="move", unit=12, to=[3, 10]))
        self.assertEqual(self.observed(row)["direct_index"], 5)
        self.assertFalse(self.observed(row)["submitted_direct"])

    def test_an_endpoint_is_not_a_step(self):
        row = step()
        row["menu"].append(dict(type="move_to", unit=12, to=[3, 10]))
        result = self.observed(row)
        self.assertEqual(result["endpoint_index"], 4)
        self.assertIsNone(result["direct_index"])

    def test_other_city_queue_and_wrong_identity(self):
        row = step()
        row["menu"][3]["city"] = 6
        self.assertIsNone(self.observed(row)["scout_index"])
        for changes in (dict(owner=0), dict(kind="builder"), dict(id=4)):
            row = step()
            row["before"]["units"][0].update(changes)
            with self.assertRaises(ValueError):
                self.observed(row)

    def test_payment_without_a_later_choice_keeps_header(self):
        self.assertEqual(len(render("").splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
