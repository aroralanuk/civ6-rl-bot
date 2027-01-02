"""Three-turn engineering histories for the first newly opened production choice."""
from copy import deepcopy
import gzip
from pathlib import Path

import pytest

from scripts.av2 import causes, continuations, interventions as iv, menu_trials, turn_receipts
import test_av2_engineering_pairs as pairs


def _legacy(seat):
    case = pairs._case("M", seat)
    case["row"].update(variant=iv.LEGACY, run_sha256="a"*64)
    return case


def _menu_log(cases):
    starts = [f"av2_controls start 100123 {arm} seat={seat} fog=true"
              for seat in range(2) for arm in ("N", "L", "N", "L", "N", "V", "N", "V", "N", "R", "N", "R")]
    starts[0] = f"test {menu_trials.TEST} ... " + starts[0]
    rows = ["av2_menu_trials case " + causes.compact(case).decode() for case in cases]
    return "\n".join(["running 1 test", *starts, *rows, "ok",
                      "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 1.0s"])


@pytest.fixture
def menus():
    cases = [pairs._case(name, seat) for seat in range(2) for name in menu_trials.LABELS]
    reference = {(iv.LEGACY, 100123, seat): _legacy(seat) for seat in range(2)}
    return cases, reference


def test_clocked_menu_log_reconciles_with_the_same_unclocked_release(menus):
    cases, reference = menus
    old = menu_trials.analyze(_menu_log(cases), reference)
    pairs._add_clocks([cases])
    before = deepcopy((cases, reference))
    text = _menu_log(cases)
    with pytest.raises(ValueError):
        menu_trials.analyze(text, reference)
    current = menu_trials.analyze(text, reference, clocked=True)
    assert (current["scope"], current["promotion"], current["starts"]) == ("engineering", "HOLD", 24)
    assert len(current["comparisons"]) == 4
    assert current["receipts"] != old["receipts"]
    assert current == dict(old, receipts=[dict(r, evidence=iv.fingerprint(case))
                                         for r, case in zip(old["receipts"], cases, strict=True)])
    choices, _ = menu_trials._trial(cases[0], 0, "M", reference[iv.LEGACY, 100123, 0], clocked=True)
    assert all(d["resources"][-1]["field"] == "seat_clock" for d in choices)
    assert (cases, reference) == before


@pytest.mark.parametrize("value", [None, 0, 1, "false"])
def test_menu_clock_mode_requires_a_boolean(menus, value):
    cases, reference = menus
    if value:
        pairs._add_clocks([cases])
    with pytest.raises(ValueError):
        menu_trials.analyze(_menu_log(cases), reference, clocked=value)


def test_clocked_menu_log_cannot_mix_in_an_unclocked_planner_control(menus):
    cases, reference = menus
    pairs._add_clocks([cases[:-1]])
    with pytest.raises(ValueError, match="clock"):
        menu_trials.analyze(_menu_log(cases), reference, clocked=True)


def test_clock_only_native_difference_still_breaks_continuation_pairing(menus):
    cases, reference = menus
    pairs._add_clocks([cases])
    pairs._change_first_clock(cases[2]["events"])
    # Check the comparison independently. The complete reader now catches
    # the impossible engineering survival flags before comparing histories.
    name = menu_trials.PLANNERS[0]
    names = {name, *continuations.controls(name).values()}
    subset = {c["row"]["variant"]: c for c in cases
              if c["row"]["key"]["seat"] == 0 and c["row"]["variant"] in names}
    with pytest.raises(ValueError, match="native path changed between treatments"):
        continuations._paired(name, subset, menu_trials.engineering_key(0), iv.transcript)
    with pytest.raises(ValueError, match="engineering seat survival"):
        menu_trials.analyze(_menu_log(cases), reference, clocked=True)


