"""One invented screen1 key at a time. No split, simulator or recorded games."""
from copy import deepcopy
import json

import pytest

from scripts.av2 import continuations as ct
from scripts.av2 import interventions as iv
from scripts.av2 import screen_receipts
from test_av2_screen_receipts import _case


VARIANT = "M-R-2-fresh"
PEER = "M-V-2-fresh"
ZERO = "M-R-0-fresh"
MOVE = dict(type="move", unit=4, to=[2, 10])
SCOUT = dict(type="produce", city=5, item=dict(unit="scout"))
END = dict(type="end_turn")


def test_exact_controls_for_every_registered_planner():
    variants = iv.contrast_plan()["variants"]
    for name, settings in variants.items():
        if settings.get("mode") not in ("R", "V"):
            with pytest.raises(ValueError):
                ct.controls(name)
            continue
        refs = ct.controls(name)
        assert refs.keys() == ({"legacy", "peer", "zero"} if settings["extra"] else {"legacy", "peer"})
        assert name not in refs.values() and refs["legacy"] == settings["profile"]
        peer = "R" if settings["mode"] == "V" else "V"
        assert variants[refs["peer"]] == dict(settings, mode=peer)
        if settings["extra"]:
            assert variants[refs["zero"]] == dict(settings, extra=0)
    with pytest.raises(ValueError):
        ct.controls("F-V-1-fresh")


def stamp(n):
    return dict(game=f"fnv1a64:{n:016x}", log=f"fnv1a64:{n:016x}", visible=f"{n:064x}")


def case(name, *, opp="Random", plans=(1, 1), actions=(MOVE, END), spend=4000, winner=None):
    seat, seed = 1, 760101
    limit = 100 if opp == "Random" else 250
    rep = int(opp == "Random")
    salt = (0xB1 << 56 | seed << 8 | seat << 4 | rep) ^ seed ^ (1-seat) if rep else 0
    key = dict(study="screen1", seed=seed, seat=seat, opp=opp, free_cities="Basic", fog_honest=True,
               max_turns=limit, replicate=rep, opponent_seed_salt=salt)
    mode = "L" if name in ("F", "M") else name.split("-")[1]
    draw = dict(score=[30, 40], cities=[1, 2], power=[10, 9], winner=None, verdict=2, turn=limit+1)
    outcome = draw if winner is None else dict(draw, winner=winner, verdict=int(winner != seat), turn=50)

    def detail(arm, summary, cost):
        turns = min(limit, summary["turn"])
        end = dict(alive=[True, True], growth=[3, 5], spend=[cost, 1000])
        snapshots = [dict(horizon=h, terminal=h >= turns, at_risk=h <= turns, **end,
                          score=summary["score"], cities=summary["cities"], power=summary["power"])
                     for h in (25, 50, 100, 150, 250)]
        return dict(id=arm, turns=turns, snapshots=snapshots, **end,
                    end_cause="turn_cap" if turns == limit else "finished",
                    victory_type="draw" if turns == limit else "domination",
                    military_provenance="{}", counters={}, replans=0, cpu_ns=0, wall_ns=5)

    n = detail("N", draw, 2000)
    t = detail(mode, outcome, spend)
    t["replans"] = plans[-1] - 1
    row = dict(schema="av2.outcome/1", key=key, variant=name, executor=mode,
               native=draw, native_detail=n, ttm=outcome, ttm_detail=t,
               coverage=dict(turns=1, decisions=len(actions)))

    def event(arm, sequence, status, before, after, **kwargs):
        base = dict(schema="av2.event/1", key=key, arm=arm, sequence=sequence, status=status,
                    turn=1, seat=seat, decision=0, order_offset=0, prefix_len=0, index=None,
                    action=None, source="boundary", error=None, refused=None, end_cause=None,
                    before=stamp(before), after=stamp(after), resources=[])
        return dict(base, **kwargs)

    events = [event("N", 0, "ai_batch", 0, 10, source="ai_log", seat=0),
              event("N", 1, "terminal", 10, 11, turn=draw["turn"], end_cause=n["end_cause"])]
    orders = []
    for i, (plan, action) in enumerate(zip(plans, actions, strict=True)):
        menu = [END, MOVE, SCOUT]
        events.append(event(mode, i, "applied", i, i+1, plan=plan, decision=i, action=action,
                            source="learner_attempt", refused=False, index=menu.index(action),
                            prefix_len=len(menu), resources=[dict(field="offered_prefix", before=menu, after=None)]))
        orders.append(dict(plan=plan, offset=plans[:i].count(plan), action=action,
                           status="applied" if mode == "L" else "exact"))
    count = len(actions)
    report = dict(turn=1, plans=plans[-1], ledger=orders, recovered=len(set(plans) - {1}))
    events += [event(mode, count, "terminal", count, count, decision=count, turn=outcome["turn"],
                     end_cause=t["end_cause"]),
               event(mode, count+1, "teacher_turn", count, count, decision=count,
                     resources=[dict(field="executor", before=None, after=report)])]
    return dict(row=row, events=events)


