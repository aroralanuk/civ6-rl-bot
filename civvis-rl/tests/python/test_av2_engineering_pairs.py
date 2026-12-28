"""Invented three-turn receipts only. No constructor, campaign or archived history."""
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace

import pytest

from scripts.av2 import (boundary, causes, engineering_pairs, interventions, replay_receipts,
                         screen_cadence, screen_receipts)
import test_av2_screen_receipts as wire


def _case(name, seat, opp="Basic", rep=0, *, reset=False):
    seed = 100123
    salt = (0xb1 << 56 | seed << 8 | seat << 4 | rep) ^ seed ^ (1 - seat)
    key = dict(study="engineering", seed=seed, max_turns=3, free_cities="Basic",
               fog_honest=True, seat=seat, opp=opp, replicate=rep,
               opponent_seed_salt=salt if opp == "Random" else 0)
    mode = wire.DRAFT["variants"][name].get("mode", "U")
    design = dict(variant=name, executor=mode, arms=["N", mode])

    def batch_log(previous, orders):
        # The opponent's individual orders are opaque. Give each stream a
        # different log from the first opponent batch onwards.
        if orders[0][0] != seat:
            stream = 3 * seat + (rep + 1 if opp == "Random" else 0)
            return "fnv1a64:" + sha256(f"{previous}/{stream}".encode()).hexdigest()[:16]
        return boundary.log_after(previous, orders)

    # Reuse the synthetic event builder at the engineering horizon. Only
    # the test builder sees these substitutions, never the reader.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(wire, "_identity", lambda *_: ("engineering-fixture", {"design": design}, key))
        patch.setattr(wire, "boundary", SimpleNamespace(log_after=batch_log))
        *_, row, events = wire._case(name, seat, opp, capped=not reset, reset=reset)
    return dict(row=row, events=events)


def _control(*stream):
    case = _case("U", *stream)
    row = case["row"]
    detail = dict(row["native_detail"], cpu_ns=100, wall_ns=200)
    return dict(key=row["key"], native=row["native"], native_detail=detail, events=case["events"][:7])


@pytest.fixture(scope="module")
def inputs():
    controls = [_control(0), _control(1), _control(0, "Random", 0), _control(0, "Random", 1),
                _control(1, "Random", 0), _control(1, "Random", 1)]
    menus, replays = [], []
    for seat in range(2):
        menus.extend(_case(name, seat) for name in (
            "M", "F", "F-V-2-checkpoint", "F-V-0-checkpoint", "F-R-2-checkpoint", "F-R-0-checkpoint"))
        replays.extend(_case(name, seat) for name in ("U", "U-no-endpoints", "U-without-Q"))
        replays.extend(_case("U", seat, "Random", rep) for rep in range(2))
    return causes.compact([menus, replays, controls], sort=True)


@pytest.fixture
def panel(inputs, monkeypatch):
    monkeypatch.setattr(interventions, "contrast_plan", lambda: wire.DRAFT)
    monkeypatch.setattr(replay_receipts, "_tags", lambda: {"end_turn", "produce"})
    return causes.decode(inputs)


def _path(record):
    stable = {k: v for k, v in record["native_detail"].items() if k not in ("cpu_ns", "wall_ns")}
    return sha256(causes.compact([record["native"], stable, record["events"]], sort=True)).hexdigest()


def _add_clocks(panel):
    # Each invented batch or indexed EndTurn in the base panel closes one seat.
    for records in panel:
        for record in records:
            for event in record["events"]:
                if event["status"] in ("terminal", "teacher_turn"):
                    continue
                turn, seat = event["turn"], event["seat"]
                wire._add_clock(event, wire._clock(turn, seat), wire._clock(turn + seat, 1 - seat))


@pytest.fixture
def clocked(panel):
    _add_clocks(panel)
    return panel


def test_complete_engineering_join_returns_only_counts_and_sorted_commitments(panel):
    before = causes.compact(panel)
    result = engineering_pairs.verify(*panel)
    assert causes.compact(panel) == before
    assert causes.decode(causes.compact(result)) == dict(
        controls=6, pairs=22, native_paths=sorted(_path(record) for record in panel[2]),
        menu=dict(cases=12, events=204, decisions=36, replans=0),
        replay=dict(cases=10, events=140, decisions=30, replans=0))


