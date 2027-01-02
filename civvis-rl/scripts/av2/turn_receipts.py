"""Cross-check executor::Audit receipts against the choices retained by transcript.

The caller owns the treatment, custody and terminal checks. AI batches expose no
individual attempts. Only indexed Env steps have corresponding Report.attempts.
"""
from collections import Counter
import re

from . import screen_cadence
from .causes import fields, require, same, uint


def _stamp(value):
    return (isinstance(value, dict) and value.keys() == {"game", "log", "visible"}
            and all(isinstance(v, str) for v in value.values())
            and all(re.fullmatch("fnv1a64:[0-9a-f]{16}", value[k]) for k in ("game", "log"))
            and re.fullmatch("[0-9a-f]{64}", value["visible"]) is not None)


def validate_path(row, events, settings=None):
    """Join a checked N prefix to the physical Env path, including automation.

    An executor report describes the turn just played. It is emitted at the
    next pending decision, which can follow an opponent batch or even the
    terminal advance. The report itself makes no state transition.
    """
    try:
        _path(row, events, settings)
    except (KeyError, TypeError, IndexError, AttributeError) as error:
        raise ValueError("malformed executor path") from error


_AUTOPILOT = ({"type": "government", "government": "oligarchy"},
              {"type": "slot_policy", "policy": "agoge"},
              {"type": "slot_policy", "policy": "discipline"})


def _automatic(event, settings, detail, cursor):
    """The wire source folds turn-entry autopilot, singletons and dead-seat ends together."""
    action = event["action"]
    if settings["automation"] and action in _AUTOPILOT:
        rank = _AUTOPILOT.index(action)
        require(event["order_offset"] == 0 and rank >= cursor, "automatic order outside turn entry")
        return rank + 1
    # Normal menus always include EndTurn. Only mandatory capture decisions
    # can produce a different singleton. Env aborts if a singleton is refused.
    end = action == {"type": "end_turn"}
    single = settings["auto_single"] and (end or action["type"] in CAPTURES)
    stamp = screen_cadence.clock(event)
    alive = detail["alive"][0] if stamp is None else stamp["before"]["alive"][event["seat"]]
    dead = end and event["order_offset"] == 0 and cursor == 0 and not alive
    require(not event["refused"] and (single or dead), "automatic order disabled or impossible")
    return len(_AUTOPILOT)


