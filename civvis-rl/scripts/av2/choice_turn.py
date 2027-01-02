"""Reconcile one fresh Teacher's report at a pending deployment decision.

The caller checks the opening, intervening board states and automatic orders.
Only indexed submissions belong to Report.attempts, even at the end of a turn.
"""
from collections import Counter

from . import turn_receipts
from .causes import require, same, uint


_COUNTS = turn_receipts.COUNTS - {"planning_ns", "replan_ns", "wall_ns"}
_ATTEMPT = {"selection", "action", "refused"}
_INDEX = {"plan", "offset", "prefix_len", "index"}
_FLAGS = {"synthetic", "expansion"}


def _units(board, seat):
    """Translate the compact own-unit records to the names used in audit deltas."""
    units = {}
    previous = -1
    require(isinstance(board["units"], list), "missing own units")
    for u in board["units"]:
        identity = u["id"]
        require(uint(identity) and identity > previous and same(u["owner"], seat),
                "foreign, duplicate or disordered unit")
        previous = identity
        units[str(identity)] = dict(id=identity, owner=seat, type=u["kind"], formation=u["formation"],
                                    pos=u["pos"], moves_left=u["moves"], linked_to=u["linked_to"])
    return units


def _changes(before, after):
    # Keep before's numeric unit order, including linked followers. Sorting
    # the string field names would put unit 12 before unit 2.
    return [dict(field=k, before=before.get(k), after=after.get(k))
            for k in before | after if before.get(k) != after.get(k)]


def _event(step, attempt, seat, turn):
    require(step.keys() == _ATTEMPT | {"menu", "before", "after"}
            and same(attempt, {k: step[k] for k in _ATTEMPT}), "detached executor attempt")
    s, action, refused = step["selection"], step["action"], step["refused"]
    require(s.keys() == _INDEX | _FLAGS and all(uint(s[k]) for k in _INDEX)
            and all(type(s[k]) is bool for k in _FLAGS) and type(refused) is bool,
            "invalid executor selection")
    menu, index = step["menu"], s["index"]
    require(isinstance(menu, list) and index < len(menu) == s["prefix_len"]
            and all(isinstance(a["type"], str) and a["type"] for a in menu)
            and same(menu[index], action) and menu.index(action) == index,
            "selection outside ordered offer")
    before, after = step["before"], step["after"]
    require(same(before["turn"], turn) and uint(after["turn"]), "wrong decision turn")
    units = _changes(_units(before, seat), _units(after, seat))
    captures = _changes(before["cities"], after["cities"])
    require(not refused or not (units or captures), "refusal changed the roster")
    # found_city_for initializes an empty queue. Only that birth and later
    # Produce orders are needed for the observed production refresh guard.
    queues = [dict(field=c["field"], before=None, after=[]) for c in captures
              if action["type"] == "found_city" and c["before"] is None]
    status = ("expansion_" if s["expansion"] else "") + ("refused" if refused else "applied")
    return dict(seat=seat, turn=turn, action=action, refused=refused, status=status,
                source="fallback" if s["synthetic"] else "learner_attempt",
                plan=s["plan"], parent=s["offset"], index=index, units=units,
                captures=captures, queues=queues, automatic_before=[])


def _unchanged(report, steps):
    """Tighten the frame bounds using the immediate own rosters."""
    # drive exits before testing progress on a closed turn or completed
    # checkpoint. Any synthetic submissions happen *after* that test.
    checked = report["plans"] - int(not report["synthetic"] or report["commits"] or report["native_mismatches"])
    idle = changed = 0
    for plan in range(1, checked + 1):
        frame = [s for s in steps if s["selection"]["plan"] == plan and not s["selection"]["synthetic"]]
        if all(s["refused"] for s in frame):
            idle += 1
        elif any(frame[0]["before"][k] != frame[-1]["after"][k] for k in ("units", "cities")):
            changed += 1
    # Other orders can change the observation without a roster change.
    require(idle <= report["unchanged"] <= checked - changed, "inconsistent unchanged frames")


