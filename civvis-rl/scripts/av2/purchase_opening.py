"""Task 29 P0 draft (HOLD). Pure reference for a future Task 35A adapter.

Project one fresh fog view and the live post-C10, post-K menu into View.
Use canonical offset (row, column), observed ranks local to this view, own
queue fronts, and current sight only. Keep every menu position, projecting
irrelevant orders to None. Never pass a board, raw handle or success flag.

opening returns one index or a proposed Fork. matched checks two refreshed
public views. None means no funded competing offer yet. ValueError stops the
attempt. The two witness helpers are for separate script checks only. No
result establishes legality, birth, debit, arrival, or permission to run.
"""
from collections import Counter
from dataclasses import dataclass
from math import isclose, isfinite

Pos = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Kind:
    name: str
    category: str
    domain: str | None

    @property
    def land_combat(self):
        # actions.rs::land_combat_purchase_slot_open includes absent domain.
        return self.category == "military" and self.domain not in ("sea", "air")


@dataclass(frozen=True, slots=True)
class City:
    owner: int
    at: Pos
    # queue.first(): (kind, 0) for Unit, (kind, tier) for Formation,
    # canonical non-unit item text otherwise. Never inspect the backlog.
    head: tuple[Kind, int] | str | None


@dataclass(frozen=True, slots=True)
class Unit:
    owner: int
    at: Pos
    kind: Kind
    moves: float
    linked: bool


@dataclass(frozen=True, slots=True)
class Tile:
    at: Pos
    hills: bool
    water: bool
    passable: bool
    improvement: str | None
    camp: bool


@dataclass(frozen=True, slots=True)
class Found:
    actor: int  # index into this view's units only


@dataclass(frozen=True, slots=True)
class Move:
    actor: int
    to: Pos


@dataclass(frozen=True, slots=True)
class Produce:
    city: Pos
    item: Kind | str  # plain Unit or "building:<name>" only


@dataclass(frozen=True, slots=True)
class Research:
    tech: str


@dataclass(frozen=True, slots=True)
class Civic:
    name: str


@dataclass(frozen=True, slots=True)
class Buy:
    city: Pos
    unit: Kind
    currency: str
    formation: int
    quote: float  # view.purchase_quote on this exposed Buy only


def _finite(value):
    return type(value) in (int, float) and isfinite(value)


