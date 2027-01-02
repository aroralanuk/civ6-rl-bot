"""The omitted teacher ID must never take credit for the actual newborn."""
from copy import deepcopy

import pytest

from scripts.av2 import boundary, causes, faith_attack as fa
from scripts.av2.screen_receipts import _replay_action


def set_log(row):
    logged = [1, _replay_action(row["action"])]
    row["wire"] = causes.compact(logged).decode()
    row["after"]["log"] = boundary.log_after(row["before"]["log"], [logged])
    return row


def state(i):
    return {"game": f"fnv1a64:{100 + i:016x}", "log": f"fnv1a64:{200 + i:016x}", "log_len": 3579 + i}


def attack():
    a = {"type": "attack", "unit": 127, "target": [1, 7]}
    before = {"attacker": [127, 1, "pikeman", [2, 6], 100], "defender": [37, 0, "warrior", [1, 7], 70]}
    after = deepcopy(before)
    after["attacker"][-1] = 76
    after["defender"][-1] = 49
    return set_log(dict(action=a, before=state(0), after=state(1), units_before=before, units_after=after,
                strike=dict(visible=True, targetable_units=[37], units=[[37, 0]], pos=[1, 7],
                            defense=None, city=None, blocking_units=[], war={"0": True},
                            targetable_defense=False, blocked_by_defense=False),
                visible=True, occupants=[37], error=None, logged=[1, deepcopy(a)],
                view=[deepcopy(a)], menu=[{"type": "end_turn"}, deepcopy(a)]))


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
    row.update(after=state(0), error="no moves left", logged=None, wire=None)
    assert not check(row)["applied"]
    row["units_after"]["defender"][-1] -= 1
    with pytest.raises(ValueError):
        check(row)


@pytest.mark.parametrize("mutate", [
    lambda r: r["after"].update(game=state(0)["game"]),
    lambda r: r["after"].update(log=state(1)["log"]),
    lambda r: r.update(wire='[1,{"unit":127,"type":"attack","target":[1,7]}]'),
    lambda r: r["units_after"]["defender"].__setitem__(3, [0, 7]),
    lambda r: r["units_after"]["attacker"].__setitem__(3, [1, 7]),
    lambda r: r["strike"].update(defense={"hp": 100}),
    lambda r: r["strike"].update(city=[10, 0]),
    lambda r: r["strike"].update(targetable_units=[36]),
    lambda r: r["strike"].update(war={"0": False}),
    lambda r: r["strike"].update(war={"0": 1}),
    lambda r: r["strike"].update(blocked_by_defense=True),
    lambda r: r["strike"].update(targetable_defense=True),
    lambda r: r["units_after"]["attacker"].__setitem__(4, 101),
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


def fork():
    # Keep the published purchase and fabricate the separate combat outcome.
    from pathlib import Path
    from scripts.av2 import causes, faith
    path = Path(__file__).parents[2] / "results/action_v2/causes-078e38dd0d4b/turn137.json"
    assert causes.sha(path) == "e0531f8a1c4f6297389ea63ade68813902f8402960936385bf7cef1e09ea5b53"
    old = causes.read(path)[1]
    h = old["evidence"]
    plan = list(faith.anchors())[1][2]
    control = dict(action=plan, error="not your unit", menu=[], view=[], logged=None, wire=None)
    target = dict(visible=True, targetable_units=[37], units=[[37, 0]], pos=[1, 7], defense=None, city=None)
    s0 = dict(h["control"]["before"], log_len=3577)
    s1 = dict(h["adoption"]["after"], log_len=3578)
    s2 = dict(h["enabled"]["after"], log_len=3579)
    cut = dict(state=s0)
    row = attack()
    row["before"] = s2
    set_log(row)
    fixture = dict(historic=deepcopy(h), buy=h["buy"], planned=plan, paid=h["enabled"]["paid"],
                   birth=deepcopy(h["enabled"]["births"][0]), bridge=[], baseline_end=cut,
                   control=dict(control, before=s0, after=s0), actual=row,
                   stale=dict(control, before=s2, after=s2, view=row["view"], menu=row["menu"]))
    for label, action, before, after in (("adopt", faith.GOVERNMENT, s0, s1), ("purchase", h["buy"], s1, s2)):
        fixture[label] = set_log(dict(action=action, logged=[1, action], error=None, before=before, after=after,
                              view=[action], menu=[]))
    return fixture, old, [cut], target


def test_separate_pre_hill_branch():
    summary = fa._branch(*fork())
    assert summary["hill_deployed"] and summary["effect"]["damage"] == 21
    assert summary["purchase"]["menu_rank"] is None


@pytest.mark.parametrize("mutate", [
    lambda r: r["stale"].update(before=state(0), after=state(0)),
    lambda r: r.update(paid=0),
    lambda r: r["birth"].update(id=130),
    lambda r: r["purchase"].update(before=state(-1)),
    lambda r: r["stale"].update(menu=[]),
    lambda r: r["control"].update(error="no moves"),
    lambda r: r["control"]["view"].append(r["planned"]),
    lambda r: r["actual"].update(before=r["historic"]["deploy"]["attempt"]["after"]),
    lambda r: r.update(bridge=[{}]),
    lambda r: r["adopt"].update(view=[]),
])
def test_unmatched_intervention(mutate):
    row, *rest = fork()
    mutate(row)
    with pytest.raises(ValueError):
        fa._branch(row, *rest)


def test_decode_only_the_four_authenticated_anchor_lines(tmp_path, monkeypatch):
    from scripts.av2 import causes, faith
    import json
    shard = tmp_path / "events.jsonl"
    selected = dict(zip((4955, 4959, 4960, 4962), (1361, 1364, 1364, 1364), strict=True))
    with shard.open("w") as out:
        for i in range(1, 4965):
            item = dict(key=fa.KEY, arm="M", plan=136, decision=selected[i]) if i in selected else {}
            print(json.dumps(item), file=out)
    monkeypatch.setattr(fa, "EVENTS", causes.sha(shard))
    monkeypatch.setattr(faith, "local_trials", lambda rows: [])
    decode = causes.decode
    opened = []

    def observe(data):
        opened.append(decode(data))
        return opened[-1]

    monkeypatch.setattr(causes, "decode", observe)
    rows, _ = fa.history(shard)
    assert rows == opened
    with shard.open("a") as out:
        print("{}", file=out)
    with pytest.raises(ValueError, match="different historical shard"):
        fa.history(shard)
    assert rows == opened
