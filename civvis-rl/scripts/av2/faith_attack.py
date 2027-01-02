"""Audit two same-target attack forks. Membership and damage are separate outcomes."""
import re
from hashlib import sha256

from . import boundary, faith
from .causes import compact, require, same, uint
from .screen_receipts import _replay_action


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
        entry = [1, _replay_action(action)]
        require(same(row["logged"], entry) and row["wire"] == compact(entry).decode() and after["log_len"] == before["log_len"] + 1
                and after["log"] == boundary.log_after(before["log"], [entry]), "missing or different success")
    else:
        require(isinstance(row["error"], str) and row["error"] and same(before, after)
                and row["logged"] is None and row["wire"] is None, "refusal changed board or log")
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
    strike = row["strike"]
    require(strike["visible"] is True and same(strike["pos"], target)
            and same(strike["targetable_units"], [defender]) and same(strike["units"], [[defender, 0]])
            and same(strike.get("war"), {"0": True}) and strike.get("blocked_by_defense") is False
            and strike.get("targetable_defense") is False and strike["blocking_units"] == []
            and strike["city"] is None and strike["defense"] is None,
            "ambiguous strike target")
    before, after = row["units_before"], row["units_after"]
    require(same(before, after) or start["game"] != row["after"]["game"], "unchanged combat state")
    a = _unit(before["attacker"], actor, 1)
    d = _unit(before["defender"], defender, 0)
    require(a[2] == "pikeman" and same(a[3], origin) and same(d[3], target), "different attack")
    if after["attacker"] is not None:
        end = _unit(after["attacker"], actor, 1)
        require(end[2] == a[2] and (same(end[3], origin) or (after["defender"] is None and same(end[3], target))), "changed attacker")
    removed = after["defender"] is None
    remaining = 0
    if not removed:
        end = _unit(after["defender"], defender, 0)
        require(end[2] == d[2] and same(end[3], target) and end[4] <= d[4], "changed defender")
        remaining = end[4]
    applied = row["error"] is None
    require(applied or same(before, after), "combat effects on refusal")
    view, menu = (_rank(row[k], action) for k in ("view", "menu"))
    require(menu is None or view is not None, "menu attack missing from public offers")
    return dict(applied=applied, damage=d[4] - remaining, removed=removed, view_rank=view, menu_rank=menu)


RUN = "078e38dd0d4b7e6f75cf9895aefc80d150e035016bff340d072428ddcb152092"
SPLIT = "b27ea41f81635dc7efaed82a86c68cacec6029724af9918773729c7bd318aa75"
EVENTS = "1dd9c26bffb94746a85a5ec806c82331eea1ecf6f28158e58f98ea4a711d418b"
KEY = dict(study="C", seed=10028, seat=1, fog_honest=True, replicate=0, opponent_seed_salt=0,
           opp="Basic", free_cities="Basic", max_turns=250)


def history(events):
    """Read only the four anchored M requests from the committed, closed map shard."""
    from . import causes
    require(not events.is_symlink(), "different historical shard")
    digest = sha256()
    anchors = []
    with events.open("rb") as stream:
        for i, line in enumerate(stream, 1):
            digest.update(line)
            if i in (4955, 4959, 4960, 4962):
                anchors.append(line)
    require(digest.hexdigest() == EVENTS and len(anchors) == 4, "different historical shard")
    rows = [causes.decode(line) for line in anchors]
    require(all(same(r["key"], KEY) and r["arm"] == "M" and r["plan"] == 136 for r in rows),
            "different historical case")
    trials = faith.local_trials(rows)
    require([r["decision"] for r in rows] == [1361, 1364, 1364, 1364], "different decision anchors")
    return rows, trials


def _stamp(cut):
    return {k: cut["state"][k] for k in ("game", "log", "log_len")}


def _offers(order):
    action = order["action"]
    view = _rank(order["view"], action)
    menu = _rank(order["menu"], action)
    require(menu is None or view is not None, "private menu action")
    return dict(view_rank=view, menu_rank=menu)