def test_clocked_panel_preserves_engineering_evidence_and_commits_to_the_clocks(panel):
    archived = engineering_pairs.verify(*panel)
    with pytest.raises(ValueError, match="clock"):
        engineering_pairs.verify(*panel, clocked=True)
    _add_clocks(panel)
    before = causes.compact(panel)
    with pytest.raises(ValueError, match="clock"):
        engineering_pairs.verify(*panel)
    current = engineering_pairs.verify(*panel, clocked=True)
    assert causes.compact(panel) == before
    expected = sorted(_path(record) for record in panel[2])
    assert set(expected).isdisjoint(archived["native_paths"])
    assert current == dict(archived, native_paths=expected)


@pytest.mark.parametrize("index", [0, 6, 9], ids=["unrestricted", "filtered", "random"])
def test_clocked_engineering_requires_end_turn_alive_on_the_middle_replay(clocked, index):
    events = clocked[1][index]["events"]
    middle = next(e for e in events if e["status"] == "replay_batch" and e["turn"] == 2)
    del middle["resources"][0]["after"]["end_turn_alive"]
    with pytest.raises(ValueError):
        engineering_pairs.verify(*clocked, clocked=True)


@pytest.mark.parametrize("value", [None, [True, True, 0], [True, True, True]])
def test_clocked_engineering_checks_end_turn_eligibility_even_on_wrap(clocked, value):
    step = clocked[1][6]["events"][-2]
    assert step["status"] == "replay_batch" and step["seat"] == 1
    step["resources"][0]["after"]["end_turn_alive"] = value
    with pytest.raises(ValueError):
        engineering_pairs.verify(*clocked, clocked=True)


def test_unclocked_engineering_rejects_end_turn_alive(panel):
    step = panel[1][6]["events"][-2]
    step["resources"][0]["after"]["end_turn_alive"] = [True, True, False]
    with pytest.raises(ValueError):
        engineering_pairs.verify(*panel)


@pytest.mark.parametrize("value", [None, 0, 1, "false"])
def test_clock_mode_requires_an_explicit_boolean(panel, value):
    if value:
        _add_clocks(panel)
    with pytest.raises(ValueError):
        engineering_pairs.verify(*panel, clocked=value)


@pytest.mark.parametrize("use_clocks", [False, True])
def test_cannot_mix_one_complete_random_stream_into_the_other_format(panel, use_clocks):
    menus, replays, controls = panel
    _add_clocks((menus, replays[:-1], controls[:-1]) if use_clocks else (replays[-1:], controls[-1:]))
    with pytest.raises(ValueError, match="clock"):
        engineering_pairs.verify(*panel, clocked=use_clocks)


@pytest.mark.parametrize("stream", [0, 1], ids=["menu", "replay"])
def test_whole_treatment_must_share_its_native_clock_mode(clocked, inputs, stream):
    archived = causes.decode(inputs)
    old, new = archived[stream][-1]["events"], clocked[stream][-1]["events"]
    old[7:], new[7:] = new[7:], old[7:]
    with pytest.raises(ValueError, match="clock"):
        engineering_pairs.verify(*archived)
    with pytest.raises(ValueError, match="clock"):
        engineering_pairs.verify(*clocked, clocked=True)


def test_shared_clocks_do_not_make_engineering_and_screen1_pairs_interchangeable(clocked):
    case = clocked[0][0]
    screen = wire._case("M", 0, "Basic")
    screen_receipts.verify(*screen)
    run, spec, _, row, events = screen
    with pytest.raises(ValueError, match="screen1 key"):
        screen_receipts.verify(run, spec, case["row"]["key"], case["row"], case["events"])
    clocked[0][0] = dict(row=row, events=events)
    with pytest.raises(ValueError):
        engineering_pairs.verify(*clocked, clocked=True)


