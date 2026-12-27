"""Invented public menus only. No map, reset, evaluator, or learner."""
from dataclasses import replace
import json
from pathlib import Path

import pytest

from scripts.av2 import purchase_opening as p


C, WEST, EAST, HILL = (2, 0), (2, 7), (2, 1), (3, 0)  # width 8, wrapped west
WAR = p.Kind("warrior", "military", None)
SLING = p.Kind("slinger", "military", "land")
BOAT = p.Kind("galley", "military", "sea")
SETTLER = p.Kind("settler", "civilian", None)
CITY = p.City(1, C, None)
GUARD = p.Unit(1, C, WAR, 2, False)
TRAIN = p.Produce(C, WAR)
PAY = p.Buy(C, WAR, "gold", 0, 80)
E, W, H = p.Move(0, EAST), p.Move(0, WEST), p.Move(0, HILL)
END = "end_turn"


def tile(at, hills=False):
    return p.Tile(at, hills, False, True, None, False)


def start():
    return p.View(seat=1, turn=10, orders=2, gold=80, width=8,
                  cities=(CITY,), units=(GUARD,),
                  sight=(tile(C), tile(WEST), tile(EAST), tile(HILL, True)),
                  offers=(END, W, None, p.Research("pottery"), H, TRAIN, E, p.Research("mining")))


def branches():
    common = start()
    blocked = replace(common, orders=3, offers=(END, H, E, W, TRAIN))
    opened = replace(common, orders=3, units=(replace(GUARD, at=EAST, moves=1),),
                     offers=(END, p.Research("pottery"), TRAIN, None, PAY))
    return common, blocked, opened


def test_registration_is_inert():
    spec = json.loads(Path(p.__file__).with_suffix(".json").read_text())
    assert spec["pin"] == "0e087d42e7e21ccba2bf941a528bf305fc9da50f"
    assert spec["status"] == "draft" and spec["promotion"] == "HOLD"
    assert spec["measured"] is False and spec["run_authorized"] is False


def test_found_in_place_keep_guard_and_never_spend_or_take_the_control():
    v = start()
    settler = replace(GUARD, kind=SETTLER)
    fresh = replace(v, cities=(), units=(GUARD, settler), offers=(END, None, p.Found(1)))
    assert p.opening(fresh) == 2
    for wrong in (GUARD, replace(settler, owner=0), replace(settler, moves=0)):
        with pytest.raises(ValueError):
            p.opening(replace(fresh, units=(GUARD, wrong)))
    poor = replace(v, gold=0)
    assert p.opening(poor) == 0
    assert p.opening(replace(poor, offers=poor.offers + (p.Produce(C, "building:monument"),))) == 8
    assert p.opening(replace(v, offers=v.offers + (p.Civic("code_of_laws"),))) == 8
    empty = replace(v, units=(replace(GUARD, at=WEST),), offers=(END, PAY, p.Move(0, C)))
    assert p.opening(empty) == 2
    assert p.opening(replace(empty, units=(replace(GUARD, at=WEST, linked=True),))) == 0


def test_only_own_city_and_active_land_combat_unit_or_formation_blocks_queue():
    v = start()
    other = p.City(0, WEST, None)
    with pytest.raises(ValueError):
        p.opening(replace(v, cities=(other,)))
    with pytest.raises(ValueError):
        p.opening(replace(v, cities=(CITY, replace(other, owner=1))))
    for head in ((WAR, 0), (SLING, 1), (WAR, 2)):
        busy = replace(v, cities=(replace(CITY, head=head),))
        assert p.opening(busy) == 0
        assert p.opening(replace(busy, offers=busy.offers + (p.Produce(C, "building:granary"),))) == 8
    for head in ((BOAT, 0), (SETTLER, 0), "building:granary"):
        assert isinstance(p.opening(replace(v, cities=(replace(CITY, head=head),))), p.Fork)


@pytest.mark.parametrize("changes", [
    {"owner": 0}, {"moves": 0}, {"linked": True}, {"kind": BOAT}, {"kind": SETTLER},
    {"kind": p.Kind("fighter", "military", "air")},
])
def test_only_a_movable_unlinked_owned_land_guard(changes):
    assert p.opening(replace(start(), units=(replace(GUARD, **changes),))) == 0


