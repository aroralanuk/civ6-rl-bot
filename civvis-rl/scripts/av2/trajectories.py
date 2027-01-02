"""Descriptive fixed-horizon comparisons for matched av2.outcome/1 games."""

from fractions import Fraction
from statistics import mean
from sys import float_info


HORIZONS = (25, 50, 100, 150, 250)
_UNITS = dict(alive="fraction alive", score="points", cities="owned cities",
              growth="owned population", spend="cumulative purchase debits in thousandths of gold plus faith",
              power="military power")
_SNAPSHOT = {"horizon", "at_risk", "terminal", *_UNITS}
_RANGES = dict(score=range(-(2**63), 2**63), cities=range(2**32),
               growth=range(2**63), spend=range(2**64))


def _valid(field, value):
    if field == "alive":
        return type(value) is bool
    if field == "power":
        return type(value) in (int, float) and 0 <= value <= float_info.max
    return type(value) is int and value in _RANGES[field]


def _check_state(state, where):
    for field in _UNITS:
        values = state[field]
        if not isinstance(values, list) or len(values) != 2 or not all(_valid(field, v) for v in values):
            raise ValueError(f"invalid {where} {field} pair")


def _validate_arm(row, arm, limit):
    summary, detail = row.get(arm), row.get(arm + "_detail")
    if not isinstance(summary, dict) or not isinstance(detail, dict):
        raise ValueError(f"missing {arm} summary or detail")
    turn, turns = summary.get("turn"), detail.get("turns")
    if (type(turn) is not int or not 1 <= turn <= limit + 1
            or type(turns) is not int or turns != min(turn, limit)):
        raise ValueError(f"invalid {arm} final turn")
    end = {f: summary.get(f) for f in ("score", "cities", "power")}
    end.update({f: detail.get(f) for f in ("alive", "growth", "spend")})
    _check_state(end, f"{arm} terminal")
    snapshots = detail.get("snapshots")
    if not isinstance(snapshots, list) or len(snapshots) != len(HORIZONS):
        raise ValueError(f"invalid {arm} snapshot count")

    # Economy::observe emits a live snapshot only if the board survives
    # the turn wrap. At h+1 the terminal clock alone cannot tell whether
    # the game finished during that wrap or after the next turn began.
    # The ordered Screen1 events resolve this one ambiguous boundary.
    previous = [0, 0]
    for h, point in zip(HORIZONS, snapshots):
        if (not isinstance(point, dict) or point.keys() != _SNAPSHOT
                or type(point["horizon"]) is not int or point["horizon"] != h
                or point["at_risk"] is not (h <= turns) or type(point["terminal"]) is not bool
                or (point["terminal"] is not (h >= turns)
                    and not (point["terminal"] and h + 1 == turn and detail.get("end_cause") == "finished"))):
            raise ValueError(f"invalid {arm} snapshot at turn {h}")
        _check_state(point, f"{arm} turn {h}")
        if point["terminal"] and any(point[f] != end[f] for f in _UNITS):
            raise ValueError(f"inconsistent {arm} terminal carry at turn {h}")
        if any(now < before for now, before in zip(point["spend"], previous)):
            raise ValueError(f"decreasing {arm} spend at turn {h}")
        previous = point["spend"]


def validate(row):
    """Check both arms' trajectory fields. The caller audits keys, verdicts and provenance."""
    if not isinstance(row, dict) or row.get("schema") != "av2.outcome/1" or not isinstance(row.get("key"), dict):
        raise ValueError("expected an av2.outcome/1 row")
    limit = row["key"].get("max_turns")
    if type(limit) is not int or not 1 <= limit <= HORIZONS[-1]:
        raise ValueError("invalid game horizon")
    for arm in ("native", "ttm"):
        _validate_arm(row, arm, limit)


def _metric(pairs, field, *, reference_v1=False):
    native = [n[field] for n, _ in pairs]
    ttm = [t[field] for _, t in pairs]
    # Difference within games before averaging, retaining integer precision
    # for small changes in large scores and cumulative milli-unit debits.
    # A finite mean need not have finite intermediate lead changes. Converting
    # the inputs before subtraction also preserves small changes that cancel
    # across players or games. The closed reference v1 used float subtraction.
    def change(after, before):
        if field == "power" and not reference_v1:
            return Fraction(after) - Fraction(before)
        return after - before

    deltas = [(change(t[0], n[0]), change(t[1], n[1])) for n, t in zip(native, ttm)]

    def average(values):
        if field != "power":
            return sum(values) / len(pairs)
        value = mean(values)
        if not -float_info.max <= value <= float_info.max:
            raise ValueError("unrepresentable power lead delta")
        return float(value) if isinstance(value, Fraction) else value

    def means(values):
        return [average(column) for column in zip(*values)]

    lead_delta = average(teacher - opponent for teacher, opponent in deltas)
    return dict(native=means(native), ttm=means(ttm), delta=means(deltas), lead_delta=lead_delta)


def paired(rows, *, reference_v1=False):
    """Reduce one complete matched panel for a single opponent, variant, mode and turn limit.

    The caller verifies assignment and completeness. Every mean uses all pairs,
    including terminal carries. At-risk counts describe exposure only.
    Reserve reference_v1 for reproducing av2.reference-trajectories/1.
    """
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty list of matched games")
    for row in rows:
        validate(row)
    horizons = []
    for i, h in enumerate(HORIZONS):
        pairs = [(r["native_detail"]["snapshots"][i], r["ttm_detail"]["snapshots"][i]) for r in rows]
        risk = dict(native=sum(n["at_risk"] for n, _ in pairs),
                    ttm=sum(t["at_risk"] for _, t in pairs),
                    both=sum(n["at_risk"] and t["at_risk"] for n, t in pairs))
        metrics = {f: _metric(pairs, f, reference_v1=reference_v1) for f in _UNITS}
        horizons.append(dict(horizon=h, at_risk=risk, metrics=metrics))
    return dict(pairs=len(rows), order=["teacher", "opponent"], delta="ttm - native",
                lead="teacher - opponent", units=_UNITS.copy(), horizons=horizons)


def terminal_milli(rows):
    """Recover the separate cumulative debits when both arms record them.

    The fixed snapshots contain only the combined counter. Never infer a
    currency split at earlier horizons from the terminal proportions.
    """
    def currencies(detail):
        counters = detail["counters"]
        parts = {currency: [counters.get(f"{role}_{currency}_milli")
                            for role in ("teacher", "opponent")]
                 for currency in ("gold", "faith")}
        if (not all(_valid("spend", v) for pair in parts.values() for v in pair)
                or [g + f for g, f in zip(parts["gold"], parts["faith"])] != detail["spend"]):
            raise ValueError("missing or inconsistent cumulative purchase debits")
        return parts

    pairs = [(currencies(r["native_detail"]), currencies(r["ttm_detail"])) for r in rows]
    return {currency: _metric(pairs, currency) for currency in ("gold", "faith")}