@pytest.mark.parametrize("stream,index", [(0, 5), (0, 7), (0, -3), (1, 0), (1, 7), (1, -2), (2, 5)])
def test_every_playing_event_requires_a_clock(clocked, stream, index):
    removed = clocked[stream][-1]["events"][index]["resources"].pop()
    assert removed["field"] == "seat_clock"
    with pytest.raises(ValueError):
        engineering_pairs.verify(*clocked, clocked=True)


@pytest.mark.parametrize("stream,index", [(0, 6), (0, 9), (0, -2), (0, -1), (1, -1), (2, -1)])
def test_reports_and_finalizers_never_carry_clocks(clocked, stream, index):
    event = clocked[stream][0]["events"][index]
    assert event["status"] in ("terminal", "teacher_turn")
    event["resources"].append(wire._stay(event))
    with pytest.raises(ValueError):
        engineering_pairs.verify(*clocked, clocked=True)


@pytest.mark.parametrize("stream", [0, 1], ids=["menu", "filtered_replay"])
@pytest.mark.parametrize("damage", [
    "duplicate", "position", "type", "detached", "terminal", "survival", "snapshot",
])
def test_clocks_bind_to_the_played_path_and_carried_outcome(clocked, stream, damage):
    case = clocked[stream][1]
    events, detail = case["events"], case["row"]["ttm_detail"]
    resources = events[7]["resources"]
    if damage == "duplicate":
        resources.append(deepcopy(resources[-1]))
    elif damage == "position":
        resources.reverse()
    elif damage == "type":
        resources[-1]["before"]["seat"] = False
    elif damage == "detached":
        events[8]["resources"][-1]["before"]["alive"][2] = True
    elif damage == "terminal":
        events[-2 if stream else -3]["resources"][-1]["after"]["finished"] = True
    elif damage == "survival":
        detail["alive"][1] = False
        for snap in detail["snapshots"]:
            snap["alive"][1] = False
    else:
        detail["snapshots"][-1]["alive"][1] = False
    with pytest.raises(ValueError):
        engineering_pairs.verify(*clocked, clocked=True)


def _change_first_clock(events):
    # The next AI may settle the status of Free Cities within its batch.
    events[0]["resources"][-1]["after"]["alive"][2] = True
    events[1]["resources"][-1]["before"]["alive"][2] = True


def test_native_commitment_detects_a_clock_only_change(clocked):
    _change_first_clock(clocked[0][0]["events"])
    with pytest.raises(ValueError, match="native"):
        engineering_pairs.verify(*clocked, clocked=True)


def test_unrestricted_replay_cannot_change_only_the_clock(clocked):
    _change_first_clock(clocked[1][0]["events"][7:])
    # The fixed opening now rejects this before the unrestricted pair join.
    with pytest.raises(ValueError, match="engineering seat survival"):
        engineering_pairs.verify(*clocked, clocked=True)


def test_random_salt_cannot_change_the_clock_before_the_first_opponent_order(clocked):
    _, replays, controls = clocked
    paired = replays[4]["events"]
    for events in (controls[3]["events"], paired[:7], paired[7:]):
        _change_first_clock(events)
    # Keep a direct check of replicate independence, even though the
    # engineering fixture also detects the changed flags on its own.
    with pytest.raises(ValueError, match="Random"):
        engineering_pairs._random_streams([c["events"] for c in controls[2:]])
    with pytest.raises(ValueError, match="engineering seat survival"):
        engineering_pairs.verify(*clocked, clocked=True)


@pytest.mark.parametrize("change", [
    dict(study="dev"), dict(seed=100139), dict(max_turns=4), dict(fog_honest=1), dict(extra=0),
    dict(free_cities="Random"), dict(seat=True), dict(opp="Basic"), dict(replicate=True),
    dict(opponent_seed_salt=0),
])
def test_shared_reader_does_not_accept_other_engineering_clock_keys(clocked, change):
    record = clocked[2][-1]
    record["key"].update(change)
    for event in record["events"]:
        event["key"].update(change)
    with pytest.raises(ValueError, match="clock|invalid seat"):
        screen_cadence.check(record["key"], "N", record["events"])