def test_no_guessing_eligibility_from_menu_length_or_fog():
    v = start()
    for units in ((GUARD, replace(GUARD, owner=0)), (GUARD, GUARD),
                  (GUARD, replace(GUARD, at=HILL, kind=SETTLER))):
        assert p.opening(replace(v, units=units)) == 0
    assert p.opening(replace(v, sight=v.sight[:-1])) == 0  # remembered hill is absent
    for bad in (dict(water=True), dict(passable=False), dict(hills=False)):
        assert p.opening(replace(v, sight=v.sight[:-1] + (replace(v.sight[-1], **bad),))) == 0
    for hazard in (dict(camp=True), dict(improvement="goody_hut"), dict(improvement="meteor_goody")):
        sight = tuple(replace(t, **hazard) if t.at == EAST else t for t in v.sight)
        assert p.opening(replace(v, sight=sight)) == 0
        hill = replace(v.sight[-1], **hazard)
        assert p.opening(replace(v, sight=v.sight[:-1] + (hill,))) == p.opening(v)
    far = (4, 0)
    assert p.opening(replace(v, sight=v.sight[:-1] + (tile(far, True),),
                             offers=v.offers + (p.Move(0, far),))) == 0
    for offers in ((END, W, E, H, TRAIN), (END, W, H, TRAIN, p.Research("mining"), None),
                   v.offers + (PAY,), (END, W, H, E, p.Research("mining"))):
        assert p.opening(replace(v, offers=offers)) == 0


def test_fork_indices_are_local_and_ordering_is_visible_even_across_seam():
    a = start()
    b = replace(a, sight=a.sight[::-1], offers=(END, *reversed(a.offers[1:])))
    for v in (a, b):
        fork = p.opening(v)
        assert v.offers[fork.blocked] == p.Research("mining")
        assert v.offers[fork.opened] == E
        assert v.offers[fork.otherwise] == END
    assert p.opening(a) != p.opening(b)
    assert p.opening(replace(a, seat=0, cities=(replace(CITY, owner=0),),
                             units=(replace(GUARD, owner=0),))) == p.opening(a)
    assert isinstance(p.opening(replace(a, turn=250, orders=60)), p.Fork)
    assert p.opening(replace(a, orders=61)) == 0


def test_refresh_each_branch_and_each_witness_order_without_reusing_actor_ranks():
    common, blocked, opened = branches()
    pair = p.matched(common, blocked, opened)
    assert blocked.offers[pair.blocked_move] == E and opened.offers[pair.open_buy] == PAY
    cleared = replace(opened, orders=4, offers=(END, PAY, TRAIN))
    assert p.buy_after_clear(opened, cleared) == 1
    for before in (opened, cleared):
        after = replace(before, orders=before.orders + 1, gold=0,
                        units=(*before.units, GUARD),
                        offers=(END, None, p.Move(1, WEST), p.Move(1, HILL)))
        assert p.deployment(pair, before, after) == 3
        for offers in ((END, H, W), (END, p.Move(1, HILL)), (END, p.Move(1, WEST))):
            with pytest.raises(ValueError):
                p.deployment(pair, before, replace(after, offers=offers))
        with pytest.raises(ValueError):
            p.deployment(pair, before, replace(after, units=(*before.units, replace(GUARD, moves=0))))


def test_no_visible_substitution_or_newly_seen_hill_in_the_witness():
    common, blocked, opened = branches()
    pair = p.matched(common, blocked, opened)
    after = replace(opened, orders=4, gold=0, units=(GUARD, *opened.units), offers=(END, H, W))
    assert p.deployment(pair, opened, after) == 1  # same rank as old guard in common
    for units in ((GUARD,), (GUARD, *opened.units, GUARD), (replace(GUARD, owner=0), *opened.units)):
        with pytest.raises(ValueError):
            p.deployment(pair, opened, replace(after, units=units))
    unseen = (1, 0)
    with pytest.raises(ValueError):
        p.deployment(pair, opened, replace(after, sight=(*after.sight, tile(unseen, True)),
                                           offers=(END, p.Move(0, unseen), W)))


