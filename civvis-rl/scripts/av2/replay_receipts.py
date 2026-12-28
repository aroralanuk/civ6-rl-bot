"""Recompute Task 29 U denominators from ordered teacher fork receipts.

The caller authenticates the treatment, event stream, constructors and episode.
These checks bind claims to the reported orders, not to an independent engine.
In particular, the receipts cannot prove what a menu would have offered.
"""
from collections import Counter
import csv
from functools import lru_cache

from . import causes, execution, faith, interventions, screen_cadence, turn_receipts
from .causes import require, same, uint

# The native observer supplies these separately. All remaining counters must
# agree exactly with ReplayTeacher::Totals, including explicitly recorded zeros.
OBSERVER = {"ai_turns", "judge_batches", "ai_fallbacks", "successful_orders",
            "teacher_gold_milli", "opponent_gold_milli", "teacher_faith_milli", "opponent_faith_milli"}
STOPS = {"missing_unit", "wrong_owner", "out_of_moves", "mandatory", "no_closer_move"}


@lru_cache(maxsize=1)
def _tags():
    with interventions.INVENTORY.open(newline="") as f:
        return frozenset(r["tag"] for r in csv.DictReader(f))


@lru_cache(maxsize=1)
def _registered():
    return {k: causes.compact(v, sort=True) for k, v in interventions.contrast_plan()["variants"].items()
            if v["profile"] == "U"}


def _distance(start, end):
    q, r = end[0] - start[0], end[1] - start[1]
    return min(max(abs(d), abs(r), abs(d+r)) for d in (q, q-faith.WIDTH, q+faith.WIDTH))


def _movement(action, movement, attempts, reason, counts, cov):
    """Use actual endpoints for progress. A logged direct order can stop short."""
    require(set(action) == {"type", "unit", "to"} and uint(action["unit"]), "invalid MoveTo request")
    source, target, final = movement["from"], action["to"], movement["to"]
    faith._tiles([p for p in (source, final) if p is not None] + [target])
    moved = source is not None and final is not None and source != final
    advanced = moved and _distance(final, target) < _distance(source, target)
    require(same(movement, {"from": source, "to": final, "moved": moved,
                            "advanced": advanced, "arrived": final == target}), "invalid movement effect")
    cov["move_to_progress"] += int(advanced)
    if not attempts or (len(attempts) == 1 and attempts[0]["error"] is not None):
        require(source == final, "movement without a successful order")
    if not attempts:
        if reason == "already_there":
            require(source == target, "missing arrival")
        if reason == "missing_unit":
            require(source is None, "missing actor still present")
        return False
    if reason == "exact":
        success = attempts[0]["error"] is None
        if success and final != target:
            counts["direct_short"] += 1
        return success
    require(source is not None and reason in STOPS | {"arrived", "advanced", "refused",
            "no_progress", "unexpected_step"}, "unknown expansion stop")
    position = source
    for i, attempt in enumerate(attempts):
        step = attempt["action"]
        to = step["to"]
        faith._tiles([to])
        require(same(step, dict(type="move", unit=action["unit"], to=to))
                and _distance(position, to) == 1 and _distance(to, target) < _distance(position, target),
                "expanded step did not approach the goal")
        if attempt["error"] is not None:
            require(i == len(attempts)-1, "continued after refusal")
        else:
            position = to
    failed = attempts[-1]["error"] is not None
    require(failed == (reason == "refused") and (reason == "arrived") == (final == target),
            "expansion result disagrees with stop")
    if reason in {"no_progress", "unexpected_step"}:
        prev = attempts[-2]["action"]["to"] if len(attempts) > 1 else source
        require(final is not None and final != position
                and (_distance(final, target) >= _distance(prev, target)) == (reason == "no_progress"),
                "unexplained step discrepancy")
    elif reason == "missing_unit":
        require(final is None, "lost actor still present")
    elif reason not in {"advanced", "wrong_owner"}:
        require(position == final, "disconnected expansion endpoint")
    counts["expanded_requests"] += 1
    counts["expanded_steps"] += len(attempts)
    counts["expansion." + reason] += 1
    counts["expanded_arrivals"] += int(reason == "arrived")
    return reason == "arrived"


