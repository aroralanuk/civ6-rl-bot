"""The omitted teacher ID must never take credit for the actual newborn."""
from copy import deepcopy

import pytest

from scripts.av2 import faith_attack as fa


def state(i):
    return {"game": f"fnv1a64:{100 + i:016x}", "log": f"fnv1a64:{200 + i:016x}", "log_len": 3579 + i}


def attack():
    a = {"type": "attack", "unit": 127, "target": [1, 7]}
    before = {"attacker": [127, 1, "pikeman", [2, 6], 100], "defender": [37, 0, "warrior", [1, 7], 70]}
    after = deepcopy(before)
    after["attacker"][-1] = 76
    after["defender"][-1] = 49
    return dict(action=a, before=state(0), after=state(1), units_before=before, units_after=after,
                visible=True, occupants=[37], error=None, logged=[1, deepcopy(a)],
                view=[deepcopy(a)], menu=[{"type": "end_turn"}, deepcopy(a)])


def check(row):
    return fa.check_attack(row, actor=127, origin=[2, 6], target=[1, 7], defender=37, start=state(0))


def test_measure_actual_damage_independently_of_membership():
    row = attack()
    assert check(row) == dict(damage=21, removed=False, applied=True, view_rank=0, menu_rank=1)
    row["menu"].pop()
    assert check(row)["menu_rank"] is None
    row["units_after"]["defender"] = None
    row["units_after"]["attacker"][3] = [1, 7]
    assert check(row)["removed"] and check(row)["damage"] == 70


def test_keep_a_refusal_and_a_no_damage_success():
    row = attack()
    row["units_after"] = deepcopy(row["units_before"])
    assert check(row)["damage"] == 0
    row.update(after=state(0), error="no moves left", logged=None)
    assert not check(row)["applied"]
    row["units_after"]["defender"][-1] -= 1
    with pytest.raises(ValueError):
        check(row)


@pytest.mark.parametrize("mutate", [
    lambda r: r["action"].update(unit=130),
    lambda r: r["action"].update(target=[3, 5]),
    lambda r: r.update(visible=False),
    lambda r: r.update(occupants=[37, 21]),
    lambda r: r["units_before"]["defender"].__setitem__(0, 38),
    lambda r: r["units_before"]["attacker"].__setitem__(3, [3, 5]),
    lambda r: r["units_after"]["defender"].__setitem__(4, True),
    lambda r: r["units_after"]["attacker"].__setitem__(1, 0),
    lambda r: r["units_after"]["defender"].__setitem__(0, 36),
    lambda r: r["units_after"]["defender"].__setitem__(4, 100),
    lambda r: r.update(logged=None),
    lambda r: r["logged"][1].update(unit=130),
    lambda r: r.update(error="refused"),
    lambda r: r["after"].update(log_len=3581),
    lambda r: r["before"].update(game=state(1)["game"]),
    lambda r: r.update(view=[]),
    lambda r: r["menu"].append(r["action"]),
])
def test_corrupt_effect_is_rejected(mutate):
    row = attack()
    mutate(row)
    with pytest.raises(ValueError):
        check(row)
