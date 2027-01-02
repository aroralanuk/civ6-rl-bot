"""Bound war age from successive public decisions in the passive Online duel.

The caller binds each view digest to the same learner and checks that only
EndTurn was chosen between decisions. Elapsed time alone cannot establish
that a bilateral peace proposal will be accepted or even available.
"""
import re


_FIELDS = {"turn", "view", "alive", "at_war", "received_dow", "minimum"}


def _validate(obs):
    if type(obs) is not dict or obs.keys() != _FIELDS:
        raise ValueError("expected exactly the public war timing fields")
    if type(obs["turn"]) is not int or obs["turn"] < 1:
        raise ValueError("expected a positive turn")
    if type(obs["view"]) is not str or not re.fullmatch("[0-9a-f]{64}", obs["view"]):
        raise ValueError("invalid public view digest")
    alive = obs["alive"]
    if type(alive) is not list or len(alive) != 2 or any(type(a) is not bool for a in alive):
        raise ValueError("expected two major alive flags in seat order")
    if type(obs["at_war"]) is not bool:
        raise ValueError("expected a boolean war flag")
    if type(obs["received_dow"]) is not int or obs["received_dow"] < 0:
        raise ValueError("invalid learner declaration counter")
    if type(obs["minimum"]) is not int or obs["minimum"] != 8:
        raise ValueError("expected the Online minimum of eight turns")


def _start_bounds(seat, previous, current, bounds):
    if (previous is None or current["turn"] != previous["turn"] + 1
            or not all(previous["alive"]) or not all(current["alive"]) or not current["at_war"]):
        return None
    change = current["received_dow"] - previous["received_dow"]
    if previous["at_war"]:
        # A later declaration breaks continuity without a witnessed peace.
        return bounds if change == 0 else None
    if change == 0:
        return previous["turn"], current["turn"]
    if change == 1:
        # start_war bumps each defender's counter. In this passive duel
        # rival 1 acts before do_end_turn wraps the clock, rival 0 after.
        turn = previous["turn"] if seat == 0 else current["turn"]
        return turn, turn
    return None


def classify(seat, observations):
    """Return one independent assessment per decision, using only its prefix.

    After a break, bounds stay absent until a fresh peace-to-war transition.
    A known interval that straddles the minimum retains both bounds.
    """
    if type(seat) is not int or seat not in (0, 1):
        raise ValueError("expected a major seat in the duel")
    if type(observations) is not list:
        raise ValueError("expected a list of public decisions")

    rows = []
    previous = bounds = None
    for obs in observations:
        _validate(obs)
        turn = obs["turn"]
        if previous is not None and turn <= previous["turn"]:
            raise ValueError("expected strictly increasing decision turns")
        bounds = _start_bounds(seat, previous, obs, bounds)
        earliest = latest = age_min = age_max = None
        status = "unknown"
        if all(obs["alive"]) and not obs["at_war"]:
            status = "peace"
        elif bounds is not None:
            earliest, latest = bounds
            age_min, age_max = turn - latest, turn - earliest
            if age_max < obs["minimum"]:
                status = "young"
            elif age_min >= obs["minimum"]:
                status = "elapsed"
        rows.append(dict(turn=turn, earliest=earliest, latest=latest,
                         age_min=age_min, age_max=age_max, status=status,
                         corroborated=bounds is not None and earliest == latest))
        previous = obs
    return rows
