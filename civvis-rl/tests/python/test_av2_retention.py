"""Synthetic Task 27 observer inputs only. No campaign files or simulator."""

import json

import pytest

from scripts.av2 import causes, retention


def event(status, turn, action, **fields):
    return dict(status=status, turn=turn, action=action, resources=[
        dict(field=name, before=before, after=after) for name, (before, after) in fields.items()])


def fixture(key, *, native=2, menu=2, attacks=0, covered=0, lead=False):
    row = dict(schema="av2.outcome/1", run_sha256="a"*64, key=key, variant="M", executor="L")
    for arm, verdict in (("native", native), ("ttm", menu)):
        turn = 251 if verdict == 2 else 75
        winner = None if verdict == 2 else 1-key["seat"] if verdict == 1 else key["seat"]
        end = dict(alive=[True, True], score=[30, 20], cities=[3, 1], growth=[10, 4],
                   spend=[800, 0], power=[50, 900])
        row[arm] = dict(verdict=verdict, winner=winner, turn=turn,
                        **{k: end[k] for k in ("score", "power", "cities")})
        points = []
        for h in (25, 50, 100, 150, 250):
            live = dict(end, power=[20 if h == 25 or arm == "native" else 30 if lead else 10, 900],
                        spend=[100 if arm == "native" else 0, 0])
            points.append(dict(horizon=h, at_risk=h <= turn, terminal=h >= min(turn, 250),
                               **(end if h >= min(turn, 250) else live)))
        row[arm+"_detail"] = dict(
            turns=min(turn, 250), snapshots=points, **{k: end[k] for k in ("alive", "growth", "spend")},
            counters=dict(teacher_gold_milli=500, teacher_faith_milli=300,
                          opponent_gold_milli=0, opponent_faith_milli=0))
    row["coverage"] = dict(requested={"produce": 9, "buy": 7}, covered={"produce": 2})
    counts = row["ttm_detail"]["counters"]
    counts.update({"production.advanced": 1, "production.view.site_absent": 3,
                   "production.view.item_absent": 2, "production.real.site_absent": 1,
                   "production.repeat_city": 4, "production.real.item_absent": 2,
                   "production.family.unit": 3, "production.family.district": 3, "production.family.wonder": 2,
                   "production.cross.unit.exact.exact.partial": 3,
                   "production.cross.district.exact.site_absent.unlisted": 2,
                   "production.cross.district.site_absent.site_absent.unlisted": 1,
                   "production.cross.wonder.item_absent.item_absent.view_unavailable": 2})
    if attacks:
        row["coverage"]["requested"].update(attack=attacks, ranged=4)
        row["coverage"]["covered"].update(attack=covered, ranged=3 if lead else 4)
        counts["attack.miss_birth.buy"] = attacks - covered
    change = dict(type="government", government="chiefdom")
    orders = [[key["seat"], change], [key["seat"], dict(type="move")]]
    events = [
        event("request", 1, dict(type="end_turn"), request=(None, dict(
            kind="end_turn", step=3, primary="advanced", legacy_covered=False))),
        event("native_first_log", 5, orders[1][1], entry=orders),
        event("request", 5, change, request=(None, dict(
            kind="government", step=9, primary="family", legacy_covered=False))),
        event("request", 10, dict(type="buy"), request=(None, dict(
            kind="buy", step=12, primary="family", legacy_covered=False))),
        event("request", 15, dict(type="produce"), request=(None, dict(
            kind="produce", step=20, primary="unlisted", legacy_covered=False)),
            production=(None, dict(family="district", view="site_absent", real="exact"))),
    ]
    for i in range(attacks):
        strike = event("request", 26+i, dict(type="attack"), request=(None, dict(
            kind="attack", step=40+i, primary="exact" if i < covered else "missing",
            legacy_covered=i < covered)))
        strike["units"] = [dict(field="birth_source", before=dict(kind="buy"), after=None)]
        events.append(strike)
    events.append(event("counterfactual", 5, change, summary=(row["ttm"], dict(row["ttm"], score=[12, 4]))))
    chain = dict(key=key, run_sha256=row["run_sha256"], arm="M", events=events,
                 comparison=dict(first=3, consequential=9, native_order_prefix=17, gate="family",
                                 step=9, terminal_changed=True, terminal_board_changed=True))
    return row, chain


def panel():
    keys = iter(causes.keys(fog_only=True))
    yield fixture(next(keys), native=0)  # No requests
    yield fixture(next(keys), native=0, menu=1, attacks=2, covered=2, lead=True)
    yield fixture(next(keys), native=0, attacks=3, covered=1)
    yield fixture(next(keys), native=4, menu=0)  # Same board winner, replacement military win
    yield fixture(next(keys), native=0, menu=0)
    for key in keys:
        yield fixture(key)
    yield fixture(next(causes.keys()), native=0)  # Full mode, same seed and seat


def reduce_panel(items):
    audit = retention.Audit()
    for row, chain in items:
        audit.add(row, chain)
    return audit.result()