def _item(action):
    item = action["item"]
    require(set(action) == {"type", "city", "item"} and uint(action["city"])
            and isinstance(item, dict), "invalid production request")
    label = turn_receipts.production_label(item)
    tag = label.split(":")[0]
    if tag == "formation":
        require(set(item) == {"unit", "formation"} and uint(item["formation"])
                and item["formation"] in (1, 2), "invalid formation")
        tag = "unit"
    elif tag in {"district", "wonder", "repair"}:
        require(set(item) == {tag, "pos"}, "site missing")
        faith._tiles([item["pos"]])
    else:
        require(set(item) == {tag}, "invalid production item")
    require(isinstance(item[tag], str) and item[tag].strip(), "empty item name")
    return label


def _production_stops(action, settings, produced):
    mode = settings["membership"]
    allowed = set()
    if settings["queue"] or mode != "unrestricted":
        allowed.update(("missing_city", "wrong_owner"))
    if settings["queue"]:
        allowed.add("same_front")
        if action["city"] in produced:
            return allowed | {"repeat_city"}
    if mode != "unrestricted":
        allowed.add("item_absent")
        if mode != "item" and "pos" in action["item"]:
            if mode == "first_offered_same_item" and "repair" not in action["item"]:
                allowed.add("substitute_same_front")
            else:
                allowed.add("site_absent")
    return allowed


def _request(r, settings, produced, counts, cov, advanced):
    require(set(r) == {"requested", "attempts", "reason", "movement"}, "invalid request fields")
    a, attempts, reason = r["requested"], r["attempts"], r["reason"]
    k = a["type"]
    require(k in _tags() and isinstance(attempts, list) and isinstance(reason, str), "invalid request")
    require((k == "move_to") == (r["movement"] is not None), "missing or extraneous movement")
    if k == "end_turn":
        require(a == {"type": k}, "invalid end order")
    if k == "produce":
        cov["produce"][_item(a)] += 1
    cov["requested"][k] += 1
    counts["replay_requested"] += 1
    for x in attempts:
        require(set(x) == {"action", "error"} and isinstance(x["action"], dict)
                and (x["error"] is None or isinstance(x["error"], str) and x["error"].strip()),
                "invalid attempt")

    deleted = k in settings["skip"]
    expand = k == "move_to" and settings["move_to"] == "offered_steps"
    stops = _production_stops(a, settings, produced) if k == "produce" else set()
    if not attempts:
        allowed = {"family"} if deleted else (STOPS | {"already_there"} if expand else stops)
        require(reason in allowed | {"advanced"}, "unexpected replay omission")
        counts["skip." + reason] += 1
        counts["replay_skips"] += 1
    elif reason == "exact":
        require(not deleted and not expand and "repeat_city" not in stops
                and len(attempts) == 1 and same(attempts[0]["action"], a), "changed exact attempt")
    elif reason == "first_offered_same_item":
        require(len(attempts) == 1 and "substitute_same_front" in stops, "unauthorized site substitution")
        placed = attempts[0]["action"]
        require(_item(placed) == _item(a) and placed["type"] == k and placed["city"] == a["city"]
                and placed["item"]["pos"] != a["item"]["pos"], "substitution changed the item or city")
        counts["substitutions"] += 1
        counts["applied_substitutions"] += int(attempts[0]["error"] is None)
    else:
        require(expand, "unexpected replay treatment")
    require(not advanced or not attempts and reason == "advanced", "attempt after seat advanced")
    if k == "move_to":
        covered = _movement(a, r["movement"], attempts, reason, counts, cov)
    else:
        covered = reason == "exact" and attempts[0]["error"] is None
    if covered:
        cov["covered"][k] += 1


