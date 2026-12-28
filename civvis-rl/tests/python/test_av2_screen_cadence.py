"""Invented judge and Env events, with no map, game or recorded transcript."""
from copy import deepcopy

import pytest

from scripts.av2 import boundary, interventions, replay_receipts, screen_cadence, screen_receipts, turn_receipts


END = {"type": "end_turn"}
VARIANTS = interventions.contrast_plan()["variants"]


def _stamp(i):
    return dict(game=f"fnv1a64:{i:016x}", log=f"fnv1a64:{i:016x}", visible=f"{i:064x}")


def _event(key, arm, turn, seat, before, after, status, **changes):
    event = dict(schema="av2.event/1", key=key, arm=arm, turn=turn, seat=seat, decision=0,
                 plan=None, frame=None, parent=None, order_offset=0, full_rank=None, prefix_len=0,
                 source="boundary", origin="observed", action=None, index=None, refused=None,
                 error=None, units=[], captures=[], queues=[], resources=[], status=status,
                 end_cause=None, before=before, after=after)
    return deepcopy(dict(event, **changes))


def _replay(turn, seat, before, after, i, fallback):
    def full(stamp, length):
        return dict(stamp, log_len=length, notes="a"*64, without_notes="b"*64, fog_memory="c"*64)

    start, end = full(before, i), full(after, i+1)
    request = dict(requested=END, attempts=[dict(action=END, error=None)], movement=None, reason="exact")
    batch = dict(before=start, after=end, proposal=(start if fallback else end).copy(),
                 after_ai=(start if fallback else end).copy(), fallback=fallback,
                 history=dict(seat=seat, turn=turn, orders=int(not fallback), refused=[], produced=[]),
                 requests=[] if fallback else [request])
    return [dict(field="replay", before=None, after=batch)]