def test_paired_verdict_transitions_and_denominators_are_independent_of_order():
    result = reduce_panel(panel())
    assert json.loads(json.dumps(result, allow_nan=False)) == reduce_panel(reversed(list(panel())))
    assert result["panel"] == dict(pairs=100, maps=50, native_military=4, menu_military=2,
                                   lost=3, retained=1, replacement=1)
    assert [c["melee"] for c in result["cases"]] == ["no_requests", "fully_covered", "with_misses"]
    assert [c["coverage"]["attack"] for c in result["cases"]] == [[0, 0], [2, 2], [3, 1]]
    assert result["replacements"][0]["N"]["verdict"] == 4
    groups = result["groups"]
    assert groups["all"]["pairs"] == 100
    assert groups["zero_misses"]["maps"] == 1 and groups["zero_misses"]["pairs"] == 2
    assert groups["lost"]["coverage"]["attack"] == [5, 3]
    assert groups["lost"]["M_verdicts"] == {"1": 1, "2": 2}
    assert groups["with_misses"]["missed_melee_by_birth"] == {"buy": 2}
    assert groups["no_requests"]["coverage"]["ranged"] == [0, 0]
    assert groups["fully_covered"]["coverage"]["ranged"] == [4, 3]


def test_early_reversals_and_terminal_carry_keep_the_teacher_first_in_both_seats():
    report = reduce_panel(panel())
    case = report["cases"][1]
    assert report["horizons"] == [25, 50, 100, 150, 250]
    assert case["M"]["power"] == [20, 30, 50, 50, 50]
    assert case["N"]["gold_milli"] == 500 and case["N"]["faith_milli"] == 300
    assert case["first"]["snapshot"] == dict(cities=None, growth=None, spend=25, power=50)
    group = report["groups"]["zero_misses"]
    assert group["at_risk"]["both"] == [2, 2, 0, 0, 0]
    assert group["power"]["M"] == [20, 20, 30, 30, 50]
    assert group["power"]["M_lower"] == [0, 1, 1, 1, 0]
    assert group["power"]["M_higher"] == [0, 1, 0, 0, 0]
    assert report["counterexamples"]["zero_misses_M_power_higher"][1] == [[10000, 1]]


def test_distinguish_successful_orders_requests_sampled_production_and_toggle():
    case = reduce_panel(panel())["cases"][2]
    first = case["first"]
    assert first["log"]["prefix"] == 17 and first["log"]["M"][1]["type"] == "move"
    assert first["request"]["step"] == 3 and first["request"]["primary"] == "advanced"
    assert first["consequential"]["step"] == 9 and first["consequential"]["turn"] == 5
    assert first["consequential"]["action"]["government"] == "chiefdom"
    assert first["sampled_uncovered_buy"] == dict(turn=10, step=12, primary="family")
    assert first["sampled_uncovered_produce"]["turn"] == 15
    assert first["sampled_uncovered_produce"]["view"] == "site_absent"
    assert first["attack_turn"] == 26 and first["missed_attack_turn"] == 27
    assert case["toggle"]["summary_changed"] and not case["toggle"]["verdict_changed"]
    assert case["coverage"]["produce"] == [9, 2]
    assert case["production"]["audited"] == 8
    assert case["production"]["view.site_absent"] == 3 and case["production"]["real.site_absent"] == 1
    assert case["production"]["repeat_city"] == 4
    assert case["production"]["view_by_family"] == dict(district=[3, 0, 3], unit=[3, 0, 0], wonder=[2, 2, 0])


def test_missing_witnesses_are_distinct_from_zero_requests_and_unchanged_toggles():
    items = list(panel())
    row, chain = items[1]
    row["coverage"]["covered"]["ranged"] = 4
    chain["events"] = [e for e in chain["events"] if e["status"] == "request"
                       and e["action"]["type"] != "buy"]
    chain["comparison"]["gate"] = "unknown"
    report = reduce_panel(items)
    case = report["cases"][1]
    assert case["toggle"] is None and case["first"]["log"] is None
    assert case["first"]["sampled_uncovered_buy"] is None and case["coverage"]["buy"] == [7, 0]
    assert report["counterexamples"]["no_strike_requests"] == [[10000, 0]]
    assert report["counterexamples"]["all_strikes_covered_with_melee"] == [[10000, 1]]


@pytest.mark.parametrize("error", ["duplicate", "omitted", "wrong_chain", "mixed_run", "spend", "carry"])
def test_incomplete_or_detached_evidence_fails_closed(error):
    items = list(panel())
    row, chain = items[10]  # Even a key outside the outcome-selected subset matters.
    if error == "duplicate":
        items.append(items[10])
    elif error == "omitted":
        items.pop(10)
    elif error == "wrong_chain":
        chain["key"] = items[11][0]["key"]
    elif error == "mixed_run":
        row["run_sha256"] = chain["run_sha256"] = "b"*64
    elif error == "spend":
        row["ttm_detail"]["counters"]["teacher_gold_milli"] += 1
    else:
        row["ttm_detail"]["snapshots"][-1]["growth"] = [5, 6]
    with pytest.raises(ValueError):
        reduce_panel(items)