def _path(row, events, settings):
    key, arm = row["key"], row["executor"]
    seat = key["seat"]
    batches = row["native_detail"]["counters"]["ai_turns"]
    require(uint(batches) and batches > 0 and arm in ("L", "R", "V"), "missing control or executor")
    split = batches + 1
    native, played = events[:split], events[split:]
    screen_cadence.check(key, "N", native, detail=row["native_detail"])
    screen_cadence.check(key, arm, played, detail=row["ttm_detail"], executor_report=bool(row["coverage"]["turns"]))
    screen_cadence.check_opening(key, native, played)
    previous = native[0]["before"]
    choices = reports = orders = cursor = 0
    pending = None
    prior = None
    for i, event in enumerate(played):
        status, source = event["status"], event["source"]
        before, after = event["before"], event["after"]
        require(event["origin"] == "observed" and event["decision"] == choices
                and (status == "terminal" or event["end_cause"] is None)
                and _stamp(before) and _stamp(after), "invalid observation or decision clock")
        # Env emits a self-pair AFTER finalization. Rescoring a draw can
        # change the game and visible hashes, but must preserve the order log.
        if status == "terminal":
            cause = row["ttm_detail"]["end_cause"]
            require(prior is not None and source == "boundary" and event["end_cause"] == cause
                    and same(event["turn"], row["ttm"]["turn"]) and same(event["seat"], seat)
                    and before == after and previous["log"] == before["log"]
                    and (cause == "turn_cap" or previous == before)
                    and event["plan"] is None and event["resources"] == [], "detached executor terminal")
        else:
            require(previous == before, "disconnected executor transition")
        if status in ("terminal", "teacher_turn", "ai_batch"):
            require(all(event[k] is None for k in ("index", "action", "error", "refused",
                                                   "parent", "frame", "full_rank"))
                    and event["prefix_len"] == event["order_offset"] == 0,
                    "action attached to a non-choice boundary")
        if status == "teacher_turn":
            old, report = fields(event)["executor"]
            # Env drains all AI and automatic transitions before returning
            # a pending offer. The previous turn's report immediately precedes
            # the next indexed decision, or follows the terminal observation.
            require(source == "boundary" and same(event["seat"], seat) and pending is not None
                    and pending == event["turn"] == report["turn"]
                    and (prior["status"] == "terminal" or
                         played[i+1]["index"] is not None and played[i+1]["turn"] > pending)
                    and same(event["plan"], report["plans"]) and old is None
                    and before == after and len(event["resources"]) == 1, "detached teacher report")
            pending = None
            reports += 1
        elif status == "ai_batch":
            # Audit::observe folds AI fallback EndTurn into the AI batch.
            require(source == "ai_log" and event["seat"] != seat and event["plan"] is None
                    and before["log"] != after["log"], "wrong AI issuer or missing batch")
            orders = cursor = 0
        elif status != "terminal":
            require(same(event["seat"], seat) and event["order_offset"] == orders
                    and isinstance(event["action"], dict) and isinstance(event["action"]["type"], str)
                    and type(event["refused"]) is bool
                    and (before == after if event["refused"] else before["log"] != after["log"]),
                    "foreign or mistimed order in executor path")
            if event["index"] is not None:
                require(source in ("learner_attempt", "fallback")
                        and pending in (None, event["turn"]), "choice crossed an unreported turn")
                pending = event["turn"]
                choices += 1
                orders += 1
            else:
                require(source == "automatic"
                        and event["plan"] is event["parent"] is event["frame"] is event["full_rank"] is None
                        and event["prefix_len"] == 0
                        and event["refused"] == (event["error"] is not None)
                        and status == ("refused" if event["refused"] else "applied"), "invalid automatic order")
                if settings is not None:
                    cursor = _automatic(event, settings, row["ttm_detail"], cursor)
        previous, prior = after, event
    require(pending is None and choices == row["coverage"]["decisions"]
            and reports == row["coverage"]["turns"], "incomplete executor path")


# Audit::report adds every numeric Report field except turn to the arm counters,
# including zeros. Keep the wire schema explicit so missing receipts fail closed.
COUNTS = set("""
    plans ai_clones native_refreshes original_requests replan_requests unusable overflows
    rollbacks commits native_mismatches bindings ambiguous cancelled prevented recovered
    replan_decisions reversals forgotten_moves skipped_conditions expansions arrivals
    partial synthetic unchanged captures planning_ns replan_ns wall_ns
""".split())
CAPTURES = screen_cadence.CAPTURE_CHOICES
# Bindings::check can fail before submitting a request or after an applied order.
CHECK = {"roster_changed", "unbound_unit", "missing_unit", "unit_changed", "unbound_city",
         "missing_city", "city_changed", "economy_or_relations_changed"}
DECLINED = CHECK | {"cancelled", "advanced", "condition_false", "invalid_target", "wrong_unit_owner",
                    "wrong_city_owner", "unbound_target", "missing_target", "wrong_spy_owner",
                    "prevented", "reversal", "mandatory", "unoffered", "production_opened"}
APPLIED = CHECK | {"exact", "no_effect", "partial", "sighting", "projection_changed", "end_failed",
                   "boundary_changed", "closing_player_changed", "ambiguous_buy", "ambiguous_city",
                   "unexpected_creation", "automatic_change"}
EXPANDED = {"arrival", "partial", "sighting", "step_changed", "prevented", "reversal"}


def production_label(item):
    """The payload label ignores the site and preserves the formation tier."""
    if "formation" in item:
        return f"formation:{item['unit']}:{item['formation']}"
    kinds = item.keys() & {"unit", "building", "district", "wonder", "repair", "project", "product"}
    require(len(kinds) == 1, "invalid production request")
    kind = kinds.pop()
    return f"{kind}:{item[kind]}"


