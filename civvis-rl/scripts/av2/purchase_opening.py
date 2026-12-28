"""Task 29 exploratory P0 draft (unfrozen, HOLD). Pure reference for Task 35A.

Project one fresh fog view and the live post-C10, post-K menu into View.
Use canonical offset (row, column), observed ranks local to this view, own
queue fronts, and current sight only. Keep every menu position, projecting
irrelevant orders to None. Never pass a board, raw handle or success flag.
The adapter must stop on refusal, reset or terminal before projecting a step.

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

    @property
    def builder(self):
        return self.name == "builder" and self.category == "civilian" and self.domain in (None, "land")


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

    @property
    def land(self):
        return self.passable and not self.water

    @property
    def safe_flat(self):
        # Entering a camp or either hut can change the economics.
        return (self.land and not self.hills and not self.camp
                and self.improvement not in ("barbarian_camp", "goody_hut", "meteor_goody"))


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
    item: Kind | str  # unit kind or "<non-unit variant>:<name>"
    site: Pos | None = None  # District, Wonder and Repair
    formation: int = 0  # 0 = plain, 1 or 2 = Formation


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
    height: int
    cities: tuple[City, ...]
    units: tuple[Unit, ...]
    sight: tuple[Tile, ...]  # currently visible, known terrain, never memory
    offers: tuple[str | Found | Move | Produce | Research | Civic | Buy | None, ...]

    def __post_init__(self):
        if (any(type(x) is not int for x in (self.seat, self.turn, self.orders, self.width, self.height))
                or self.seat not in (0, 1) or not 1 <= self.turn <= 250 or self.width < 3 or self.height <= 0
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
        for x in (*self.cities, *self.units, *self.sight):
            self.check_position(x.at)
        for group in (self.sight, self.cities):
            if len({x.at for x in group}) != len(group):
                raise ValueError("ambiguous tile")
        if (any(type(x) is not bool for t in self.sight for x in (t.hills, t.water, t.passable, t.camp))
                or any(t.improvement is not None and not isinstance(t.improvement, str) for t in self.sight)):
            raise ValueError("incomplete sight")
        visible = {t.at for t in self.sight}
        if any(x.at not in visible for x in (*self.cities, *self.units)):
            raise ValueError("occupant without current sight")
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
                self.check_position(a.to)
            if isinstance(a, (Buy, Produce)):
                self.check_position(a.city)
                if type(a.formation) is not int or not 0 <= a.formation <= 2:
                    raise ValueError("invalid formation")
            if isinstance(a, Research) and not (isinstance(a.tech, str) and a.tech.strip()):
                raise ValueError("invalid technology")
            if isinstance(a, Civic) and not (isinstance(a.name, str) and a.name.strip()):
                raise ValueError("invalid civic")
            if isinstance(a, Produce):
                if isinstance(a.item, Kind):
                    if a.site is not None:
                        raise ValueError("unit production has no site")
                else:
                    variant, _, name = a.item.partition(":") if isinstance(a.item, str) else ("", "", "")
                    if a.formation or not name.strip() or variant not in (
                            "building", "district", "wonder", "repair", "project", "product"):
                        raise ValueError("invalid production projection")
                    if variant in ("district", "wonder", "repair"):
                        self.check_position(a.site)
                    elif a.site is not None:
                        raise ValueError("unexpected production site")
            key = a
            if isinstance(a, Buy):
                if not _finite(a.quote) or not isinstance(a.unit, Kind) or a.currency not in ("gold", "faith"):
                    raise ValueError("invalid purchase")
                key = a.city, a.unit.name, a.currency, a.formation
            if key in seen:
                raise ValueError("duplicate semantic order")
            seen.add(key)

    def check_position(self, pos):
        # The tuple comparison (2, False) == (2, 0) must never bind an order.
        if (type(pos) is not tuple or len(pos) != 2 or any(type(x) is not int for x in pos)
                or not 0 <= pos[0] < self.height or not 0 <= pos[1] < self.width):
            raise ValueError("noncanonical tile")

    def city(self):
        own = [c for c in self.cities if c.owner == self.seat]
        if len(own) != 1 or not any(t.at == own[0].at and t.land for t in self.sight):
            raise ValueError("need exactly one visible owned land city")
        return own[0]

    def distance(self, a, b):
        # Odd-row offset equivalent of hex::wdistance(a, b, width).
        self.check_position(a)
        self.check_position(b)
        dr = b[0] - a[0]
        dq = b[1] - b[0] // 2 - a[1] + a[0] // 2
        return min(max(abs(q), abs(dr), abs(q + dr))
                   for q in (dq, dq - self.width, dq + self.width))

    def adjacent(self, a, b):
        return self.distance(a, b) == 1

    def center(self):
        at = self.city().at
        return [u for u in self.units if u.at == at]

    def own(self):
        return Counter(u for u in self.units if u.owner == self.seat)

    def mobile(self, u):
        return u.owner == self.seat and u.moves > 0 and not u.linked and u.kind.land_combat

    def vacant_land(self):
        occupied = {x.at for x in (*self.units, *self.cities)}
        return {t.at: t for t in self.sight if t.at not in occupied and t.land}

    def free(self):
        center = self.city().at
        return {p: t for p, t in self.vacant_land().items() if self.adjacent(center, p)}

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
                and isinstance(a.item, Kind) and a.item.land_combat and a.formation == 0}

    def purchases(self):
        at = self.city().at
        return [a for a in self.offers if isinstance(a, Buy) and a.city == at
                and a.unit.land_combat and a.currency == "gold" and a.formation == 0]

    def choices(self):
        return {a for a in self.offers if isinstance(a, (Research, Civic, Produce))}

    def buys(self):
        return {a for a in self.offers if isinstance(a, Buy)}


@dataclass(frozen=True, slots=True)
class Fork:
    blocked: int
    opened: int
    otherwise: int  # continue on the untouched parent only if matched returns None


def _first(choices):
    ranked = sorted(choices, key=lambda choice: choice[0])
    if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
        raise ValueError("unresolved public tie")
    return ranked[0][1] if ranked else 0  # EndTurn


def _outward(v, worker, radius):
    """Rebind one Builder step. Never target a hill, occupied tile or fog."""
    if worker.linked or not worker.moves:
        return 0
    center = v.city().at
    free = v.vacant_land()
    return _first((a.to, i) for i, a in enumerate(v.offers)
                  if isinstance(a, Move) and v.units[a.actor] == worker
                  and a.to in free and free[a.to].safe_flat and v.adjacent(worker.at, a.to)
                  and v.distance(center, a.to) == radius + 1)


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
    production = [(a, i) for i, a in enumerate(v.offers) if isinstance(a, Produce) and a.city == city.at]
    buildings = _first((a.item, i) for a, i in production
                       if isinstance(a.item, str) and a.item.startswith("building:"))
    workers = [u for u in v.units if u.owner == v.seat and u.kind.builder]
    if not workers and not (isinstance(city.head, tuple) and city.head[0].builder):
        train = _first((a.item.name, i) for a, i in production
                       if isinstance(a.item, Kind) and a.item.builder and not a.formation)
        if train:
            return train
    if isinstance(city.head, tuple) and city.head[0].land_combat:
        return buildings
    # A trained civilian can start on top of the garrison. Walk two
    # outward steps on the common path, refreshing between them.
    if len(workers) == 1:
        worker, = workers
        radius = v.distance(city.at, worker.at)
        if radius < 2:
            return _outward(v, worker, radius)
    if not v.center():
        return _first(((u.at, u.kind.name), i) for i, a in enumerate(v.offers)
                      if isinstance(a, Move) and a.to == city.at
                      and v.mobile(u := v.units[a.actor]) and v.adjacent(u.at, city.at))
    civic = _first((a.name, i) for i, a in enumerate(v.offers) if isinstance(a, Civic))
    if civic:
        return civic
    wait = buildings if city.head is None else 0
    if len(workers) != 1 or v.gold <= 0 or not v.production() or v.purchases():
        return wait
    if (radius != 2 or sum(u.at == worker.at for u in v.units) != 1
            or any(c.at == worker.at for c in v.cities)
            or not any(t.at == worker.at and t.safe_flat for t in v.sight)):
        return wait
    control = _outward(v, worker, radius)
    exits, free = v.exits(), v.free()
    flats = [pos for pos in exits if free[pos].safe_flat]
    if not control or len(flats) < 2 or not any(free[pos].hills for pos in exits):
        return wait
    return Fork(control, exits[min(flats)], wait)


@dataclass(frozen=True, slots=True)
class Pair:
    blocked_move: int
    open_buy: int
    buy: Buy
    hills: frozenset[Pos]
    flats: frozenset[Pos]


def _next(before, after):
    if (after.seat, after.turn, after.orders, after.width, after.height, after.city()) != (
            before.seat, before.turn, before.orders + 1, before.width, before.height, before.city()):
        raise ValueError("wrong seat, turn, order count, map or city front")


def _funded(v):
    production = v.production()
    return sorted((a for a in v.purchases() if a.unit in production and 0 < a.quote <= v.gold),
                  key=lambda a: (a.quote, a.unit.name))


def _check_move(before, after, index):
    """Only this actor may move. Check both endpoints even when now occupied."""
    _next(before, after)
    if before.gold != after.gold or before.choices() != after.choices():
        raise ValueError("changed economics, research, civic or production choices")
    step = before.offers[index]
    actor = before.units[step.actor]
    old = {t.at: t for t in before.sight}
    new = {t.at: t for t in after.sight}
    required = {u.at for u in before.own()} | {step.to, before.city().at}
    if any(p not in old or old[p] != new.get(p) for p in required):
        raise ValueError("lost sight or changed terrain on a required tile")
    landed = [u for u in after.units if u.at == step.to]
    if (any(u.at == actor.at for u in after.units) or any(c.at == step.to for c in after.cities)
            or len(landed) != 1 or landed[0].owner != before.seat or landed[0].kind != actor.kind
            or landed[0].linked or landed[0].moves >= actor.moves
            or after.own() + Counter([actor]) != before.own() + Counter(landed)):
        raise ValueError("unmatched departure or collateral unit change")
    return landed[0]


def matched(common: View, blocked: View, opened: View) -> Pair | None:
    """Inspect the two public successors of opening(common), before any witness."""
    fork = opening(common)
    if not isinstance(fork, Fork):
        raise ValueError("not a fork")
    _check_move(common, blocked, fork.blocked)
    departed = _check_move(common, opened, fork.opened)
    free = common.free()
    if (blocked.center() != common.center() or blocked.buys() != common.buys()
            or blocked.exits().keys() != common.exits().keys() or blocked.free() != free):
        raise ValueError("Builder move changed the guard or competing choices")
    del free[departed.at]
    if opened.free() != free:
        raise ValueError("changed deployment alternatives")
    # A blocked slot has no quote. Only a real refreshed exposed Buy paired
    # with production of that same unit is evidence of visible affordability.
    buys = _funded(opened)
    if not buys:
        return None
    if opened.buys() - set(opened.purchases()) != common.buys():
        raise ValueError("unmatched competing purchases")
    hills = frozenset(pos for pos, tile in free.items() if tile.hills)
    return Pair(blocked.exits()[departed.at], opened.offers.index(buys[0]), buys[0],
                hills, frozenset(free) - hills)


def buy_after_clear(common: View, blocked: View, opened: View, cleared: View) -> int:
    """Witness only. Follow the actual blocked parent so the Builder cannot reset."""
    pair = matched(common, blocked, opened)
    if pair is None:
        raise ValueError("no matched public opportunity")
    guard = _check_move(blocked, cleared, pair.blocked_move)
    # Compare every exposed unit Buy, even rivals without same-unit Produce.
    if (guard not in opened.own() or opened.free() != cleared.free()
            or opened.buys() != cleared.buys()):
        raise ValueError("unmatched purchase choices")
    return cleared.offers.index(pair.buy)


def cue_probe(common: View, blocked: View, opened: View, cleared: View,
              choices: tuple[int, int, int, int]):
    """Offline only. Audit four independent greedy predictions after inference.

    Count exposed moves separately from tiles entering sight relative to
    common. Current sight cannot tell whether a tile was ever seen before.
    No choice here is executed or counts toward rollout success.
    """
    buy_after_clear(common, blocked, opened, cleared)
    views = (common, blocked, opened, cleared)
    if len(choices) != len(views) or any(type(i) is not int or not 0 <= i < len(v.offers)
                                          for v, i in zip(views, choices)):
        raise ValueError("expected one live index per observation")
    research = tuple(any(isinstance(a, Research) for a in v.offers) for v in views)
    workers = tuple(next(u for u in v.own() if u.kind.builder) for v in views)
    moves = tuple([a for a in v.offers if isinstance(a, Move)] for v in views)
    counts = tuple(map(len, moves))
    civilian = tuple([a.to for a in menu if v.units[a.actor] == worker]
                     for v, menu, worker in zip(views, moves, workers))
    builder_counts = tuple(map(len, civilian))
    seen = tuple({t.at for t in v.sight} for v in views)
    added = tuple(s - seen[0] for s in seen)
    additions = tuple(map(len, added))
    return dict(orders=tuple(v.orders for v in views), research_offered=research,
                research_separates_pair=research[1] != research[2],
                move_counts=counts, move_count_separates_pair=counts[1] != counts[2],
                builder_move_counts=builder_counts,
                builder_move_count_separates_pair=builder_counts[1] != builder_counts[2],
                builder_moves_left=tuple(u.moves for u in workers),
                builder_step_offered=tuple(u.at == workers[0].at and workers[1].at in targets
                                           for u, targets in zip(workers, civilian)),
                new_sight_counts=additions, new_sight_count_separates_pair=additions[1] != additions[2],
                lost_sight_counts=tuple(len(seen[0] - s) for s in seen),
                moves_into_new_sight=tuple(sum(a.to in new for a in menu) for menu, new in zip(moves, added)),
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
