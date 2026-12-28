"""Offline checks for the physical inventory and decisions in a Task 27 strike."""

from collections import Counter


DIRECT = {"attack", "ranged", "air_strike"}
BOMBARD = {"city_strike", "encampment_strike", "district_strike"}
PATROLS = {"ranged", "air_strike"}


def _require(ok, reason):
    if not ok:
        raise ValueError("invalid strike " + reason)


def _i32(n):
    return type(n) is int and -(2**31) <= n < 2**31


def _id(n):
    return type(n) is int and 0 <= n < 2**32


def _owner(n):
    return type(n) is int and 0 <= n < 2**64


def position(pos):
    return isinstance(pos, list) and len(pos) == 2 and all(map(_i32, pos))


def _occupant(pair):
    return isinstance(pair, list) and len(pair) == 2 and _id(pair[0]) and _owner(pair[1])


def _war_map(raw, seat):
    """Rust serializes the consulted owner ids as canonical decimal keys."""
    _require(isinstance(raw, dict), "war map")
    war = {}
    for key, hostile in raw.items():
        _require(isinstance(key, str) and len(key) <= 20 and key.isascii() and key.isdecimal(), "war key")
        owner = int(key)
        _require(str(owner) == key and _owner(owner) and owner != seat and type(hostile) is bool,
                 "war relation")
        war[owner] = hostile
    return war


def _defense(d, city, pos):
    if d is None:
        _require(city is None, "city without defenses")
        return
    _require(isinstance(d, dict) and set(d) == {"city", "owner", "identity", "district", "hp", "wall_hp"}
             and _id(d["city"]) and _owner(d["owner"]) and _i32(d["hp"]) and _i32(d["wall_hp"]),
             "defense")
    identity, district = d["identity"], d["district"]
    _require(isinstance(identity, list) and len(identity) == 2
             and position(identity[0]) and _owner(identity[1]), "city identity")
    # The original owner survives a capture. The pools may be depleted.
    if district is None:
        _require(_occupant(city) and city == [d["city"], d["owner"]] and identity[0] == pos, "center")
    else:
        _require(isinstance(district, str) and district and district != "city_center"
                 and city is None and identity[0] != pos, "district")


def check_snapshot(s, action, seat):
    kind, pos = action["type"], action["target"]
    _require(isinstance(s, dict) and set(s) == {
        "pos", "visible", "units", "city", "defense", "targetable_defense",
        "blocked_by_defense", "targetable_units", "blocking_units", "war"
    } and position(s["pos"]) and s["pos"] == pos
        and all(type(s[k]) is bool for k in ("visible", "targetable_defense", "blocked_by_defense")),
        "inventory")
    d, units, war = s["defense"], s["units"], _war_map(s["war"], seat)
    _defense(d, s["city"], pos)
    _require(isinstance(units, list) and all(map(_occupant, units))
             and len(dict(units)) == len(units), "occupants")
    targets, blockers = s["targetable_units"], s["blocking_units"]
    for ids in (targets, blockers):
        _require(isinstance(ids, list) and all(map(_id, ids)) and len(set(ids)) == len(ids), "unit ids")

    # The physical defense exists independently of sight and of what can hit it.
    visible = s["visible"]
    foreign = visible and d is not None and d["owner"] != seat
    direct = foreign and kind in DIRECT
    hit = direct and war.get(d["owner"]) is True
    blocked = (visible and d is not None and kind in BOMBARD
               or foreign and kind == "theological_attack" and d["district"] is None)
    _require(s["targetable_defense"] == hit and s["blocked_by_defense"] == blocked, "defense decision")
    if not visible or blocked or hit:
        _require(not targets and not blockers and war == ({d["owner"]: True} if hit else {}),
                 "unit scan behind a defense or out of sight")
        return

    occupants = {uid: owner for uid, owner in units if owner != seat}
    if kind not in PATROLS:
        _require(targets == [uid for uid in occupants if uid in targets], "off-tile or friendly target")
    if kind == "theological_attack":
        # Opposing faiths cannot be inferred from the owner ids. The
        # attacker itself can never have a different religion.
        _require(not war and not blockers and action.get("unit") not in targets, "theological target")
        return
    if kind == "priority_target":
        # A support target needs a distinct same-owner escort. Other occupants
        # need not have been considered, and peaceful bystanders cannot veto.
        owners = Counter(occupants.values())
        chosen = Counter(occupants[uid] for uid in targets)
        _require(not blockers and all(owners[p] >= max(2, chosen[p] + 1) for p in war)
                 and set(chosen) == {p for p in war if war[p]}, "priority target or escort")
        return

    consulted = set(occupants.values())
    if direct:
        consulted.add(d["owner"])
    _require(consulted <= war.keys()
             and blockers == [uid for uid, owner in occupants.items() if not war[owner]],
             "peaceful blockers")
    _require(not (blockers and targets) and all(war.get(owner) for uid, owner in units if uid in targets),
             "blocked or non-hostile target")
    extra = war.keys() - consulted
    if kind in PATROLS and not blockers:
        # Patrol bases and owners are absent. A hostile extra owner needs a
        # target, but a peaceful patrol can be consulted without being hit.
        remote = set(targets) - occupants.keys()
        _require(targets == sorted(targets) and (not remote or any(war.values()))
                 and sum(war[p] for p in extra) <= len(remote), "patrol target")
    else:
        _require(not extra, "unconsulted war owner")


