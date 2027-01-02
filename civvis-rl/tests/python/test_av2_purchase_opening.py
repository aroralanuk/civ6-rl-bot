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
BUILDER = p.Kind("builder", "civilian", None)
STAGE, AWAY = (2, 2), (2, 3)
CITY = p.City(1, C, None)
GUARD = p.Unit(1, C, WAR, 2, False)
WORKER = p.Unit(1, STAGE, BUILDER, 2, False)
MOVED = replace(WORKER, at=AWAY, moves=1)
LEFT = replace(GUARD, at=EAST, moves=1)
OUT = p.Move(1, AWAY)
BUILD = p.Produce(C, BUILDER)
MINING, POTTERY = p.Research("mining"), p.Research("pottery")
TRAIN = p.Produce(C, WAR)
PAY = p.Buy(C, WAR, "gold", 0, 80)
E, W, H = p.Move(0, EAST), p.Move(0, WEST), p.Move(0, HILL)
END = "end_turn"


def tile(at, hills=False):
    return p.Tile(at, hills, False, True, None, False)


def start():
    return p.View(seat=1, turn=10, orders=2, gold=80, width=8, height=8,
                  cities=(CITY,), units=(GUARD, WORKER),
                  sight=(tile(C), tile(WEST), tile(EAST), tile(STAGE), tile(AWAY), tile(HILL, True)),
                  offers=(END, W, None, POTTERY, H, TRAIN, E, MINING, OUT))


def branches():
    common = start()
    blocked = replace(common, orders=3, units=(GUARD, MOVED),
                      offers=(END, H, E, W, TRAIN, MINING, POTTERY))
    opened = replace(common, orders=3, units=(LEFT, WORKER),
                     offers=(END, POTTERY, TRAIN, None, MINING, OUT, PAY))
    return common, blocked, opened


def frames():
    common, blocked, opened = branches()
    cleared = replace(opened, orders=4, units=(MOVED, LEFT), offers=(END, PAY, TRAIN, MINING, POTTERY))
    return common, blocked, opened, cleared


def test_registration_is_inert():
    spec = json.loads(Path(p.__file__).with_suffix(".json").read_text())
    assert spec["pin"] == "0e087d42e7e21ccba2bf941a528bf305fc9da50f"
    assert spec["status"] == "draft" and spec["promotion"] == "HOLD"
    assert spec["measured"] is False and spec["run_authorized"] is False
    assert spec["exploratory"] is True and spec["frozen"] is False


def test_exposed_builder_training_and_two_outward_staging_steps_precede_the_fork():
    v = start()
    before = replace(v, units=(GUARD,), offers=(END, TRAIN, PAY, BUILD))
    for front in (None, (WAR, 0), (WAR, 2)):
        assert p.opening(replace(before, cities=(replace(CITY, head=front),))) == 3
    queued = replace(before, cities=(replace(CITY, head=(BUILDER, 0)),))
    assert p.opening(queued) == 0  # no repeated order, no purchase
    born = replace(v, units=(GUARD, replace(WORKER, at=C)),
                   offers=(END, p.Move(1, HILL), p.Move(1, WEST), p.Move(1, EAST), BUILD))
    assert p.opening(born) == 3
    step = replace(v, units=(GUARD, replace(WORKER, at=EAST)),
                   offers=(END, p.Move(1, C), p.Move(1, HILL), p.Move(1, STAGE)))
    assert p.opening(step) == 3
    for origin in (C, EAST):
        on_path = replace(born, units=(GUARD, replace(WORKER, at=origin)),
                          offers=(END, p.Move(1, HILL)))
        assert p.opening(on_path) == 0  # never stage on the deployment objective


def test_equal_cost_control_is_a_visible_builder_step_and_never_spends_research():
    v = start()
    fork = p.opening(v)
    assert isinstance(fork, p.Fork) and v.offers[fork.blocked] == OUT
    assert v.offers[fork.opened] == E and v.offers[fork.otherwise] == END
    assert p.opening(replace(v, offers=v.offers[:-1])) == 0


def test_missing_guard_landing_cannot_be_hidden_by_the_new_occupant():
    common, blocked, opened = branches()
    with pytest.raises(ValueError):
        p.matched(common, blocked, replace(opened, sight=tuple(t for t in opened.sight if t.at != EAST)))