@dataclass(frozen=True, slots=True)
class View:
    seat: int
    turn: int
    orders: int
    gold: float
    width: int
    cities: tuple[City, ...]
    units: tuple[Unit, ...]
    sight: tuple[Tile, ...]  # currently visible, known terrain, never memory
    offers: tuple[str | Found | Move | Produce | Research | Civic | Buy | None, ...]

    def __post_init__(self):
        if (any(type(x) is not int for x in (self.seat, self.turn, self.orders, self.width))
                or self.seat not in (0, 1) or not 1 <= self.turn <= 250 or self.width <= 0
                or not 0 <= self.orders <= 64 or not _finite(self.gold)):
            raise ValueError("outside P0 limits")
        if not 1 <= len(self.offers) <= 512 or self.offers[0] != "end_turn":
            raise ValueError("need ordinary exposed prefix with EndTurn first")
        for x in (*self.cities, *self.units):
            if type(x.owner) is not int or x.owner < 0:
                raise ValueError("invalid owner")
        for c in self.cities:
            head = c.head
            if head is None:
                continue
            if c.owner != self.seat:
                raise ValueError("foreign production")
            if isinstance(head, tuple):
                if (len(head) != 2 or not isinstance(head[0], Kind)
                        or type(head[1]) is not int or not 0 <= head[1] <= 2):
                    raise ValueError("invalid unit or formation front")
            elif not isinstance(head, str) or head.partition(":")[0] not in (
                    "building", "district", "wonder", "project", "repair", "product"):
                raise ValueError("need typed unit or formation front")
        def check_position(pos):
            # The tuple comparison (2, False) == (2, 0) must never bind an order.
            if (not isinstance(pos, tuple) or len(pos) != 2 or any(type(x) is not int for x in pos)
                    or pos[0] < 0 or not 0 <= pos[1] < self.width):
                raise ValueError("noncanonical tile")

        for x in (*self.cities, *self.units, *self.sight):
            check_position(x.at)
        for group in (self.sight, self.cities):
            if len({x.at for x in group}) != len(group):
                raise ValueError("ambiguous tile")
        if any(type(x) is not bool for t in self.sight for x in (t.hills, t.water, t.passable, t.camp)):
            raise ValueError("incomplete sight")
        if any(not _finite(u.moves) or u.moves < 0 or type(u.linked) is not bool for u in self.units):
            raise ValueError("invalid movement")
        seen = set()
        for a in self.offers[1:]:
            if a is None:
                continue
            if type(a) not in (Found, Move, Produce, Research, Civic, Buy):
                raise ValueError("unknown order projection")
            if isinstance(a, (Found, Move)) and (
                    type(a.actor) is not int or not 0 <= a.actor < len(self.units)):
                raise ValueError("stale visible rank")
            if isinstance(a, Move):
                check_position(a.to)
            if isinstance(a, (Buy, Produce)):
                check_position(a.city)
            if isinstance(a, Research) and not (isinstance(a.tech, str) and a.tech.strip()):
                raise ValueError("invalid technology")
            if isinstance(a, Civic) and not (isinstance(a.name, str) and a.name.strip()):
                raise ValueError("invalid civic")
            if isinstance(a, Produce) and not isinstance(a.item, Kind) and not (
                    isinstance(a.item, str) and a.item.startswith("building:") and a.item[9:]):
                raise ValueError("invalid production projection")
            key = a
            if isinstance(a, Buy):
                if not _finite(a.quote) or type(a.formation) is not int:
                    raise ValueError("invalid purchase")
                key = a.city, a.unit.name, a.currency, a.formation
            if key in seen:
                raise ValueError("duplicate semantic order")
            seen.add(key)

    def city(self):
        own = [c for c in self.cities if c.owner == self.seat]
        if len(own) != 1 or not any(t.at == own[0].at for t in self.sight):
            raise ValueError("need exactly one visible owned city")
        return own[0]

    def adjacent(self, a, b):
        # Odd-row offset equivalent of hex::wdistance(a, b, width) == 1.
        dr = b[0] - a[0]
        dq = b[1] - b[0] // 2 - a[1] + a[0] // 2
        return any(max(abs(q), abs(dr), abs(q + dr)) == 1
                   for q in (dq, dq - self.width, dq + self.width))

    def center(self):
        at = self.city().at
        return [u for u in self.units if u.at == at]

    def own(self):
        return Counter(u for u in self.units if u.owner == self.seat)

    def mobile(self, u):
        return u.owner == self.seat and u.moves > 0 and not u.linked and u.kind.land_combat

    def free(self):
        center = self.city().at
        occupied = {x.at for x in (*self.units, *self.cities)}
        return {t.at: t for t in self.sight if self.adjacent(center, t.at)
                and t.at not in occupied and t.passable and not t.water}

    def exits(self):
        center = self.center()
        if len(center) != 1 or not self.mobile(center[0]):
            return {}
        free = self.free()
        return {a.to: i for i, a in enumerate(self.offers) if isinstance(a, Move)
                and self.units[a.actor] == center[0] and a.to in free}

    def production(self):
        at = self.city().at
        return {a.item for a in self.offers if isinstance(a, Produce) and a.city == at
                and isinstance(a.item, Kind) and a.item.land_combat}

    def purchases(self):
        at = self.city().at
        return [a for a in self.offers if isinstance(a, Buy) and a.city == at
                and a.unit.land_combat and a.currency == "gold" and a.formation == 0]


@dataclass(frozen=True, slots=True)
class Fork:
    blocked: int
    opened: int
    otherwise: int  # continue on the untouched parent only if matched returns None


def _first(choices):
    ranked = sorted(choices)
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        raise ValueError("unresolved public tie")
    return ranked[0][1] if ranked else 0  # EndTurn


def opening(v: View) -> int | Fork:
    """One decision before discovery. Refresh after every attempted index."""
    if v.orders > 60:  # one setup order and three explicit blocked choices
        return 0
    if not any(c.owner == v.seat for c in v.cities):
        found = _first((u.at, i) for i, a in enumerate(v.offers) if isinstance(a, Found)
                       and (u := v.units[a.actor]).owner == v.seat
                       and u.kind.name == "settler" and u.moves > 0 and not u.linked)
        if not found:
            raise ValueError("no offered founding")
        return found
    city = v.city()
    buildings = _first((a.item, i) for i, a in enumerate(v.offers) if isinstance(a, Produce)
                       and a.city == city.at and isinstance(a.item, str))
    if isinstance(city.head, tuple) and city.head[0].land_combat:
        return buildings
    if not v.center():
        return _first(((u.at, u.kind.name), i) for i, a in enumerate(v.offers)
                      if isinstance(a, Move) and a.to == city.at
                      and v.mobile(u := v.units[a.actor]) and v.adjacent(u.at, city.at))
    # Service civics first, reserving research for the matched order slot.
    civic = _first((a.name, i) for i, a in enumerate(v.offers) if isinstance(a, Civic))
    if civic:
        return civic
    wait = buildings if city.head is None else 0
    research = _first((a.tech, i) for i, a in enumerate(v.offers) if isinstance(a, Research))
    if not research or v.gold <= 0 or not v.production() or v.purchases():
        return wait
    exits, free = v.exits(), v.free()
    # A camp or either hut can change the economics merely by entering it.
    flats = [pos for pos in exits if not (t := free[pos]).hills and not t.camp
             and t.improvement not in ("barbarian_camp", "goody_hut", "meteor_goody")]
    if len(flats) < 2 or not any(free[pos].hills for pos in exits):
        return wait
    return Fork(research, exits[min(flats)], wait)