@pytest.mark.parametrize("damage", [
    "native_arm", "menu_arm", "native_batch", "ai_batch", "decision", "report", "native_end", "menu_end",
    "duplicate", "position", "detached", "native_survival", "menu_snapshot", "split",
])
def test_menu_trial_validates_both_clocks_before_historical_comparison(damage):
    case = pairs._case("F", 1)
    pairs._add_clocks([[case]])
    events = case["events"]
    if damage in ("native_arm", "menu_arm"):
        for event in events[:7] if damage == "native_arm" else events[7:]:
            if event["status"] not in ("teacher_turn", "terminal"):
                event["resources"].pop()
    elif damage in ("native_batch", "ai_batch", "decision"):
        events[{"native_batch": 4, "ai_batch": 7, "decision": 8}[damage]]["resources"].pop()
    elif damage in ("report", "native_end", "menu_end", "duplicate"):
        event = events[{"report": -1, "native_end": 6, "menu_end": -2, "duplicate": 8}[damage]]
        event["resources"].append(deepcopy(events[8]["resources"][-1]))
    elif damage == "position":
        events[8]["resources"].reverse()
    elif damage == "detached":
        events[8]["resources"][-1]["before"]["alive"][2] = True
    elif damage == "native_survival":
        events[5]["resources"][-1]["after"]["alive"][0] = False
    elif damage == "menu_snapshot":
        case["row"]["ttm_detail"]["snapshots"][-1]["alive"][0] = False
    else:
        case["row"]["native_detail"]["counters"]["ai_turns"] -= 1
    with pytest.raises(ValueError):
        menu_trials._trial(case, 1, "F", _legacy(1), clocked=True)


@pytest.mark.parametrize("damage", ["native_resource", "legacy_offer", "extra_field", "clocked_reference"])
def test_menu_trial_excludes_only_the_appended_clock_from_release_comparison(damage):
    case, reference = pairs._case("M", 0), _legacy(0)
    pairs._add_clocks([[case]])
    if damage == "native_resource":
        case["events"][2]["resources"].insert(0, dict(field="extra", before=None, after=1))
    elif damage == "legacy_offer":
        case["events"][7]["resources"][0]["before"][1]["unit"] += 1
    elif damage == "extra_field":
        case["extra"] = True
    else:
        pairs._add_clocks([[reference]])
    with pytest.raises(ValueError):
        menu_trials._trial(case, 0, "M", reference, clocked=True)


@pytest.mark.parametrize("damage", [
    "reset", "predecessor", "order", "issuer", "ai_counter", "ai_turn", "ai_source",
    "report_counter", "report_plan", "report_before", "report_after", "end_turn", "end_log",
    "end_seat", "end_cause", "end_source", "end_not_observed", "extra_arm",
])
def test_menu_trials_reject_disconnected_trajectory_evidence(damage):
    path = Path(__file__).resolve().parents[1] / "fixtures/av2_founding.jsonl.gz"
    reference, case, _ = [causes.decode(line) for line in gzip.decompress(path.read_bytes()).splitlines()]
    events = case["events"]
    start, move, ai, report, end, last = (events[i] for i in (7, 10, 15, 16, 22, 23))
    assert (ai["status"], report["status"], end["status"]) == ("ai_batch", "teacher_turn", "terminal")
    if damage == "reset":
        start["before"] = start["after"]
    elif damage == "predecessor":
        move["before"] = start["before"]
    elif damage == "order":
        events[8]["after"] = move["before"]
    elif damage == "issuer":
        ai["seat"] = 1
    elif damage == "ai_counter":
        ai["decision"] -= 1
    elif damage == "ai_turn":
        ai["turn"] = 1
    elif damage == "ai_source":
        ai["source"] = "proposal"
    elif damage == "report_counter":
        report["decision"] += 1
    elif damage == "report_plan":
        report["plan"] = 1
    elif damage == "report_before":
        report["before"] = start["before"]
    elif damage == "report_after":
        report["after"] = start["before"]
    elif damage == "end_turn":
        end["turn"] = 3
    elif damage == "end_log":
        for event in (end, last):
            for side in ("before", "after"):
                event[side]["log"] = start["after"]["log"]
    elif damage == "end_seat":
        end["seat"] = 0
    elif damage == "end_cause":
        end["end_cause"] = "finished"
    elif damage == "end_source":
        end["source"] = "ai_log"
    elif damage == "end_not_observed":
        end["origin"] = "reconstructed"
    else:
        events.append(dict(last, arm="N"))
    with pytest.raises(ValueError):
        menu_trials._trial(case, 1, case["row"]["variant"], reference)