def _choice(row, event, attempt, turn, decision, order, settings):
    """Selection.offset is a proposal offset. Env charges one order per index."""
    s = attempt["selection"]
    require(attempt.keys() == {"action", "refused", "selection"}
            and s.keys() == {"plan", "offset", "prefix_len", "index", "synthetic", "expansion"}
            and all(uint(s[k]) for k in ("plan", "offset", "prefix_len", "index"))
            and all(type(s[k]) is bool for k in ("synthetic", "expansion"))
            and type(attempt["refused"]) is bool, "invalid executor attempt")
    refused = attempt["refused"]
    status = ("expansion_" if s["expansion"] else "") + ("refused" if refused else "applied")
    require(event["schema"] == "av2.event/1" and event["arm"] == row["executor"]
            and same(event["key"], row["key"]) and event["origin"] == "observed"
            and event.get("comparison_variant", row["variant"]) == row["variant"]
            and event["source"] == ("fallback" if s["synthetic"] else "learner_attempt")
            and event["end_cause"] is None and event["status"] == status
            and event["refused"] is refused and same(event["action"], attempt["action"])
            and same([event[k] for k in ("seat", "turn", "decision", "order_offset", "plan", "frame",
                                         "parent", "prefix_len", "index", "full_rank")],
                     [row["key"]["seat"], turn, decision, order, s["plan"], s["plan"]-1,
                      s["offset"], s["prefix_len"], s["index"], s["index"]]), "detached choice or attempt")
    data = fields(event)
    menu, after = data["offered_prefix"]
    require(after is None and isinstance(menu, list) and s["index"] < len(menu) == s["prefix_len"]
            and (settings["k"] is None or len(menu) <= settings["k"])
            and same(menu[s["index"]], attempt["action"]), "choice outside ordered offer")
    if refused:
        require(isinstance(event["error"], str) and event["error"].strip()
                and same(event["before"], event["after"]) and not event["units"]
                and not event["captures"] and not event["queues"]
                and data.keys() <= {"offered_prefix", "ambiguous_label", "seat_clock"}, "invalid or mutable refusal")
        stamp = screen_cadence.clock(event)
        if stamp is not None:
            require(screen_cadence.supports_clock(row["key"], row["executor"]), "unexpected refusal clock")
            require(stamp["before"] == stamp["after"], "refusal changed seat clock")
    else:
        require(event["error"] is None, "applied choice with error")
    if "ambiguous_label" in data:
        require(settings["profile"] == "M" and same(data["ambiguous_label"], (None, True)),
                "invalid ambiguous label")
    return menu, "ambiguous_label" in data


def _movements(e):
    """Memory::observe includes changes in movement points and linked followers."""
    if e["refused"] or e["action"]["type"] == "end_turn":
        return
    for key, (a, b) in fields(e, "units").items():
        if a is None or b is None or a["owner"] != e["seat"] or b["owner"] != e["seat"] or a["type"] != b["type"]:
            continue
        require(uint(a["id"]) and same(a["id"], b["id"]) and key == str(a["id"]), "wrong movement unit")
        if any(a[k] != b[k] for k in ("pos", "linked_to", "moves_left")):
            yield {"turn": e["turn"], "unit": a["id"], "kind": a["type"], "from": a["pos"], "to": b["pos"],
                   "remaining": b["moves_left"], "previous_link": a["linked_to"], "linked_to": b["linked_to"]}


def _arrived(e, to):
    if e["refused"]:
        return False
    unit = e["action"]["unit"]
    after = fields(e, "units").get(str(unit), (None, None))[1]
    return after is not None and same([after["id"], after["owner"], after["pos"]], [unit, e["seat"], to])


def _fallback(menu, index, legacy_capture):
    # Legacy replay inserts its first capture at index zero before a logged
    # end. The general fallback selects by capture priority, then menu order.
    options = [(CAPTURES.index(a["type"]), i) for i, a in enumerate(menu) if a["type"] in CAPTURES]
    if legacy_capture:
        require(index == 0 and menu[0]["type"] in CAPTURES, "incorrect legacy capture")
    elif options:
        require(index == min(options)[1], "incorrect mandatory fallback")
    else:
        require(menu[index] == {"type": "end_turn"} and index == menu.index(menu[index]),
                "expected offered fallback end")