@dataclass(frozen=True, slots=True)
class Pair:
    blocked_move: int
    open_buy: int
    buy: Buy
    hills: frozenset[Pos]
    flats: frozenset[Pos]


def _next(before, after):
    if (after.seat, after.turn, after.orders, after.width, after.city()) != (
            before.seat, before.turn, before.orders + 1, before.width, before.city()):
        raise ValueError("wrong seat, turn, order count, map or city front")


def _funded(v):
    production = v.production()
    return sorted((a for a in v.purchases() if a.unit in production and 0 < a.quote <= v.gold),
                  key=lambda a: (a.quote, a.unit.name))


def matched(common: View, blocked: View, opened: View) -> Pair | None:
    """Inspect the two public successors of opening(common), before any witness."""
    fork = opening(common)
    if not isinstance(fork, Fork):
        raise ValueError("not a fork")
    _next(common, blocked)
    _next(common, opened)
    guard, = common.center()
    dest = common.offers[fork.opened].to
    free = common.free()
    if (blocked.gold != common.gold or blocked.center() != [guard] or blocked.own() != common.own()
            or blocked.purchases() or blocked.production() != common.production()
            or blocked.exits().keys() != common.exits().keys() or blocked.free() != free
            or any(isinstance(a, Research) for a in blocked.offers)):
        raise ValueError("control changed the opportunity or did not start research")
    moved = [u for u in opened.units if u.at == dest]
    del free[dest]
    if (opened.gold != common.gold or opened.center() or len(moved) != 1
            or moved[0].owner != common.seat or moved[0].kind != guard.kind
            or moved[0].linked or moved[0].moves >= guard.moves or opened.free() != free
            or opened.own() + Counter([guard]) != common.own() + Counter(moved)):
        raise ValueError("unmatched garrison departure")
    # A blocked slot has no quote. Only a real refreshed exposed Buy paired
    # with production of that same unit is evidence of visible affordability.
    buys = _funded(opened)
    if not buys or opened.production() != blocked.production():
        return None
    hills = frozenset(pos for pos, tile in free.items() if tile.hills)
    return Pair(blocked.exits()[dest], opened.offers.index(buys[0]), buys[0],
                hills, frozenset(free) - hills)


def buy_after_clear(opened: View, cleared: View) -> int:
    """Witness only. Require equivalent funded choices on the refreshed blocked path."""
    _next(opened, cleared)
    buys = _funded(opened)
    if (not buys or buys != _funded(cleared) or opened.gold != cleared.gold
            or any(isinstance(a, Research) for a in cleared.offers)
            or opened.own() != cleared.own() or opened.production() != cleared.production()
            or opened.center() or cleared.center() or opened.free() != cleared.free()):
        raise ValueError("unmatched purchase choices")
    return cleared.offers.index(buys[0])


def cue_probe(common: View, blocked: View, opened: View, cleared: View,
              choices: tuple[int, int, int, int]):
    """Offline only. Audit four independent greedy predictions after inference.

    At the common prefix Research is available but the guard still blocks
    the buy. On the cleared path research has started and the buy is open.
    These two extra observations check a shortcut in the scored pair. No
    choice here is executed or counts toward rollout success.
    """
    if matched(common, blocked, opened) is None:
        raise ValueError("no matched public opportunity")
    buy_after_clear(opened, cleared)
    views = (common, blocked, opened, cleared)
    if len(choices) != len(views) or any(type(i) is not int or not 0 <= i < len(v.offers)
                                          for v, i in zip(views, choices)):
        raise ValueError("expected one live index per observation")
    research = tuple(any(isinstance(a, Research) for a in v.offers) for v in views)
    return dict(orders=tuple(v.orders for v in views), research_offered=research,
                research_separates_pair=research[1] != research[2],
                matches_intent=(choices[0] in common.exits().values(), choices[1] in blocked.exits().values(),
                                opened.offers[choices[2]] in _funded(opened),
                                cleared.offers[choices[3]] in _funded(cleared)))


def deployment(pair: Pair, before: View, after: View) -> int:
    """Witness only. The public occupant is a hypothesis until 35A binds the birth."""
    _next(before, after)
    center = after.center()
    if (pair.buy not in _funded(before) or before.center() or len(center) != 1
            or center[0].kind != pair.buy.unit or after.own() != before.own() + Counter(center)):
        raise ValueError("no matching center unit")
    # Compare only our public balance immediately around this attempted order.
    # The independent evaluator still verifies the authoritative transaction.
    if not isclose(before.gold - after.gold, pair.buy.quote, rel_tol=0, abs_tol=1e-8):
        raise ValueError("visible gold debit differs from the selected quote")
    exits, free = after.exits(), after.free()
    hills = [p for p in pair.hills if p in exits and free[p].hills]
    if not hills or not any(p in exits and not free[p].hills for p in pair.flats):
        raise ValueError("need initially visible hill and competing flat moves")
    return exits[min(hills)]