def cases():
    return {VARIANT: case(VARIANT, plans=(1, 3)), PEER: case(PEER, plans=(1, 3)),
            ZERO: case(ZERO, spend=5000), "M": case("M", winner=0)}


@pytest.mark.parametrize("fault", [
    "missing", "extra", "memory", "profile", "budget", "wrong_variant", "schema", "executor",
    "native_id", "played_id", "event_arm", "event_key", "row_key", "origin", "both_origins",
    "bad_origin", "native_batch", "native_sequence", "native_path", "native_detail", "native_end",
    "native_summary", "played_summary", "terminal_turn", "terminal_cause", "terminal_seat",
    "spend", "growth", "alive", "carried_summary", "carried_spend", "missing_terminal",
    "early_terminal", "late_terminal", "victory_type", "military_provenance", "zero_replanned",
])
def test_refuse_detached_evidence(fault):
    group = cases()
    row, events = group[ZERO]["row"], group[ZERO]["events"]
    if fault == "missing":
        del group[PEER]
    if fault == "extra":
        group["F"] = case("F")
    if fault in ("memory", "profile", "budget"):
        wrong = {"memory": "M-R-0-checkpoint", "profile": "F-R-0-fresh", "budget": "M-R-1-checkpoint"}[fault]
        group[wrong] = group.pop(ZERO)
    if fault == "wrong_variant":
        row["variant"] = PEER
    if fault == "schema":
        row["schema"] = "av2.outcome/0"
    if fault == "executor":
        row["executor"] = "V"
    if fault == "native_id":
        row["native_detail"]["id"] = "L"
    if fault == "played_id":
        row["ttm_detail"]["id"] = "N"
    if fault == "event_arm":
        events.append(dict(events[0], arm="L"))
    if fault == "event_key":
        events[0]["key"] = dict(row["key"], seat=0)
    if fault == "row_key":
        row["key"] = dict(row["key"], seed=760102)
    if fault in ("origin", "both_origins"):
        events[2]["before"] = stamp(8)
    if fault == "both_origins":
        events[0]["before"] = stamp(8)
    if fault == "bad_origin":
        for item in group.values():
            item["events"][0]["before"] = item["events"][2]["before"] = {}
    if fault == "native_batch":
        events[0]["status"] = "terminal"
    if fault == "native_sequence":
        events[0]["sequence"] = False
    if fault == "native_path":
        events[0]["after"] = events[1]["before"] = stamp(12)
    if fault == "native_detail":
        row["native_detail"]["snapshots"][0]["growth"] = [7, 8]
    if fault == "native_end":
        events[1]["after"] = stamp(12)
    if fault == "native_summary":
        row["native"] = dict(row["native"], score=[0, 40])
        for snap in row["native_detail"]["snapshots"]:
            if snap["terminal"]:
                snap["score"] = [0, 40]
    if fault == "played_summary":
        row["ttm"] = dict(row["ttm"], verdict=True)
    if fault == "terminal_turn":
        events[-2]["turn"] -= 1
    if fault == "terminal_cause":
        events[-2]["end_cause"] = "finished"
    if fault == "terminal_seat":
        events[-2]["seat"] = True
    if fault in ("spend", "growth", "alive"):
        bad = {"spend": [True, 1], "growth": [1, -1], "alive": [1, 1]}[fault]
        row["ttm_detail"][fault] = bad
        for snap in row["ttm_detail"]["snapshots"]:
            if snap["terminal"]:
                snap[fault] = bad
    if fault == "carried_summary":
        row["ttm_detail"]["snapshots"][-1]["cities"] = [1, 9]
    if fault == "carried_spend":
        row["ttm_detail"]["snapshots"][2]["spend"] = [0, 1]
    if fault == "missing_terminal":
        events.pop(-2)
    if fault == "early_terminal":
        row["ttm_detail"]["snapshots"][0]["terminal"] = True
    if fault == "late_terminal":
        row["ttm_detail"]["snapshots"][2]["terminal"] = False
    if fault in ("victory_type", "military_provenance"):
        row["ttm_detail"][fault] = None
    if fault == "zero_replanned":
        group[ZERO] = case(ZERO, plans=(1, 2))
    with pytest.raises(ValueError):
        ct.compare(VARIANT, group)