def _case(name, seat, cycles=(2, 3, 2), timing="cap", *, fallback=None, automatic=None, seats=None):
    """One successful order per observed seat. Each cycle lists its actual width."""
    settings = VARIANTS[name]
    mode = settings.get("mode", "U")
    limit = len(cycles)
    key = dict(study="screen1", seat=seat, free_cities="Basic", fog_honest=True, max_turns=limit)
    cause = "turn_cap" if timing == "cap" else "finished"
    clock = limit + int(timing != "during")
    n = sum(cycles)
    counts = dict.fromkeys(replay_receipts.OBSERVER, 0)
    counts.update(ai_turns=n, judge_batches=n, successful_orders=n, ai_fallbacks=int(fallback is not None))
    native_detail = dict(id="N", end_cause=cause, turns=limit, branching=[], caps=0, replans=0,
                         overflows=0, spend=[0, 0], alive=[True, True], growth=[0, 0], snapshots=[],
                         military_provenance="{}", victory_type="draw" if timing == "cap" else "domination",
                         counters=dict(counts, teacher_probe_uses_player_observation=1))
    played_detail = dict(native_detail, id=mode, counters={})
    native, played = [], []
    before = _stamp(0)
    decisions = teachers = 0
    pending = None

    def report(turn):
        selection = dict(plan=1, offset=0, prefix_len=2, index=0, synthetic=False, expansion=False)
        receipt = dict.fromkeys(turn_receipts.COUNTS, 0)
        receipt.update(turn=turn, plans=1, ai_clones=1, commits=1, original_requests=1, movements=[],
                       attempts=[dict(action=END, refused=False, selection=selection)],
                       ledger=[dict(plan=1, offset=0, action=END, status="applied" if mode == "L" else "exact")])
        played.append(_event(key, mode, turn, seat, before, before, "teacher_turn", decision=decisions,
                             plan=1, resources=[dict(field="executor", before=None, after=receipt)]))

    for turn, width in enumerate(cycles, 1):
        for issuer in (range(width) if seats is None else seats[turn-1]):
            i = len(native)
            after = dict(_stamp(i+1), log=boundary.log_after(before["log"], [[issuer, END]]))
            native.append(_event(key, "N", turn, issuer, before, after, "ai_batch", source="ai_log"))
            if issuer != seat:
                played.append(_event(key, mode, turn, issuer, before, after, "ai_batch",
                                     source="ai_log", decision=0 if mode == "U" else decisions))
            elif mode == "U":
                resources = _replay(turn, seat, before, after, i, turn == fallback)
                played.append(_event(key, mode, turn, seat, before, after, "replay_batch",
                                     source="proposal", resources=resources))
                teachers += 1
                decisions += int(turn != fallback)
            elif turn == automatic:
                played.append(_event(key, mode, turn, seat, before, after, "applied",
                                     source="automatic", decision=decisions, action=END, refused=False))
            else:
                if pending is not None:
                    report(pending)
                pending = turn
                offer = dict(field="offered_prefix", before=[END, {"type": "fortify", "unit": 5}], after=None)
                played.append(_event(key, mode, turn, seat, before, after, "applied",
                                     source="learner_attempt", decision=decisions, plan=1, parent=0,
                                     frame=0, action=END, index=0, full_rank=0, prefix_len=2, refused=False,
                                     resources=[offer]))
                teachers += 1
                decisions += 1
            before = after
    final = dict(before, game="fnv1a64:"+"f"*16) if timing == "cap" else before
    native.append(_event(key, "N", clock, seat, before, final, "terminal", end_cause=cause))
    played.append(_event(key, mode, clock, seat, before if mode == "U" else final, final, "terminal",
                         decision=0 if mode == "U" else decisions, end_cause=cause))
    if mode == "U":
        counters = played_detail["counters"] = dict(counts, teacher_uses_player_observation=1)
        if teachers:
            counters.update(replay_requested=decisions, replay_applied=decisions, replay_skips=0, replay_refusals=0)
    elif teachers:
        before = final
        report(pending)
        counters = played_detail["counters"] = dict.fromkeys(turn_receipts.COUNTS, 0)
        counters.update(plans=teachers, commits=teachers, ai_clones=teachers, original_requests=teachers,
                        turns_with_1_plans=teachers)
        if settings["profile"] == "M":
            counters.update(labels_checked=decisions, ambiguous_labels=0, ambiguous_menus=0)
        else:
            counters.update(unencoded_choices=decisions)
        played_detail["branching"] = [[2, decisions]]
    kinds = {"end_turn": decisions} if decisions else {}
    coverage = dict(requested=kinds, covered=kinds.copy(), decisions=decisions, turns=teachers, refusals=[],
                    produce={}, move_to_progress=0, capture_fallbacks=0)
    row = dict(schema="av2.outcome/1", variant=name, key=key, executor=mode, coverage=coverage,
               native=dict(turn=clock), ttm=dict(turn=clock), native_detail=native_detail, ttm_detail=played_detail)
    for stream in (native, played):
        for i, event in enumerate(stream):
            event["sequence"] = i
    return row, native, played


def _check(row, native, played):
    settings = VARIANTS[row["variant"]]
    if row["executor"] == "U":
        replay_receipts.validate_pair(row, settings, native + played)
        screen_receipts._batches(row, "ttm", played)
        screen_receipts._replay_logs(row, played)
    else:
        replay_receipts._trace(row, native, "N", "native", [])
        screen_receipts._menu(row, native + played, played, settings)
    screen_receipts._batches(row, "native", native)


@pytest.mark.parametrize("name", ["U", "U-site", "F-V-0-checkpoint", "M"])
@pytest.mark.parametrize("seat", [0, 1])
@pytest.mark.parametrize("cycles", [(2, 2, 2), (2, 3, 2), (2, 3, 3), (2, 3, 2, 3)])
def test_caps_follow_observed_activation_and_deactivation(name, seat, cycles):
    case = _case(name, seat, cycles)
    saved = deepcopy(case)
    _check(*case)
    assert case == saved