def _validate(report, steps, seat, turn, variant, after_peace, after_repeat):
    require(uint(seat) and seat < 2 and uint(turn) and 0 < turn < 2**32
            and variant in ("L", "R0", "R1", "R2", "V0", "V1", "V2"), "invalid teacher setting")
    mode, extra = variant[0], 0 if variant == "L" else int(variant[1])
    require(report.keys() == _COUNTS | {"turn", "attempts", "movements", "ledger"}
            and same(report["turn"], turn) and all(uint(report[k]) and report[k] < 2**64 for k in _COUNTS)
            and all(isinstance(report[k], list) for k in ("attempts", "movements", "ledger"))
            and isinstance(steps, list) and steps and report["ledger"], "invalid pending turn report")
    plans = report["plans"]
    require(1 <= plans == report["ai_clones"] <= 1 + extra and report["commits"] + report["rollbacks"] == plans
            and report["commits"] + report["native_mismatches"] <= 1
            and (mode == "R" or not report["native_mismatches"])
            and (mode != "V" or not report["native_refreshes"]), "invalid plan accounting")

    events, menus, refused, expansions = [], [], [], {}
    for step, attempt in zip(steps, report["attempts"], strict=True):
        event = _event(step, attempt, seat, turn)
        require(event["action"] not in refused, "retried refusal")
        if event["refused"]:
            refused.append(event["action"])
        if step["selection"]["expansion"]:
            expansions.setdefault((event["plan"], event["parent"]), step)
        events.append(event)
        menus.append(step["menu"])

    # The local path has no automatic captures, including after its last
    # index. An Env singleton EndTurn can still close the turn there.
    settings = dict(mode=mode, extra=extra, fresh_per_turn=False, auto_single=False)
    coverage = dict(requested=Counter(), covered=Counter(), produce=Counter(),
                    move_to_progress=0, capture_fallbacks=0)
    turn_receipts._captures(events, 0, len(events), report, settings)
    if after_peace is not None:
        # The caller binds the exact public origin and full control history.
        original = seat == 1 and turn in (51, 56) and variant in ("V0", "V1")
        two_births = (seat, turn, variant, after_peace) == (0, 51, "V1", (2, 2))
        purchase = (seat == 0 and turn in (57, 58) and variant in ("V0", "V1")
                    and after_peace == (1, 3))
        require((original or two_births or purchase) and type(after_peace) is tuple
                and len(after_peace) == 2 and all(map(uint, after_peace)),
                "wrong engineering refusal cut")
    require(type(after_repeat) is bool and (not after_repeat or
            (seat == 0 and turn in (57, 58) and variant == "V1" and plans == 2
             and after_peace in (None, (1, 3)) and not report["commits"])),
            "wrong masked-repeat comparison")
    turn_receipts._turn(report, events, menus, settings, coverage,
                        after_peace=after_peace, after_repeat=after_repeat)
    if mode != "L":
        _unchanged(report, steps)

    # A still-active teacher must submit a fallback. Once the last index
    # closes the turn, the remaining proposals can only be marked advanced.
    last = events[-1]
    require(last["plan"] == plans, "no index in final plan")
    for d in reversed(report["ledger"]):
        if (d["plan"], d["offset"]) == (last["plan"], last["parent"]):
            break
        require(d["status"] == "advanced", "pending request after last index")

    # Both execution loops try the direct MoveTo before expanding. A later
    # menu may offer the route. Use the first index and the resolved actor.
    for d in report["ledger"]:
        first = expansions.get((d["plan"], d["offset"]))
        if first is not None:
            direct = dict(d["action"], unit=first["action"]["unit"])
            require(direct not in first["menu"], "expanded an offered MoveTo")


def validate(report, steps, *, seat, turn, variant, after_peace=None, after_repeat=False) -> None:
    """Validate an untimed executor::Report and ordered indexed submissions, or raise ValueError."""
    try:
        _validate(report, steps, seat, turn, variant, after_peace, after_repeat)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed choice turn ({exc})") from exc