@pytest.mark.parametrize("changes", [
    {"owner": 0}, {"moves": 0}, {"linked": True}, {"kind": SETTLER},
    {"kind": replace(BUILDER, category="military")}, {"kind": replace(BUILDER, domain="sea")},
])
def test_control_requires_an_owned_mobile_unlinked_civilian_builder(changes):
    assert p.opening(replace(start(), units=(GUARD, replace(WORKER, **changes)))) == 0


def test_builder_cannot_target_occupied_unknown_unsafe_or_nonlocal_land():
    v = start()
    for bad in (dict(water=True), dict(hills=True), dict(passable=False), dict(camp=True),
                dict(improvement="goody_hut"), dict(improvement="meteor_goody"),
                dict(improvement="barbarian_camp")):
        sight = tuple(replace(t, **bad) if t.at == AWAY else t for t in v.sight)
        assert p.opening(replace(v, sight=sight)) == 0
    for extra in (replace(GUARD, at=AWAY), replace(GUARD, at=AWAY, owner=0), WORKER,
                  replace(GUARD, at=STAGE, owner=0)):
        assert p.opening(replace(v, units=(*v.units, extra))) == 0
    assert p.opening(replace(v, cities=(CITY, p.City(0, AWAY, None)))) == 0
    assert p.opening(replace(v, sight=tuple(t for t in v.sight if t.at != AWAY))) == 0
    for pos in (EAST, STAGE, (1, 1), (2, 4), (2, 6)):  # inward, same, lateral or remote
        sight = v.sight if pos in (EAST, STAGE) else (*v.sight, tile(pos))
        assert p.opening(replace(v, sight=sight, offers=(*v.offers[:-1], p.Move(1, pos)))) == 0


def test_builder_and_guard_ranks_are_rebound_on_each_view_and_lexical_ties_use_position():
    first = (1, 2)
    v = start()
    v = replace(v, sight=(*v.sight, tile(first)), offers=(*v.offers, p.Move(1, first)))
    assert v.offers[p.opening(v).blocked].to == first
    wrapped = replace(v, units=(GUARD, replace(WORKER, at=(2, 6))),
                      sight=(*v.sight, tile((2, 6)), tile((2, 5))),
                      offers=(*v.offers[:-2], p.Move(1, (2, 5))))
    assert wrapped.offers[p.opening(wrapped).blocked].to == (2, 5)

    def reorder(view):
        offers = tuple(replace(a, actor=1 - a.actor) if isinstance(a, p.Move) else a
                       for a in reversed(view.offers[1:]))
        return replace(view, units=view.units[::-1], offers=(END, *offers))

    common, blocked, opened, cleared = frames()
    blocked, opened = reorder(blocked), reorder(opened)
    fork = p.opening(reorder(common))
    assert reorder(common).offers[fork.blocked] == p.Move(0, AWAY)
    pair = p.matched(common, blocked, opened)
    assert blocked.offers[pair.blocked_move] == p.Move(1, EAST)
    assert opened.offers[pair.open_buy] == PAY
    assert p.buy_after_clear(common, blocked, opened, cleared) == 1
    d = p.cue_probe(common, blocked, opened, cleared, (1, pair.blocked_move, pair.open_buy, 1))
    assert d["builder_step_offered"] == (True, False, True, False)
    assert all(d["matches_intent"])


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
    assert p.opening(replace(poor, offers=poor.offers + (p.Produce(C, "building:monument"),))) == 9
    assert p.opening(replace(v, offers=v.offers + (p.Civic("code_of_laws"),))) == 9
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
        assert p.opening(replace(busy, offers=busy.offers + (p.Produce(C, "building:granary"),))) == 9
    for head in ((BOAT, 0), (SETTLER, 0), "building:granary"):
        assert isinstance(p.opening(replace(v, cities=(replace(CITY, head=head),))), p.Fork)


@pytest.mark.parametrize("changes", [
    {"owner": 0}, {"moves": 0}, {"linked": True}, {"kind": BOAT}, {"kind": SETTLER},
    {"kind": p.Kind("fighter", "military", "air")},
])
def test_only_a_movable_unlinked_owned_land_guard(changes):
    assert p.opening(replace(start(), units=(replace(GUARD, **changes), WORKER))) == 0