@pytest.mark.parametrize("field,value", [
    ("opponent_seed_salt", 0), ("replicate", 2), ("seed", 10000), ("study", "screen2"),
    ("fog_honest", 1), ("max_turns", 250), ("seat", True), ("opp", "Basic"),
    ("free_cities", "Random"), ("private", 0),
])
def test_even_identical_wrong_keys_fail(field, value):
    group = cases()
    for item in group.values():
        item["row"]["key"][field] = value
    with pytest.raises(ValueError):
        ct.compare(VARIANT, group)


def test_same_broken_native_chain_in_all_arms_is_invalid():
    group = cases()
    for item in group.values():
        events = item["events"]
        events.insert(1, dict(events[0], sequence=1, before=stamp(9)))
        events[2]["sequence"] = 2
    with pytest.raises(ValueError):
        ct.compare(VARIANT, group)


def test_recovery_and_no_attempt_both_get_witnesses_and_complete_controls():
    group = cases()
    group[ZERO]["row"]["native_detail"].update(wall_ns=20, cpu_ns=11)
    original = deepcopy(group)
    result = ct.compare(VARIANT, group)
    assert group == original and json.loads(json.dumps(result, allow_nan=False)) == result
    assert result["promotion"] == "HOLD" and result["variant"] == VARIANT
    assert result["key"] == group[VARIANT]["row"]["key"]
    assert result["controls"] == {"legacy": "M", "zero": ZERO, "peer": PEER}
    assert result["extra_plans"] == 2 and result["recovered"] == 1
    empty, recovery = result["records"]
    assert empty["selection"] is None and not empty["recovered"]
    assert all(empty[role] == {"relation": "no_selection"} for role in result["controls"])
    assert recovery["recovered"] and recovery["plan"] == 3
    assert recovery["zero"]["relation"] == "same_choice" and recovery["zero"]["same_action"]
    assert not recovery["zero"]["same_proposal"] and recovery["peer"]["same_proposal"]
    assert result["outcomes"]["legacy"]["summary"]["winner"] == 0
    assert result["outcomes"]["zero"]["spend"] == [5000, 1000]
    assert result["outcomes"]["native"]["terminal"] == stamp(11)
    assert not result["comparisons"]["legacy"]["same_summary"]
    assert result["comparisons"]["zero"]["same_summary"]
    assert not result["comparisons"]["zero"]["same_economy"]
    assert result["comparisons"]["peer"]["same_outcome"]
    assert not result["legacy_vs_zero"]["same_summary"]
    assert not result["legacy_vs_zero"]["same_economy"]


def test_zero_budget_compares_whole_games_without_self_or_replans():
    name, peer = "F-V-0-checkpoint", "F-R-0-checkpoint"
    group = {v: case(v, opp="Basic") for v in (name, peer, "F")}
    result = ct.compare(name, group)
    assert result["controls"] == {"legacy": "F", "peer": peer}
    assert "legacy_vs_zero" not in result
    assert result["records"] == [] and result["extra_plans"] == result["recovered"] == 0
    for pair in result["comparisons"].values():
        assert pair["first_split"] == dict(relation="matched_choices", decisions=2)
        assert pair["aligned_choices"] == pair["proposal_matches"] == 2
        assert pair["proposal_differences"] == []