@pytest.mark.parametrize("remaining", [80, 79.5, 1, -1])
def test_free_wrongly_priced_or_overdrawn_birth_is_not_a_visible_witness(remaining):
    common, blocked, opened = branches()
    pair = p.matched(common, blocked, opened)
    after = replace(opened, orders=4, gold=remaining, units=(GUARD, *opened.units), offers=(END, H, W))
    with pytest.raises(ValueError, match="debit"):
        p.deployment(pair, opened, after)


def test_fractional_gold_and_visible_debit_are_compared_on_the_same_order():
    common, blocked, opened = (replace(v, gold=101.3) for v in branches())
    opened = replace(opened, offers=(*opened.offers[:-1], replace(PAY, quote=79.7)))
    pair = p.matched(common, blocked, opened)
    after = replace(opened, orders=4, gold=21.6, units=(GUARD, *opened.units), offers=(END, H, W))
    assert p.deployment(pair, opened, after) == 1
    with pytest.raises(ValueError, match="debit"):
        p.deployment(pair, opened, replace(after, gold=21.601))


def test_research_cue_distinguishes_the_scored_pair_but_fails_at_the_two_other_prefixes():
    common, blocked, opened = branches()
    cleared = replace(opened, orders=4, offers=(END, PAY, TRAIN))
    # Simulate "buy iff research appears, else move", with EndTurn if
    # the requested action is absent. This picks both scored first steps.
    pair = p.matched(common, blocked, opened)
    shortcut = (0, pair.blocked_move, pair.open_buy, 0)
    d = p.cue_probe(common, blocked, opened, cleared, shortcut)
    assert d["research_offered"] == (True, False, True, False)
    assert d["orders"] == (2,3,3,4)
    assert d["research_separates_pair"] is True
    assert d["matches_intent"] == (False, True, True, False)
    # The same move target and buy are at different indices on each path.
    refreshed = (common.offers.index(E), pair.blocked_move, pair.open_buy, cleared.offers.index(PAY))
    assert all(p.cue_probe(common, blocked, opened, cleared, refreshed)["matches_intent"])
    # Production of the same military unit is never a purchase.
    train = (common.offers.index(W), pair.blocked_move, opened.offers.index(TRAIN), cleared.offers.index(TRAIN))
    assert p.cue_probe(common, blocked, opened, cleared, train)["matches_intent"] == (True,True,False,False)


def test_no_research_cue_is_inferred_from_omitted_or_masked_candidates():
    common, blocked, opened = branches()
    opened = replace(opened, offers=(END, TRAIN, PAY))
    cleared = replace(opened, orders=4)
    d = p.cue_probe(common, blocked, opened, cleared, (1,1,2,2))
    assert d["research_separates_pair"] is False
    for invalid in ((1,1,2), (True,1,2,2), (1,1,3,2), (1,-1,2,2)):
        with pytest.raises(ValueError):
            p.cue_probe(common, blocked, opened, cleared, invalid)
    with pytest.raises(ValueError):
        p.cue_probe(common, blocked, opened, replace(cleared, offers=(END, TRAIN, PAY, p.Research("mining"))),
                    (1,1,2,2))
    with pytest.raises(ValueError):
        p.cue_probe(common, blocked, replace(opened, offers=(END, TRAIN)), cleared, (1,1,1,2))


def test_garrison_move_requires_a_spent_movement_point_or_fraction():
    common, blocked, opened = branches()
    for moves in (0, 1.75):
        assert p.matched(common, blocked, replace(opened, units=(replace(GUARD, at=EAST, moves=moves),)))
    with pytest.raises(ValueError, match="departure"):
        p.matched(common, blocked, replace(opened, units=(replace(GUARD, at=EAST),)))


@pytest.mark.parametrize("order", [
    p.Move(0, (2, True)), p.Buy((2, False), WAR, "gold", 0, 80), p.Produce((2, 0.0), WAR),
    p.Move(0, (2, 8)), p.Move(0, (-1, 0)), p.Research(""), p.Civic(""),
])
def test_invalid_projected_operand_cannot_alias_a_tile_or_win_a_tie(order):
    with pytest.raises(ValueError):
        replace(start(), offers=(END, order))