@pytest.mark.parametrize("name", ["U-site", "F", "M-R-0-checkpoint"])
@pytest.mark.parametrize("seat", [0, 1])
def test_each_arm_has_its_own_cadence(name, seat):
    row, native, played = _case(name, seat)
    other, control, trial = _case(name, seat, (2, 2, 2))
    _check(dict(row, native_detail=other["native_detail"]), control, played)
    _check(dict(other, native_detail=row["native_detail"]), native, trial)


def test_unrestricted_u_must_match_the_native_seats_even_when_counts_and_hashes_match():
    row, native, played = _case("U", 0)
    # Move the sole optional batch from turn 2 to turn 3, retaining all stamps.
    for event, issuer in zip(native[4:7], (0, 1, 2), strict=True):
        event.update(turn=3, seat=issuer)
    with pytest.raises(ValueError, match="unrestricted batch"):
        _check(row, native, played)


@pytest.mark.parametrize("name", ["U", "M"])
@pytest.mark.parametrize("seat", [0, 1])
@pytest.mark.parametrize("width,timing", [(1, "during"), (2, "during"), (2, "wrap"), (3, "during"), (3, "wrap")])
def test_finish_during_a_batch_or_on_wrap(name, seat, width, timing):
    _check(*_case(name, seat, (2, 3, width), timing))


@pytest.mark.parametrize("name", ["U-site", "F", "M"])
def test_terminal_on_the_opening_opponent_has_no_teacher_turn(name):
    row, native, played = _case(name, 1, (1,), "during")

    def check():
        if name == "U-site":
            replay_receipts.validate_pair(row, VARIANTS[name], native + played)
        else:
            turn_receipts.validate_path(row, native + played)

    check()
    assert row["coverage"]["turns"] == 0
    played[0]["after"]["visible"] = played[1]["before"]["visible"] = played[1]["after"]["visible"] = "f"*64
    with pytest.raises(ValueError, match="first opponent"):
        check()


@pytest.mark.parametrize("name", ["U-site", "F"])
@pytest.mark.parametrize("seat", [0, 1])
@pytest.mark.parametrize("arm", ["native", "played"])
@pytest.mark.parametrize("i,change", [
    (0, dict(seat=2)), (0, dict(seat=False)), (1, dict(seat=2)), (2, dict(turn=1)),
    (3, dict(seat=2)), (4, dict(seat=1)), (4, dict(seat=3)), (4, dict(turn=3)),
    (5, dict(seat=2, turn=2)), (5, dict(turn=2)), (5, dict(turn=4)),
])
def test_reject_early_duplicate_foreign_or_mistimed_seat(name, seat, arm, i, change):
    row, native, played = _case(name, seat)
    physical = [e for e in played if e["status"] != "teacher_turn"]
    (native if arm == "native" else physical)[i].update(change)
    with pytest.raises(ValueError, match="wrong seat or turn"):
        _check(row, native, played)


@pytest.mark.parametrize("name", ["U-site", "F"])
@pytest.mark.parametrize("seat", [0, 1])
@pytest.mark.parametrize("width,timing,clock", [(1, "during", 3), (1, "cap", 3), (2, "wrap", 4),
                                               (3, "cap", 2), (3, "cap", 4), (3, "during", 1)])
def test_reject_false_wrap_or_cap_even_with_matching_summary(name, seat, width, timing, clock):
    row, native, played = _case(name, seat, (2, width), "during" if width == 1 else timing)
    for side, stream in (("native", native), ("ttm", played)):
        # Isolate each arm's clock from the other arm's result.
        end = next(e for e in stream if e["status"] == "terminal")
        detail = row[side + "_detail"]
        original, cause = end["turn"], end["end_cause"]
        if timing == "cap":
            end["end_cause"] = detail["end_cause"] = "turn_cap"
        row[side]["turn"] = end["turn"] = clock
        with pytest.raises(ValueError, match="terminal outside"):
            if side == "native":
                replay_receipts._trace(row, native, "N", side, [])
            elif name == "U-site":
                replay_receipts._trace(row, played, "U", side, [])
            else:
                turn_receipts.validate_path(row, native + played)
        row[side]["turn"] = end["turn"] = original
        end["end_cause"] = detail["end_cause"] = cause