def test_unused_positive_budget_keeps_the_zero_comparison_and_all_outcomes():
    name, peer, zero = "F-V-1-checkpoint", "F-R-1-checkpoint", "F-V-0-checkpoint"
    group = {v: case(v, opp="Basic") for v in (name, peer, zero, "F")}
    group[name] = case(name, opp="Basic", winner=1)
    result = ct.compare(name, group)
    assert result["records"] == [] and result["controls"]["zero"] == zero
    assert result["outcomes"]["selected"]["summary"]["winner"] == 1
    assert result["legacy_vs_zero"]["same_outcome"]
    assert not result["comparisons"]["zero"]["same_outcome"]
    assert result["promotion"] == "HOLD"


def test_identical_choices_can_hide_different_planner_actions():
    group = cases()
    # The cancelled operand changes. The same second action comes from a
    # different frame number, which alone cannot change the proposal.
    group[PEER] = case(PEER, plans=(1, 2))
    for name, unit in ((VARIANT, 5), (PEER, 6)):
        ledger = group[name]["events"][-1]["resources"][0]["after"]["ledger"]
        ledger.insert(1, dict(plan=1, offset=1, status="cancelled", action=dict(MOVE, unit=unit)))
    pair = ct.compare(VARIANT, group)["comparisons"]["peer"]
    assert pair["first_split"] == dict(relation="matched_choices", decisions=2)
    assert pair["aligned_choices"] == 2 and pair["proposal_matches"] == 1
    [change] = pair["proposal_differences"]
    assert change["decisions"] == [0]
    assert change["left"] == [MOVE, dict(MOVE, unit=5)]
    assert change["right"] == [MOVE, dict(MOVE, unit=6)]


def test_same_proposal_can_lead_to_a_different_fallback_choice():
    group = cases()
    group[PEER] = case(PEER, plans=(1, 3), actions=(MOVE, SCOUT))
    events = group[VARIANT]["events"]
    events[3]["source"] = "fallback"
    report = events[-1]["resources"][0]["after"]
    report["ledger"][-1].update(action=SCOUT, status="prevented")
    report["ledger"].append(dict(plan=3, offset=2, action=END, status="synthetic"))
    report["recovered"] = 0
    result = ct.compare(VARIANT, group)
    pair = result["comparisons"]["peer"]
    assert pair["first_split"]["relation"] == "different_choice"
    assert pair["proposal_differences"] == [] and pair["proposal_matches"] == 2
    frame = result["records"][1]
    assert frame["selection"]["source"] == "fallback" and not frame["recovered"]
    assert not frame["peer"]["same_action"] and frame["peer"]["same_proposal"]


def test_late_split_preserves_matched_choices_with_different_plans():
    group = cases()
    group[VARIANT] = case(VARIANT, plans=(1, 2, 2, 2), actions=(MOVE, SCOUT, MOVE, END))
    group[PEER] = case(PEER, plans=(1, 2, 2, 2), actions=(MOVE, SCOUT, MOVE, SCOUT))
    result = ct.compare(VARIANT, group)
    pair = result["comparisons"]["peer"]
    assert pair["first_split"]["decision"] == 3
    assert pair["matched_choices"] == 3 and pair["aligned_choices"] == 4
    [change] = pair["proposal_differences"]
    assert change["decisions"] == [1, 2, 3]
    [frame] = result["records"]
    assert frame["peer"]["relation"] == "same_choice" and not frame["peer"]["same_proposal"]


@pytest.mark.parametrize("action,menu,relation", [
    (END, [MOVE, END, SCOUT], "different_menu"),
    (SCOUT, [MOVE, SCOUT], "different_menu"),
    (SCOUT, [END, MOVE, SCOUT], "different_choice"),
])
def test_offer_selection_and_proposal_are_separate(action, menu, relation):
    group = cases()
    group[PEER] = case(PEER, plans=(1, 3), actions=(MOVE, action))
    other = group[PEER]["events"][3]
    other.update(index=menu.index(action), prefix_len=len(menu))
    other["resources"][0]["before"] = menu
    result = ct.compare(VARIANT, group)
    frame = result["records"][1]["peer"]
    split = result["comparisons"]["peer"]["first_split"]
    assert split["decision"] == 1 and frame["offered_by_control"] == (END in menu)
    for witness in (split, frame):
        assert witness["relation"] == relation
        assert witness["same_action"] == (action == END)
        assert witness["same_proposal"] == (action == END)