def _branch(row, archived, cuts, target):
    """Require the same immediate birth as the hill probe before changing its continuation."""
    old = archived["evidence"]
    buy = old["buy"]
    born = old["enabled"]["births"][0]
    planned = dict(type="attack", unit=archived["projected_birth"], target=target["pos"])
    require(same(row["historic"], old) and same(row["buy"], buy) and same(row["planned"], planned)
            and same(row["birth"], born) and same(row["paid"], old["enabled"]["paid"])
            and born["id"] != planned["unit"] and faith.faith_support(old)["enabled"],
            "unmatched purchase, actor or target")
    require(same(row["baseline_end"], cuts[-1]) and len(row["bridge"]) == len(cuts) - 1,
            "different ordering or endpoint")
    start = _stamp(cuts[0])
    for name, request, evidence in [("adopt", faith.GOVERNMENT, old["adoption"]),
                                    ("purchase", buy, old["enabled"])]:
        order = row[name]
        start = _order(order, request, start)
        require(order["error"] is None and same(faith._stamp(start), evidence["after"])
                and (_offers(order)["view_rank"] is not None) == evidence["visible_offer"],
                "different enabling order")
    bridge = []
    for i, pair in enumerate(row["bridge"]):
        base, fork = pair["original"], pair["alternative"]
        action = base["action"]
        require(base["error"] is None and uint(pair["index"]) and _offers(base)["menu_rank"] == pair["index"]
                and len(base["menu"]) == cuts[i]["prefix_len"]
                and same(_order(base, action, _stamp(cuts[i])), _stamp(cuts[i + 1])),
                "changed intervening order")
        if start is None:
            require(fork is None, "continued a blocked fork")
            continue
        start = _order(fork, action, start)
        bridge.append(dict(action=action, error=fork["error"], **_offers(fork)))
        if fork["error"] is not None:
            start = None
    summary = dict(city=buy["city"], planned=planned, actual_birth=born, paid=row["paid"],
                   adopt=_offers(row["adopt"]), purchase=_offers(row["purchase"]), bridge=bridge,
                   hill_deployed=archived["result"]["deployed"])
    control = row["control"]
    _order(control, planned, _stamp(cuts[-1]))
    require(control["error"] == "not your unit"
            and _offers(control) == {"menu_rank": None, "view_rank": None},
            "missed attack control changed")
    if start is None:
        require(row["actual"] is None and row["stale"] is None, "attack after blocked bridge")
        return dict(summary, effect=None)
    _order(row["stale"], planned, start)
    require(row["stale"]["error"] == control["error"] and same(row["actual"]["menu"], row["stale"]["menu"])
            and same(row["actual"]["view"], row["stale"]["view"])
            and _offers(row["stale"]) == {"menu_rank": None, "view_rank": None},
            "different pre-strike fork")
    defender, = target["targetable_units"]
    require(target["visible"] is True and same(target["units"], [[defender, 0]])
            and target["defense"] is None and target["city"] is None, "ambiguous historical defender")
    effect = check_attack(row["actual"], actor=born["id"], origin=born["pos"], target=target["pos"],
                          defender=defender, start=start)
    return dict(summary, effect=effect, defender=defender, error=row["actual"]["error"],
                before=row["actual"]["units_before"], after=row["actual"]["units_after"])


def verify(record, events, *, revision, binary_sha256):
    """Join to the historical requests only after checking the new release identity."""
    from . import custody
    from .causes import fields
    build = record["build"]
    require(record["schema"] == "task29.faith-attack/1" and record["reference"] == RUN
            and same(record["key"], KEY) and record["split_sha256"] == SPLIT
            and record["reservation"] == f"faith-attack/{RUN}/{binary_sha256}/10028/1"
            and build["repo_commit"] == revision and build["binary_sha256"] == binary_sha256
            and build["civvis_commit"] == custody.PIN and build["profile"] == "release"
            and build["clean"] is True and build["submodule_clean"] is True, "different release")
    terminal = _state(record["terminal"])
    require(terminal["game"] == "fnv1a64:ebee03e3abb1cacd" and terminal["log"] == "fnv1a64:04ac4f23b61c6397",
            "legacy M changed")
    anchors, trials = history(events)
    cuts = record["cuts"]
    require(len(cuts) == 4 and len(record["trials"]) == 2, "incomplete historical forks")
    for start, r in zip([0, 3, 3, 3], anchors, strict=True):
        data = fields(r)
        require(same(cuts[start]["state"], data["state"][0])
                and same(cuts[start]["prefix_len"], r["prefix_len"])
                and cuts[start]["tensor_sha256"] == data["request"][1]["tensor_sha256"],
                "different M prefix")
    for i, cut in enumerate(cuts):
        turn = cut["turn"]
        require(same([turn["seat"], turn["turn"], turn["orders"]], [1, 137, cuts[0]["turn"]["orders"] + i])
                and same(cut["state"]["log_len"], 3574 + i), "broken decision sequence")
    rows = [_branch(row, match, cuts[start:], fields(r, "captures")["target"][0])
            for start, row, match, r in zip([0, 3], record["trials"], trials, anchors[1::2], strict=True)]
    return dict(reference=RUN, seed=10028, seat=1, turn=137, cases=rows, confirmation="HOLD")