@pytest.mark.parametrize("seat", [0, 1])
def test_teacher_report_cannot_precede_an_optional_batch(seat):
    row, native, played = _case("M", seat)
    free = next(e for e in played if e["seat"] == 2)
    report = next(e for e in played if e["status"] == "teacher_turn" and e["turn"] == 2)
    played.remove(report)
    report.update(before=free["before"], after=free["before"])
    played.insert(played.index(free), report)
    for i, event in enumerate(played):
        event["sequence"] = i
    with pytest.raises(ValueError, match="detached teacher report"):
        turn_receipts.validate_path(row, native + played)


@pytest.mark.parametrize("seat", [0, 1])
def test_automatic_turn_intervenes_before_the_next_report_and_choice(seat):
    row, native, played = _case("M", seat, automatic=2)
    _check(row, native, played)
    assert [e["turn"] for e in played if e["status"] == "teacher_turn"] == [1, 3]
    auto = next(e for e in played if e["source"] == "automatic")
    auto["action"] = {"type": "fortify", "unit": 5}
    with pytest.raises(ValueError, match="wrong seat or turn"):
        turn_receipts.validate_path(row, native + played)


@pytest.mark.parametrize("name", ["U-site", "F"])
def test_last_teacher_order_without_end_can_finish_but_cannot_wrap(name):
    row, native, played = _case(name, 1, timing="during")
    end = next(e for e in played if e["status"] == "terminal")
    last = played[end["sequence"]-1]
    attack = dict(type="attack", unit=5, target=7)
    log = boundary.log_after(last["before"]["log"], [[1, attack]])
    last["after"]["log"] = end["before"]["log"] = end["after"]["log"] = log
    if name == "U-site":
        batch = last["resources"][0]["after"]
        req = batch["requests"][0]
        req["requested"] = req["attempts"][0]["action"] = attack
        for k in ("after", "proposal", "after_ai"):
            batch[k]["log"] = log
    else:
        last["action"] = last["resources"][0]["before"][0] = attack
        report = played[-1]
        report["before"]["log"] = report["after"]["log"] = log
        receipt = report["resources"][0]["after"]
        receipt["attempts"][0]["action"] = receipt["ledger"][0]["action"] = attack
    row["coverage"].update(requested=dict(end_turn=2, attack=1), covered=dict(end_turn=2, attack=1))
    _check(row, native, played)
    row["ttm"]["turn"] = end["turn"] = 4
    with pytest.raises(ValueError, match="terminal"):
        _check(row, native, played)


@pytest.mark.parametrize("seat", [0, 1])
def test_each_ai_batch_needs_log_progress_between_teacher_receipts(seat):
    row, native, played = _case("U-site", seat)
    last = [e["resources"][0]["after"] for e in played if e["status"] == "replay_batch"][-1]
    for k in ("before", "proposal", "after_ai", "after"):
        last[k]["log_len"] -= 1
    with pytest.raises(ValueError, match="missing intervening opponent"):
        replay_receipts.validate_pair(row, VARIANTS["U-site"], native + played)


@pytest.mark.parametrize("seat", [0, 1])
def test_full_trace_justifies_additional_judgments_and_possible_fallbacks(seat):
    row, native, played = _case("U-site", seat, fallback=2)
    counts = row["ttm_detail"]["counters"]
    _check(row, native, played)
    # One documented teacher fallback plus at most one per other batch.
    counts["ai_fallbacks"] = 1 + len(played) - 1 - row["coverage"]["turns"]
    _check(row, native, played)
    for field, value in (("ai_fallbacks", 0), ("ai_fallbacks", counts["ai_fallbacks"] + 1),
                         ("ai_turns", 6), ("judge_batches", 6), ("successful_orders", 6)):
        saved = counts[field]
        counts[field] = value
        with pytest.raises(ValueError):
            _check(row, native, played)
        counts[field] = saved


