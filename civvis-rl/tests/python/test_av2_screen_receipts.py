"""Invented Screen1 cases, using only the registered design and wire formats."""
from copy import deepcopy
from hashlib import sha256

import pytest

from scripts.av2 import boundary, causes, custody, execution, screen_cadence, screen_receipts, screen_shards, turn_receipts


FIXTURES = causes.ROOT / "tools/ttm/tests/fixtures"
DRAFT = causes.read(FIXTURES / "av2_screen1.json")
_, TEMPLATE = causes.read(FIXTURES / "av2_screen1_designs.json")
END = {"type": "end_turn"}
EMPTY = "fnv1a64:0000000000000000"


def _identity(name, seat, opp):
    # Use the pinned teacher-first Rust template. Manifest custody is external.
    treatment = deepcopy(DRAFT["variants"][name])
    profile, mode = treatment["profile"], treatment.get("mode", "U")
    seeds = list(range(760100, 760112))
    seed, rep = seeds[1], int(opp == "Random")
    salt = custody.random_salt("screen1", seed, seat, rep) if rep else 0
    key = dict(study="screen1", seed=seed, seat=seat, fog_honest=True, replicate=rep,
               opponent_seed_salt=salt, opp=opp, free_cities="Basic", max_turns=100 if rep else 250)
    design = deepcopy(TEMPLATE)
    cfg = design["config"]
    cfg.update(max_turns=key["max_turns"], seats=["Advanced" if mode == "U" else "Learner", opp, "Basic"])
    settings = dict(contrast_sha256=DRAFT["design_sha256"], intervention_diagnostics=1)
    if mode != "U":
        cfg.update(order_cap=treatment["cap"] or 2**32-1, k_max=treatment["k"] or 2**32-1)
        settings["teacher"] = {k: treatment[k] for k in ("extra", "fresh_per_turn", "mode")}
    settings["treatment"] = treatment
    design.update(variant=name, executor=mode, arms=["N", mode], profile=profile, settings=settings)
    if profile != "M":
        design.update(encoder="none", vocabulary=[])
    spec = dict(schema="av2.run/1", command="interventions", seeds=seeds,
                design=design, design_sha256=causes.digest(design))
    return causes.digest(spec), spec, key


def _event(key, arm, sequence, before, after, status, **fields):
    base = dict(schema="av2.event/1", key=key, arm=arm, sequence=sequence, turn=1, seat=key["seat"],
                decision=0, plan=None, frame=None, parent=None, order_offset=0, source="boundary",
                origin="observed", action=None, prefix_len=0, index=None, full_rank=None,
                refused=None, error=None, before=before, after=after, units=[], queues=[],
                resources=[], captures=[], status=status, end_cause=None)
    return deepcopy(dict(base, **fields))