def _match(action, actual, born, bindings):
    """Allow only consistent, frame-local typed handles after an observed birth."""
    if not bindings and same(action, actual):
        return
    mapped = action.copy()

    def handle(domain, old, new):
        key = (domain, old)
        if not same(old, new) or key in bindings:
            require(uint(old) and uint(new) and new in born[domain]
                    and (key in bindings or (domain, new) not in bindings.values())
                    and bindings.setdefault(key, (domain, new)) == (domain, new),
                    "unbound executor handle")
        return new

    for name in ("unit", "other", "with", "target_unit", "city"):
        if name in action and uint(action[name]):
            mapped[name] = handle("city" if name == "city" else "unit", action[name], actual[name])
    if action["type"] == "move_product":
        for name in ("from", "to"):
            mapped[name] = handle("city", action[name], actual[name])
    if action["type"] == "trade":
        for name in ("offer", "request"):
            cities = [handle("city", x, y) for x, y in
                      zip(action[name]["cities"], actual[name]["cities"], strict=True)]
            mapped[name] = dict(action[name], cities=cities)
    require(same(mapped, actual), "changed proposal operands")


def _submission(d, group, legacy, born, bindings, counts, coverage):
    """One request has zero steps, one direct step, or a run of Move steps."""
    status, action = d["status"], d["action"]
    kind = action["type"]
    if not group:
        require(status in ({"advanced", "unoffered"} if legacy else DECLINED),
                "disposition missing its attempt")
        return
    last = group[-1]
    expanded = last["status"].startswith("expansion_")
    require(all(e["status"].startswith("expansion_") == expanded and not e["refused"]
                for e in group[:-1]) and last["refused"] == (status == "refused"),
            "incorrect expansion or refusal disposition")
    if expanded:
        require(kind == "move_to" and (legacy or len(group) <= 16)
                and (status == "refused" or status in ({"arrival", "partial"} if legacy else EXPANDED)),
                "invalid expanded disposition")
        for e in group:
            step = e["action"]
            require(same(step["unit"], last["action"]["unit"]), "changed expansion actor")
            _match(dict(type="move", unit=action["unit"], to=step["to"]), step, born, bindings)
        arrivals = [_arrived(e, action["to"]) for e in group]
        moved = len(group) > int(last["refused"])
        coverage["move_to_progress"] += moved
        counts["expansions"] += len(group)
        counts["arrivals"] += sum(arrivals)
        # L checks coverage on the post-advance board. R/V stop the frame on
        # arrival, including when an earlier sighting check supersedes it.
        if not legacy:
            require(not any(arrivals[:-1]) and (status != "arrival" or arrivals[-1])
                    and (not arrivals[-1] or status in ("arrival", "sighting", "step_changed")),
                    "inconsistent movement endpoint")
            counts["partial"] += moved and status != "arrival"
        return

    require(len(group) == 1 and (status == "refused" or status in ({"applied"} if legacy else APPLIED)),
            "invalid direct disposition")
    _match(action, last["action"], born, bindings)
    if legacy or last["refused"]:
        return
    require((status != "partial" or kind in ("move", "move_to"))
            and (status not in ("end_failed", "closing_player_changed") or kind == "end_turn")
            and (status != "ambiguous_buy" or kind == "buy")
            and (status != "ambiguous_city" or kind == "found_city"), "disposition for wrong action")
    if kind in ("move", "move_to") and status != "no_effect":
        arrived = _arrived(last, action["to"])
        require(arrived == (status != "partial"), "inconsistent direct movement")
        counts["partial"] += not arrived
        counts["arrivals"] += arrived and kind == "move_to"
    if kind in ("buy", "found_city") and status in CHECK | {"exact", "automatic_change"}:
        domain, field = ("unit", "units") if kind == "buy" else ("city", "captures")
        created = [(int(key), b) for key, (a, b) in fields(last, field).items() if a is None and b is not None
                   and (b["owner"] if domain == "unit" else b[0]) == last["seat"]]
        require(len(created) == 1, "missing unique observed birth")
        [(identity, entity)] = created
        if domain == "unit":
            require(same([entity["id"], entity["type"], entity["formation"]],
                         [identity, action["unit"], action["formation"]]), "wrong purchased unit")
        born[domain].add(identity)
        counts["bindings"] += 1