@pytest.mark.parametrize("seat", [0, 1])
def test_teacher_only_receipts_cannot_prove_an_extra_batch(seat):
    row, _, played = _case("U-site", seat)
    batches = [e["resources"][0]["after"] for e in played if e["status"] == "replay_batch"]
    with pytest.raises(ValueError):
        replay_receipts.validate(row, VARIANTS["U-site"], iter(batches))
    # An opaque opponent may have issued multiple orders in a single batch.
    row["ttm_detail"]["counters"].update(ai_turns=6, judge_batches=6)
    replay_receipts.validate(row, VARIANTS["U-site"], iter(batches))


def test_unclocked_pairs_and_teacher_only_receipts_reject_end_turn_alive():
    row, native, played = _case("U-site", 1, (2, 2, 2))
    batches = [e["resources"][0]["after"] for e in played if e["status"] == "replay_batch"]
    _check(row, native, played)
    replay_receipts.validate(row, VARIANTS["U-site"], batches)
    batches[1]["end_turn_alive"] = [True, True, False]
    with pytest.raises(ValueError):
        _check(row, native, played)
    with pytest.raises(ValueError):
        replay_receipts.validate(row, VARIANTS["U-site"], batches)


def test_unobserved_extra_batch_cannot_be_disguised_as_next_turns_opponent():
    row, native, played = _case("U-site", 1, (2, 3), "during")
    # The fifth batch is on turn 2. Without its event the same counts would
    # require the opening opponent on turn 3 and a different terminal clock.
    for item in [row, *native, *played]:
        item["key"]["max_turns"] = 10
    _check(row, native, played)
    batches = [e["resources"][0]["after"] for e in played if e["source"] == "proposal"]
    with pytest.raises(ValueError, match="terminal outside"):
        replay_receipts.validate(row, VARIANTS["U-site"], batches)


def _loyalty_turns(name, teacher, *, eliminated=1, restore=False, fallback=None):
    """Use actual cursors on both sides of each complete batch.

    Entry upkeep can eliminate the player just selected by EndTurn. Seat 2
    remains active after restoration when another Free City is still present.
    """
    both = (True, True, False)
    active = (True, True, True)
    only = (eliminated != 0, eliminated != 1, True)
    if eliminated == 1:
        path = [(1, 0, both), (1, 1, only), (1, 2, only),
                (2, 0, only), (2, 2, only), (3, 0, only)]
        if restore:
            path.extend([(3, 1, active), (3, 2, active), (4, 0, active)])
        else:
            path.extend([(3, 2, only), (4, 0, only)])
        dead_turn = 1
    else:
        path = [(1, 0, both), (1, 1, active), (1, 2, active),
                (2, 0, only), (2, 1, only), (2, 2, only),
                (3, 1, only), (3, 2, only), (4, 1, only)]
        dead_turn = 2
    automatic = dead_turn if teacher == eliminated else None
    return _clocked_case(name, teacher, path, automatic=automatic, fallback=fallback)


def _clocked_case(name, teacher, path, **options):
    seats = [[s for t, s, _ in path if t == turn] for turn in range(1, path[-1][0])]
    row, native, played = _case(name, teacher, cycles=tuple(map(len, seats)), seats=seats, **options)

    def state(point):
        turn, seat, alive = point
        return dict(turn=turn, seat=seat, alive=list(alive), finished=False)

    for stream, side in ((native, "native"), (played, "ttm")):
        changes = [e for e in stream if e["status"] not in ("teacher_turn", "terminal")]
        for event, previous, following in zip(changes, path[:-1], path[1:], strict=True):
            if event["status"] == "replay_batch":
                event["resources"][0]["after"]["end_turn_alive"] = list(previous[2])
            event["resources"].append(dict(field="seat_clock", before=state(previous), after=state(following)))
        row[side+"_detail"]["alive"] = [path[-1][2][i] for i in (teacher, 1-teacher)]
    return row, native, played