def _disposition(actual, flags, kind, seat):
    disposition = flags & {"missing_target", "wrong_target"}
    no_faith = kind == "theological_attack" and "missing" in flags
    if actual["targetable_defense"]:
        # The owning city's lifetime is not in this inventory.
        _require("missing_target" not in flags, "missing defender")
    elif actual["targetable_units"]:
        _require(not disposition and not no_faith, "unit target disposition")
    else:
        d = actual["defense"]
        friendly = actual["visible"] and kind in DIRECT and d is not None and d["owner"] == seat
        # Candidate classes, religions and friendly patrols are not recorded.
        own = sum(p == seat for _, p in actual["units"])
        possible = (actual["visible"] and not actual["blocked_by_defense"] and not actual["blocking_units"]
                    and not no_faith and (kind in PATROLS or own >= (2 if kind == "priority_target" else 1)))
        _require(len(disposition) == 1, "empty target disposition")
        if friendly or not possible:
            _require(("wrong_target" in flags) == friendly, "friendly target")


def check_claims(records, request, seat):
    """Only the two pre-action captures can support a divergent dependency."""
    actual = records["target"][0]
    flags = set(request["flags"])
    links = {k: v for k, v in request["links"].items() if k in ("target", "war")}
    if "advanced" in flags:
        _require(not flags.intersection({"missing_target", "wrong_target"}) and not links, "claim past the cutoff")
        return
    _disposition(actual, flags, request["kind"], seat)
    _require(("war" not in links or actual["war"])
             and (actual["visible"] or links.get("target") is None)
             and (len(links) < 2 or links["target"] == links["war"]), "conflicting sources")
    if "projected_target" not in records:
        # The first failed reconstruction can still have known input links.
        return
    planned = records["projected_target"][0]
    left, right = (s["defense"] if s["targetable_defense"] else None for s in (planned, actual))
    targets = planned["targetable_units"] + actual["targetable_units"]
    changed = left != right or planned["targetable_units"] != actual["targetable_units"]
    if not changed and not targets:
        _require(not links, "dependency without a changed target")
        return
    if planned["visible"] != actual["visible"]:
        _require(links == {"target": None}, "source for a sight change")
        return
    a, b = dict(planned["units"]), dict(actual["units"])
    relevant = targets + planned["blocking_units"] + actual["blocking_units"]
    moved = any(a.get(uid) != b.get(uid) for uid in relevant)
    # Unit health and other fields can differ even when the ids match.
    if not changed and not moved and not links:
        return
    # An arrival can introduce a new owner without a change of hostility.
    common = planned["war"].keys() & actual["war"].keys()
    war = any(planned["war"][p] != actual["war"][p] for p in common)
    physical = (moved or planned["blocked_by_defense"] != actual["blocked_by_defense"]
                or (left != right and planned["defense"] != actual["defense"]))
    _require(("war" in links) == war, "war dependency")
    if not war or physical or not changed:
        _require("target" in links, "missing target dependency")
    elif not targets:
        _require("target" not in links, "physical cause for a treaty alone")
