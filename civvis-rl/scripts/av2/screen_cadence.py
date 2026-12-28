"""Seat and turn boundaries shared by the observed N, U and Env paths."""
from .causes import check_events, require, same, uint

CAPTURE_CHOICES = ("keep_city", "liberate_city", "raze_city")
# CIVVIS 0e087d42 checks elimination on capture disposition and some unit
# losses. A move can take the last Settler. Damaging a base can scatter
# aircraft. These orders permit a loss but do not by themselves prove one.
MAY_ELIMINATE = frozenset({
    *CAPTURE_CHOICES, "move", "move_to", "attack", "ranged", "city_strike",
    "encampment_strike", "district_strike", "air_strike", "air_pillage",
    "priority_target", "pillage", "coastal_raid", "wmd_strike", "mass_driver_strike",
})


def check_end(cause, turn, limit, last_turn, *, can_wrap):
    """Both producers check for a winner before finalizing an over-limit wrap."""
    wrapped = can_wrap and turn == last_turn + 1
    require(uint(turn) and 1 <= last_turn <= limit
            and ((cause == "finished" and (turn == last_turn or wrapped))
                 or (cause == "turn_cap" and wrapped and turn == limit + 1)),
            "terminal outside the last seat or wrap")


def clock(event):
    """Return the sole audit cursor, placed after the arm's normal attachments."""
    resources = event["resources"]
    items = [c for c in resources if c["field"] == "seat_clock"]
    if not items:
        return None
    require(len(items) == 1 and items[0] is resources[-1]
            and items[0].keys() == {"field", "before", "after"}, "malformed seat clock")
    for state in (items[0]["before"], items[0]["after"]):
        require(isinstance(state, dict) and state.keys() == {"turn", "seat", "alive", "finished"}
                and uint(state["turn"]) and 0 < state["turn"] < 2**32
                and uint(state["seat"]) and state["seat"] < 3 and type(state["finished"]) is bool
                and isinstance(state["alive"], list) and len(state["alive"]) == 3
                and all(type(x) is bool for x in state["alive"]), "invalid seat clock state")
    return items[0]


def supports_clock(key, arm):
    """The short engineering panel shares Screen1's clock on a fixed set of arms."""
    if key.get("study") != "engineering":
        return key.get("study") == "screen1"
    # Import the roster on demand because the pair reader uses this module.
    from .engineering_pairs import _control_keys

    return ((arm in ("N", "U") or arm in ("L", "R", "V") and key.get("opp") == "Basic")
            and any(same(key, expected) for expected in _control_keys()))


def _check_survival(before, after, orders):
    """Constrain visible successful orders only, excluding EndTurn and upkeep."""
    if before == after:
        return
    kinds = {order["type"] for order in orders}
    require(not MAY_ELIMINATE.isdisjoint(kinds), "changed eligibility without an intervening effect")
    if "liberate_city" not in kinds:
        require(all(was or not now for was, now in zip(before, after, strict=True)),
                "restored seat survival without liberation")


def _replay_end(event, cursor, after):
    """Check the live seats at successor selection, before incoming upkeep."""
    replay, _ = event["resources"]
    require(replay["field"] == "replay", "missing replay before seat clock")
    batch = replay["after"]
    successful = [a["action"] for r in batch["requests"] for a in r["attempts"] if a["error"] is None]
    if batch["fallback"]:
        successful.append({"type": "end_turn"})
    require("end_turn_alive" in batch, "missing replay EndTurn eligibility")
    eligible = batch["end_turn_alive"]
    if not successful or successful[-1] != {"type": "end_turn"}:
        require(eligible is None, "eligibility without a successful EndTurn")
        # A terminal attack can finish the game before any seat change.
        _check_survival(cursor["alive"], after["alive"], successful)
        return None
    require(isinstance(eligible, list) and len(eligible) == 3 and all(type(x) is bool for x in eligible),
            "invalid replay EndTurn eligibility")
    if event["key"]["study"] == "engineering":
        # All 30 selections on these six fixed T3 keys have this Rust assertion.
        require(eligible == [True, True, False], "wrong engineering replay eligibility")
    _check_survival(cursor["alive"], eligible, successful[:-1])
    return eligible


def _advance(event, cursor, arm, teacher):
    """An individual EndTurn selects its successor before incoming upkeep.

    A complete AI or replay batch may eliminate or liberate a participant
    before its last order. Only its observed exit fixes the next active seat.
    """
    stamp = clock(event)
    require(stamp is not None and cursor == stamp["before"] and not cursor["finished"]
            and same([event["turn"], event["seat"]], [cursor["turn"], cursor["seat"]]),
            "detached or missing seat clock")
    after = stamp["after"]
    seat, turn = cursor["seat"], cursor["turn"]
    individual = arm in ("L", "R", "V") and seat == teacher
    if individual and not cursor["alive"][seat]:
        require(event["source"] == "automatic" and event["order_offset"] == 0
                and event["index"] is None and event["refused"] is False
                and event["action"] == {"type": "end_turn"}, "missing automatic dead-seat end")
    if event["refused"]:
        require(individual and after == cursor, "refusal changed seat clock")
        return after

    # For single orders and replay the successful suffix is public. A
    # fallback EndTurn also closes the seat and does not appear in requests.
    ended = None
    eligible = None
    if individual:
        ended = event["action"] == {"type": "end_turn"}
        if ended:
            eligible = cursor["alive"]
        else:
            _check_survival(cursor["alive"], after["alive"], [event["action"]])
    elif arm == "U" and seat == teacher:
        eligible = _replay_end(event, cursor, after)
        ended = eligible is not None

    stationary = (seat, turn) == (after["seat"], after["turn"])
    if stationary:
        require(ended is not True and (individual or after["finished"]), "incomplete or stationary seat end")
    else:
        successor = after["seat"]
        require(ended is not False and successor != seat and after["turn"] == turn + int(successor < seat),
                "impossible seat clock wrap")
        other = (seat + 1) % 3
        if eligible is not None:
            require(eligible[successor] and (other == successor or not eligible[other]),
                    "end skipped a live seat")
        if other != successor and other != 2:
            # A major cannot be eliminated and liberated by incoming upkeep.
            # Free Cities can lose its final city before EndTurn and regain
            # one on the incoming loyalty tick, even with both flags true.
            require(not after["alive"][other], "batch skipped a live major")
    return after