@pytest.mark.parametrize("damage", ["early_report", "ignore_end", "counter", "offset", "cap", "cause",
                                   "plan", "noop", "role", "stamp", "shape", "report_choice"])
def test_automatic_boundaries_cannot_replace_or_reorder_steps(damage):
    path = Path(__file__).resolve().parents[1] / "fixtures/av2_founding_m.jsonl.gz"
    with gzip.open(path) as stream:
        case = causes.decode(next(stream))
    events, row = case["events"], case["row"]
    automatic, ai, report = events[11:14]
    assert automatic["source"] == "automatic" and automatic["action"] == {"type": "end_turn"}
    turn_receipts.validate_path(row, events)
    if damage == "early_report":
        events[12:14] = [report, ai]
        report.update(sequence=5, before=ai["before"], after=ai["before"])
        ai.update(sequence=6)
    elif damage == "ignore_end":
        automatic["action"] = {"type": "fortify", "unit": 1}
    elif damage == "counter":
        automatic["decision"] += 1
    elif damage == "offset":
        automatic["order_offset"] = 0
    elif damage == "cap":
        row["ttm"]["turn"] = events[-2]["turn"] = 3
    elif damage == "cause":
        automatic["end_cause"] = "turn_cap"
    elif damage == "plan":
        events[-2]["plan"] = 1
    elif damage == "noop":
        automatic["after"] = ai["before"] = automatic["before"]
    elif damage == "role":
        automatic["seat"] = 1
    elif damage == "stamp":
        automatic["after"]["log"] = ai["before"]["log"] = "fnv1a64:0"
    elif damage == "shape":
        del automatic["action"]
    else:
        report["refused"] = False
    with pytest.raises(ValueError):
        turn_receipts.validate_path(row, events)


def test_terminal_before_first_decision_has_no_teacher_report():
    path = Path(__file__).resolve().parents[1] / "fixtures/av2_founding.jsonl.gz"
    with gzip.open(path) as stream:
        case = causes.decode(next(stream))
    events, row = case["events"], case["row"]
    assert events[7]["status"] == "ai_batch" and events[7]["seat"] == 0
    end = events[-2]
    end.update(sequence=1, decision=0, turn=1, end_cause="finished",
               before=events[7]["after"], after=events[7]["after"])
    events[8:] = [end]
    row["ttm"].update(turn=1, verdict=1, winner=0)
    row["ttm_detail"].update(end_cause="finished", replans=0)
    row["coverage"].update(turns=0, decisions=0)
    turn_receipts.validate_path(row, events)
    assert iv.transcript(case) == ([], {})


def test_founding_refresh_changes_the_first_order_at_the_same_pending_menu():
    path = Path(__file__).resolve().parents[1] / "fixtures/av2_founding.jsonl.gz"
    archived, revised, peer = [causes.decode(line) for line in gzip.decompress(path.read_bytes()).splitlines()]
    assert [iv.fingerprint(case) for case in (archived, revised, peer)] == [
        "f0dd979fa3efbccf030b9a86b62607f87afd12d5ed5cda4ce40f2abac91ad2c3",
        "49a080aee678ae8d2fba85b3a7aacecc5070cd73d085604414bf037396ad09de",
        "91dbb13961fe6dc59fdc976ea67e1d2141fadd24362dce82f939ca28094c5c17",
    ]
    key = menu_trials.engineering_key(1)
    iv.check_native_path(iv.native_paths()[100123, 1], key, archived["row"]["native"], archived["events"][:7])
    v, r = menu_trials.PLANNERS
    # _trial compares the native control and validates each reported
    # disposition, budget and actual menu choice against the engine trace.
    old, new, reference = [menu_trials._trial(case, 1, name, archived)
                           for case, name in ((archived, v), (revised, v), (peer, r))]
    split = iv.first_split(old, new)
    assert (split["relation"], split["decision"]) == ("different_choice", 5)
    before, after = split["left"], split["right"]
    assert before["before"] == after["before"]
    assert before["menu"] == after["menu"] and len(after["menu"]) == 5
    assert (before["plan"], after["plan"]) == (2, 3)
    assert before["action"] == {"type": "end_turn"}
    scout = {"type": "produce", "city": 5, "item": {"unit": "scout"}}
    assert after["action"] == scout == before["menu"][2]
    assert [e["turn"] for e in old[0] if e["action"] == scout] == [2]
    assert [e["turn"] for e in new[0] if e["action"] == scout] == [1]
    assert new[0][5]["queues"] == [{"field": "5", "before": [], "after": [scout["item"]]}]
    first = new[1][1]
    assert (first["plans"], first["rollbacks"], first["commits"], first["synthetic"]) == (3, 2, 1, 0)
    assert [d for d in first["ledger"] if d["status"] == "production_opened"] == [
        dict(plan=2, offset=2, action=before["action"], status="production_opened")]
    assert iv.first_split(new, reference) == dict(relation="matched_choices", decisions=10)
    assert revised["events"][-1]["after"] == peer["events"][-1]["after"]
    assert archived["events"][-1]["after"]["game"] != revised["events"][-1]["after"]["game"]
    assert archived["row"]["ttm"] == revised["row"]["ttm"] == peer["row"]["ttm"]