def test_no_guessing_eligibility_from_menu_length_or_fog():
    v = start()
    for extra in (replace(GUARD, owner=0), GUARD, replace(GUARD, at=HILL, kind=SETTLER)):
        assert p.opening(replace(v, units=(*v.units, extra))) == 0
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
    for offers in ((END, W, E, H, TRAIN), (END, W, H, TRAIN, MINING, OUT, None),
                   v.offers + (PAY,), (END, W, H, E, MINING, OUT)):
        assert p.opening(replace(v, offers=offers)) == 0


def test_fork_indices_are_local_and_ordering_is_visible_even_across_seam():
    a = start()
    b = replace(a, sight=a.sight[::-1], offers=(END, *reversed(a.offers[1:])))
    for v in (a, b):
        fork = p.opening(v)
        assert v.offers[fork.blocked] == OUT
        assert v.offers[fork.opened] == E
        assert v.offers[fork.otherwise] == END
    assert p.opening(a) != p.opening(b)
    assert p.opening(replace(a, seat=0, cities=(replace(CITY, owner=0),),
                             units=tuple(replace(u, owner=0) for u in a.units))) == p.opening(a)
    assert isinstance(p.opening(replace(a, turn=250, orders=60)), p.Fork)
    assert p.opening(replace(a, orders=61)) == 0


def test_refresh_each_branch_and_each_witness_order_without_reusing_actor_ranks():
    common, blocked, opened, cleared = frames()
    pair = p.matched(common, blocked, opened)
    assert blocked.offers[pair.blocked_move] == E and opened.offers[pair.open_buy] == PAY
    assert p.buy_after_clear(common, blocked, opened, cleared) == 1
    for before in (opened, cleared):
        after = replace(before, orders=before.orders + 1, gold=0,
                        units=(*before.units, GUARD),
                        offers=(END, None, p.Move(2, WEST), p.Move(2, HILL)))
        assert p.deployment(pair, before, after) == 3
        for offers in ((END, H, W), (END, p.Move(2, HILL)), (END, p.Move(2, WEST))):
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


def test_four_frame_probe_logs_move_and_sight_cues_separately_from_intent():
    common, blocked, opened, cleared = frames()
    extra = tile((2, 4))
    blocked = replace(blocked, sight=(*blocked.sight, extra),
                      offers=(*blocked.offers, p.Move(1, extra.at)))
    cleared = replace(cleared, sight=(*cleared.sight, extra))
    pair = p.matched(common, blocked, opened)
    shortcut = (0, pair.blocked_move, pair.open_buy, 0)
    d = p.cue_probe(common, blocked, opened, cleared, shortcut)
    assert d["research_offered"] == (True, True, True, True)
    assert d["orders"] == (2, 3, 3, 4)
    assert d["research_separates_pair"] is False
    assert d["move_counts"] == (4, 4, 1, 0)
    assert d["builder_move_counts"] == (1, 1, 1, 0)
    assert d["builder_step_offered"] == (True, False, True, False)
    assert d["new_sight_counts"] == (0, 1, 0, 1)
    assert d["moves_into_new_sight"] == (0, 1, 0, 0)
    assert d["move_count_separates_pair"] and d["new_sight_count_separates_pair"]
    assert not d["builder_move_count_separates_pair"]
    assert d["matches_intent"] == (False, True, True, False)
    # The same move target and buy are at different indices on each path.
    refreshed = (common.offers.index(E), pair.blocked_move, pair.open_buy, cleared.offers.index(PAY))
    assert all(p.cue_probe(common, blocked, opened, cleared, refreshed)["matches_intent"])
    # Production of the same military unit is never a purchase.
    train = (common.offers.index(W), pair.blocked_move, opened.offers.index(TRAIN), cleared.offers.index(TRAIN))
    assert p.cue_probe(common, blocked, opened, cleared, train)["matches_intent"] == (True, True, False, False)
    civilian = (common.offers.index(OUT), len(blocked.offers) - 1, pair.open_buy, 1)
    assert p.cue_probe(common, blocked, opened, cleared, civilian)["matches_intent"] == (False, False, True, True)