def test_clock_cannot_replace_the_second_major_in_the_engineering_schedule(clocked):
    record = clocked[2][0]
    screen_cadence.check(record["key"], "N", record["events"])
    first, second = record["events"][:2]
    second["seat"] = 2
    for state in (first["resources"][-1]["after"], second["resources"][-1]["before"]):
        state.update(seat=2, alive=[True, False, True])
    with pytest.raises(ValueError, match="seat"):
        screen_cadence.check(record["key"], "N", record["events"])


@pytest.mark.parametrize("stream,index", [(0, 7), (1, 6), (2, 5)], ids=["F", "U", "native"])
def test_last_engineering_clock_cannot_invent_a_free_city(clocked, stream, index):
    # No later playing event exists to contradict this change. The two
    # major-only terminal flags would still match.
    record = clocked[stream][index]
    last = next(e for e in reversed(record["events"]) if e["status"] not in ("teacher_turn", "terminal"))
    assert last["resources"][-1]["after"]["turn"] == 4
    last["resources"][-1]["after"]["alive"][2] = True
    with pytest.raises(ValueError, match="seat|survival"):
        engineering_pairs.verify(*clocked, clocked=True)


@pytest.mark.parametrize("stream", [0, 1, 2], ids=["menus", "replays", "controls"])
@pytest.mark.parametrize("damage", ["missing", "extra", "duplicate", "swapped", "samples", "malformed"])
def test_requires_every_record_in_producer_order(panel, stream, damage):
    records = panel[stream]
    if damage == "missing":
        records.pop()
    elif damage == "extra":
        records.append(records[0])
    elif damage == "duplicate":
        records[-1] = records[-2]
    elif damage == "swapped":
        records[-1], records[-2] = records[-2], records[-1]
    elif damage == "samples":
        records[0]["samples"] = []
    else:
        records[0] = None
    with pytest.raises(ValueError):
        engineering_pairs.verify(*panel)


@pytest.mark.parametrize("change", [
    dict(study="screen1"), dict(seed=100139), dict(max_turns=100), dict(free_cities="Random"),
    dict(fog_honest=1), dict(extra=0), dict(seat=True), dict(opp="Basic"), dict(replicate=True),
    dict(opponent_seed_salt=0),
])
def test_rejects_consistently_rekeyed_random_control_and_pair(panel, change):
    _, replays, controls = panel
    for record in (controls[-1], replays[-1]):
        record.get("row", record)["key"].update(change)
        for event in record["events"]:
            event["key"].update(change)
    with pytest.raises(ValueError):
        engineering_pairs.verify(*panel)


@pytest.mark.parametrize("stream", [0, 1], ids=["menu", "replay"])
@pytest.mark.parametrize("damage", ["run", "variant", "executor", "schema", "event_key", "extra_event"])
def test_no_label_or_envelope_substitution(panel, stream, damage):
    case = panel[stream][0]
    row, events = case["row"], case["events"]
    if damage == "run":
        row["run_sha256"] = "a"*64
    elif damage == "variant":
        row["variant"] = "M-L-0-legacy" if not stream else "U-site"
    elif damage == "executor":
        row["executor"] = "R"
    elif damage == "schema":
        row["schema"] = "av2.outcome/2"
    elif damage == "event_key":
        events[7]["key"]["seat"] = False
    else:
        events.append(events[-1])
    with pytest.raises(ValueError):
        engineering_pairs.verify(*panel)


def _change_path(events):
    events[2]["after"]["visible"] = events[3]["before"]["visible"] = "c"*64


@pytest.mark.parametrize("stream,index", [(0, 0), (0, 11), (1, 2), (1, 9), (2, 0), (2, 5)])
def test_every_native_trajectory_must_match_the_external_control(panel, stream, index):
    _change_path(panel[stream][index]["events"])
    with pytest.raises(ValueError, match="native"):
        engineering_pairs.verify(*panel)


def test_consensus_between_all_paired_natives_cannot_replace_the_control(panel):
    menus, replays, _ = panel
    for case in menus[:6] + replays[:3]:
        _change_path(case["events"])
    with pytest.raises(ValueError, match="native"):
        engineering_pairs.verify(*panel)