def _capped_histories():
    # Keep all 36 current cases and only the eight different earlier ones.
    # The control commitment was computed from the prior release (a14ebc1).
    root = Path(__file__).resolve().parents[2]
    path = root / "results/action_v2/founding-1ede8900778d/predictions.json"
    assert causes.sha(path) == "1ede8900778d95a93fd385e3d2b0e8015407b5aa33e553b1c536d565ac3d60ac"
    forecast = causes.unique((tuple(r["key"]), r) for r in causes.read(path)["refreshes"])

    def keyed(case):
        row = case["row"]
        return (row["variant"], row["key"]["seed"], row["key"]["seat"]), case

    with gzip.open(root / "tests/fixtures/av2_founding_m.jsonl.gz") as stream:
        cases = causes.unique(keyed(causes.decode(next(stream))) for _ in range(36))
        previous = causes.unique(keyed(causes.decode(line)) for line in stream)
    assert previous.keys() == forecast.keys() and len(previous) == 8
    controls = sorted(cases.keys() - forecast.keys())
    assert len(controls) == 28
    assert iv.fingerprint([cases[k] for k in controls]) == (
        "58f46ffacab028f4fda7112ccb80fdc27d8d6b80dc57875f7828a964ebf20c31")
    iv.check_origins(cases)
    for case in (*cases.values(), *previous.values()):
        turn_receipts.validate_path(case["row"], case["events"])
    return cases, previous, forecast


def test_release_comparison_finds_the_eight_changes_despite_identical_verdicts():
    cases, previous, forecast = _capped_histories()
    result = iv.compare_engineering({**cases, **previous}, cases)
    assert result["promotion"] == "HOLD" and result["unchanged"] == 28
    changes = {tuple(r["case"]): r for r in result["changes"]}
    assert changes.keys() == forecast.keys()
    for key, r in changes.items():
        assert r["summary_changed"] is False and r["reports_changed"]
        assert r["first_split"]["relation"] == "different_choice"
        assert r["first_split"]["decision"] == forecast[key]["decision"]
        assert r["first_split"]["left"]["action"] == {"type": "end_turn"}
        assert r["first_split"]["right"]["action"]["type"] == "produce"


def test_release_comparison_ignores_only_timers_and_run_identity():
    cases, _, _ = _capped_histories()
    original, _, _ = _capped_histories()
    row = next(iter(cases.values()))["row"]
    row["run_sha256"] = "a"*64
    row["ttm_detail"]["wall_ns"] += 1
    result = iv.compare_engineering(original, cases)
    assert result["unchanged"] == 36 and result["changes"] == []
    assert result["previous_sha256"] == result["current_sha256"]
    # Even when every submitted action matches, an unanticipated terminal
    # change must be visible. Input validation is the release reader's job.
    row["ttm"]["score"][0] += 1
    [change] = iv.compare_engineering(original, cases)["changes"]
    assert change["summary_changed"] and change["first_split"]["relation"] == "matched_choices"


