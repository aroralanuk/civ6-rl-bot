"""Synthetic OutcomeRows only. No lab, split or evidence inputs."""

from copy import deepcopy
import json

import pytest

from scripts.av2 import trajectories


def outcome(seat=1, native=101, ttm=25, limit=100):
    key = dict(study="engineering", seed=100123, seat=seat, fog_honest=True, replicate=0,
               opponent_seed_salt=0, opp="Basic", free_cities="Basic", max_turns=limit)
    row = dict(schema="av2.outcome/1", key=key, variant="M", executor="L", run_sha256="a"*64,
               coverage=dict(requested={}, covered={}, produce={}, move_to_progress=0, refusals=[],
                             decisions=0, turns=0, capture_fallbacks=0))
    for arm, turn, name in (("native", native, "N"), ("ttm", ttm, "L")):
        capped = turn == limit + 1
        if capped:
            end = dict(alive=[True, True], score=[13, 7], cities=[2, 1], growth=[6, 3],
                       power=[9.5, 4.0], spend=[1005, 900])
        else:
            end = dict(alive=[False, True], score=[7, 17], cities=[0, 3], growth=[0, 8],
                       power=[0.0, 12.0], spend=[605, 1402])
        row[arm] = dict(turn=turn, winner=None if capped else 1-seat, verdict=2 if capped else 1,
                        score=end["score"], cities=end["cities"], power=end["power"])
        snapshots = []
        for h in (25, 50, 100, 150, 250):
            live = dict(alive=[True, True], score=[h, -1], cities=[1, 1], growth=[3, 2],
                        power=[1.0, 2.5], spend=[h, 2*h])
            terminal = h >= min(turn, limit)
            snapshots.append(dict(horizon=h, terminal=terminal, at_risk=h <= min(turn, limit),
                                  **(deepcopy(end) if terminal else live)))
        row[arm + "_detail"] = dict(
            id=name, turns=min(turn, limit), end_cause="turn_cap" if capped else "finished",
            victory_type="draw" if capped else "military", military_provenance="{}",
            alive=end["alive"], growth=end["growth"], spend=end["spend"], snapshots=snapshots,
            branching=[], overflows=0, caps=0, replans=0, cpu_ns=0, wall_ns=0, counters={})
    return row


def test_every_game_counts_even_after_both_arms_end():
    rows = [outcome(), outcome(seat=0, native=24, ttm=24)]
    original = deepcopy(rows)
    report = trajectories.paired(rows)
    assert rows == original
    assert json.loads(json.dumps(report, allow_nan=False)) == trajectories.paired(rows[::-1])
    assert report["pairs"] == 2 and report["order"] == ["teacher", "opponent"]
    assert report["delta"] == "ttm - native" and report["lead"] == "teacher - opponent"
    assert report["units"]["growth"] == "owned population"
    assert report["units"]["spend"] == "cumulative purchase debits in thousandths of gold plus faith"
    points = report["horizons"]
    assert [p["horizon"] for p in points] == [25, 50, 100, 150, 250]
    assert [p["at_risk"] for p in points] == [
        dict(native=1, ttm=1, both=1), dict(native=1, ttm=0, both=0),
        dict(native=1, ttm=0, both=0), dict(native=0, ttm=0, both=0), dict(native=0, ttm=0, both=0)]
    # Seat 1 is still first. Its native T25 observation precedes the draw.
    assert points[0]["metrics"]["score"]["delta"] == [-9, 9]
    final = points[2]["metrics"]
    assert final == points[3]["metrics"] == points[4]["metrics"]
    assert final["score"] == dict(native=[10, 12], ttm=[7, 17], delta=[-3, 5], lead_delta=-8)
    assert {k: v["delta"] for k, v in final.items()} == dict(
        alive=[-0.5, 0], score=[-3, 5], cities=[-1, 1], growth=[-3, 2.5],
        spend=[-200, 251], power=[-4.75, 4])


def test_at_risk_counts_are_paired_by_game():
    rows = [outcome(), outcome(seat=0, native=24, ttm=101)]
    point = trajectories.paired(rows)["horizons"][1]
    assert point["at_risk"] == dict(native=1, ttm=1, both=0)
    assert all(m["delta"] == [0, 0] and m["lead_delta"] == 0 for m in point["metrics"].values())


def test_cap_before_first_snapshot_is_carried_for_the_whole_panel():
    row = outcome(native=4, ttm=2, limit=3)
    trajectories.validate(row)
    for point in trajectories.paired([row])["horizons"]:
        assert point["at_risk"] == dict(native=0, ttm=0, both=0)
        assert point["metrics"]["alive"]["delta"] == [-1, 0]


def test_full_length_game_keeps_live_turn_150_and_differences_before_rounding():
    row = outcome(native=251, ttm=150, limit=250)
    for arm, debit in (("native", 2**64 - 2), ("ttm", 2**64 - 1)):
        detail = row[arm + "_detail"]
        detail["spend"][0] = debit
        for point in detail["snapshots"]:
            if point["terminal"]:
                point["spend"][0] = debit
    t150, t250 = trajectories.paired([row])["horizons"][-2:]
    assert t150["at_risk"] == dict(native=1, ttm=1, both=1)
    assert t150["metrics"]["score"]["native"] == [150, -1]
    assert t250["at_risk"] == dict(native=1, ttm=0, both=0)
    assert t250["metrics"]["spend"]["delta"] == [1, 502]
    assert t250["metrics"]["spend"]["lead_delta"] == -501


