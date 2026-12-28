"""Seat and turn boundaries shared by the observed N, U and Env paths."""
from .causes import check_events, require, same, uint


def check_end(cause, turn, limit, last_turn, *, can_wrap):
    """Both producers check for a winner before finalizing an over-limit wrap."""
    wrapped = can_wrap and turn == last_turn + 1
    require(uint(turn) and 1 <= last_turn <= limit
            and ((cause == "finished" and (turn == last_turn or wrapped))
                 or (cause == "turn_cap" and wrapped and turn == limit + 1)),
            "terminal outside the last seat or wrap")


def check(key, arm, events, *, executor_report=False):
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
                      can_wrap=(last["turn"] + 1, 0) in expected)
            continue

        require(uint(seat) and turn <= limit and (turn, seat) in expected
                and (seat != 2 or key.get("free_cities") == "Basic"),
                "wrong seat or turn in observed path")
        if arm == "N" or seat != key["seat"]:
            require(status == "ai_batch" and event["source"] == "ai_log" and event["origin"] == "observed",
                    "missing observed AI batch")
        last = event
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
    if key["seat"] == 1:
        require(same(native[0]["after"], played[0]["after"]), "different first opponent batch")