def test_different_keys_do_not_make_reused_native_paths_distinct(panel):
    _, replays, controls = panel
    for records in (controls, replays):
        target = records[-1].get("row", records[-1])["key"]
        records[-1] = deepcopy(records[-2])
        records[-1].get("row", records[-1])["key"] = target
        for event in records[-1]["events"]:
            event["key"] = target
    with pytest.raises(ValueError, match="distinct"):
        engineering_pairs.verify(*panel)


@pytest.mark.parametrize("damage", ["reset", "teacher", "last_log"])
def test_random_replicates_must_first_diverge_on_an_opponent_batch(panel, damage):
    _, replays, controls = panel
    # Keep both N records and the untreated U path consistent for seat zero.
    native, paired = controls[3]["events"], replays[4]["events"]
    for arm in (native, paired[:7], paired[7:]):
        if damage == "reset":
            arm[0]["before"]["visible"] = "c"*64
            if arm[0]["arm"] == "U":
                arm[0]["resources"][0]["after"]["before"]["visible"] = "c"*64
        elif damage == "teacher":
            arm[0]["after"]["game"] = arm[1]["before"]["game"] = "fnv1a64:" + "d"*16
            if arm[0]["arm"] == "U":
                for edge in ("after", "after_ai"):
                    arm[0]["resources"][0]["after"][edge]["game"] = arm[0]["after"]["game"]
        else:
            log = controls[2]["events"][-1]["after"]["log"]
            arm[-2]["after"]["log"] = arm[-1]["before"]["log"] = arm[-1]["after"]["log"] = log
    with pytest.raises(ValueError, match="Random"):
        engineering_pairs.verify(*panel)


def test_native_commitment_binds_detail_even_when_summary_and_events_match(panel):
    panel[0][3]["row"]["native_detail"]["counters"]["ai_fallbacks"] += 1
    with pytest.raises(ValueError, match="native"):
        engineering_pairs.verify(*panel)


def test_shared_invalid_native_evidence_is_still_validated(panel):
    _, replays, controls = panel
    for record in (controls[-1], replays[-1]):
        record.get("row", record)["native_detail"]["counters"]["teacher_probe_uses_player_observation"] = 0
    with pytest.raises(ValueError):
        engineering_pairs.verify(*panel)


@pytest.mark.parametrize("stream,index", [(0, 6), (1, 6)], ids=["menu", "replay"])
def test_cannot_replace_the_treatment_with_a_complete_opening_loss(panel, stream, index):
    case = panel[stream][index]
    lost = _case(case["row"]["variant"], 1, reset=True)
    for field in ("ttm", "ttm_detail", "coverage"):
        case["row"][field] = lost["row"][field]
    case["events"][7:] = lost["events"][2:]
    with pytest.raises(ValueError):
        engineering_pairs.verify(*panel)


def test_an_extra_ai_batch_is_outside_the_three_turn_replay_fixture(panel):
    case = panel[1][1]
    row, events = case["row"], case["events"]
    end = events[-1]
    after = dict(end["before"], log="fnv1a64:" + "d"*16)
    events.insert(-1, wire._event(row["key"], "U", 6, end["before"], after, "ai_batch",
                                 source="ai_log", turn=3, seat=2))
    end.update(sequence=7, before=after)
    end["after"]["log"] = after["log"]
    row["ttm_detail"]["counters"].update(ai_turns=7, judge_batches=7, successful_orders=7)
    with pytest.raises(ValueError):
        engineering_pairs.verify(*panel)


@pytest.mark.parametrize("damage", [
    "reset", "opening", "choice", "report", "log", "spend", "caps", "attachment", "report_change", "verdict",
])
def test_menu_path_reports_and_costs_are_bound_to_actual_orders(panel, damage):
    menus, _, _ = panel
    row, events = menus[6]["row"], menus[6]["events"]
    opening, step, opponent, report = events[7:11]
    if damage == "reset":
        opening["before"]["visible"] = "c"*64
    elif damage == "opening":
        opening["after"]["visible"] = step["before"]["visible"] = "c"*64
    elif damage == "choice":
        step["resources"][0]["before"].reverse()
    elif damage == "report":
        report["resources"][0]["after"]["attempts"][0]["selection"]["offset"] += 1
    elif damage == "log":
        step["after"]["log"] = opponent["before"]["log"] = "fnv1a64:" + "f"*16
    elif damage == "spend":
        row["ttm_detail"]["spend"][0] = 100
        for snap in row["ttm_detail"]["snapshots"]:
            snap["spend"][0] = 100
    elif damage == "caps":
        row["ttm_detail"]["caps"] = 1
    elif damage == "attachment":
        step["resources"].append(dict(field="replay", before=None, after={}))
    elif damage == "report_change":
        report["units"].append(dict(field="1", before=None, after={}))
    else:
        row["ttm_detail"]["victory_type"] = "domination"
    with pytest.raises(ValueError):
        engineering_pairs.verify(*panel)