def test_no_research_or_reveal_cue_is_inferred_from_omitted_or_masked_candidates():
    common, blocked, opened, cleared = (
        replace(v, offers=tuple(a for a in v.offers if not isinstance(a, p.Research))) for v in frames()
    )
    d = p.cue_probe(common, blocked, opened, cleared, (1, 1, 2, 2))
    assert not any(d["research_offered"])
    assert d["research_separates_pair"] is False
    assert not d["new_sight_count_separates_pair"]
    for invalid in ((1, 1, 2), (True, 1, 2, 2), (1, 1, len(opened.offers), 2), (1, -1, 2, 2)):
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
        assert p.matched(common, blocked, replace(opened, units=(replace(LEFT, moves=moves), WORKER)))
        assert p.matched(common, replace(blocked, units=(GUARD, replace(MOVED, moves=moves))), opened)
    with pytest.raises(ValueError, match="departure"):
        p.matched(common, blocked, replace(opened, units=(replace(GUARD, at=EAST), WORKER)))


@pytest.mark.parametrize("order", [
    p.Move(0, (2, True)), p.Buy((2, False), WAR, "gold", 0, 80), p.Produce((2, 0.0), WAR),
    p.Move(0, (2, 8)), p.Move(0, (-1, 0)), p.Research(""), p.Civic(""),
])
def test_invalid_projected_operand_cannot_alias_a_tile_or_win_a_tie(order):
    with pytest.raises(ValueError):
        replace(start(), offers=(END, order))


def test_quote_only_on_refreshed_open_offer_with_same_production_distractor():
    common, blocked, opened, cleared = frames()
    for change in (dict(currency="faith"), dict(formation=1), dict(quote=81), dict(quote=0),
                   dict(city=WEST), dict(unit=BOAT), dict(unit=SETTLER), dict(unit=SLING)):
        offers = (*opened.offers[:-1], replace(PAY, **change))
        assert p.matched(common, blocked, replace(opened, offers=offers)) is None
    with pytest.raises(ValueError):
        p.matched(common, blocked, replace(opened, offers=(END, PAY, None, MINING, POTTERY)))
    for offers in ((END, TRAIN, replace(PAY, quote=79)), (END, TRAIN), (END, PAY)):
        with pytest.raises(ValueError):
            p.buy_after_clear(common, blocked, opened, replace(cleared, offers=(*offers, POTTERY, MINING)))


def test_witness_uses_price_then_text_and_rematches_competing_units():
    common, blocked, opened = branches()
    rival = p.Produce(C, SLING)
    common = replace(common, offers=(*common.offers, rival))
    blocked = replace(blocked, offers=(*blocked.offers, rival))
    for cost, wanted in ((80, SLING), (79, WAR)):
        offers = (END, MINING, TRAIN, rival, POTTERY, replace(PAY, quote=cost), replace(PAY, unit=SLING))
        for menu in (offers, (END, *reversed(offers[1:]))):
            view = replace(opened, offers=menu)
            pair = p.matched(common, blocked, view)
            assert view.offers[pair.open_buy].unit == wanted
    # A new training option in just one branch must not change the witness.
    with pytest.raises(ValueError):
        p.matched(start(), branches()[1], view)


@pytest.mark.parametrize("offer", [
    p.Research("writing"), p.Civic("code_of_laws"), p.Produce(C, SLING),
    BUILD, p.Produce(C, "building:granary"), p.Produce(C, "project:festival"),
])
def test_complete_exposed_choice_sets_must_survive_each_setup_and_clear(offer):
    for changed in (1, 2, 3):
        views = list(frames())
        v = views[changed]
        views[changed] = replace(v, offers=(*v.offers, offer))
        with pytest.raises(ValueError):
            p.buy_after_clear(*views)
        if changed != 3:
            with pytest.raises(ValueError):
                p.matched(*views[:3])
    common, blocked, opened = branches()
    with pytest.raises(ValueError):
        p.matched(common, blocked, replace(opened, offers=tuple(
            p.Research("writing") if a == MINING else a for a in opened.offers)))


