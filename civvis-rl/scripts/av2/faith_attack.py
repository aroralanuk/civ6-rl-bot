"""Audit two same-target attack forks. Membership and damage are separate outcomes."""
import re

from . import faith
from .causes import require, same, uint


def _state(value):
    require(isinstance(value, dict) and set(value) == {"game", "log", "log_len"}
            and uint(value["log_len"]) and all(isinstance(value[k], str)
            and re.fullmatch("fnv1a64:[0-9a-f]{16}", value[k]) for k in ("game", "log")),
            "invalid fork fingerprint")
    return value


def _order(row, action, start):
    before, after = _state(row["before"]), _state(row["after"])
    require(same(before, start) and same(action, row["action"]), "detached order")
    if row["error"] is None:
        require(same(row["logged"], [1, action]) and after["log_len"] == before["log_len"] + 1
                and after["log"] != before["log"], "missing or different success")
    else:
        require(isinstance(row["error"], str) and row["error"] and same(before, after)
                and row["logged"] is None, "refusal changed board or log")
    return after


def _rank(actions, action):
    require(isinstance(actions, list) and all(isinstance(a, dict) for a in actions), "missing offers")
    ranks = [i for i, candidate in enumerate(actions) if same(candidate, action)]
    require(len(ranks) <= 1, "duplicate offer")
    return ranks[0] if ranks else None


def _unit(row, unit, owner):
    require(isinstance(row, list) and len(row) == 5 and same(row[:2], [unit, owner])
            and isinstance(row[2], str) and row[2] and uint(row[4]) and 0 < row[4] <= 100,
            "malformed participant or changed identity")
    faith._tiles([row[3]])
    return row


def check_attack(row, *, actor, origin, target, defender, start):
    action = dict(type="attack", unit=actor, target=target)
    _order(row, action, start)
    require(row["visible"] is True and same(row["occupants"], [defender])
            and faith._neighbor(origin, target), "cannot identify the original defender")
    before, after = row["units_before"], row["units_after"]
    a = _unit(before["attacker"], actor, 1)
    d = _unit(before["defender"], defender, 0)
    require(a[2] == "pikeman" and same(a[3], origin) and same(d[3], target), "different attack")
    if after["attacker"] is not None:
        end = _unit(after["attacker"], actor, 1)
        require(end[2] == a[2] and end[3] in (origin, target), "changed attacker")
    removed = after["defender"] is None
    remaining = 0
    if not removed:
        end = _unit(after["defender"], defender, 0)
        require(end[2] == d[2] and end[4] <= d[4], "changed defender")
        remaining = end[4]
    applied = row["error"] is None
    require(applied or same(before, after), "combat effects on refusal")
    view, menu = (_rank(row[k], action) for k in ("view", "menu"))
    require(menu is None or view is not None, "menu attack missing from public offers")
    return dict(applied=applied, damage=d[4] - remaining, removed=removed, view_rank=view, menu_rank=menu)