@pytest.mark.parametrize("fault", ["previous_choice", "result", "automatic", "ended"])
def test_never_compare_proposals_past_a_split_or_at_an_unmatched_choice(fault):
    group = cases()
    if fault == "previous_choice":
        group[PEER] = case(PEER, actions=(SCOUT, END))
    elif fault == "ended":
        group[PEER] = case(PEER, plans=(1,), actions=(MOVE,))
    else:
        group[PEER] = case(PEER)
        events = group[PEER]["events"]
        if fault == "result":
            events[2]["after"] = stamp(90)
        if fault == "automatic":
            events.insert(3, dict(events[3], source="automatic", index=None, prefix_len=0, resources=[]))
            for i, event in enumerate(events[2:]):
                event["sequence"] = i
    result = ct.compare(VARIANT, group)
    pair = result["comparisons"]["peer"]
    assert pair["aligned_choices"] == 1
    assert all(w["decisions"] == [0] for w in pair["proposal_differences"])
    split = pair["first_split"]
    assert split["relation"] == {"previous_choice": "different_choice", "result": "different_result",
                                 "automatic": "unmatched", "ended": "unmatched"}[fault]
    if split["relation"] == "unmatched":
        assert "same_proposal" not in split
    frame = result["records"][1]["peer"]
    assert frame["relation"] == "unmatched" and "same_proposal" not in frame
    assert result["promotion"] == "HOLD"


def test_unreceipted_descriptive_inputs_cannot_promote_to_a_verified_comparison():
    # The small synthetic examples above omit the executor attempts and cost ledger.
    # A caller handling the actual screen must check both, even if the endpoints agree.
    with pytest.raises(ValueError):
        ct.verified_compare(VARIANT, cases())


def screen_cases(variant=VARIANT, *, reset=True):
    group = {}
    for name in (variant, *ct.controls(variant).values()):
        pair = _case(name, 1, reset=reset)
        screen_receipts.verify(*pair)
        group[name] = dict(row=pair[-2], events=pair[-1])
    return group


@pytest.mark.parametrize("variant", [VARIANT, "F-V-1-checkpoint", "F-R-0-fresh"])
def test_opening_finish_compares_all_outcomes_without_teacher_choices(variant):
    group = screen_cases(variant)
    original = deepcopy(group)
    result = ct.verified_compare(variant, group)
    assert group == original and result == ct.compare(variant, group)
    refs = ct.controls(variant)
    assert result["schema"] == "task29.continuations/1" and result["promotion"] == "HOLD"
    assert result["controls"] == refs and result["comparisons"].keys() == refs.keys()
    assert result["records"] == [] and result["extra_plans"] == result["recovered"] == 0
    assert result["outcomes"].keys() == {"selected", "native", *refs}
    native = result["outcomes"]["native"]
    assert native["turns"] == 1 and native["terminal"] == group[variant]["events"][-1]["after"]
    assert all(outcome == native for outcome in result["outcomes"].values())
    matches = dict(same_summary=True, same_economy=True, same_terminal=True, same_outcome=True)
    assert ("legacy_vs_zero" in result) == ("zero" in refs)
    if "zero" in refs:
        assert result["legacy_vs_zero"] == matches
    for pair in result["comparisons"].values():
        assert pair == dict(matches, first_split=dict(relation="matched_choices", decisions=0),
                            matched_choices=0, aligned_choices=0, proposal_matches=0, proposal_differences=[])


@pytest.mark.parametrize("name", [VARIANT, "M", ZERO, PEER])
def test_played_turn_still_needs_its_report(name):
    group = screen_cases(reset=False)
    result = ct.verified_compare(VARIANT, group)
    assert all(pair["matched_choices"] == 1 for pair in result["comparisons"].values())
    assert group[name]["events"].pop()["status"] == "teacher_turn"
    with pytest.raises(ValueError):
        ct.verified_compare(VARIANT, group)
    group[name]["row"]["coverage"]["turns"] = 0
    with pytest.raises(ValueError):
        ct.verified_compare(VARIANT, group)