def test_release_comparison_rejects_incomplete_or_mismatched_controls():
    cases, _, _ = _capped_histories()
    prior, _, _ = _capped_histories()
    with pytest.raises(ValueError, match="grid"):
        iv.compare_engineering({}, cases)
    row = next(iter(cases.values()))["row"]
    row["native_detail"]["counters"]["ai_turns"] += 1
    with pytest.raises(ValueError, match="native control"):
        iv.compare_engineering(prior, cases)
    row["native_detail"]["counters"]["ai_turns"] -= 1
    row["key"]["seat"] = 1
    with pytest.raises(ValueError, match="control"):
        iv.compare_engineering(prior, cases)


def test_capped_menu_matches_the_eight_pre_run_forecasts_and_28_controls():
    cases, previous, forecast = _capped_histories()
    end = {"type": "end_turn"}
    for k, expected in forecast.items():
        assert iv.fingerprint(previous[k]) == expected["previous"]
        old, new = (iv.verified_transcript(panel[k]) for panel in (previous, cases))
        i, t, p = (expected[field] for field in ("decision", "turn", "plan"))
        split = iv.first_split(old, new)
        assert (split["relation"], split["decision"]) == ("different_choice", i)
        a, b = split["left"], split["right"]
        assert a["before"] == b["before"] == expected["before"]
        assert a["menu"] == b["menu"] == expected["menu"]
        assert (a["action"], a["plan"], b["plan"]) == (end, p, p + 1)
        assert iv.fingerprint(a["proposal"]) == expected["first_plan"]
        assert iv.proposal(new[1], t, p) == [
            *a["proposal"][:-1], dict(a["proposal"][-1], status="production_opened")]
        scout = dict(type="produce", city=expected["city"], item={"unit": "scout"})
        assert b["action"] == scout == b["menu"][b["index"]]
        assert [e["turn"] for e in old[0] if e["action"] == scout] == [t + 1]
        assert new[0][i]["queues"] == [dict(field=str(scout["city"]), before=[], after=[scout["item"]])]
        following = new[0][i + 1]["automatic_before"][0]
        assert (following["turn"], following["source"], following["action"]) == (t, "automatic", end)
        assert following["before"] == new[0][i]["after"] and not following["refused"]
        assert len(new[0]) == len(old[0]) == 9
        assert cases[k]["row"]["ttm"] == previous[k]["row"]["ttm"]
        assert cases[k]["events"][-1]["after"]["game"] != previous[k]["events"][-1]["after"]["game"]
        peer = cases[k[0].replace("-V-", "-R-"), k[1], k[2]]
        assert iv.first_split(new, iv.verified_transcript(peer)) == dict(relation="matched_choices", decisions=9)
        assert cases[k]["events"][-1]["after"] == peer["events"][-1]["after"]


def test_remaining_scout_disagreements_are_on_the_last_permitted_plan():
    cases, _, _ = _capped_histories()
    review = iv.diagnose(cases)
    assert (review["cases"], review["extra_plans"], review["recovered"]) == (36, 38, 32)
    assert sum(c["row"]["coverage"]["decisions"] for c in cases.values()) == 337
    splits = [r for r in review["peer_splits"] if r["relation"] != "matched_choices"]
    assert len(review["peer_splits"]) == 16 and len(splits) == 5
    expected = {(seed, seat, "M-V-0-checkpoint") for seed in iv.SEEDS for seat in range(2)}
    expected.add((100123, 1, "M-V-1-checkpoint"))
    assert {(r["seed"], r["seat"], r["right_variant"]) for r in splits} == expected
    variants = iv.contrast_plan()["variants"]
    for split in splits:
        r, v = split["left"], split["right"]
        assert split["relation"] == "different_choice"
        assert r["before"] == v["before"] and r["menu"] == v["menu"]
        # City IDs are local to a history. One later founding has ID 6.
        assert r["action"] == v["menu"][r["index"]]
        assert r["action"]["type"] == "produce" and r["action"]["item"] == {"unit": "scout"}
        assert v["action"] == {"type": "end_turn"}
        variant = split["right_variant"]
        assert v["plan"] == 1 + variants[variant]["extra"]
