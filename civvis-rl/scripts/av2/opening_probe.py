"""Pure public side of the four-start Task 29 engineering rehearsal.

A coordinator supplies one ordered transcript per start. This module has no
simulator access or launch capability. Keep evaluation and authority separate.
"""
from . import purchase_opening as p


def _offer(a):
    if a is None or a == "end_turn":
        return a
    tag, *x = a
    if tag == "move":
        actor, to = x
        return p.Move(actor, tuple(to))
    if tag == "produce":
        city, item, site, formation = x
        return p.Produce(tuple(city), item if isinstance(item, str) else p.Kind(*item),
                         None if site is None else tuple(site), formation)
    if tag == "buy":
        city, unit, currency, formation, quote = x
        return p.Buy(tuple(city), p.Kind(*unit), currency, formation, quote)
    return {"found": p.Found, "civic": p.Civic, "research": p.Research}[tag](*x)


def decode(row):
    """Retain original positions of opaque orders and all production operands."""
    def head(value):
        if value is None or isinstance(value, str):
            return value
        kind, formation = value
        return p.Kind(*kind), formation

    try:
        fields = dict(row)
        cities, units, sight, offers = (fields.pop(k) for k in ("cities", "units", "sight", "offers"))
        return p.View(
            **fields,
            cities=tuple(p.City(owner, tuple(at), head(front)) for owner, at, front in cities),
            units=tuple(p.Unit(owner, tuple(at), p.Kind(*kind), moves, linked)
                        for owner, at, kind, moves, linked in units),
            sight=tuple(p.Tile(tuple(at), *parts) for at, *parts in sight),
            offers=tuple(map(_offer, offers)),
        )
    except (TypeError, KeyError) as error:
        raise ValueError("invalid public projection") from error


class Probe:
    """Pass only views to the fixed draft. Branch order is blocked, then open."""

    def __init__(self):
        self.stage = "opening"
        self.forks = 0

    def choose(self, stage, *views):
        if stage != self.stage or self.stage == "done":
            raise ValueError("out-of-order engineering probe")
        if stage == "opening":
            self.common, = views
            choice = p.opening(self.common)
            if isinstance(choice, p.Fork):
                self.stage = "compare"
                self.forks += 1
                self.otherwise = choice.otherwise
                return [choice.blocked, choice.opened]
            return [choice]
        if stage == "compare":
            self.blocked, self.opened = views
            self.pair = p.matched(self.common, self.blocked, self.opened)
            if self.pair is None:
                self.stage = "opening"
                return [self.otherwise]
            self.stage = "cleared"
            return [self.pair.blocked_move]
        if stage == "cleared":
            self.cleared, = views
            index = p.buy_after_clear(self.common, self.blocked, self.opened, self.cleared)
            self.stage = "births"
            return [index, self.pair.open_buy]
        moves = [p.deployment(self.pair, before, after)
                 for before, after in zip((self.cleared, self.opened), views, strict=True)]
        self.stage = "done"
        return moves