def _captures(choices, start, stop, r, settings):
    """Only the automatic prefix immediately following a step enters its count."""
    count = consecutive = 0
    for i in range(start, stop):
        e = choices[i]
        if e["action"]["type"] in CAPTURES:
            before, after = fields(e, "captures")[str(e["action"]["city"])]
            require(not e["refused"] and before[0] == e["seat"] and before[1] is not None
                    and (after is None or after[0] != e["seat"] or after[1] is None),
                    "mandatory capture did not progress")
            count += 1
            consecutive += 1
        else:
            consecutive = 0
        if i+1 < len(choices):
            for auto in choices[i+1]["automatic_before"]:
                if (auto["source"] != "automatic" or auto["seat"] != e["seat"]
                        or auto["turn"] != e["turn"] or auto["action"]["type"] not in CAPTURES):
                    break
                require(settings["auto_single"] and auto["refused"] is False, "invalid automatic capture")
                count += 1
                consecutive += 1
        require(consecutive <= 64, "capture chain limit")
    # transcript attaches automatic transitions to the *next* choice. At the
    # end of the episode it cannot tell us the length of that trailing chain.
    trailing = stop == len(choices) and settings["auto_single"] and choices[stop-1]["action"]["type"] != "end_turn"
    require(count <= r["captures"] <= count + (64-consecutive if trailing else 0), "capture count")


def _frames(r, requests, steps, failed, born, bindings, extra):
    """Check the exits from Teacher::drive without assuming private planner state."""
    last = r["plans"]
    frames = set(range(1, last+1))
    full = {p for p in frames if requests[p] == 256}
    # A nonempty frame of verified orders / skipped conditions is complete
    # unless it overflowed. A complete frame stops the loop even on rollback.
    complete = {p for p in frames if requests[p] and p not in failed}
    needs_overflow = complete - {last}
    checkpoint_checked = r["commits"] or r["native_mismatches"]
    if checkpoint_checked:
        require(last in complete and not bindings, "incomplete or remapped checkpoint")
        full.discard(last)
    elif last in complete and not any(born.values()):
        # A birth can remap a handle without any later use in the trace.
        # Without one, only an overflow could prevent this final checkpoint.
        needs_overflow.add(last)
    require(max(requests.values(), default=0) <= 256 and needs_overflow <= full
            and len(needs_overflow) <= r["overflows"] <= len(full), "impossible plan continuation")
    # An incomplete frame with no step leaves the view unchanged. The last
    # inactive or complete frame exits before testing for unchanged state.
    idle = {p for p in frames if not steps[p] and (p < last or p not in complete)}
    checked = last - int(not r["synthetic"] or checkpoint_checked)
    require(len(idle) <= r["unchanged"] <= min(2, checked)
            and not (last == 3 and (idle >= {1, 2} or checked == r["unchanged"] == 2))
            and (not r["synthetic"] or last in complete or last == 1+extra or r["unchanged"] == 2),
            "invalid unchanged-frame stop")


def _production_refresh(entry, events, menus, pos, born, plans, settings):
    """The declined end consumes no decision. The next index sees the same offer."""
    plan = entry["plan"]
    require(settings["mode"] == "V" and entry["action"] == {"type": "end_turn"}
            and plan < plans <= 1 + settings["extra"] and pos < len(events)
            and events[pos]["plan"] > plan, "invalid production refresh")
    open_cities = set()
    refused = []
    for event in events[:pos]:
        action = event["action"]
        if event["refused"]:
            refused.append(action)
            continue
        if event["plan"] != plan:
            continue
        captures, queues = fields(event, "captures"), fields(event, "queues")
        for city in born["city"]:
            key = str(city)
            if (action["type"] == "found_city"
                    and same(captures.get(key), (None, [event["seat"], None]))
                    and same(queues.get(key), (None, []))):
                open_cities.add(city)
            elif (key in captures or key in queues or
                  (action["type"] == "produce" and action["city"] == city)):
                open_cities.discard(city)
    menu = menus[pos]
    require(entry["action"] in menu and entry["action"] not in refused
            and any(a["type"] == "produce" and uint(a["city"]) and a["city"] in open_cities
                    and a not in refused for a in menu), "missing open production choice")