def test_quote_only_on_refreshed_open_offer_with_same_production_distractor():
    common, blocked, opened = branches()
    for change in (dict(currency="faith"), dict(formation=1), dict(quote=81), dict(quote=0),
                   dict(city=WEST), dict(unit=BOAT), dict(unit=SETTLER), dict(unit=SLING)):
        offers = (*opened.offers[:-1], replace(PAY, **change))
        assert p.matched(common, blocked, replace(opened, offers=offers)) is None
    assert p.matched(common, blocked, replace(opened, offers=(END, PAY, None))) is None
    for offers in ((END, TRAIN, replace(PAY, quote=79)), (END, TRAIN), (END, PAY)):
        with pytest.raises(ValueError):
            p.buy_after_clear(opened, replace(opened, orders=4, offers=offers))


def test_witness_uses_price_then_text_and_rematches_competing_units():
    common, blocked, opened = branches()
    rival = p.Produce(C, SLING)
    common = replace(common, offers=(*common.offers, rival))
    blocked = replace(blocked, offers=(*blocked.offers, rival))
    for cost, wanted in ((80, SLING), (79, WAR)):
        offers = (END, TRAIN, rival, replace(PAY, quote=cost), replace(PAY, unit=SLING))
        for menu in (offers, (END, *reversed(offers[1:]))):
            view = replace(opened, offers=menu)
            pair = p.matched(common, blocked, view)
            assert view.offers[pair.open_buy].unit == wanted
    # A new training option in just one branch must not change the witness.
    assert p.matched(start(), branches()[1], view) is None


def test_unrelated_order_must_leave_guard_and_economics_intact_and_open_move_must_land():
    common, blocked, opened = branches()
    for view in (blocked, opened):
        for change in (dict(seat=0), dict(turn=11), dict(orders=2), dict(gold=90),
                       dict(cities=(replace(CITY, head=(WAR, 1)),)), dict(sight=view.sight[:-1])):
            bad = replace(view, **change)
            with pytest.raises(ValueError):
                p.matched(common, bad if view is blocked else blocked, bad if view is opened else opened)
    for bad in (replace(blocked, offers=(*blocked.offers, PAY)), replace(blocked, units=opened.units),
                replace(blocked, offers=common.offers),
                replace(blocked, units=(replace(GUARD, moves=1),)), replace(blocked, offers=(END, W, H))):
        with pytest.raises(ValueError):
            p.matched(common, bad, opened)
    for bad in (GUARD, replace(GUARD, at=HILL), replace(GUARD, at=EAST, owner=0),
                replace(GUARD, at=EAST, moves=3)):
        with pytest.raises(ValueError):
            p.matched(common, blocked, replace(opened, units=(bad,)))
    with pytest.raises(ValueError):
        p.buy_after_clear(opened, replace(opened, orders=4, units=(replace(GUARD, at=EAST, owner=0),)))


def test_reject_hidden_fields_bad_menus_and_invalid_numbers():
    v = start()
    for name in ("next_id", "eligible", "seed", "witness", "reward", "blocked_quote"):
        with pytest.raises(TypeError):
            replace(v, **{name: 1})
    for change in (dict(gold=float("nan")), dict(turn=251), dict(offers=()), dict(offers=(TRAIN,)),
                   dict(cities=(replace(CITY, owner=True),)), dict(cities=(replace(CITY, head="unit:warrior"),)),
                   dict(cities=(replace(CITY, head=(WAR, -1)),)),
                   dict(cities=(CITY, p.City(0, WEST, (WAR, 0)))),
                   dict(offers=(END, p.Produce(C, "unit:warrior"))),
                   dict(sight=(replace(v.sight[0], water=None), *v.sight[1:])),
                   dict(units=(replace(GUARD, linked=None),)),
                   dict(sight=(*v.sight, tile((2, -1)))), dict(units=(replace(GUARD, owner=True),)),
                   dict(offers=v.offers + (W,)), dict(offers=(END,) + (None,) * 512),
                   dict(offers=(END, p.Move(-1, WEST))), dict(offers=(END, p.Move(False, WEST))),
                   dict(units=(replace(GUARD, moves=float("inf")),)),
                   dict(offers=(END, replace(PAY, quote=float("nan")))),
                   dict(offers=(END, PAY, replace(PAY, quote=79)))):
        with pytest.raises(ValueError):
            p.opening(replace(v, **change))