def test_indexed_refusal_requires_an_unchanged_clock(clocked):
    case = clocked[0][0]
    row, events = case["row"], case["events"]
    step, report = events[7], events[9]["resources"][0]["after"]
    refused = deepcopy(step)
    action = refused["resources"][0]["before"][1]
    refused.update(action=action, index=1, full_rank=1, refused=True, error="blocked", status="refused",
                   after=refused["before"])
    refused["resources"][-1] = wire._stay(refused)
    for event in events[7:]:
        event["sequence"] += 1
        event["decision"] += 1
    events.insert(7, refused)
    selection = report["attempts"][0]["selection"]
    step["parent"] = step["order_offset"] = 1
    selection["offset"] = report["ledger"][0]["offset"] = 1
    attempt = dict(selection=dict(selection, offset=0, index=1), action=action, refused=True)
    report["attempts"].insert(0, attempt)
    report["ledger"].insert(0, dict(plan=1, offset=0, action=action, status="refused"))
    report["original_requests"] += 1
    row["ttm_detail"]["counters"]["original_requests"] += 1
    row["ttm_detail"]["counters"]["labels_checked"] += 1
    row["ttm_detail"]["branching"] = [[2, 4]]
    row["coverage"]["requested"]["fortify"] = 1
    row["coverage"].update(decisions=4, refusals=[[1, action]])
    assert engineering_pairs.verify(*clocked, clocked=True)["menu"]["decisions"] == 37

    refused["resources"][-1]["after"]["alive"][2] = step["resources"][-1]["before"]["alive"][2] = True
    with pytest.raises(ValueError, match="refusal changed seat clock"):
        engineering_pairs.verify(*clocked, clocked=True)


@pytest.mark.parametrize("use_clocks", [False, True])
def test_menu_rehashes_sorted_automatic_orders_in_declaration_order(panel, use_clocks):
    if use_clocks:
        _add_clocks(panel)
    case = panel[0][0]
    events, key = case["events"], case["row"]["key"]
    step, opponent = events[7:9]
    action = dict(type="government", government="oligarchy")
    wire_action = dict(sorted(action.items()))
    assert list(action) != list(wire_action)
    before = step["before"]
    after = dict(before, log=boundary.log_after(before["log"], [[0, action]]))
    automatic = wire._event(key, "L", 0, before, after, "applied", source="automatic",
                            action=wire_action, refused=False)
    if use_clocks:
        automatic["resources"].append(wire._stay(automatic))
    for event in events[7:]:
        event["sequence"] += 1
    events.insert(7, automatic)
    step["before"] = after
    step["after"]["log"] = opponent["before"]["log"] = boundary.log_after(after["log"], [[0, wire.END]])
    saved = causes.compact(panel)
    assert engineering_pairs.verify(*panel, clocked=use_clocks)["menu"]["events"] == 205
    assert causes.compact(panel) == saved

    # Keep every edge connected but forge the chain using sorted JSON.
    after["log"] = automatic["after"]["log"] = boundary.log_after(before["log"], [[0, wire_action]])
    step["after"]["log"] = opponent["before"]["log"] = boundary.log_after(after["log"], [[0, wire.END]])
    with pytest.raises(ValueError, match="log"):
        engineering_pairs.verify(*panel, clocked=use_clocks)


