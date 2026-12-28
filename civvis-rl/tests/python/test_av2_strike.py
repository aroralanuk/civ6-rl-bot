"""Synthetic Task 27 strike captures at a fixed hex, without a game."""

import pytest

from scripts.av2.causes import check_strike


DIRECT = ("attack", "ranged", "air_strike")
BOMBARD = ("city_strike", "encampment_strike", "district_strike")
KINDS = DIRECT + BOMBARD + ("priority_target", "theological_attack")
FORT = dict(city=7, owner=2, identity=[[3, 4], 0], district="encampment", hp=0, wall_hp=10)
CENTER = dict(FORT, district=None, identity=[[5, 4], 0])


def tile(**fields):
    return dict(pos=[5, 4], city=None, units=[[10, 1], [20, 1]], visible=True,
                defense=None, targetable_defense=False, blocked_by_defense=False,
                targetable_units=[], blocking_units=[], war={}) | fields


def witness(kind, observed, projected=None, *, after=None, flags=(), links=None):
    actor = dict(city=4) if kind in BOMBARD else dict(unit=5)
    if kind == "district_strike":
        actor["source"] = [4, 3]
    event = dict(seat=0, action=dict(type=kind, target=[5, 4], **actor), captures=[
        dict(field="target", before=observed, after=observed)])
    if projected is not None:
        event["captures"].append(dict(field="projected_target", before=projected,
                                      after=projected if after is None else after))
    check_strike(event, dict(kind=kind, reconstructed=projected is not None, choices=[],
                             flags=["declined", *flags], links=links or {}))


def check(kind, after):
    # Change just the projected result. A skipped request leaves the observed pair equal.
    before = tile(targetable_units=[10], war={} if kind == "theological_attack" else {"1": True})
    witness(kind, before, before, after=after)


@pytest.mark.parametrize("damage", [
    dict(units=None), dict(units=[[10, 1, 2]]), dict(units=[[10, True]]),
    dict(units=[[10, 1], [10, 2]]), dict(units=[[2**32, 1]]), dict(units=[[-1, 1]]),
    dict(targetable_units=[10.0]), dict(targetable_units=[10, 10]), dict(targetable_units=[99]),
    dict(targetable_units=[20, 10]), dict(targetable_units=[10], units=[[10, 0], [20, 1]]),
    dict(blocking_units=[False]), dict(blocked_by_defense=0), dict(targetable_defense=1),
    dict(war=[]), dict(war={"1": 1}), dict(war={1: True}), dict(war={"01": True}),
    dict(war={"1": True, "0": False}), dict(war={"1": True, "2": False}),
])
def test_strict_physical_ids_hostility_and_targets(damage):
    snapshot = tile(war={"1": True})
    check("attack", snapshot)  # The stack need not contain any eligible units.
    with pytest.raises(ValueError, match="strike"):
        check("attack", dict(snapshot, **damage))


@pytest.mark.parametrize("kind", DIRECT + BOMBARD)
@pytest.mark.parametrize("damage", [
    dict(blocking_units=[]), dict(blocking_units=[20]), dict(blocking_units=[10, 20]),
    dict(blocking_units=[20, 20]), dict(blocking_units=[30, 20]), dict(targetable_units=[10]),
    dict(war={"2": False}), dict(war={"1": True, "2": True}),
    dict(war={"1": True, "2": False, "3": False}),
])
def test_all_peaceful_occupants_veto_the_entire_scan(kind, damage):
    blocked = tile(units=[[10, 1], [20, 2], [30, 2], [40, 0]],
                   war={"1": True, "2": False}, blocking_units=[20, 30])
    check(kind, blocked)
    with pytest.raises(ValueError, match="strike"):
        check(kind, dict(blocked, **damage))


@pytest.mark.parametrize("damage", [
    dict(city=None), dict(city=[7, True]), dict(city=[8, 2]), dict(city=[7, 1]),
    dict(defense=None), dict(defense=FORT), dict(defense=dict(CENTER, identity=[[4, 4], 0])),
    dict(defense=dict(CENTER, identity=[[5, 4], False])), dict(defense=dict(CENTER, hp=True)),
    dict(defense=dict(CENTER, wall_hp=10.0)), dict(defense=dict(CENTER, owner=2.0)),
    dict(defense=dict(CENTER, city=7.0)), dict(defense=dict(CENTER, district="")),
    dict(defense={k: v for k, v in CENTER.items() if k != "wall_hp"}),
])
def test_center_and_defense_identify_the_same_physical_city_even_when_hidden(damage):
    hidden = tile(visible=False, city=[7, 2], defense=CENTER)
    check("attack", hidden)
    with pytest.raises(ValueError, match="strike"):
        check("attack", dict(hidden, **damage))


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("damage", [
    dict(war={"1": True}), dict(blocking_units=[10]), dict(targetable_units=[10]),
    dict(targetable_defense=True), dict(blocked_by_defense=True),
])
def test_unseen_tile_retains_inventory_without_target_decisions(kind, damage):
    hidden = tile(visible=False, defense=FORT)
    check(kind, hidden)
    with pytest.raises(ValueError, match="strike"):
        check(kind, dict(hidden, **damage))