def test_rival_purchase_opportunity_is_independent_of_cheapest_witness_and_production():
    common, blocked, opened, cleared = (
        replace(v, offers=(*v.offers, p.Produce(C, SLING))) for v in frames()
    )
    warrior, rival = replace(PAY, quote=70), replace(PAY, unit=SLING)
    opened = replace(opened, offers=tuple(warrior if a == PAY else a for a in opened.offers) + (rival,))
    cleared = replace(cleared, offers=tuple(warrior if a == PAY else a for a in cleared.offers) + (rival,))
    pair = p.matched(common, blocked, opened)
    assert pair.buy == warrior
    assert p.buy_after_clear(common, blocked, opened, cleared) == cleared.offers.index(warrior)
    picks = (1, 2, opened.offers.index(rival), cleared.offers.index(rival))
    assert all(p.cue_probe(common, blocked, opened, cleared, picks)["matches_intent"])
    for wrong in (None, replace(rival, quote=79), replace(rival, formation=1), replace(rival, currency="faith")):
        with pytest.raises(ValueError):
            p.buy_after_clear(common, blocked, opened, replace(cleared, offers=(*cleared.offers[:-1], wrong)))
    # Even an exposed rival outside the qualifying set must not drift.
    for other in (replace(PAY, unit=BUILDER), replace(PAY, unit=SLING, formation=1),
                  replace(PAY, unit=replace(SLING, name="scout"))):
        with pytest.raises(ValueError):
            p.buy_after_clear(common, blocked, opened, replace(cleared, offers=(*cleared.offers, other)))
    civilian_buy = replace(PAY, unit=BUILDER)
    for branch in (blocked, opened):
        drift = replace(branch, offers=(*branch.offers, civilian_buy))
        with pytest.raises(ValueError):
            p.matched(common, drift if branch is blocked else blocked, drift if branch is opened else opened)


def test_civilian_delta_is_exact_and_cannot_reset_on_clear():
    common, blocked, opened, cleared = frames()
    for bad in (WORKER, replace(MOVED, owner=0), replace(MOVED, kind=SETTLER), replace(MOVED, linked=True),
                replace(MOVED, at=WEST), replace(MOVED, moves=2), replace(MOVED, moves=3)):
        with pytest.raises(ValueError):
            p.matched(common, replace(blocked, units=(GUARD, bad)), opened)
    for units in ((GUARD,), (GUARD, MOVED, WORKER), (GUARD, MOVED, replace(MOVED, owner=0)),
                  (GUARD, MOVED, replace(GUARD, at=STAGE))):
        with pytest.raises(ValueError):
            p.matched(common, replace(blocked, units=units), opened)
    with pytest.raises(ValueError):
        p.matched(common, blocked, replace(opened, units=(LEFT, MOVED)))
    for units in ((WORKER, LEFT), (replace(MOVED, moves=1.5), LEFT), (MOVED, replace(LEFT, moves=0)),
                  (MOVED, replace(LEFT, moves=2)), (MOVED, replace(LEFT, at=WEST))):
        with pytest.raises(ValueError):
            p.buy_after_clear(common, blocked, opened, replace(cleared, units=units))
    for change in (dict(orders=0), dict(turn=1), dict(turn=11), dict(gold=79), dict(width=9)):
        with pytest.raises(ValueError):
            p.buy_after_clear(common, blocked, opened, replace(cleared, **change))


def test_both_ends_of_each_move_must_remain_visible_and_unchanged():
    for index, endpoints in ((1, (STAGE, AWAY)), (2, (C, EAST)), (3, (C, EAST, AWAY))):
        for at in endpoints:
            views = list(frames())
            view = views[index]
            for sight in (tuple(t for t in view.sight if t.at != at),
                          tuple(replace(t, water=True) if t.at == at else t for t in view.sight)):
                with pytest.raises(ValueError):
                    views[index] = replace(view, sight=sight)
                    p.buy_after_clear(*views)