def test_loss_does_not_establish_a_military_capture():
    rows = list(panel())
    rows[1][0]["ttm"]["winner"] = None  # The eliminated teacher can also lose at the cap.
    report = reduce_panel(rows)
    assert report["cases"][1]["M"]["verdict"] == 1
    assert report["cases"][1]["M"]["winner"] is None
    assert "military loss" not in " ".join(report["notes"])


def test_power_reversal_flags_preserve_carries_but_identify_joint_exposure():
    rows = list(panel())
    rows[0][0]["ttm_detail"]["snapshots"][2]["power"][0] = 60
    report = reduce_panel(rows)
    case = report["cases"][0]
    assert case["N"]["at_risk"] == [True, True, False, False, False]
    assert case["M"]["at_risk"] == [True]*5
    assert case["M"]["terminal"] == [False]*4 + [True]
    counts = report["counterexamples"]
    assert counts["zero_misses_M_power_higher"][2] == [[10000, 0]]
    assert counts["zero_misses_M_power_higher_both_at_risk"] == [[], [[10000, 1]], [], [], []]


def controls():
    from copy import deepcopy
    from scripts.av2 import baseline
    audit = retention.Audit()
    data = {}
    for row, chain in panel():
        audit.add(row, chain)
        key = row["key"]
        if not key["fog_honest"]:
            continue
        for arm in baseline.ARMS:
            outcome = row["ttm"] if arm == "trace" else row["native"]
            data[arm, key["seed"], key["seat"]] = deepcopy(dict(
                condition=arm, seed=key["seed"], seat=key["seat"], ttm=outcome, coverage=row["coverage"]))
    return audit, data


def test_preexisting_controls_count_recoveries_and_replacements_independently():
    audit, controls_by_key = controls()
    groups = audit.historical(controls_by_key)["groups"]
    assert groups["all"]["pairs"] == 100
    assert groups["lost"]["pairs"] == 3 and groups["lost"]["maps"] == 2
    assert groups["zero_misses"]["arms"]["native"]["military"] == [[10000, 0], [10000, 1]]
    assert groups["with_misses"]["arms"]["trace"]["military"] == []
    assert groups["all"]["arms"]["trace"]["military"] == [[10001, 1], [10002, 0]]
    assert [10001, 1] in groups["all"]["arms"]["native"]["board"]
    assert [10001, 1] not in groups["all"]["arms"]["native"]["military"]
    assert groups["zero_misses"]["arms"]["trace"]["board"] == []


@pytest.mark.parametrize("fault", ["absent", "detached", "native", "replay", "coverage", "legacy", "surplus"])
def test_historical_arms_must_match_outside_the_selected_cohort_too(fault):
    audit, index = controls()
    if fault == "absent":
        del index["without_purchases", 10049, 1]
    elif fault == "surplus":
        index["other", 10049, 1] = {}
    elif fault == "detached":
        index["substitute", 10049, 1]["seat"] = 0
    elif fault == "coverage":
        index["trace", 10049, 1]["coverage"]["requested"]["produce"] += 1
    else:
        arm = dict(replay="control", legacy="trace", native="native")[fault]
        index[arm, 10049, 1]["ttm"]["score"][0] += 1
    with pytest.raises(ValueError):
        audit.historical(index)


def test_timing_uses_native_finish_and_only_missed_projected_buys():
    items = list(panel())
    row, chain = items[2]
    attacks = [e for e in chain["events"] if e["status"] == "request" and e["action"]["type"] == "attack"]
    for i, attack in enumerate(attacks):
        attack["turn"] = row["native"]["turn"] + i - 1
    case = reduce_panel(items)["cases"][2]
    assert case["missed_purchase_attacks"] == [
        dict(turn=75, step=41, relative_to_native_end="same_turn"),
        dict(turn=76, step=42, relative_to_native_end="after"),
    ]
    attacks[1]["turn"] = 74
    attacks[2]["units"][0].update(before=dict(kind="move"), after=dict(kind="buy"))
    row["ttm_detail"]["counters"].update({"attack.miss_birth.buy": 1, "attack.miss_birth.move": 1})
    assert reduce_panel(items)["cases"][2]["missed_purchase_attacks"] == [
        dict(turn=74, step=41, relative_to_native_end="before")]


@pytest.mark.parametrize("error", ["origin", "omitted", "covered_only"])
def test_timing_requires_every_missed_purchase_attacker(error):
    items = list(panel())
    row, chain = items[2]
    last = next(e for e in reversed(chain["events"]) if e["status"] == "request")
    if error == "origin":
        last["units"][0]["before"] = None
    elif error == "omitted":
        chain["events"].remove(last)
    else:
        last["resources"][0]["after"]["legacy_covered"] = True
    with pytest.raises(ValueError, match="purchase-linked melee"):
        reduce_panel(items)