def test_played_trial_can_diverge_only_after_the_opening_opponent():
    group = screen_cases(reset=False)
    row, events = group[PEER]["row"], group[PEER]["events"]
    opponent, step, end, report = events[-4:]
    step["after"] = dict(step["after"], game="fnv1a64:" + "c"*16)
    end["before"] = end["after"] = report["before"] = report["after"] = step["after"]
    row["ttm"]["score"] = [8, 3]
    for snap in row["ttm_detail"]["snapshots"]:
        snap["score"] = [8, 3]
    pair = ct.verified_compare(VARIANT, group)["comparisons"]["peer"]
    assert not pair["same_outcome"] and not pair["same_terminal"]
    assert pair["first_split"]["relation"] == "different_result"
    opponent["after"] = step["before"] = dict(step["before"], visible="d"*64)
    with pytest.raises(ValueError):
        ct.verified_compare(VARIANT, group)


@pytest.mark.parametrize("fault", ["terminal", "summary", "economy", "provenance", "counter", "coverage", "caps"])
def test_opening_finish_must_have_the_native_outcome_and_empty_receipts(fault):
    group = screen_cases()
    row, events = group[ZERO]["row"], group[ZERO]["events"]
    detail = row["ttm_detail"]
    if fault == "terminal":
        events[-1]["before"] = events[-1]["after"] = stamp(9)
    elif fault == "summary":
        row["ttm"]["score"] = [8, 3]
        for snap in detail["snapshots"]:
            snap["score"] = [8, 3]
    elif fault == "economy":
        for state in [detail, *detail["snapshots"]]:
            state["growth"] = [0, 1]
    elif fault == "provenance":
        detail["military_provenance"] += " "
    elif fault == "counter":
        detail["counters"]["plans"] = 0
    elif fault == "caps":
        detail["caps"] = 1
    else:
        row["coverage"]["covered"] = {"end_turn": 1}
    with pytest.raises(ValueError):
        ct.verified_compare(VARIANT, group)


@pytest.mark.parametrize("fault", ["interleave", "native_issuer", "trial_issuer", "opening", "path"])
def test_opening_finish_preserves_the_ordered_native_and_opponent_proof(fault):
    group = screen_cases()
    for name, item in group.items():
        events = item["events"]
        native, control, opponent, trial = events
        if fault == "interleave":
            events[1], events[2] = events[2], events[1]
        elif fault == "native_issuer":
            native["seat"] = 1
        elif fault == "trial_issuer":
            opponent["seat"] = 1
        elif fault == "opening":
            opponent["after"] = trial["before"] = trial["after"] = stamp(9)
        elif fault == "path" and name == PEER:
            native["after"] = control["before"] = control["after"] = stamp(9)
            opponent["after"] = trial["before"] = trial["after"] = stamp(9)
    with pytest.raises(ValueError):
        ct.verified_compare(VARIANT, group)


@pytest.mark.parametrize("reset", [True, False])
def test_only_one_arm_ending_after_the_opening_opponent_is_invalid(reset):
    group = screen_cases(reset=reset)
    for name, item in group.items():
        _, _, _, row, events = _case(name, 1, reset=not reset)
        item["row"].update(native=row["native"], native_detail=row["native_detail"])
        item["events"] = [e for e in events if e["arm"] == "N"] + [
            e for e in item["events"] if e["arm"] != "N"]
    with pytest.raises(ValueError):
        ct.verified_compare(VARIANT, group)


def test_menu_trials_are_engineering_only_and_cannot_replace_the_screen():
    from scripts.av2 import menu_trials as trials

    for name in trials.PLANNERS:
        assert set(ct.controls(name).values()) <= set(trials.LABELS)
    assert len(trials.LABELS) == len(set(trials.LABELS)) == 6
    assert trials.LABELS[:2] == ("M", "F")
    for seat in range(2):
        key = trials.engineering_key(seat)
        with pytest.raises(ValueError):
            ct._check_key(key)
        for label in trials.LABELS:
            row = dict(key=key, executor=iv.contrast_plan()["variants"][label]["mode"],
                       variant=label, run_sha256="engineering-fixture", schema="av2.outcome/1")
            trials.check_identity(row, seat, label)
            for bad in (dict(row, key=dict(key, study="screen1")), dict(row, key=dict(key, max_turns=250)),
                        dict(row, key=dict(key, seat=1-seat)), dict(row, key=dict(key, seed=100139)),
                        dict(row, key=dict(key, seat=bool(seat))), dict(row, executor="U"),
                        dict(row, run_sha256="c"*64), dict(row, variant="M-L-0-legacy")):
                with pytest.raises(ValueError):
                    trials.check_identity(bad, seat, label)