@pytest.mark.parametrize("name", ["F", "M-R-0-checkpoint", "F-V-0-checkpoint"])
@pytest.mark.parametrize("order", [
    {"type": "produce", "city": 7, "item": {"unit": "scout"}},
    {"type": "slot_policy", "policy": "discipline"},
    {"type": "unslot_policy", "policy": "discipline"},
    {"type": "fortify", "unit": 5},
])
def test_menu_order_cannot_wake_free_cities_between_decisions(name, order):
    alive = (True, True, False)
    row, _, played = _clocked_case(name, 0, [(1, 0, alive), (1, 1, alive), (2, 0, alive)])
    end = played[0]
    choice = deepcopy(end)
    choice.update(action=order, after=_stamp(97))
    end["before"] = choice["after"]
    stamp = choice["resources"][-1]
    stamp["after"] = deepcopy(stamp["before"])
    played.insert(0, choice)
    for i, event in enumerate(played):
        event["sequence"] = i
        event["decision"] += int(i > 0)

    def check():
        screen_cadence.check(row["key"], row["executor"], played, executor_report=True)

    check()
    # Keep both sides of the boundary consistent. Seat 1 remains the
    # immediate successor even with the invented third player.
    stamp["after"]["alive"][2] = end["resources"][-1]["before"]["alive"][2] = True
    with pytest.raises(ValueError, match="survival|eligibility"):
        check()


@pytest.mark.parametrize("name", ["U", "U-site", "M", "F-V-0-checkpoint", "M-R-0-checkpoint"])
@pytest.mark.parametrize("seat", [0, 1])
@pytest.mark.parametrize("lost", [0, 1])
def test_upkeep_eliminates_selected_seat_then_subsequent_wrap_skips_it(name, seat, lost):
    case = _loyalty_turns(name, seat, eliminated=lost)
    saved = deepcopy(case)
    _check(*case)
    assert case == saved


@pytest.mark.parametrize("fallback", [None, 1], ids=["explicit", "fallback"])
def test_replay_selects_the_next_major_before_its_own_upkeep(fallback):
    row, native, played = _loyalty_turns("U-site", 0, fallback=fallback)
    batch = played[0]["resources"][0]["after"]
    after = played[0]["resources"][-1]["after"]
    assert after["seat"] == 1 and after["alive"] == [True, False, True]
    _check(row, native, played)
    # Seat one was alive when selected. A lone close also cannot change
    # seat two's eligibility, even if the successor would still be one.
    for wrong in (after["alive"], [True, True, True], None):
        batch["end_turn_alive"] = wrong
        with pytest.raises(ValueError):
            _check(row, native, played)
    del batch["end_turn_alive"]
    with pytest.raises(ValueError):
        _check(row, native, played)


@pytest.mark.parametrize("fallback", [None, 3], ids=["explicit", "fallback"])
@pytest.mark.parametrize("reactivate", [False, True])
@pytest.mark.parametrize("expanded", [False, True], ids=["move", "expanded_steps"])
def test_move_takes_the_last_free_cities_settler_before_end_turn(fallback, reactivate, expanded):
    # Seat two can retain a settler after losing its last city to seat zero.
    # Entering the settler's hex eliminates it without a pending city choice.
    # A revolt on zero's incoming turn can wake Free Cities again.
    both, active = (True, True, False), (True, True, True)
    path = [(1, 0, both), (1, 1, both), (2, 0, active), (2, 1, active), (2, 2, active),
            (3, 0, active), (3, 1, active), (4, 0, active if reactivate else both)]
    name = "U-no-endpoints" if expanded else "U-site"
    row, native, played = _clocked_case(name, 1, path, fallback=fallback)
    step, end = played[-2:]
    batch = step["resources"][0]["after"]
    moves = [dict(type="move", unit=3, to=[2, 1])]
    request = dict(requested=moves[0], reason="exact", movement=None)
    counts = row["ttm_detail"]["counters"]
    if expanded:
        moves.insert(0, dict(type="move", unit=3, to=[1, 1]))
        request.update(requested=dict(type="move_to", unit=3, to=[2, 1]), reason="arrived",
                       movement={"from": [0, 1], "to": [2, 1], "moved": True, "advanced": True, "arrived": True})
        counts.update(expanded_requests=1, expanded_steps=2, expanded_arrivals=1)
        counts["expansion.arrived"] = 1
        row["coverage"]["move_to_progress"] = 1
    request["attempts"] = [dict(action=move, error=None) for move in moves]
    batch["requests"].insert(0, request)
    batch["history"]["orders"] += len(moves)
    batch["end_turn_alive"] = list(both)
    proposed = [r["requested"] for r in batch["requests"]]
    applied = moves if batch["fallback"] else moves + [END]
    for edge, actions in (("proposal", proposed), ("after_ai", applied), ("after", moves + [END])):
        log = boundary.log_after(step["before"]["log"], [[1, a] for a in actions])
        batch[edge].update(log=log, log_len=batch["before"]["log_len"] + len(actions))
    step["after"]["log"] = end["before"]["log"] = end["after"]["log"] = batch["after"]["log"]
    for field in ("requested", "covered"):
        row["coverage"][field][request["requested"]["type"]] = 1
    row["coverage"]["decisions"] += len(moves)
    counts["replay_requested"] += 1
    counts["replay_applied"] += len(moves)
    counts["successful_orders"] += len(moves)
    _check(row, native, played)

    # Neither the move nor a subsequent change during upkeep licenses a
    # wrap past a seat that was still eligible when EndTurn was submitted.
    for wrong in (list(active), [False, True, False]):
        batch["end_turn_alive"] = wrong
        with pytest.raises(ValueError):
            _check(row, native, played)