def _check_clocks(key, arm, events, detail):
    cursor = dict(turn=1, seat=0, alive=[True, True, False], finished=False)
    teacher = key["seat"]
    live = {}
    for e in events:
        if e["status"] in ("teacher_turn", "terminal"):
            require(clock(e) is None, "seat clock on a report")
            if e["status"] == "terminal":
                cap = cursor["turn"] == key["max_turns"] + 1
                require(same(e["turn"], cursor["turn"]) and (
                    (e["end_cause"] == "finished" and cursor["finished"])
                    or (e["end_cause"] == "turn_cap" and cap and not cursor["finished"])),
                    "wrong terminal clock")
            continue
        cursor = _advance(e, cursor, arm, teacher)
        if key["study"] == "engineering":
            # The fixed three-turn fixtures assert all three flags. Terminal
            # summaries alone only report the two majors.
            require(cursor["alive"] == [True, True, False] and not cursor["finished"],
                    "unexpected engineering seat survival or finish")
        if cursor["turn"] > e["turn"] and not cursor["finished"] and cursor["turn"] <= key["max_turns"]:
            live[e["turn"]] = cursor["alive"]
    if detail is not None:
        def relative(flags):
            return [flags[teacher], flags[1-teacher]]

        require(same(detail["alive"], relative(cursor["alive"])), "wrong terminal survival flags")
        for snap in detail["snapshots"]:
            flags = live.get(snap["horizon"])
            require(snap["terminal"] is (flags is None), "terminal carry differs from observed clock")
            expected = cursor["alive"] if flags is None else flags
            require(same(snap["alive"], relative(expected)), "wrong snapshot survival flags")


def check(key, arm, events, *, executor_report=False, detail=None):
    """Check the physical clock, independently of decision and report numbers.

    CIVVIS 0e087d42 Game::do_end_turn visits the next live seat and only
    increments the turn on wrap. Loyalty can wake the reserved Free Cities
    player or make it dormant again. Only its observed AI batch establishes
    that it played. No observation of a private AI order is required.
    """
    check_events(key, arm, events, executor_report=executor_report)
    limit = key["max_turns"]
    require(uint(limit) and limit > 0 and uint(key["seat"]) and key["seat"] < 2, "invalid seat or limit")
    menu = arm in ("L", "R", "V")
    clocked = any(c["field"] == "seat_clock" for e in events for c in e["resources"])
    if clocked:
        require(supports_clock(key, arm), "unexpected seat clock for this case or arm")
        _check_clocks(key, arm, events, detail)
    # Only Screen1 uses clocks to explain skipped majors. The engineering
    # timetable stays the same with or without the additional evidence.
    may_skip_major = clocked and key["study"] == "screen1"
    expected = ((1, 0),)
    last = None
    for event in events:
        status, turn, seat = event["status"], event["turn"], event["seat"]
        if status == "teacher_turn":
            require(menu, "teacher report outside executor path")
            continue
        if status == "terminal":
            require(last is not None and not last["refused"] and same(seat, key["seat"]),
                    "terminal without a playing seat")
            check_end(event["end_cause"], turn, limit, last["turn"],
                      can_wrap=may_skip_major or (last["turn"] + 1, 0) in expected)
            continue

        require(uint(seat) and turn <= limit and (may_skip_major or (turn, seat) in expected)
                and (seat != 2 or key.get("free_cities") == "Basic"),
                "wrong seat or turn in observed path")
        if arm == "N" or seat != key["seat"]:
            require(status == "ai_batch" and event["source"] == "ai_log" and event["origin"] == "observed",
                    "missing observed AI batch")
        last = event
        if may_skip_major:
            continue
        # Audit folds an AI fallback into the batch. U's replay receipts
        # separately prove closure before any following batch or wrap.
        if menu and seat == key["seat"] and (
                event["refused"] or event["action"] != {"type": "end_turn"}):
            expected = ((turn, seat),)
        elif seat == 0:
            expected = ((turn, 1),)
        elif seat == 1:
            expected = ((turn, 2), (turn + 1, 0))
        else:
            expected = ((turn + 1, 0),)


def check_opening(key, native, played):
    """A seat-one teacher has no influence over the first opponent batch."""
    require(same(native[0]["before"], played[0]["before"]), "different initial positions")
    first, other = clock(native[0]), clock(played[0])
    require((first is None) == (other is None), "mixed seat clock evidence")
    if key["seat"] == 1:
        require(same(first, other) and same(native[0]["after"], played[0]["after"]), "different first opponent batch")