def _replay(before, after, i):
    def state(stamp, length):
        return dict(stamp, log_len=length, notes="1"*64, without_notes="2"*64, fog_memory="3"*64)

    attempt = dict(action=END, error=None)
    request = dict(requested=END, attempts=[attempt], reason="exact", movement=None)
    batch = dict(before=state(before, i), after=state(after, i+1), after_ai=state(after, i+1),
                 proposal=state(after, i+1), requests=[request], fallback=False,
                 history=dict(turn=i//2+1, seat=i%2, orders=1, produced=[], refused=[]))
    return [dict(field="replay", before=None, after=batch)]


def _report(mode, turn):
    selection = dict(plan=1, offset=0, index=0, prefix_len=2, synthetic=False, expansion=False)
    receipt = dict.fromkeys(turn_receipts.COUNTS, 0)
    receipt.update(turn=turn, plans=1, ai_clones=1, commits=1, original_requests=1, movements=[],
                   attempts=[dict(action=END, refused=False, selection=selection)],
                   ledger=[dict(plan=1, offset=0, action=END, status="applied" if mode == "L" else "exact")])
    return [dict(field="executor", before=None, after=receipt)]


def _clock(t, seat, *, finished=False):
    return dict(turn=t, seat=seat, alive=[True, True, False], finished=finished)


def _add_clock(event, before, after):
    # The base replay submits only EndTurn. Upkeep may change the flags on exit.
    if event["status"] == "replay_batch":
        event["resources"][0]["after"]["end_turn_alive"] = before["alive"].copy()
    event["resources"].append(dict(field="seat_clock", before=before, after=after))


def _stay(event):
    here = _clock(event["turn"], event["seat"])
    return dict(field="seat_clock", before=here, after=deepcopy(here))


def _case(name="M", seat=0, opp="Random", *, capped=False, reset=False, wrap=False):
    run, spec, key = _identity(name, seat, opp)
    mode = spec["design"]["executor"]
    limit = key["max_turns"]
    n = 2*limit if capped else 1 if reset else 50 if wrap else 2
    played, cause = (limit, "turn_cap") if capped else (n//2 + 1, "finished")
    summary = dict(winner=None if capped else 0, turn=n//2+1, verdict=2 if capped else 3,
                   score=[2, 3], cities=[0, 0], power=[1., 1.])
    economy = dict(alive=[True, True], growth=[0, 0], spend=[0, 0])
    snapshots = [dict(horizon=h, at_risk=h <= played, terminal=h >= played,
                      score=[2, 3], cities=[0, 0], power=[1., 1.], **economy) for h in (25, 50, 100, 150, 250)]
    counts = dict(ai_turns=n, judge_batches=n, successful_orders=n, ai_fallbacks=0,
                  teacher_gold_milli=0, teacher_faith_milli=0, opponent_gold_milli=0, opponent_faith_milli=0)
    detail = dict(id="N", victory_type="draw" if capped else "domination", end_cause=cause, turns=played,
                  military_provenance='{"capital_changes":[],"original_capital_id":[null,null,null]}',
                  branching=[], overflows=0, caps=0, replans=0, cpu_ns=0, wall_ns=12, snapshots=snapshots,
                  counters=dict(counts, teacher_probe_uses_player_observation=1), **economy)
    trial = deepcopy(dict(detail, id=mode, counters={}))
    decisions = 0
    previous = dict(game="fnv1a64:"+"a"*16, log=EMPTY, visible="b"*64)
    native, treatment = [], []
    for i in range(n):
        turn, issuer = i//2+1, i%2
        after = dict(game=f"fnv1a64:{i+1:016x}", log=boundary.log_after(previous["log"], [[issuer, END]]),
                     visible=f"{i+1:064x}")
        native.append(_event(key, "N", i, previous, after, "ai_batch", source="ai_log", turn=turn, seat=issuer))
        if mode != "U" and issuer == seat and decisions:
            treatment.append(_event(key, mode, len(treatment), previous, previous, "teacher_turn",
                                    turn=turn-1, decision=decisions, plan=1, resources=_report(mode, turn-1)))
        if issuer != seat:
            treatment.append(_event(key, mode, len(treatment), previous, after, "ai_batch",
                                    source="ai_log", seat=issuer, turn=turn, decision=0 if mode == "U" else decisions))
        elif mode == "U":
            treatment.append(_event(key, mode, i, previous, after, "replay_batch", source="proposal",
                                    turn=turn, resources=_replay(previous, after, i)))
            decisions += 1
        else:
            offer = dict(field="offered_prefix", before=[END, dict(type="fortify", unit=3)], after=None)
            treatment.append(_event(key, mode, len(treatment), previous, after, "applied",
                                    source="learner_attempt", turn=turn, decision=decisions, action=END,
                                    plan=1, frame=0, parent=0, index=0, prefix_len=2, full_rank=0,
                                    refused=False, resources=[offer]))
            decisions += 1
        if key["study"] == "screen1":
            for event in (native[-1], treatment[-1]):
                _add_clock(event, _clock(turn, issuer),
                           _clock(turn+issuer, 1-issuer, finished=i == n-1 and not capped))
        previous = after
    final = dict(previous, game="fnv1a64:"+"f"*16) if capped else previous
    native.append(_event(key, "N", n, previous, final, "terminal", turn=summary["turn"], end_cause=cause))
    treatment.append(_event(key, mode, len(treatment), previous if mode == "U" else final, final,
                            "terminal", turn=summary["turn"], decision=0 if mode == "U" else decisions,
                            end_cause=cause))
    if mode == "U":
        trial["counters"] = dict(counts, teacher_uses_player_observation=1)
        if decisions:
            trial["counters"].update(replay_requested=decisions, replay_applied=decisions,
                                     replay_refusals=0, replay_skips=0)
    elif decisions:
        treatment.append(_event(key, mode, len(treatment), final, final, "teacher_turn", turn=decisions,
                                decision=decisions, plan=1, resources=_report(mode, decisions)))
        c = trial["counters"] = dict.fromkeys(turn_receipts.COUNTS, 0)
        c.update(plans=decisions, ai_clones=decisions, commits=decisions,
                 original_requests=decisions, turns_with_1_plans=decisions)
        if name.startswith("M"):
            c.update(labels_checked=decisions, ambiguous_labels=0, ambiguous_menus=0)
        else:
            c.update(unencoded_choices=decisions)
        trial["branching"] = [[2, decisions]]
    kinds = {"end_turn": decisions} if decisions else {}
    coverage = dict(requested=kinds, covered=kinds.copy(), produce={}, move_to_progress=0,
                    refusals=[], decisions=decisions, turns=decisions, capture_fallbacks=0)
    row = dict(schema="av2.outcome/1", key=key.copy(), variant=name, executor=mode, run_sha256=run,
               native=summary, native_detail=detail, ttm=deepcopy(summary), ttm_detail=trial, coverage=coverage)
    events = native + treatment
    screen_shards._check_outcome(key, row, run, spec["design"])
    screen_shards._check_events(key, row, events)
    return run, spec, key, row, events


@pytest.mark.parametrize("seat,opp", [(0, "Basic"), (1, "Random")])
def test_one_native_path_across_every_profile_and_executor(seat, opp):
    paths = set()
    for name in DRAFT["variants"]:
        case = _case(name, seat, opp)
        saved = deepcopy(case)
        result = screen_receipts.verify(*case)
        assert case == saved
        assert result["origin_sha256"] == causes.digest(case[-1][0]["before"])
        assert result["native_batches"] == 2 and result["events"] == len(case[-1])
        assert result["decisions"] == result["teacher_turns"] == result["requested"] == 1
        assert result["covered"] == 1 and result["refusals"] == result["replans"] == 0
        assert len(result["native_path_sha256"]) == 64
        paths.add(result["native_path_sha256"])
    assert len(paths) == 1


@pytest.mark.parametrize("name,seat", [("U", 0), ("U-without-P", 1), ("F", 0), ("M-R-0-checkpoint", 1)])
def test_finalizer_is_separate_from_the_last_observed_batch(name, seat):
    case = _case(name, seat, capped=True)
    result = screen_receipts.verify(*case)
    assert result["native_batches"] == 200 and result["decisions"] == 100
    case[-1][200]["after"]["log"] = EMPTY
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("name", ["F-V-2-fresh", "M", "U-site", "U"])
def test_terminal_reset_has_no_teacher_report(name):
    case = _case(name, 1, reset=True)
    result = screen_receipts.verify(*case)
    assert result["teacher_turns"] == result["decisions"] == result["replans"] == 0
    # Both opening opponents reached the exact same observed state. Only
    # one of them claims that state let the teacher play.
    _, _, _, row, events = _case(name, 1)
    row.update(native=case[-2]["native"], native_detail=case[-2]["native_detail"])
    with pytest.raises(ValueError):
        screen_receipts.verify(*case[:3], row, case[-1][:2] + events[3:])


def test_unrestricted_clock_must_match_even_when_both_transitions_are_possible():
    case = _case("U", 1)
    screen_receipts.verify(*case)
    # Incoming upkeep can wake Free Cities. The native arm must agree.
    step = case[-1][-2]
    step["resources"][-1]["after"]["alive"][2] = True
    with pytest.raises(ValueError, match="unrestricted"):
        screen_receipts.verify(*case)


def test_unrestricted_notes_may_differ_after_the_teacher_but_gameplay_must_match():
    case = _case("U", 1)
    expected = screen_receipts.verify(*case)
    step, end = case[-1][-2:]
    b = step["resources"][0]["after"]
    for state in (step["after"], end["before"], end["after"], b["after_ai"], b["after"]):
        state["visible"] = "c"*64
    assert screen_receipts.verify(*case) == expected
    for state in (step["after"], end["before"], end["after"], b["after_ai"], b["after"]):
        state["game"] = "fnv1a64:"+"c"*16
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


def test_executor_ai_deltas_and_automatic_orders_do_not_count_as_teacher_choices():
    case = _case("M", 1)
    events = case[-1]
    opening, step, end, report = events[3:]
    opening["resources"].insert(0, dict(field="gold_faith_0", before=[0., 0.], after=[5., 0.]))
    # Automatic government order precedes the only indexed choice.
    order = dict(type="government", government="oligarchy")
    after = dict(step["before"], log=boundary.log_after(step["before"]["log"], [[1, order]]))
    auto = _event(case[2], "L", 1, step["before"], after, "applied", action=order,
                  source="automatic", refused=False)
    auto["resources"].append(_stay(auto))
    step["before"] = after
    log = boundary.log_after(after["log"], [[1, END]])
    step["after"]["log"] = end["before"]["log"] = end["after"]["log"] = log
    report["before"]["log"] = report["after"]["log"] = log
    for event in (step, end, report):
        event["sequence"] += 1
    events.insert(4, auto)
    assert screen_receipts.verify(*case)["decisions"] == 1
    auto["action"]["government"] = "autocracy"
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("fault", ["ai", "attempt", "caps", "singleton"])
def test_unearned_executor_counts_and_foreign_attachments(fault):
    case = _case("M", 1)
    row, events = case[-2:]
    if fault == "caps":
        row["ttm_detail"]["caps"] = 1
    elif fault == "singleton":
        step = events[4]
        step["resources"][0]["before"] = [END]
        step["prefix_len"] = 1
        events[-1]["resources"][0]["after"]["attempts"][0]["selection"]["prefix_len"] = 1
        row["ttm_detail"]["branching"] = [[1, 1]]
    else:
        events[3 if fault == "ai" else 4]["resources"].append(dict(field="replay", before=None, after={}))
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


def test_replay_log_uses_original_serde_action_and_item_order_inside_a_sorted_value():
    case = _case("U-site", 1)
    row, events = case[-2:]
    step, end = events[-2:]
    batch = step["resources"][0]["after"]
    order = dict(type="produce", city=7, item=dict(unit="archer", formation=1))
    sorted_order = causes.decode(causes.compact(order, sort=True))
    assert list(order) != list(sorted_order) and list(order["item"]) != list(sorted_order["item"])
    batch["requests"].insert(0, dict(requested=sorted_order, movement=None, reason="exact",
                                     attempts=[dict(action=sorted_order, error=None)]))
    batch["history"].update(orders=2, produced=[7])
    log = boundary.log_after(step["before"]["log"], [[1, order], [1, END]])
    for edge in ("after", "after_ai", "proposal"):
        batch[edge].update(log_len=3, log=log)
    step["after"]["log"] = end["before"]["log"] = end["after"]["log"] = log
    row["coverage"].update(requested=dict(produce=1, end_turn=1), covered=dict(produce=1, end_turn=1),
                           produce={"formation:archer:1": 1}, decisions=2)
    row["ttm_detail"]["counters"].update(successful_orders=3, replay_applied=2, replay_requested=2)
    assert screen_receipts.verify(*case)["requested"] == 2
    sorted_order["city"] = 8
    batch["history"]["produced"] = [8]
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


def test_replay_fallback_is_outside_the_proposal_and_counts_as_a_success():
    case = _case("U-without-Q", 1)
    row, events = case[-2:]
    step, end = events[-2:]
    b = step["resources"][0]["after"]
    order = dict(type="produce", city=7, item=dict(unit="scout"))
    b["requests"] = [dict(requested=order, reason="family", attempts=[], movement=None)]
    b["history"]["orders"] = 0
    b["proposal"]["log"] = boundary.log_after(b["before"]["log"], [[1, order]])
    b["after_ai"] = b["before"].copy()
    b["fallback"] = True
    row["coverage"].update(requested=dict(produce=1), covered={}, produce={"unit:scout": 1}, decisions=0)
    counts = row["ttm_detail"]["counters"]
    counts.update(ai_fallbacks=1, replay_applied=0, replay_skips=1)
    counts["skip.family"] = 1
    assert screen_receipts.verify(*case)["decisions"] == 0
    counts["successful_orders"] += 1
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)
    counts["successful_orders"] -= 1
    b["after"]["log"] = step["after"]["log"] = end["before"]["log"] = end["after"]["log"] = EMPTY
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("value", [
    pytest.param(..., id="missing"), None, True, "110", (True, True, False), [True, True],
    [True, True, False, False], [1, True, False], [True, True, 0], [True, True, None],
])
def test_clocked_replay_end_requires_three_absolute_booleans(value):
    case = _case("U-site", 1)
    batch = case[-1][-2]["resources"][0]["after"]
    if value is ...:
        del batch["end_turn_alive"]
    else:
        batch["end_turn_alive"] = value
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


def test_clocked_replay_rejects_extra_batch_fields():
    case = _case("U", 0)
    batch = case[-1][3]["resources"][0]["after"]
    batch["extra"] = batch["end_turn_alive"].copy()
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


def test_clocked_replay_terminal_without_end_requires_an_explicit_null():
    case = _case("U-site", 1)
    row, events = case[-2:]
    step, end = events[-2:]
    batch = step["resources"][0]["after"]
    attack = dict(type="attack", unit=3, target=[2, 1])
    request = batch["requests"][0]
    request["requested"] = request["attempts"][0]["action"] = attack
    log = boundary.log_after(step["before"]["log"], [[1, attack]])
    for edge in ("after", "after_ai", "proposal"):
        batch[edge]["log"] = log
    step["after"]["log"] = end["before"]["log"] = end["after"]["log"] = log
    step["resources"][-1]["after"] = _clock(1, 1, finished=True)
    row["ttm_detail"]["turns"] = row["ttm"]["turn"] = end["turn"] = 1
    row["coverage"].update(requested=dict(attack=1), covered=dict(attack=1))
    batch["end_turn_alive"] = None
    screen_receipts.verify(*case)
    # This batch has neither a liberation nor incoming upkeep. A lethal
    # attack can remove a player, but it cannot revive a dormant one.
    step["resources"][-1]["after"]["alive"][2] = True
    with pytest.raises(ValueError, match="survival|eligibility"):
        screen_receipts.verify(*case)
    step["resources"][-1]["after"]["alive"][2] = False
    batch["end_turn_alive"] = [True, True, False]
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)
    del batch["end_turn_alive"]
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("fault", ["turn", "victory", "verdict", "cost", "report", "terminal"])
def test_matching_clocks_and_labels_alone_cannot_validate_a_terminal(fault):
    case = _case("F")
    row, events = case[-2:]
    if fault == "turn":
        row["native"]["turn"] = row["native_detail"]["turns"] = events[2]["turn"] = 4
    elif fault == "victory":
        row["ttm_detail"]["victory_type"] = "draw"
    elif fault == "verdict":
        row["native"]["verdict"] = 5
        row["native"]["winner"] = None
    elif fault == "cost":
        row["ttm_detail"]["caps"] = 1
    else:
        event = events[-1 if fault == "report" else -2]
        event["units"].append(dict(field="3", before=None, after={}))
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("name", ["U", "U-site", "M", "F-V-2-checkpoint"])
@pytest.mark.parametrize("field", ["game", "log", "visible"])
def test_both_the_reset_and_the_whole_opening_opponent_batch_must_match(name, field):
    for edge in ("before", "after"):
        case = _case(name, 1)
        opening, teacher = case[-1][3:5]
        other = "c"*64 if field == "visible" else "fnv1a64:" + "c"*16
        opening[edge][field] = other
        if edge == "after":
            teacher["before"][field] = other
            if name.startswith("U"):
                teacher["resources"][0]["after"]["before"][field] = other
        with pytest.raises(ValueError):
            screen_receipts.verify(*case)


@pytest.mark.parametrize("fault", ["run", "row", "use", "bad_salt", "seed", "executor", "settings",
                                   "contrast", "teacher", "profile", "alias", "unknown", "diagnostics",
                                   "k_max", "order_cap", "opponents_fog_honest", "opponent_seed_salt"])
def test_bind_to_registered_treatment_and_exact_key_even_after_rehashing(fault):
    run, spec, key, row, events = _case()
    design = spec["design"]
    settings = design["settings"]
    if fault == "row":
        row["variant"] = "F"
    elif fault == "use":
        key["seat"] = False
    elif fault == "bad_salt":
        for k in [key, row["key"], *(e["key"] for e in events)]:
            k["opponent_seed_salt"] = 0
    elif fault == "seed":
        spec["seeds"].remove(key["seed"])
    elif fault == "executor":
        design["executor"] = "V"
    elif fault == "settings":
        settings["treatment"] = DRAFT["variants"]["M-k-1024"]
    elif fault == "contrast":
        settings["contrast_sha256"] = "0"*64
    elif fault == "teacher":
        settings["teacher"]["extra"] = 1
    elif fault == "profile":
        design["profile"] = "F"
    elif fault == "alias":
        settings["treatment"]["automation"] = 1
    elif fault == "unknown":
        design["variant"] = row["variant"] = "M-unknown"
    elif fault == "diagnostics":
        settings["intervention_diagnostics"] = True
    elif fault in design["config"]:
        design["config"][fault] = 1
    spec["design_sha256"] = causes.digest(design)
    run = row["run_sha256"] = "f"*64 if fault == "run" else causes.digest(spec)
    with pytest.raises(ValueError):
        screen_receipts.verify(run, spec, key, row, events)


@pytest.mark.parametrize("fault", ["order", "origin", "source", "status", "attachment", "plan", "seat",
                                   "turn", "link", "no_log", "reset_log", "format", "finished", "cause",
                                   "probe", "batches", "fallbacks", "orders", "gold", "caps", "branching"])
def test_reject_corrupt_native_evidence_even_for_menu_comparisons(fault):
    case = _case("F")
    row, events = case[-2:]
    detail = row["native_detail"]
    if fault == "order":
        events[1], events[3] = events[3], events[1]
    elif fault in {"origin", "source", "status", "plan", "seat", "turn"}:
        events[0][fault] = dict(origin="reconstructed", source="proposal", status="other",
                                plan=0, seat=1, turn=2)[fault]
    elif fault == "attachment":
        events[0]["resources"] = [dict(field="replay", before=None, after={})]
    elif fault == "link":
        events[1]["before"]["visible"] = "d"*64
    elif fault == "no_log":
        events[0]["after"]["log"] = events[1]["before"]["log"] = EMPTY
    elif fault == "reset_log":
        events[0]["before"]["log"] = events[3]["before"]["log"] = "fnv1a64:"+"f"*16
    elif fault == "format":
        events[0]["after"]["game"] = events[1]["before"]["game"] = "bad"
    elif fault == "finished":
        events[2]["after"]["game"] = EMPTY
    elif fault == "cause":
        events[2]["end_cause"] = detail["end_cause"] = "turn_cap"
    elif fault in ("caps", "branching"):
        detail[fault] = 1 if fault == "caps" else [[1, 1]]
    else:
        counter, value = dict(probe=("teacher_probe_uses_player_observation", 0), batches=("judge_batches", 1),
                              fallbacks=("ai_fallbacks", 3), orders=("successful_orders", 1),
                              gold=("teacher_gold_milli", 1))[fault]
        detail["counters"][counter] = value
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


def test_native_commitment_covers_the_ordered_path_and_outcome_except_clocks():
    case = _case()
    row, events = case[-2:]
    result = screen_receipts.verify(*case)
    detail = row["native_detail"]
    stable = {k: v for k, v in detail.items() if k not in ("cpu_ns", "wall_ns")}
    wire = causes.compact([row["native"], stable, events[:3]], sort=True)
    assert result["native_path_sha256"] == sha256(wire).hexdigest()
    detail.update(cpu_ns=15, wall_ns=100)
    assert screen_receipts.verify(*case) == result
    events[0]["after"]["visible"] = events[1]["before"]["visible"] = "c"*64
    assert screen_receipts.verify(*case)["native_path_sha256"] != result["native_path_sha256"]


@pytest.mark.parametrize("name", ["U", "U-site", "M", "F-R-0-fresh"])
@pytest.mark.parametrize("fault", ["source", "receipt", "coverage", "origin", "wrong_log", "terminal"])
def test_reject_detached_attempts_reports_and_costs(name, fault):
    case = _case(name, 1)
    row, events = case[-2:]
    step, terminal = events[4:6]
    if fault == "source":
        step["source"] = "automatic"
    elif fault == "receipt":
        if name.startswith("U"):
            step["resources"][0]["after"]["history"]["orders"] = 2
        else:
            events[-1]["resources"][0]["after"]["attempts"][0]["selection"]["offset"] = 1
    elif fault == "coverage":
        row["coverage"]["turns"] = 0
    elif fault == "origin":
        step["origin"] = "reconstructed"
    elif fault == "wrong_log":
        # Preserve neighbouring edges and the turn receipt.
        for event in events[4:]:
            for edge in (["after"] if event is step else ["before", "after"]):
                event[edge]["log"] = "fnv1a64:"+"f"*16
        if name.startswith("U"):
            batch = step["resources"][0]["after"]
            for edge in ("after", "after_ai", "proposal"):
                batch[edge]["log"] = step["after"]["log"]
    else:
        terminal["turn"] += 1
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


def test_unrestricted_opening_termination_reduces_without_teacher_counters():
    case = _case("U", 1, reset=True)
    screen_receipts.verify(*case)
    row = case[-2]
    assert execution.unrestricted([row]) == dict(cases=1, orders=0, matched=1, discrepancies=[])
    row["ttm_detail"]["counters"]["replay_applied"] = 0
    with pytest.raises(ValueError):
        execution.unrestricted([row])


@pytest.mark.parametrize("name", ["U", "M", "F-V-2-fresh"])
def test_finish_on_the_wrap_carries_the_previous_horizon(name):
    case = _case(name, wrap=True)
    row = case[-2]
    for side in ("native", "ttm"):
        assert row[side]["turn"] == 26
        row[side + "_detail"]["snapshots"][0]["terminal"] = True
    screen_shards._check_outcome(case[2], row, case[0], case[1]["design"])
    screen_receipts.verify(*case)
    row["ttm_detail"]["snapshots"][0]["terminal"] = False
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("side", ["native", "ttm"])
@pytest.mark.parametrize("name", ["U-site", "M", "F-V-2-fresh"])
def test_no_military_credit_without_military_transfer(side, name):
    case = _case(name, 0)
    case[-2][side]["verdict"] = 0
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("seat", [0, 1])
def test_end_turn_cannot_explain_purchase_spending(seat):
    case = _case("M", seat)
    detail = case[-2]["ttm_detail"]
    for state in [detail, *detail["snapshots"]]:
        state["spend"] = [80000, 0]
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("military,verdict", [(True, 0), (False, 4)])
def test_incoming_capital_requires_the_right_transfer_history(military, verdict):
    summary = dict(winner=0, verdict=verdict)
    change = {"city": 6, "from": 1, "to": 0, "military": military}
    facts = dict(original_capital_id=[5, 6, None], capital_changes=[change])
    assert causes.validate_capital_verdict(summary, causes.compact(facts).decode(), 0) == facts
    for bad in (dict(change, military=not military), dict(change, city=5), dict(change, to=1)):
        with pytest.raises(ValueError):
            causes.validate_capital_verdict(summary, causes.compact(dict(facts, capital_changes=[bad])).decode(), 0)
    for ids in ([5, 5, None], [5, None, None], [2**32, 6, None]):
        with pytest.raises(ValueError):
            causes.validate_capital_verdict(summary, causes.compact(dict(facts, original_capital_id=ids)).decode(), 0)


def test_changing_both_verdict_and_history_without_a_capture_is_detected():
    case = _case("M")
    row = case[-2]
    row["ttm"]["verdict"] = 0
    row["ttm_detail"]["military_provenance"] = causes.compact(dict(
        original_capital_id=[5, 6, None],
        capital_changes=[{"city": 6, "from": 1, "to": 0, "military": True}])).decode()
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


def _charge(turn, kind, before, after, *, seat=1, status="applied"):
    return dict(turn=turn, seat=seat, status=status, refused=status == "refused", action=dict(type=kind),
                resources=[dict(field=f"gold_faith_{seat}", before=before, after=after)])


@pytest.mark.parametrize("kind", ["buy", "buy_plot", "buy_district", "buy_building"])
def test_debits_include_only_teacher_purchases_at_their_actual_horizon(kind):
    # The two fractional debits are exact binary halves in thousandths.
    played = [_charge(3, "upgrade", [100, 10], [90, 10]),
              _charge(25, kind, [90, 10], [89.9375, 10]),
              _charge(25, None, [89.9375, 10], [100, 20], status="ai_batch"),
              _charge(26, "buy", [100, 20], [102, 19.9375])]
    detail = dict(spend=[126, 1000], snapshots=[
        dict(horizon=25, spend=[63, 0]), dict(horizon=50, spend=[126, 1000])])
    screen_receipts._menu_spend(played, 1, detail)
    detail["snapshots"][0]["spend"][0] = 126
    with pytest.raises(ValueError):
        screen_receipts._menu_spend(played, 1, detail)


@pytest.mark.parametrize("bad", [[True, 10], [1], [float("inf"), 10], [None, 10], [100, 10]])
def test_bad_balance_records_cannot_be_ignored(bad):
    with pytest.raises(ValueError):
        screen_receipts._menu_spend([_charge(1, "end_turn", bad, [100, 10])], 1, dict(spend=[0, 0], snapshots=[]))


def test_refused_or_disconnected_debits_do_not_count():
    purchase = _charge(1, "buy", [100, 10], [50, 10])
    detail = dict(spend=[50000, 0], snapshots=[])
    with pytest.raises(ValueError):
        screen_receipts._menu_spend([dict(purchase, refused=True, status="refused")], 1, detail)
    with pytest.raises(ValueError):
        screen_receipts._menu_spend([_charge(1, "upgrade", [150, 10], [120, 10]), purchase], 1, detail)


def test_judge_observes_military_recapture_after_a_peaceful_revolt():
    facts = dict(original_capital_id=[5, 6, None], capital_changes=[
        {"city": 6, "from": 1, "to": 2, "military": False},
        {"city": 6, "from": 2, "to": 0, "military": True}])
    revolt = dict(status="ai_batch", seat=1, refused=None, action=None,
                  captures=[dict(field="6", before=[1, None], after=[2, None])])
    attack = dict(status="applied", seat=0, refused=False, action=dict(type="attack"),
                  captures=[dict(field="6", before=[2, None], after=[0, 2])])
    keep = dict(attack, action=dict(type="keep_city", city=6),
                captures=[dict(field="6", before=[0, 2], after=[0, None])])
    screen_receipts._menu_capitals([revolt, attack, keep], facts)
    for changed in (dict(attack, refused=True), dict(attack, seat=1), dict(attack, action=END),
                    dict(attack, captures=[dict(field="6", before=[1, None], after=[0, 2])])):
        with pytest.raises(ValueError):
            screen_receipts._menu_capitals([revolt, changed, keep], facts)


@pytest.mark.parametrize("name", ["F", "F-automation-true", "M-auto_single-false"])
def test_only_a_dead_seat_can_end_automatically_with_singletons_disabled(name):
    _, spec, _, row, events = _case(name, 1)
    settings = spec["design"]["settings"]["treatment"]
    events.pop()
    attempt, terminal = events[-2:]
    attempt.update(source="automatic", index=None, prefix_len=0, full_rank=None,
                   plan=None, frame=None, parent=None, resources=attempt["resources"][-1:])
    terminal["decision"] = 0
    row["coverage"].update(decisions=0, turns=0, covered={}, requested={})
    row["ttm_detail"].update(branching=[], counters={})
    with pytest.raises(ValueError, match="automatic"):
        turn_receipts.validate_path(row, events, settings)
    row["ttm_detail"]["alive"] = [False, True]
    with pytest.raises(ValueError, match="survival"):
        turn_receipts.validate_path(row, events, settings)
    # A recorded elimination during the opening must agree in both arms.
    for i in (0, 3):
        end = events[i]["resources"][-1]["after"]
        end["alive"][1] = False
        for edge in ("before", "after"):
            events[i+1]["resources"][-1][edge]["alive"][1] = False
    row["native_detail"]["alive"] = [False, True]
    for side in ("native_detail", "ttm_detail"):
        for snap in row[side]["snapshots"]:
            snap["alive"] = [False, True]
    turn_receipts.validate_path(row, events, settings)


@pytest.mark.parametrize("name", ["M", "F-automation-true", "M-auto_single-false"])
def test_turn_entry_autopilot_is_an_ordered_subsequence_even_on_refusal(name):
    _, spec, key, row, events = _case(name, 1)
    settings = spec["design"]["settings"]["treatment"]
    before = events[4]["before"]
    orders = [dict(type="government", government="oligarchy"),
              dict(type="slot_policy", policy="agoge"), dict(type="slot_policy", policy="discipline")]
    auto = [_event(key, "L", i+1, before, before, "refused", source="automatic",
                   action=order, refused=True, error="preview mismatch") for i, order in enumerate(orders)]
    for event in events[4:]:
        event["sequence"] += len(auto)
    for event in auto:
        event["resources"].append(_stay(event))
    events[4:4] = auto
    turn_receipts.validate_path(row, events, settings)
    for invalid in (orders[0], orders[2], dict(type="slot_policy", policy="survey")):
        auto[1]["action"] = invalid
        with pytest.raises(ValueError, match="automatic"):
            turn_receipts.validate_path(row, events, settings)
    auto[1]["action"] = orders[1]
    with pytest.raises(ValueError, match="automatic"):
        turn_receipts.validate_path(row, events, dict(settings, automation=False))


@pytest.mark.parametrize("name", ["M", "F-V-1-checkpoint", "U", "U-site"])
def test_screen_verification_requires_both_observed_clocks(name):
    pair = _case(name, 1)
    screen_receipts.verify(*pair)
    events = pair[-1]
    for e in events:
        if e["status"] == "replay_batch":
            del e["resources"][0]["after"]["end_turn_alive"]
        e["resources"] = [r for r in e["resources"] if r["field"] != "seat_clock"]
    with pytest.raises(ValueError, match="clock"):
        screen_receipts.verify(*pair)
    row = pair[-2]
    control = dict(key=row["key"], native=row["native"], native_detail=row["native_detail"], events=events[:3])
    with pytest.raises(ValueError, match="clock"):
        screen_receipts.native_control(control)


def test_living_snapshot_agrees_with_screen_clock_at_wrap():
    pair = _case("U", 1, capped=True)
    screen_receipts.verify(*pair)
    row = pair[-2]
    for side in ("native_detail", "ttm_detail"):
        row[side]["snapshots"][0]["alive"] = [True, False]
    with pytest.raises(ValueError, match="survival"):
        screen_receipts.verify(*pair)


@pytest.mark.parametrize("name", ["U-site", "M", "F-V-0-checkpoint"])
def test_free_cities_may_sleep_then_reactivate_within_one_opponent_batch(name):
    case = _case(name, 0)
    # Seat one can keep the last Free City before closing. On wrap,
    # incoming seat zero's loyalty revolt wakes Free Cities again.
    for arm in ("N", case[-2]["executor"]):
        first, second = [e["resources"][-1] for e in case[-1] if e["arm"] == arm
                         and e["status"] not in ("teacher_turn", "terminal")]
        first["after"]["alive"][2] = second["before"]["alive"][2] = second["after"]["alive"][2] = True
    screen_receipts.verify(*case)


@pytest.mark.parametrize("name", ["U-site", "M", "F-V-0-checkpoint"])
def test_end_turn_must_advance_even_when_the_game_finishes(name):
    case = _case(name, 1)
    row, events = case[-2:]
    step, end = events[4:6]
    assert step["seat"] == 1 and end["status"] == "terminal"
    step["resources"][-1]["after"] = _clock(1, 1, finished=True)
    row["ttm_detail"]["turns"] = row["ttm"]["turn"] = end["turn"] = 1
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("name", ["U-site", "M", "F-V-0-checkpoint"])
def test_lone_end_turn_cannot_skip_a_live_free_city_on_wrap(name):
    case = _case(name, 1, capped=True)
    first, last = [e["resources"][-1] for e in case[-1] if e["arm"] != "N"
                   and e["status"] not in ("teacher_turn", "terminal")][-2:]
    first["after"]["alive"][2] = last["before"]["alive"][2] = True
    if name == "U-site":
        case[-1][-2]["resources"][0]["after"]["end_turn_alive"][2] = True
    with pytest.raises(ValueError):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("fallback", [False, True], ids=["explicit", "fallback"])
@pytest.mark.parametrize("order", [
    {"type": "attack", "unit": 3, "target": [2, 1]},
    {"type": "fortify", "unit": 3},
    {"type": "slot_policy", "policy": "discipline"},
    {"type": "unslot_policy", "policy": "discipline"},
    {"type": "government", "government": "chiefdom"},
    {"type": "buy", "city": 7, "unit": "warrior", "formation": 0, "currency": "gold"},
    {"type": "research", "tech": "writing"},
    {"type": "produce", "city": 7, "item": {"unit": "scout"}},
])
def test_replay_needs_a_possible_loss_to_skip_then_reactivate_free_cities(order, fallback):
    case = _case("U-site", 1)
    row, events = case[-2:]
    for first, last in ((events[0], events[1]), (events[3], events[4])):
        first["resources"][-1]["after"]["alive"][2] = last["resources"][-1]["before"]["alive"][2] = True
        last["resources"][-1]["after"]["alive"][2] = True
    step, end = events[-2:]
    batch = step["resources"][0]["after"]
    # Recompute the complete replay suffix. Both cases have more than one
    # successful order and identical survival flags on both boundaries.
    capture = order["type"] == "attack"
    prefix = [order, dict(type="keep_city", city=9)] if capture else [order]
    if order["type"] == "produce":
        batch["history"]["produced"] = [7]
        row["coverage"]["produce"] = {"unit:scout": 1}
    closed = prefix + [END]
    orders = prefix if fallback else closed
    batch["requests"] = [dict(requested=a, attempts=[dict(action=a, error=None)],
                              reason="exact", movement=None) for a in orders]
    batch["fallback"] = fallback
    batch["history"]["orders"] = len(orders)
    for edge, actions in (("after_ai", orders), ("proposal", orders), ("after", closed)):
        log = boundary.log_after(step["before"]["log"], [[1, a] for a in actions])
        batch[edge].update(log_len=1 + len(actions), log=log)
    log = batch["after"]["log"]
    step["after"]["log"] = end["before"]["log"] = end["after"]["log"] = log
    kinds = {a["type"]: 1 for a in orders}
    row["coverage"].update(requested=kinds, covered=kinds.copy(), decisions=len(orders))
    row["ttm_detail"]["counters"].update(successful_orders=1 + len(closed), ai_fallbacks=int(fallback),
                                         replay_applied=len(orders), replay_requested=len(orders))
    batch["end_turn_alive"] = [True, True, False]
    if capture:
        screen_receipts.verify(*case)
    else:
        # These orders cannot put Free Cities to sleep before the close.
        with pytest.raises(ValueError):
            screen_receipts.verify(*case)

    # Even a successful KeepCity cannot excuse skipping a still-live seat.
    batch["end_turn_alive"][2] = True
    with pytest.raises(ValueError, match="skipped a live seat"):
        screen_receipts.verify(*case)

    if not capture:
        # The same order is valid if seat two was already dormant and
        # wakes only on entry to seat zero.
        for first, last in ((events[0], events[1]), (events[3], events[4])):
            first["resources"][-1]["after"]["alive"][2] = last["resources"][-1]["before"]["alive"][2] = False
        batch["end_turn_alive"][2] = False
        screen_receipts.verify(*case)
        batch["end_turn_alive"][1] = False
        with pytest.raises(ValueError):
            screen_receipts.verify(*case)


def test_replay_cannot_retry_a_refused_end_turn_as_a_successful_fallback():
    case = _case("U-site", 1)
    row, events = case[-2:]
    batch = events[-2]["resources"][0]["after"]
    batch["requests"][0]["attempts"][0]["error"] = "resolve city first"
    batch["history"]["refused"] = [END]
    batch["fallback"] = True
    batch["after_ai"] = batch["before"].copy()
    row["coverage"].update(covered={}, refusals=[[1, END]])
    row["ttm_detail"]["counters"].update(ai_fallbacks=1, replay_applied=0, replay_refusals=1)
    with pytest.raises(ValueError, match="refused EndTurn"):
        screen_receipts.verify(*case)


@pytest.mark.parametrize("teacher,skipped,successor", [(0, 1, 2), (1, 2, 0)])
def test_only_free_cities_can_reactivate_after_being_skipped(teacher, skipped, successor):
    active = dict(turn=3, seat=teacher, alive=[True]*3, finished=False)
    next_seat = dict(active, turn=3 + int(successor < teacher), seat=successor)
    event = next(e for e in _case("U-site", teacher)[-1] if e["status"] == "replay_batch")
    event.update(turn=3)
    event["resources"][-1].update(before=active, after=next_seat)
    batch = event["resources"][0]["after"]
    step = dict(type="move", unit=1, to=[0, 0])
    batch["requests"].insert(0, dict(requested=step, reason="exact", movement=None,
                                      attempts=[dict(action=step, error=None)]))
    batch["end_turn_alive"] = [i != skipped for i in range(3)]
    if skipped == 2:
        assert screen_cadence._advance(event, active, "U", teacher) == next_seat
    else:
        with pytest.raises(ValueError, match="skipped a live major"):
            screen_cadence._advance(event, active, "U", teacher)