def _batch(b, settings, seat, turn, counts, cov):
    require(set(b) == {"before", "after_ai", "proposal", "after", "history", "requests", "fallback"}
            and isinstance(b["requests"], list) and type(b["fallback"]) is bool, "invalid batch fields")
    before, plan, replay, after = (b[k] for k in ("before", "proposal", "after_ai", "after"))
    for state in (before, plan, replay, after):
        causes.validate_state(state)
    requests, applied, refused, produced = [], [], [], []
    advanced = False
    for r in b["requests"]:
        require(not requests or requests[-1]["type"] != "end_turn", "proposal continues past EndTurn")
        _request(r, settings, produced, counts, cov, advanced)
        requests.append(r["requested"])
        for x in r["attempts"]:
            action = x["action"]
            if r["requested"]["type"] == "move_to" and r["reason"] != "exact":
                require(action not in refused, "expansion retried a masked step")
            if x["error"] is None:
                applied.append(action)
                if action["type"] == "produce":
                    produced.append(action["city"])
            else:
                refused.append(action)
                cov["refusals"].append([turn, action])
        if r["reason"] == "advanced":
            require(applied, "advanced before any successful action")
            advanced = True
    n = len(applied) + len(refused)
    require(same(b["history"], dict(turn=turn, seat=seat, orders=n, produced=produced, refused=refused)),
            "inconsistent replay turn history")
    require(plan["log_len"] - before["log_len"] == len(requests)
            and replay["log_len"] - before["log_len"] == len(applied)
            and (plan["log"] == replay["log"]) == same(requests, applied)
            and (before["log"] == plan["log"]) == (not requests)
            and (before["log"] == replay["log"]) == (not applied), "inconsistent successful log suffix")
    if not applied:
        require(same(before, replay), "state change without a successful attempt")
    ended = applied and applied[-1]["type"] == "end_turn"
    if b["fallback"]:
        # A refused EndTurn is the last proposal and leaves the board unchanged.
        # The producer propagates the same error on its immediate fallback.
        require(not any(a["type"] == "end_turn" for a in refused), "fallback after refused EndTurn")
        require(not ended and not advanced and after["log_len"] == replay["log_len"] + 1
                and after["log"] != replay["log"], "invalid automatic end")
    else:
        require(same(replay, after), "unlogged end change")
    cov["decisions"] += n
    cov["turns"] += 1
    counts["replay_applied"] += len(applied)
    counts["replay_refusals"] += len(refused)
    counts["replay_skips"] += 0
    counts["replay_requested"] += 0
    return bool(ended or b["fallback"])


def validate(row, settings, batches):
    """Teacher-only receipts cannot establish any additional AI batches."""
    _validate(row, settings, batches, None)


def _opponent_orders(start, stop, batches):
    # Every AI batch advances the log at least once. Its actual orders are
    # opaque. With no intervening batch the two lengths must agree exactly.
    require(stop >= start + batches if batches else stop == start, "wrong seat or missing intervening opponent")