def test_invalid_geometry_or_missing_own_sight_is_never_actionable():
    v = start()
    for field in ("cities", "units", "sight"):
        seq = getattr(v, field)
        for pos in ((2, False), (True, 0), (2, 8), (8, 0), (-1, 0)):
            with pytest.raises(ValueError):
                replace(v, **{field: (replace(seq[0], at=pos), *seq[1:])})
    for change in (dict(width=True), dict(height=True), dict(width=0), dict(height=0), dict(height=2),
                   dict(offers=(END, p.Move(1, (8, 1))))):
        with pytest.raises(ValueError):
            replace(v, **change)
    for at in (C, STAGE):
        with pytest.raises(ValueError):
            p.opening(replace(v, sight=tuple(t for t in v.sight if t.at != at)))
    with pytest.raises(ValueError):
        p.opening(replace(v, cities=(), units=(replace(GUARD, kind=SETTLER),),
                          sight=(), offers=(END, p.Found(0))))


def test_production_competitors_include_site_and_formation():
    district = p.Produce(C, "district:campus", site=WEST)
    corps = p.Produce(C, WAR, formation=1)
    common, blocked, opened, cleared = (replace(v, offers=(*v.offers, district, corps)) for v in frames())
    assert p.buy_after_clear(common, blocked, opened, cleared) == 1
    for changed in ((replace(district, site=EAST), corps), (district, replace(corps, formation=2))):
        with pytest.raises(ValueError):
            p.matched(common, blocked, replace(opened, offers=(*opened.offers[:-2], *changed)))
    for bad in (replace(district, site=(True, 1)), replace(district, site=None),
                replace(corps, formation=True), replace(corps, site=WEST)):
        with pytest.raises(ValueError):
            replace(start(), offers=(END, bad))
    # A Formation is not the competing plain Unit production.
    assert p.opening(replace(start(), offers=tuple(corps if a == TRAIN else a for a in start().offers))) == 0


def test_unrelated_order_must_leave_guard_and_economics_intact_and_open_move_must_land():
    common, blocked, opened, cleared = frames()
    for view in (blocked, opened):
        for change in (dict(seat=0), dict(turn=11), dict(orders=2), dict(gold=90),
                       dict(cities=(replace(CITY, head=(WAR, 1)),)), dict(sight=view.sight[:-1])):
            bad = replace(view, **change)
            with pytest.raises(ValueError):
                p.matched(common, bad if view is blocked else blocked, bad if view is opened else opened)
    for bad in (replace(blocked, offers=(*blocked.offers, PAY)), replace(blocked, units=opened.units),
                replace(blocked, units=common.units), replace(blocked, units=(replace(GUARD, moves=1), MOVED)),
                replace(blocked, offers=(END, W, H, TRAIN, POTTERY, MINING))):
        with pytest.raises(ValueError):
            p.matched(common, bad, opened)
    for bad in (GUARD, replace(GUARD, at=HILL), replace(GUARD, at=EAST, owner=0),
                replace(GUARD, at=EAST, moves=3)):
        with pytest.raises(ValueError):
            p.matched(common, blocked, replace(opened, units=(bad, WORKER)))
    with pytest.raises(ValueError):
        p.buy_after_clear(common, blocked, opened, replace(cleared, units=(MOVED, replace(LEFT, owner=0))))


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


def test_public_draft_decisions_rebind_both_branches_and_replay_no_quote():
    from scripts.av2.opening_probe import Probe
    common, blocked, opened, cleared = frames()
    probe = Probe()
    assert probe.choose("opening", common) == [8, 6]
    with pytest.raises(ValueError):
        probe.choose("opening", common)
    assert probe.choose("compare", blocked, replace(opened, offers=opened.offers[:-1])) == [0]
    assert probe.choose("opening", common) == [8, 6]
    assert probe.choose("compare", blocked, opened) == [2]
    assert probe.choose("cleared", cleared) == [1, 6]
    assert probe.choose("births", *(replace(v, orders=v.orders+1, gold=0,
                                             units=(GUARD, *v.units), offers=(END, H, W))
                                    for v in (cleared, opened))) == [1, 1]
    assert probe.stage == "done"
    with pytest.raises(ValueError):
        probe.choose("opening", common)