def test_menu_trials_need_each_constructor_and_case_in_order():
    from scripts.av2 import menu_trials as trials

    starts = [f"av2_controls start 100123 {role} seat={seat} fog=true"
              for seat in (0,1) for role in ("N","L","N","L","N","V","N","V","N","R","N","R")]
    starts[0] = f"test {trials.TEST} ... " + starts[0]
    rows = ['av2_menu_trials case {"seq":'+str(i)+'}' for i in range(12)]
    lines = ["running 1 test", *starts, *rows, "ok",
             "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 9.84s"]
    assert trials.parse("\n".join(lines)) == [dict(seq=i) for i in range(12)]
    for i, bad in ((3,starts[3]),(24,starts[10]),(25,'av2_menu_trials case {"x":0,"x":1}'),
                   (36,"unknown"),(-2,"FAILED"),(-1,lines[-1].replace("0 filtered","1 filtered"))):
        changed = lines.copy()
        changed[i] = bad
        with pytest.raises(ValueError):
            trials.parse("\n".join(changed))
    for variant in (lines[1:], lines[:-1], lines+lines, lines[:31]+lines[32:]):
        with pytest.raises(ValueError):
            trials.parse("\n".join(variant))


def _automatic_only(case):
    # Seat 1 gets only a forced end as Env drains the reset. The opponent's
    # opening was nonterminal, so N's second (teacher) batch still exists.
    row, events = case["row"], case["events"]
    report = events.pop()
    assert report["status"] == "teacher_turn"
    attempt, terminal = events[-2:]
    attempt.update(source="automatic", index=None, prefix_len=0, full_rank=None,
                   plan=None, frame=None, parent=None, resources=attempt["resources"][-1:])
    terminal["decision"] = 0
    row["coverage"].update(decisions=0, turns=0, covered={}, requested={})
    row["ttm_detail"].update(branching=[], counters={})


@pytest.mark.parametrize("all_automatic", [True, False])
def test_automatic_only_turns_are_distinct_from_an_opening_opponent_finish(all_automatic):
    group = screen_cases(reset=False)
    for name, case in group.items():
        if name == VARIANT or all_automatic:
            _automatic_only(case)
            run, spec, key, _, _ = _case(name, 1)
            receipt = screen_receipts.verify(run, spec, key, case["row"], case["events"])
            assert receipt["teacher_turns"] == receipt["decisions"] == 0
    report = ct.verified_compare(VARIANT, group)
    assert report["extra_plans"] == report["recovered"] == 0
    for peer in report["comparisons"].values():
        assert peer["matched_choices"] == 0
        assert peer["first_split"]["relation"] == ("matched_choices" if all_automatic else "unmatched")


def test_verified_comparison_rejects_a_shared_impossible_opening_batch():
    group = screen_cases(reset=False)
    for item in group.values():
        item["events"][0]["seat"] = item["events"][3]["seat"] = 2
    with pytest.raises(ValueError):
        ct.verified_compare(VARIANT, group)


def test_refused_unindexed_action_cannot_fabricate_a_control_divergence():
    name = "F-V-1-checkpoint"
    group = screen_cases(name, reset=False)
    item = group[name]
    run, spec, key, _, _ = _case(name, 1)
    events = item["events"]
    step = events[4]
    fake = dict(step, source="automatic", action=dict(type="fortify", unit=3),
                status="refused", after=step["before"], refused=True, error="not offered",
                index=None, prefix_len=0, full_rank=None, plan=None, frame=None, parent=None, resources=[])
    for event in events[4:]:
        event["sequence"] += 1
    mark = step["resources"][-1]["before"]
    fake["resources"].append(dict(field="seat_clock", before=mark, after=mark))
    events.insert(4, fake)
    with pytest.raises(ValueError, match="automatic"):
        screen_receipts.verify(run, spec, key, item["row"], events)
    with pytest.raises(ValueError, match="automatic"):
        ct.verified_compare(name, group)