def _validate(row, settings, batches, positions):
    """Reconcile Totals::record with the teacher's positions in the judge stream."""
    try:
        arm, key = row["ttm_detail"], row["key"]
        require(_registered()[row["variant"]] == causes.compact(settings, sort=True)
                and arm["id"] == row["executor"] == settings["profile"] == "U"
                and settings["retain_tail"] is True and key["fog_honest"] is True
                and uint(key["seat"]) and key["seat"] < 2 and uint(key["max_turns"]), "wrong replay profile")
        cov = dict(requested=Counter(), covered=Counter(), produce=Counter(), decisions=0,
                   capture_fallbacks=0, move_to_progress=0, turns=0, refusals=[])
        counts = Counter(teacher_uses_player_observation=1)
        counters = arm["counters"]
        total = counters["ai_turns"]
        require(uint(total) and total > 0 and same(counters["judge_batches"], total), "invalid judge count")
        if positions is None:
            # Without a complete trace the only supported cadence is 0, 1.
            screen_cadence.check_end(arm["end_cause"], row["ttm"]["turn"], key["max_turns"],
                                     (total + 1) // 2, can_wrap=total % 2 == 0)
            positions = [(i, i // 2 + 1) for i in range(key["seat"], total, 2)]
        previous, next_index, closed, fallbacks = 0, 0, True, 0
        turn = 0
        for (index, turn), batch in zip(positions, batches, strict=True):
            require(closed and turn <= key["max_turns"], "continued past terminal batch")
            closed = _batch(batch, settings, key["seat"], turn, counts, cov)
            _opponent_orders(previous, batch["before"]["log_len"], index - next_index)
            next_index = index + 1
            previous = batch["after"]["log_len"]
            fallbacks += int(batch["fallback"])
        require(same(row["coverage"], cov), "replay requests, refusals or coverage disagree")
        require(OBSERVER <= counters.keys() and all(uint(n) for n in counters.values())
                and same({k: v for k, v in counters.items() if k not in OBSERVER}, counts),
                "replay counters disagree")
        teachers = cov["turns"]
        _opponent_orders(previous, counters["successful_orders"], total - next_index)
        require(0 <= counters["ai_fallbacks"] - fallbacks <= total - teachers, "invalid AI fallback count")
        require(closed or (next_index == total and arm["end_cause"] == "finished"
                           and same(row["ttm"]["turn"], turn)), "continued past terminal batch")
        if row["variant"] == "U":
            require(cov["requested"] == cov["covered"] and not cov["refusals"], "unrestricted replay diverged")
        execution.summarize([row], settings)
    except (KeyError, TypeError, IndexError, AttributeError) as error:
        raise ValueError("malformed replay receipt") from error


def _trace(row, events, arm, side, batches):
    """Check all judge boundaries, including the finalizer after the last seat."""
    key, detail = row["key"], row[side + "_detail"]
    screen_cadence.check(key, arm, events, detail=detail)
    counters = detail["counters"]
    n = len(events) - 1
    require(n > 0 and detail["id"] == arm and detail["end_cause"] in ("turn_cap", "finished")
            and all(same(counters[f], n) for f in ("ai_turns", "judge_batches"))
            and uint(counters["ai_fallbacks"]) and counters["ai_fallbacks"] <= n
            and uint(counters["successful_orders"]) and counters["successful_orders"] >= n,
            "judge cadence differs from trace")
    positions = []
    for i, event in enumerate(events):
        end = i == n
        proposed = not end and arm == "U" and event["seat"] == key["seat"]
        status, source = (("terminal", "boundary") if end else
                          ("replay_batch", "proposal") if proposed else ("ai_batch", "ai_log"))
        require(event["status"] == status and event["source"] == source and event["origin"] == "observed"
                and (not end or same(event["turn"], row[side]["turn"]))
                and event["end_cause"] == (detail["end_cause"] if end else None)
                and all(event[k] is None for k in ("refused", "action", "error", "index", "plan",
                                                   "parent", "frame", "full_rank"))
                and all(event[k] == 0 for k in ("decision", "order_offset", "prefix_len"))
                and all(event[k] == [] for k in ("units", "queues", "captures")), "invalid batch envelope")
        require(not i or same(events[i-1]["after"], event["before"]), "detached batch")
        if end:
            require(event["after"]["log"] == event["before"]["log"], "finalizer appended orders")
        else:
            require(event["before"]["log"] != event["after"]["log"], "batch without log progress")
        attachments = event["resources"]
        if screen_cadence.clock(event) is not None:
            attachments = attachments[:-1]
        if proposed:
            [item] = attachments
            require(set(item) == {"field", "before", "after"} and item["field"] == "replay"
                    and item["before"] is None, "invalid replay attachment")
            b = item["after"]
            for edge in ("before", "after"):
                require(same(event[edge], {k: b[edge][k] for k in ("game", "visible", "log")}),
                        "batch receipt does not match observed boundary")
            # The physical clock has already checked successor eligibility.
            # Keep the teacher-only receipt strict and leave the wire data intact.
            if screen_cadence.clock(event) is not None:
                b = {k: v for k, v in b.items() if k != "end_turn_alive"}
            batches.append(b)
            positions.append((i, event["turn"]))
        else:
            require(attachments == [], "unexpected receipt outside a replay batch")
    return positions


def validate_pair(row, settings, events):
    """Join N and U event streams to an authenticated row from episode::paired_fixture.

    The caller checks the roster, observed constructors and run identity.
    U is the only replay treatment expected to match every native effect.
    """
    try:
        split = row["native_detail"]["counters"]["ai_turns"] + 1
        native, replay = events[:split], events[split:]
        batches = []
        _trace(row, native, "N", "native", batches)
        positions = _trace(row, replay, "U", "ttm", batches)
        screen_cadence.check_opening(row["key"], native, replay)
        _validate(row, settings, batches, positions)
        if row["variant"] == "U":
            require(same(row["native"], row["ttm"]) and len(native) == len(replay),
                    "unrestricted outcomes disagree")
            for n, u in zip(native, replay):
                # Native AI notes can change the raw diagnostic view.
                require((n["turn"], n["seat"]) == (u["turn"], u["seat"])
                        and same(screen_cadence.clock(n), screen_cadence.clock(u))
                        and all(same(n["after"][k], u["after"][k]) for k in ("game", "log")),
                        "unrestricted batch changed gameplay or log")
            left, right = row["native_detail"], row["ttm_detail"]
            require(all(same(left[k], right[k]) for k in ("snapshots", "alive", "turns", "growth",
                        "spend", "end_cause", "military_provenance", "victory_type"))
                    and all(same(left["counters"][k], right["counters"][k]) for k in OBSERVER),
                    "unrestricted arm measurements differ")
    except (KeyError, TypeError, IndexError, AttributeError) as error:
        raise ValueError("malformed paired replay") from error
