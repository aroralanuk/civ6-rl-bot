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


def replay(events, seat):
    """Reproduce the closed engineering choices, including every failed setup.

    This checks the public transcript and its join to the recorded result.
    The Rust fixture is responsible for the authoritative effects. Only
    completed deployment and absence of an opportunity through T250 are
    accepted for this fixed historical panel.
    """
    try:
        return _replay(events, seat)
    except (TypeError, AttributeError, IndexError, KeyError) as error:
        raise ValueError("malformed engineering transcript") from error


def _replay(events, seat):
    probe = Probe()
    clock = 1, 0
    first_builder = None
    waits = 0
    for event in events[:-1]:
        prompt = event["prompt"]
        stage = prompt["stage"]
        views = [decode(v) for v in prompt["views"]]
        if (not all(v.seat == seat for v in views) or event["problem"] is not None
                or set(prompt) != {"stage", "views"} or set(event) != {"prompt", "problem", "reply"}):
            raise ValueError("wrong seat or prompt")
        v = views[0]
        if stage == "opening":
            if clock != (v.turn, v.orders):
                raise ValueError("detached opening")
            if any(u.kind.builder for u in v.own()) and first_builder is None:
                free = v.free().values()
                first_builder = dict(turn=v.turn, safe_flats=sum(t.safe_flat for t in free),
                                     hills=sum(t.hills for t in free))
        indices = probe.choose(stage, *views)
        if (event["reply"] != [probe.stage, indices]
                or any(type(i) is not int for i in event["reply"][1])):
            raise ValueError("changed draft choice")
        if probe.stage == "opening":
            # Rejected split returns to its untouched common parent.
            parent = probe.common
            clock = ((parent.turn + 1, 0) if indices[0] == 0 else
                     (parent.turn, parent.orders + 1))
            if indices[0] == 0 and any(u.kind.builder for u in parent.center()):
                waits += 1
    if set(events[-1]) != {"final"}:
        raise ValueError("missing terminal receipt")
    result = events[-1]["final"]
    report = dict(forks=probe.forks, first_builder=first_builder, builder_waits=waits)
    if (probe.stage == "opening" and clock == (251, 0)
            and result == {"status": "stopped", "reason": "ended"}):
        return dict(report, status="ended", turn=250, hill=None)
    if probe.stage != "done":
        raise ValueError("incomplete engineering comparison")
    target, other = (after.offers[i].to for after, i in zip(views, indices, strict=True))
    a, b, c, d = probe.common, probe.blocked, probe.opened, probe.cleared
    buy = probe.pair.buy
    expected = dict(turn=a.turn, quote=buy.quote, arrivals=[list(target), list(other)])
    if target != other or result != dict(status="witness", effect=expected):
        raise ValueError("wrong deployment result")
    # Script-selected controls only. No policy predictions were made.
    controls = (p.opening(a).opened, probe.pair.blocked_move, probe.pair.open_buy, d.offers.index(buy))
    return dict(report, status="witness", turn=a.turn, hill=target, unit=buy.unit.name,
                quote=buy.quote, cues=p.cue_probe(a, b, c, d, controls))