@pytest.mark.parametrize("name", ["U", "U-site", "M", "F-V-0-checkpoint", "M-R-0-checkpoint"])
def test_revived_teacher_returns_at_turn_three_after_missing_turn_two(name):
    row, native, played = _loyalty_turns(name, 1, restore=True)
    _check(row, native, played)
    if row["executor"] == "U":
        # The second receipt must be for the third world turn.
        batch = [e for e in played if e["status"] == "replay_batch"][-1]
        batch["resources"][0]["after"]["history"]["turn"] = 2
        with pytest.raises(ValueError):
            _check(row, native, played)


@pytest.mark.parametrize("name", ["U-site", "M", "F-V-0-checkpoint"])
@pytest.mark.parametrize("fault", ["wrong_seat", "missing", "extra", "type", "dead_move", "detached",
                                   "skip_live", "finished", "terminal", "wrong_end", "capital"])
def test_clocks_cannot_excuse_an_unsupported_skip(name, fault):
    row, native, played = _loyalty_turns(name, 0)
    _check(row, native, played)
    batches = [e for e in played if e["status"] not in ("teacher_turn", "terminal")]
    clocks = [e["resources"][-1] for e in batches]
    if fault == "wrong_seat":
        clocks[3]["after"]["seat"] = 1
    elif fault == "missing":
        batches[2]["resources"].pop()
    elif fault == "extra":
        batches[3]["resources"].append(deepcopy(clocks[3]))
    elif fault == "type":
        clocks[0]["before"]["seat"] = False
    elif fault == "dead_move":
        clocks[4]["after"]["turn"] = 2
        clocks[5]["before"]["turn"] = 2
        batches[5]["turn"] = 2
    elif fault == "detached":
        clocks[4]["before"]["alive"][1] = True
    elif fault == "skip_live":
        for event, c in zip(batches, clocks, strict=True):
            for edge in ("before", "after"):
                c[edge]["alive"][1] = True
            if event["status"] == "replay_batch":
                event["resources"][0]["after"]["end_turn_alive"][1] = True
        row["ttm_detail"]["alive"] = [True, True]
    elif fault == "finished":
        clocks[3]["after"]["finished"] = True
        clocks[4]["before"]["finished"] = True
    elif fault == "terminal":
        row["ttm_detail"]["alive"][1] = True
    elif fault == "wrong_end":
        clocks[-1]["after"]["finished"] = True
    else:
        clocks[3]["after"]["alive"][0] = 1
    with pytest.raises(ValueError):
        _check(row, native, played)