def test_draft_wire_has_only_local_indices_and_preserves_every_offer():
    from scripts.av2.opening_probe import decode
    v = start()
    war, builder = ["warrior", "military", None], ["builder", "civilian", None]
    row = dict(seat=1, turn=10, orders=2, gold=80, width=8, height=8, cities=[[1, C, None]],
               units=[[1, C, war, 2, False], [1, STAGE, builder, 2, False]],
               sight=[[t.at, t.hills, False, True, None, False] for t in v.sight],
               offers=[END, ["move", 0, WEST], None, ["research", "pottery"], ["move", 0, HILL],
                       ["produce", C, war, None, 0], ["move", 0, EAST], ["research", "mining"],
                       ["move", 1, AWAY]])
    assert decode(json.loads(json.dumps(row))) == v
    extra = [["produce", C, "district:campus", HILL, 0], ["civic", "code_of_laws"],
             ["buy", C, war, "gold", 0, 80], ["found", 1]]
    assert decode(dict(row, offers=[END, *extra], cities=[[1, C, [builder, 0]]])) == replace(
        v, cities=(p.City(1, C, (BUILDER, 0)),),
        offers=(END, p.Produce(C, "district:campus", HILL), p.Civic("code_of_laws"), PAY, p.Found(1)))
    for bad in (dict(row, next_id=1), dict(row, offers=[END, ["move", 9, WEST]]),
                dict(row, offers=[END, ["unknown", 7]]), dict(row, units=[[1, C, war, 2, False, 88]])):
        with pytest.raises(ValueError):
            decode(bad)


def _engineering_openings():
    import gzip
    path = Path(__file__).resolve().parents[1] / "fixtures/av2_opening_probe.jsonl.gz"
    with gzip.open(path) as stream:
        return {case["case"]: case["trace"] for case in map(json.loads, stream)}


def test_reproduce_every_public_branch_including_no_opportunity():
    from scripts.av2.opening_probe import replay
    traces = _engineering_openings()
    assert list(traces) == ["100123-0", "100123-1", "100139-0", "100139-1"]
    for (name, trace), (turn, forks, hill, new) in zip(traces.items(), (
            (13, 7, (4, 19), 4), (11, 5, (9, 8), 3), (13, 7, (7, 7), 5),
            (250, 0, None, None)), strict=True):
        report = replay(trace, int(name[-1]))
        assert (report["turn"], report["forks"], report["hill"]) == (turn, forks, hill)
        if hill is None:
            assert report["status"] == "ended" and report["builder_waits"] == 245
            assert report["first_builder"] == dict(turn=6, safe_flats=0, hills=4)
            continue
        assert report["unit"] == "scout" and report["quote"] == 60 and report["status"] == "witness"
        cues = report["cues"]
        assert cues["research_offered"] == (True,) * 4
        assert cues["orders"] == (0, 1, 1, 2)
        assert cues["new_sight_counts"] == (0, new, 0, new)
        assert cues["builder_move_count_separates_pair"] and cues["matches_intent"] == (True,) * 4


@pytest.mark.parametrize("damage", ["truncated", "initial", "skip", "clear", "goal", "price",
                                    "stage", "seat", "branch", "failed", "short", "duplicate"])
def test_rehearsal_does_not_drop_the_negative_or_supply_script_labels(damage):
    from scripts.av2.opening_probe import replay
    traces = _engineering_openings()
    trace = traces["100123-0"]
    end = trace[-1]["final"]
    if damage == "truncated":
        trace.pop()
    elif damage == "initial":
        trace.pop(0)
    elif damage == "skip":
        trace.pop(-4)
    elif damage == "clear":
        trace[-4]["reply"][1][0] = 0
    elif damage == "goal":
        end["effect"]["arrivals"][1][0] += 1
    elif damage == "price":
        end["effect"]["quote"] += 1
    elif damage == "stage":
        trace[-2]["prompt"]["stage"] = "opening"
    elif damage == "seat":
        trace[2]["prompt"]["views"][0]["seat"] = 1
    elif damage == "branch":
        trace[-4]["prompt"]["views"].reverse()
    elif damage == "failed":
        trace = traces["100139-1"]
        trace[-1] = {"final": end}
    elif damage == "short":
        trace = traces["100139-1"]
        del trace[-2]
    else:
        trace.insert(-2, trace[-3])
    with pytest.raises(ValueError):
        replay(trace, int(damage in ("failed", "short")))