@pytest.mark.parametrize("kind", DIRECT)
def test_only_a_hostile_defense_preempts_the_bystanders(kind):
    hit = tile(defense=FORT, targetable_defense=True, war={"2": True})
    check(kind, hit)
    check(kind, tile(defense=FORT, war={"2": False, "1": True}, targetable_units=[10]))
    check(kind, tile(defense=dict(FORT, owner=0), war={"1": False}, blocking_units=[10, 20]))
    for damage in (dict(defense=None), dict(targetable_defense=False), dict(war={}),
                   dict(war={"2": False}), dict(war={"1": False, "2": True}),
                   dict(blocking_units=[10]), dict(targetable_units=[10])):
        with pytest.raises(ValueError, match="strike"):
            check(kind, dict(hit, **damage))


@pytest.mark.parametrize("kind", BOMBARD)
def test_bombardment_cannot_hit_a_shield_or_consult_the_stack(kind):
    shield = tile(defense=FORT, blocked_by_defense=True)
    check(kind, shield)
    for damage in (dict(blocked_by_defense=False), dict(defense=None), dict(targetable_defense=True),
                   dict(war={"1": True}), dict(targetable_units=[10])):
        with pytest.raises(ValueError, match="strike"):
            check(kind, dict(shield, **damage))


@pytest.mark.parametrize("kind", ["ranged", "air_strike"])
def test_patrols_can_be_based_elsewhere_and_cannot_veto_the_shot(kind):
    check(kind, tile(war={"1": True, "2": False}, targetable_units=[10]))
    check(kind, tile(units=[], war={"1": True, "2": False}, targetable_units=[99]))
    check(kind, tile(war={"1": True}, targetable_units=[10, 99]))
    with pytest.raises(ValueError, match="strike"):
        check(kind, tile(units=[[10, 0]], war={"1": True}, targetable_units=[10]))
    for war in ({}, {"1": False}, {"1": True, "2": True}):
        with pytest.raises(ValueError, match="strike"):
            check(kind, tile(units=[], war=war, targetable_units=[99]))


def test_priority_only_consults_possible_escorted_targets():
    stack = tile(defense=FORT, units=[[10, 1], [20, 1], [30, 2]])
    check("priority_target", stack)
    check("priority_target", dict(stack, war={"1": False}))
    check("priority_target", dict(stack, war={"1": True}, targetable_units=[10]))
    for war, targets in [({"2": True}, [30]), ({"1": False}, [10]), ({"1": True}, []),
                         ({"1": True}, [10, 20]), ({}, [10])]:
        with pytest.raises(ValueError, match="strike"):
            check("priority_target", dict(stack, war=war, targetable_units=targets))


def test_theological_targets_ignore_war_and_only_foreign_centers_block():
    duel = tile(defense=FORT, targetable_units=[10])
    check("theological_attack", duel)
    check("theological_attack", tile())
    check("theological_attack", dict(duel, city=[7, 0], defense=dict(CENTER, owner=0)))
    check("theological_attack", tile(city=[7, 2], defense=CENTER, blocked_by_defense=True))
    for damage in (dict(city=[7, 2], defense=CENTER), dict(war={"1": True}),
                   dict(blocked_by_defense=True), dict(blocking_units=[20]),
                   dict(targetable_units=[99]), dict(units=[[10, 0]]),
                   dict(units=[[5, 1]], targetable_units=[5])):
        with pytest.raises(ValueError, match="strike"):
            check("theological_attack", dict(duel, **damage))
    with pytest.raises(ValueError, match="strike"):
        witness("theological_attack", duel, flags=["missing"])