def _turn(r, events, menus, settings, coverage, *, after_peace=None, after_repeat=False):
    # Only registered engineering comparisons opt in. Neither exception
    # removes the failed frame or permits a checkpoint.
    repeated = False
    released = None
    mode = settings["mode"]
    legacy = mode == "L"
    plans = r["plans"]
    requests, steps, counts = Counter(), Counter(), Counter()
    recovered, failed, movements = set(), set(), []
    current = pos = 0
    closed = fallback = False
    for i, d in enumerate(r["ledger"]):
        plan, offset, action, status = (d[k] for k in ("plan", "offset", "action", "status"))
        kind = action["type"]
        require(d.keys() == {"plan", "offset", "action", "status"}
                and isinstance(kind, str) and kind and uint(plan) and max(1, current) <= plan <= plans
                and uint(offset), "invalid ledger entry or plan order")
        if plan != current:
            current = plan
            born, bindings = {"city": set(), "unit": set()}, {}
            broken = reserve = False

        begin = pos
        while pos < len(events) and (events[pos]["plan"], events[pos]["parent"]) == (plan, offset):
            pos += 1
        group = events[begin:pos]
        for e in group:
            require((e["source"] == "fallback") == (status == "synthetic"), "incorrect fallback source")
            for m in _movements(e):
                if status != "synthetic" and (plan < plans or not r["commits"]):
                    counts["forgotten_moves"] += m["from"] != m["to"]
                movements.append(m)

        if status == "synthetic":
            # L can insert a capture before its logged end, reversing the two
            # offsets. All general fallback offsets equal the prior ledger length.
            inserted = legacy and i == r["original_requests"]-1
            require(not closed and plan == plans and offset == i + inserted and len(group) == 1
                    and (not inserted or kind in CAPTURES)
                    and group[0]["status"] == "applied" and same(action, group[0]["action"]),
                    "detached synthetic attempt")
            _fallback(menus[begin], group[0]["index"], legacy and not fallback and kind in CAPTURES)
            counts["synthetic"] += 1
            coverage["capture_fallbacks"] += kind in CAPTURES
            fallback = True
            closed = kind == "end_turn"
            continue

        require(offset == requests[plan] and (not fallback or legacy and kind == "end_turn")
                and (not closed or status == "advanced"), "wrong request offset or turn tail")
        requests[plan] += 1
        steps[plan] += len(group)
        coverage["requested"][kind] += 1
        if kind == "produce":
            coverage["produce"][production_label(action["item"])] += 1
        if legacy:
            require(kind != "end_turn" or status in ("applied", "advanced"), "incorrect legacy end")
        else:
            if status not in ("exact", "condition_false"):
                failed.add(plan)
            if released is not None and plan == released[0]:
                distance = offset - released[1]
                if distance > 2:
                    broken = True
                elif distance == 1:
                    require(same(action, dict(type="produce", city=5, item={"unit": "scout"})),
                            "wrong production after peace refusal")
                elif events[0]["seat"] == 0 and r["turn"] in (57, 58):
                    expected = (dict(type="buy_plot", city=5, pos=[18, 4], cost=25.) if r["turn"] == 57
                                else dict(type="buy", city=5, unit="builder", formation=0, currency="gold"))
                    require(released == (1, 3) and same(action, expected), "wrong post-queue purchase")
                else:
                    destination = [3, 10] if events[0]["seat"] else [4, 9]
                    require(kind == "move_to" and same(action["to"], destination) and
                            (not group or len(group) == 1 and group[0]["status"].startswith("expansion_")
                             and same(group[0]["action"]["to"], action["to"])), "wrong post-queue route")
            if repeated and offset > 1:
                broken = True
            require((not broken or status in ("advanced", "cancelled"))
                    and (status != "cancelled" or broken or reserve or
                         repeated or released is not None and plan == released[0])
                    and (status not in ("condition_false", "invalid_target") or mode == "V")
                    and (status != "reversal" or kind in ("move", "move_to")),
                    "invalid cancellation or conditional suffix")
            if after_repeat and (plan, offset) == (2, 0):
                first = r["ledger"][3]
                require(status == "prevented" and first["status"] == "refused"
                        and (first["plan"], first["offset"]) == (1, 3)
                        and same(action, first["action"]) and pos < len(menus) and action not in menus[pos]
                        and same(action, dict(type="propose_deal", player=1, give_gold=0.0,
                            request_gold=0.0, open_borders=False, friendship=False, peace=True, alliance=None)),
                        "masked repeat needs the actual refused bilateral offer")
                repeated = True
            elif repeated and offset == 1:
                require(kind in ("produce", "buy", "buy_plot", "move", "improve")
                        and (not group or len(group) == 1 and same(group[0]["action"], action)
                             and menus[begin].count(action) == 1), "wrong order after repeat")
                broken = True
            elif (plan, offset) == after_peace:
                require(mode == "V" and status == "refused" and not reserve
                        and same(action, dict(type="propose_deal", player=1-events[0]["seat"], give_gold=0.0,
                            request_gold=0.0, open_borders=False, friendship=False, peace=True, alliance=None)),
                        "continuation without the refused bilateral offer")
                released = after_peace
            elif status in ("unit_changed", "roster_changed") and mode == "V" and kind in (
                    "attack", "ranged", "city_strike"):
                reserve = True  # A surviving target can release a conditional backup.
            elif status not in ("exact", "condition_false"):
                broken = True
            counts["cancelled"] += status in ("advanced", "cancelled")
            counts["prevented"] += status == "prevented"
            counts["reversals"] += status == "reversal"
            counts["ambiguous"] += status in ("ambiguous_buy", "ambiguous_city")
            counts["skipped_conditions"] += status == "condition_false"
        _submission(d, group, legacy, born, bindings, counts, coverage)
        if status == "production_opened":
            _production_refresh(d, events, menus, pos, born, plans, settings)
        if status in ("unoffered", "mandatory"):
            require(pos < len(events) and action not in menus[pos], "declined an offered request")
            mandatory = not legacy and kind != "move_to" and any(a["type"] in CAPTURES for a in menus[pos])
            require((status == "mandatory") == mandatory, "incorrect mandatory decline")
        if status == "advanced":
            require(plan == plans and pos == len(events), "choice after advance")
            closed = True
        if kind == "end_turn" and status in ("exact", "applied"):
            require(plan == plans and pos == len(events), "choice after end")
            closed = True
        if plan > 1 and status in ("exact", "arrival"):
            recovered.add(plan)
        # Verified direct requests are credited before the automatic-change
        # check. Expanded arrivals are covered only by legacy replay.
        if status in (("applied", "arrival") if legacy else ("exact", "automatic_change")):
            coverage["covered"][kind] += 1

    require(repeated == after_repeat, "missing prevented repeat")
    require(released == after_peace, "missing refusal in continuation")
    require(pos == len(events) and same(r["movements"], movements), "unmatched attempts or movement history")
    counts.update(original_requests=requests[1], replan_requests=sum(requests.values())-requests[1],
                  replan_decisions=sum(steps.values())-steps[1], recovered=len(recovered),
                  unusable=0 if legacy else sum(not steps[p] for p in range(1, plans+1)))
    for name in ("original_requests", "replan_requests", "replan_decisions", "recovered", "unusable",
                 "expansions", "synthetic", "cancelled", "skipped_conditions", "prevented", "reversals",
                 "ambiguous", "arrivals", "partial", "forgotten_moves", "bindings"):
        require(r[name] == counts[name], f"incorrect {name} on turn {r['turn']}")
    if legacy:
        require(r["commits"] == 1 and not r["overflows"] and not r["unchanged"], "invalid legacy plan")
    else:
        _frames(r, requests, steps, failed, born, bindings, settings["extra"])