@pytest.mark.parametrize("damage", ["opening", "attempt", "coverage", "spend", "terminal", "untreated"])
def test_replay_validates_batches_and_control_equivalence(panel, damage):
    case = panel[1][9 if damage == "untreated" else 7]
    row, events = case["row"], case["events"]
    opening, proposal = events[7:9]
    batch = proposal["resources"][0]["after"]
    if damage == "opening":
        opening["after"]["visible"] = proposal["before"]["visible"] = batch["before"]["visible"] = "c"*64
    elif damage == "attempt":
        batch["requests"][0]["attempts"][0]["action"] = dict(type="fortify", unit=2)
    elif damage == "coverage":
        row["coverage"]["decisions"] += 1
    elif damage == "spend":
        row["ttm_detail"]["counters"]["opponent_gold_milli"] += 1
    elif damage == "terminal":
        row["ttm_detail"]["victory_type"] = "domination"
    else:
        events[-1]["after"]["game"] = "fnv1a64:" + "c"*16
    with pytest.raises(ValueError):
        engineering_pairs.verify(*panel)


def test_replay_checks_nested_item_hash_even_if_history_and_attempt_agree(panel):
    case = panel[1][6]  # U-no-endpoints, seat one
    row, events = case["row"], case["events"]
    proposal, terminal = events[-2:]
    batch = proposal["resources"][0]["after"]
    order = dict(type="produce", city=7, item=dict(unit="archer", formation=1))
    action = causes.decode(causes.compact(order, sort=True))
    batch["requests"].insert(0, dict(requested=action, movement=None, reason="exact",
                                     attempts=[dict(action=action, error=None)]))
    batch["history"].update(orders=2, produced=[7])
    log = boundary.log_after(proposal["before"]["log"], [[1, order], [1, wire.END]])
    for edge in ("after", "after_ai", "proposal"):
        batch[edge].update(log_len=7, log=log)
    proposal["after"]["log"] = terminal["before"]["log"] = terminal["after"]["log"] = log
    row["coverage"].update(requested=dict(produce=1, end_turn=3), covered=dict(produce=1, end_turn=3),
                           produce={"formation:archer:1": 1}, decisions=4)
    row["ttm_detail"]["counters"].update(successful_orders=7, replay_applied=4, replay_requested=4)
    assert engineering_pairs.verify(*panel)["replay"]["decisions"] == 31
    action["city"] = 8
    batch["history"]["produced"] = [8]
    with pytest.raises(ValueError, match="log"):
        engineering_pairs.verify(*panel)


def test_extra_eligible_seat_on_clocked_opening_even_when_successor_is_unchanged(clocked, monkeypatch):
    # The Rust engineering fixture asserts both majors alive, Free Cities dormant
    # at every replay selection, including after orders that can affect survival.
    monkeypatch.setattr(replay_receipts, "_tags", lambda: {"end_turn", "move"})
    record = clocked[1][1]
    row, events = record["row"], record["events"]
    step = next(e for e in events if e["status"] == "replay_batch")
    batch = step["resources"][0]["after"]
    move = dict(type="move", unit=1, to=[1, 1])
    batch["requests"].insert(0, dict(requested=move, reason="exact", movement=None,
                                      attempts=[dict(action=move, error=None)]))
    batch["history"]["orders"] += 1
    row["coverage"]["decisions"] += 1
    for field in ("covered", "requested"):
        row["coverage"][field]["move"] = 1
    counts = row["ttm_detail"]["counters"]
    for field in ("replay_requested", "replay_applied", "successful_orders"):
        counts[field] += 1
    log = boundary.log_after(step["before"]["log"], [[0, move], [0, wire.END]])
    step["after"]["log"] = events[events.index(step)+1]["before"]["log"] = log
    for edge in ("proposal", "after_ai", "after"):
        batch[edge].update(log=log, log_len=2)
    for e in events:
        if e["status"] == "replay_batch" and e is not step:
            for edge in ("before", "after", "after_ai", "proposal"):
                e["resources"][0]["after"][edge]["log_len"] += 1
    engineering_pairs.verify(*clocked, clocked=True)
    batch["end_turn_alive"][2] = True
    with pytest.raises(ValueError, match="engineering.*eligibility"):
        engineering_pairs.verify(*clocked, clocked=True)