def test_treaty_source_can_be_unknown_or_shared_with_unobserved_damage():
    open_tile = tile(units=[[10, 1], [20, 2]], war={"1": True, "2": True}, targetable_units=[10])
    blocked = dict(open_tile, war={"1": True, "2": False}, targetable_units=[], blocking_units=[20])
    source = {"step": 3}
    for links in ({"war": None}, {"war": source}, {"war": None, "target": None}):
        witness("attack", open_tile, blocked, links=links)
    # A failed reconstruction may have known inputs even without a projected capture.
    witness("attack", open_tile, links={"war": source})
    for links in ({}, {"target": None}, {"war": source, "target": None}):
        with pytest.raises(ValueError, match="strike"):
            witness("attack", open_tile, blocked, links=links)


def test_arriving_blocker_and_visibility_loss_are_not_treaties():
    clear = tile(units=[[10, 1]], war={"1": True}, targetable_units=[10])
    arrived = tile(units=[[10, 1], [20, 2]], war={"1": True, "2": False}, blocking_units=[20])
    hidden = tile(visible=False)
    # Matching visible lists can conceal a unit injury.
    witness("attack", clear, clear, links={"target": {"step": 3}})
    for projected in (arrived, hidden):
        witness("attack", clear, projected, links={"target": None})
        for links in ({}, {"war": None}, {"target": None, "war": None}):
            with pytest.raises(ValueError, match="strike"):
                witness("attack", clear, projected, links=links)
    with pytest.raises(ValueError, match="strike"):
        witness("attack", clear, hidden, links={"target": {"step": 3}})
    witness("attack", hidden, flags=["missing_target"], links={"target": None})
    with pytest.raises(ValueError, match="strike"):
        witness("attack", hidden, flags=["missing_target"], links={"target": {"step": 3}})


def test_pool_damage_explains_a_direct_hit_but_not_a_change_behind_a_shield():
    before = tile(defense=FORT, blocked_by_defense=True)
    after = dict(before, defense=dict(FORT, wall_hp=0))
    witness("city_strike", after, before, flags=["missing_target"])
    with pytest.raises(ValueError, match="strike"):
        witness("city_strike", after, before, flags=["missing_target"], links={"target": None})
    direct = dict(targetable_defense=True, blocked_by_defense=False, war={"2": True})
    witness("attack", dict(after, **direct), dict(before, **direct), links={"target": None})
    with pytest.raises(ValueError, match="strike"):
        witness("attack", dict(after, **direct), dict(before, **direct))


def test_defense_treaty_and_physical_damage_need_separate_evidence():
    peace = tile(units=[], defense=FORT, war={"2": False})
    hit = dict(peace, targetable_defense=True, war={"2": True})
    damaged = dict(hit, defense=dict(FORT, wall_hp=5))
    witness("attack", hit, peace, links={"war": None})
    witness("attack", damaged, peace, links={"war": None, "target": None})
    with pytest.raises(ValueError, match="strike"):
        witness("attack", hit, peace, links={"war": None, "target": None})
    with pytest.raises(ValueError, match="strike"):
        witness("attack", damaged, peace, links={"war": None})


@pytest.mark.parametrize("kind,flags", [("priority_target", []), ("theological_attack", ["missing"])])
def test_single_friendly_unit_cannot_supply_an_escort_or_an_absent_attackers_faith(kind, flags):
    lone = tile(units=[[10, 0]])
    witness(kind, lone, flags=[*flags, "missing_target"])
    with pytest.raises(ValueError, match="strike"):
        witness(kind, lone, flags=[*flags, "wrong_target"])


def test_observed_disposition_distinguishes_abstention_from_a_missing_target():
    hidden = tile(visible=False)
    witness("attack", hidden, flags=["advanced"])
    witness("attack", hidden, flags=["missing_target"])
    # A reused city can be marked wrong. The birth is not in a strike inventory.
    fort = tile(defense=FORT, targetable_defense=True, war={"2": True})
    witness("attack", fort, flags=["wrong_target"])
    own = tile(defense=dict(FORT, owner=0), war={"1": False}, blocking_units=[10, 20])
    witness("attack", own, flags=["wrong_target"])
    # The eligibility of a friendly unit, and even the presence of a friendly
    # patrol based elsewhere, are not in this capture.
    for flag in ("missing_target", "wrong_target"):
        witness("attack", tile(units=[[10, 0]]), flags=[flag])
        witness("ranged", tile(units=[]), flags=[flag])
    for snapshot, flags in ((hidden, []), (hidden, ["wrong_target"]), (fort, ["missing_target"]),
                            (hidden, ["advanced", "missing_target"]), (own, ["missing_target"]),
                            (tile(war={"1": True}, targetable_units=[10]), ["wrong_target"])):
        with pytest.raises(ValueError, match="strike"):
            witness("attack", snapshot, flags=flags)