def _validate(row, decisions, reports, settings):
    mode, profile = settings["mode"], settings["profile"]
    extra, fresh = settings["extra"], settings["fresh_per_turn"]
    arm = row["ttm_detail"]
    require(row["schema"] == "av2.outcome/1" and profile in ("M", "F")
            and mode == row["executor"] == arm["id"] and mode in ("L", "R", "V")
            and uint(extra) and extra <= 2 and type(fresh) is bool and not (fresh and extra == 1)
            and (mode != "L" or not (extra or fresh))
            and uint(row["key"]["seat"]) and row["key"]["seat"] < 2
            and isinstance(decisions, list) and isinstance(reports, dict), "wrong executor or budget")
    if mode != "L":
        memory = "fresh" if fresh else "checkpoint"
        require(row["variant"] == f"{profile}-{mode}-{extra}-{memory}", "mislabeled executor treatment")
    coverage = dict(requested=Counter(), covered=Counter(), produce=Counter(), move_to_progress=0,
                    refusals=[], decisions=len(decisions), turns=len(reports), capture_fallbacks=0)
    counters, widths = Counter(), Counter()
    previous = start = 0
    for turn, r in reports.items():
        require(r.keys() == COUNTS | {"turn", "attempts", "movements", "ledger"}
                and uint(turn) and previous < turn <= arm["turns"] and same(r["turn"], turn)
                and all(uint(r[k]) and r[k] < 2**64 for k in COUNTS)
                and all(isinstance(r[k], list) for k in ("attempts", "movements", "ledger"))
                and r["attempts"], "missing or invalid turn report")
        previous = turn
        plans = r["plans"]
        require(1 <= plans == r["ai_clones"] <= 1+extra and r["commits"] + r["rollbacks"] == plans
                and r["commits"] + r["native_mismatches"] <= 1
                and (mode == "R" or not r["native_mismatches"])
                and (mode != "V" or not r["native_refreshes"])
                and r["replan_ns"] <= r["planning_ns"] <= r["wall_ns"]
                and (plans > 1 or not r["replan_ns"]), "invalid plan accounting")
        counters.update({k: r[k] for k in COUNTS})
        counters[f"turns_with_{plans}_plans"] += 1
        stop = start + len(r["attempts"])
        require(stop <= len(decisions), "missing choice events")
        menus, refused = [], []
        for order, attempt in enumerate(r["attempts"]):
            event = decisions[start+order]
            menu, ambiguous = _choice(row, event, attempt, turn, start+order, order, settings)
            menus.append(menu)
            widths[len(menu)] += 1
            if profile == "M":
                counters["labels_checked"] += 1
                counters["ambiguous_labels"] += ambiguous
            else:
                counters["unencoded_choices"] += 1
            if mode != "L" or settings["mask_refused"]:
                require(event["action"] not in refused, "retried refusal")
            if event["refused"]:
                refused.append(event["action"])
                coverage["refusals"].append([turn, event["action"]])
        _captures(decisions, start, stop, r, settings)
        _turn(r, decisions[start:stop], menus, settings, coverage)
        start = stop
    if decisions and profile == "M":
        # The trace flags the chosen label only. An unchosen alias is opaque.
        n = arm["counters"]["ambiguous_menus"]
        require(uint(n) and counters["ambiguous_labels"] <= n <= len(decisions), "ambiguous menu count")
        counters["ambiguous_menus"] = n
    require(start == len(decisions) and same(row["coverage"], coverage), "inconsistent teacher coverage")
    require(same(arm["replans"], counters["plans"]-len(reports)) and same(arm["counters"], counters)
            and same(arm["branching"], sorted(widths.items())), "inconsistent executor totals")


def validate(row, decisions, reports, settings) -> None:
    """Validate a single F/M OutcomeRow and its ordered transcript, or raise ValueError."""
    try:
        _validate(row, decisions, reports, settings)
    except (KeyError, TypeError, IndexError, AttributeError, OverflowError) as exc:
        raise ValueError(f"malformed turn receipt ({exc})") from exc