def test_finite_power_means_survive_a_sum_larger_than_float_range():
    rows = [outcome(), outcome(seat=0)]
    for row in rows:
        row["native_detail"]["snapshots"][0]["power"] = [1e308, 0.0]
    power = trajectories.paired(rows)["horizons"][0]["metrics"]["power"]
    assert power["native"] == [1e308, 0.0]
    assert power["delta"] == [-1e308, 12.0]


def test_power_lead_retains_a_small_difference_between_large_role_deltas():
    row = outcome(ttm=101)
    row["native_detail"]["snapshots"][0]["power"] = [0.0, 1.0]
    row["ttm_detail"]["snapshots"][0]["power"] = [1e16, 1e16]
    power = trajectories.paired([row])["horizons"][0]["metrics"]["power"]
    assert power["delta"] == [1e16, 1e16]  # The two rounded values cannot recover the lead.
    assert power["lead_delta"] == 1.0


def test_power_change_rounds_only_after_cancelling_opposite_changes():
    rows = [outcome(ttm=101), outcome(seat=0, ttm=101)]
    for row, initial, final in zip(rows, (1.0, 1e16), (1e16, 0.0)):
        row["native_detail"]["snapshots"][0]["power"] = [initial, 0.0]
        row["ttm_detail"]["snapshots"][0]["power"] = [final, 0.0]
    report = trajectories.paired(rows)
    power = report["horizons"][0]["metrics"]["power"]
    assert power["delta"] == [-0.5, 0.0] and power["lead_delta"] == -0.5
    assert json.loads(json.dumps(report, allow_nan=False)) == trajectories.paired(rows[::-1])


def test_individual_power_leads_can_overflow_with_a_representable_paired_mean():
    rows = [outcome(ttm=101), outcome(seat=0, ttm=101)]
    for row, pair in zip(rows, ([1e308, 0.0], [0.0, 1e308])):
        row["native_detail"]["snapshots"][0]["power"] = pair
        row["ttm_detail"]["snapshots"][0]["power"] = pair[::-1]
    power = trajectories.paired(rows)["horizons"][0]["metrics"]["power"]
    assert power["native"] == power["ttm"] == [5e307, 5e307]
    assert power["delta"] == [0.0, 0.0] and power["lead_delta"] == 0.0


def test_unrepresentable_power_lead_cannot_emit_infinity():
    row = outcome(ttm=101)
    row["native_detail"]["snapshots"][0]["power"] = [1e308, 0.0]
    row["ttm_detail"]["snapshots"][0]["power"] = [0.0, 1e308]
    with pytest.raises(ValueError):
        trajectories.paired([row])


@pytest.mark.parametrize("arm", ["native", "ttm"])
@pytest.mark.parametrize("field", ["alive", "score", "cities", "growth", "spend", "power"])
def test_reject_corrupt_carry_even_beyond_the_cap(arm, field):
    row = outcome()
    values = row[arm + "_detail"]["snapshots"][-1][field]
    values[1] = False if field == "alive" else values[1] + 1
    with pytest.raises(ValueError):
        trajectories.paired([outcome(seat=0), row])


@pytest.mark.parametrize("index,field,bad", [
    (0, "terminal", True), (1, "at_risk", False), (2, "terminal", False),
    (2, "at_risk", False), (3, "at_risk", True), (4, "terminal", False),
    (0, "horizon", 25.0), (1, "horizon", 100), (0, "terminal", 0), (0, "at_risk", 1),
    (0, "alive", [1, True]), (0, "score", [0, False]), (0, "score", [2**63, 1]),
    (0, "cities", [0, -1]), (0, "cities", [2**32, 1]), (0, "growth", [1.0, 2]),
    (0, "growth", [-1, 0]), (0, "growth", [1]), (0, "power", [True, 0]),
    (0, "power", [float("nan"), 0]), (0, "power", [0, float("inf")]), (0, "power", [-1, 0]),
    (0, "spend", [-1, 1]), (0, "spend", [0.25, 0]), (0, "spend", [0, 2**64]),
    (1, "spend", [24, 100]), (1, "spend", [50, 49]), (1, "spend", [1006, 100]),
])
def test_reject_wrong_boundaries_types_and_decreasing_spend(index, field, bad):
    row = outcome()
    row["native_detail"]["snapshots"][index][field] = bad
    with pytest.raises(ValueError):
        trajectories.validate(row)


@pytest.mark.parametrize("fault", ["schema", "missing_arm", "short", "extra", "swapped", "limit",
                                   "turn", "turns", "early_terminal", "live_at_end", "false_risk",
                                   "summary_type", "detail_type"])
def test_reject_malformed_or_mislabeled_outcomes(fault):
    row = outcome()
    points = row["ttm_detail"]["snapshots"]
    if fault == "schema":
        row["schema"] = "av2.outcome/2"
    elif fault == "missing_arm":
        del row["native_detail"]
    elif fault == "short":
        points.pop()
    elif fault == "extra":
        points.append(points[-1])
    elif fault == "swapped":
        points[0], points[1] = points[1], points[0]
    elif fault == "limit":
        row["key"]["max_turns"] = True
    elif fault == "turn":
        row["native"]["turn"] = 102
    elif fault == "turns":
        row["native_detail"]["turns"] = 101
    elif fault == "early_terminal":
        row["ttm"]["turn"] = row["ttm_detail"]["turns"] = 40
    elif fault == "live_at_end":
        points[0]["terminal"] = False
    elif fault == "false_risk":
        points[0]["at_risk"] = False
    elif fault == "summary_type":
        row["ttm"]["cities"][0] = False
    else:
        row["ttm_detail"]["alive"][0] = 0
    with pytest.raises(ValueError):
        trajectories.validate(row)


def test_empty_panel_is_invalid():
    with pytest.raises(ValueError):
        trajectories.paired([])
