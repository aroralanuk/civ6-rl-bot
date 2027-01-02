"""Task 22. Synthetic outcomes and the published /2 data only, no simulator."""

from hashlib import sha256
import itertools
import json
from pathlib import Path
import sys

import numpy as np
import pytest

# The wheel suite runs from a temporary directory with no source package on PATH.
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
try:
    from scripts import ttm_stats as stats
    from scripts.av2 import gates, power
finally:
    sys.path.pop(0)


def arm(winner=None, verdict=2, *, horizon=250):
    return dict(winner=winner, verdict=verdict, turn=horizon + 1 if verdict == 2 else 90, score=[30, 20],
                cities=[3, 2], power=[4.5, 3.2])


def records(study, seeds, fog=False, executor="X-L"):
    random = study.endswith("A")
    for seed, seat, rep in itertools.product(seeds, (0, 1), range(6 if random else 1)):
        salt = rep
        if random and study != "A":
            domain = 0xB2 if study == "P-A" else 0xB3
            salt = ((domain << 56) | (seed << 8) | (seat << 4) | rep) ^ seed ^ (1 - seat)
        case = dict(study=study, seed=seed, seat=seat, replicate=rep, fog_honest=fog,
                    opponent_seed_salt=salt, opp="Random" if random else "Basic",
                    free_cities="Basic", max_turns=100 if random or study == "B" else 250)
        yield dict(case=case, executor=executor, contract="civvis-rl/3", max_decisions=0,
                   repo_commit="a" * 40, build="b" * 64, civvis_commit=stats.CIVVIS,
                   profile_sha256="c" * 64, native=arm(seat, 0), ttm=arm(seat, 0))


def registered_rows():
    for study, (fog, executor) in itertools.product(
            "ABCD", [(False, "X-L"), (True, "X-L"), (True, "X-V")]):
        yield from records(study, stats.CALIBRATION if study == "D" else stats.DEV, fog, executor)


def test_within_map_correlation_and_asymmetric_seats():
    rows = list(records("A", stats.DEV))
    for row in rows:
        key = row["case"]
        i, seat = key["seed"] - stats.DEV.start, key["seat"]
        if i < 5:
            row["native"] = arm(1 - seat, 1)
        elif i < 10:
            row["ttm"] = arm(1 - seat, 1)
    result = gates._summarize(rows)
    assert result["registered"] == "INCONCLUSIVE"
    assert result["civvis"]["delta_pp"] == [0, -12, 12]
    assert result["civvis"]["native"] == 540
    assert result["random_inputs"] == 54
    assert result["civvis"]["sign_flip"] == 1
    assert result["civvis"]["mcnemar"] == stats.mcnemar(60, 60)
    assert result["civvis"]["tango_pp"] == [100 * x for x in stats.tango(60, 60, 600)]


def test_zero_candidate_can_pass_registered_d_only():
    rows = list(records("D", stats.CALIBRATION))
    for i, row in enumerate(rows):
        if i >= 10:
            row["native"] = arm()
        row["ttm"] = arm()
    result = gates._summarize(rows)
    assert result["registered"] == "PASS"
    assert "zero menu wins would still yield PASS" in result["warning"]
    assert result["capability"] == "FAIL"
    assert result["checks"]["military_count"] == "FAIL"
    for row in rows:
        row["ttm"] = arm(row["case"]["seat"], 4) if row["native"]["verdict"] == 0 else arm()
    assert gates._summarize(rows)["capability"] == "FAIL"  # All wins peaceful.
    for row in rows:
        row["native"] = row["ttm"] = arm()
    assert gates._summarize(rows)["capability"] == "INCONCLUSIVE"


def test_confirmation_requires_same_pair_retention_even_on_the_same_map():
    rows = list(records("H-C", range(25)))
    for row in rows:
        if row["case"]["seat"] == 0:
            row["ttm"] = arm(0, 4)
        else:
            row["native"] = arm(1, 4)
    result = gates._summarize(rows)
    assert result["registered"] == "PASS" and result["status"] == "FAIL"
    assert result["checks"]["civvis_retention"] == "PASS"
    assert result["checks"]["military_retention"] == "FAIL"
    m = result["military"]
    assert (m["retained"], m["lost"], m["replacement"], m["neither"]) == (0, 25, 25, 0)
    assert m["conditional_retention"] == 0 and m["retention_pp"] == [-25, -25, -25]
    assert m["discordant_maps"] == 25  # Net zero on each map, still discordant.
    assert result["civvis"]["zero_discordance_upper"] == pytest.approx(1 - .05 ** (1 / 25))


@pytest.mark.parametrize("lo,hi,status", [
    (-.10, -.01, "INCONCLUSIVE"), (-.15, -.10, "FAIL"),
    (-.0999999, 0, "PASS"), (0, .10, "INCONCLUSIVE"), (.10, .12, "FAIL"),
])
def test_exact_equivalence_and_directional_boundaries(lo, hi, status):
    wins = np.ones((20, 2), dtype=int)
    checks = gates.checks(wins, wins, [[0, lo, hi]] * 2, [[0, 0, .01], [0, -.01, 0]])
    assert checks["equivalence"] == status
    assert checks["military_delta"] == (status if lo < 0 else "PASS")
    assert checks["civvis_retention"] == "INCONCLUSIVE"
    assert checks["military_retention"] == "FAIL"


def test_confirmation_map_and_point_floors():
    native = np.ones((20, 2), dtype=int)
    positive = [[.01, .01, .01]] * 2

    def evaluate(n, t):
        return gates.checks(n, t, positive, positive)

    assert evaluate(native, native)["military_support"] == "PASS"
    assert evaluate(native[:19], native[:19])["civvis_support"] == "INCONCLUSIVE"
    assert evaluate(native[:1], native[:1] * 0)["civvis_count"] == "FAIL"
    candidate = native.copy()
    candidate[:6] = 0
    assert evaluate(native, candidate)["civvis_count"] == "PASS"  # 14/20 exactly.
    candidate[6] = 0
    assert evaluate(native, candidate)["civvis_count"] == "FAIL"
    candidate[:] = 0
    candidate[:9] = 2
    assert evaluate(native, candidate)["military_support"] == "FAIL"
    candidate[9] = 1
    assert evaluate(native, candidate)["military_support"] == "PASS"


def test_calibration_cannot_rescue_failure_and_can_veto_a_pass():
    decide = gates.adjudicate
    assert decide("PASS", "FAIL", "PASS")["registered"] == "FAIL"
    assert decide("PASS", "INCONCLUSIVE", "PASS")["registered"] == "PASS"
    assert decide("FAIL", "INCONCLUSIVE", "PASS")["registered"] == "FAIL"
    assert decide("PASS", "PASS", "FAIL") == dict(registered="PASS", replication="FAIL")
    with pytest.raises(ValueError):
        decide("PASS", "UNKNOWN", "PASS")


def test_complete_cells_and_numeric_order_preserve_diagnostics():
    rows = list(registered_rows())
    for row in rows:
        if row["case"]["study"] == "B":
            row["ttm"] = dict(arm(horizon=100), score=[1, 20])
    result = gates.registered(reversed(rows))
    assert len(result["cells"]) == 12 and result["status"] == "PASS"
    b = result["cells"]["B/fog/X-V"]
    assert b["registered"] == "DIAGNOSTIC"
    assert b["leads"]["score"] == [-29] * 3 and b["score_diagnostic"] == "WARNING"
    assert gates.exit_code(result["status"]) == 0
    for row in rows:
        if row["case"]["study"] == "D" and row["executor"] == "X-V":
            row["ttm"] = arm()
    result = gates.registered(rows)
    assert result["registered"] == "PASS" and result["replication"] == "FAIL"
    assert result["status"] == "FAIL" and gates.exit_code(result["status"]) == 1
    assert gates.exit_code("INCONCLUSIVE") == 1
    assert gates.exit_code("INVALID") == 2


@pytest.mark.parametrize("field,bad", [
    ("build", "dirty"), ("repo_commit", "a" * 40 + "-dirty"), ("build", "f" * 64),
    ("contract", "civvis-rl/2"), ("profile_sha256", "d" * 64), ("max_decisions", False),
    ("case.fog_honest", 0), ("case.replicate", True), ("case.opponent_seed_salt", 99),
    ("case.free_cities", "Random"), ("case.max_turns", 250), ("case.seat", 2),
    ("ttm.verdict", False), ("native.winner", None), ("ttm.power", [1, np.nan]),
    ("ttm.score", [1, True]), ("executor", "X-V"),
])
def test_invalid_required_values(field, bad):
    rows = list(itertools.islice(registered_rows(), 2))
    target = rows[1]
    if "." in field:
        parent, field = field.split(".")
        target = target[parent]
    target[field] = bad
    with pytest.raises(ValueError, match=field):
        gates.registered(rows)


@pytest.mark.parametrize("winner,verdict", [
    (0, 1), (0, 2), (1, 2), (None, 3), (None, 4), (1, 4), (0, 5), (1, 6),
])
def test_winner_must_be_possible_for_the_teacher_verdict(winner, verdict):
    with pytest.raises(ValueError, match="winner"):
        gates._validate_arm(arm(winner, verdict), 0, 100, "ttm")


def test_elimination_without_winner_and_unfounded_capitals_are_valid():
    gates._validate_arm(arm(None, 1), 0, 100, "native")
    for seat in (0, 1):
        gates._validate_arm(arm(seat, 3), 0, 100, "native")


@pytest.mark.parametrize("limit", [100, 250])
def test_only_cap_draws_require_the_exact_cap(limit):
    draw = arm(horizon=limit)
    gates._validate_arm(draw, 0, limit, "ttm")
    for turn in (90, limit):
        with pytest.raises(ValueError, match="turn"):
            gates._validate_arm(dict(draw, turn=turn), 0, limit, "ttm")
    for verdict in (1, 5, 6):
        gates._validate_arm(arm(None, verdict), 0, limit, "ttm")


@pytest.mark.parametrize("field,bad", [
    ("score", 0.5), ("score", 2**63), ("cities", 1.5), ("cities", -1), ("power", -1),
])
def test_invalid_summary_measurements(field, bad):
    row = arm(horizon=100)
    row[field][0] = bad
    with pytest.raises(ValueError, match=field):
        gates._validate_arm(row, 0, 100, "ttm")


def test_missing_pooled_duplicate_or_mismatched_native():
    rows = list(registered_rows())
    with pytest.raises(ValueError, match="incomplete"):
        gates.registered(rows[:-1])
    with pytest.raises(ValueError, match="incomplete"):
        gates.registered(r for r in rows if r["executor"] != "X-V")
    with pytest.raises(ValueError, match="duplicate"):
        gates.registered([*rows, rows[0]])
    rows[0]["case"]["fog_honest"] = True
    with pytest.raises(ValueError, match="duplicate"):
        gates.registered(rows)
    rows[0]["case"]["fog_honest"] = False
    rows[-1]["native"] = arm()
    with pytest.raises(ValueError, match="native"):
        gates.registered(rows)


def test_historical_reproduction_and_immutable_spec(tmp_path):
    assert gates.main(["historical", "--root", str(tmp_path)]) == 0
    raw = (tmp_path / "historical.json").read_bytes()
    report = json.loads(raw)
    digest = sha256((ROOT / "scripts/av2/gates.json").read_bytes()).hexdigest()
    assert report["gates_sha256"] == digest == gates.GATES_SHA256
    assert report["contract"] == "civvis-rl/2"
    assert report["identical_cells"] == 8
    expected = [
        (335, 109, 321, 102, "FAIL"), (367, 173, 358, 167, "FAIL"),
        (0, 0, 0, 0, "DIAGNOSTIC"), (2, 0, 2, 0, "DIAGNOSTIC"),
        (12, 0, 9, 0, "INCONCLUSIVE"), (18, 1, 14, 1, "FAIL"),
        (29, 0, 26, 0, "PASS"), (49, 3, 43, 3, "INCONCLUSIVE"),
    ]
    for (study, mode), truth in zip(itertools.product("ABCD", ("full", "fog")), expected):
        cell = report["cells"][f"{study}/{mode}/M"]
        c, m = cell["civvis"], cell["military"]
        assert (c["native"], c["candidate"], m["native"], m["candidate"], cell["registered"]) == truth
    assert report["cells"]["C/fog/M"]["military"]["retained"] == 0
    assert report["cells"]["D/full/M"]["capability"] == "FAIL"
    assert gates.main(["historical", "--root", str(tmp_path)]) == 2
    assert (tmp_path / "historical.json").read_bytes() == raw


def test_pilot_and_confirmation_reject_incomplete_rosters_before_inference():
    with pytest.raises(ValueError, match="roster"):
        gates.confirmation([], [])
    with pytest.raises(ValueError, match="roster"):
        power.estimate([], [760000] * 100)
    with pytest.raises(ValueError, match="incomplete"):
        power.estimate([], range(760000, 760100))


def pilot_fixture():
    # Six small aligned cells. A replacement on every other seat in fog V
    # should not alter any of the counterfactual native-only scenarios.
    pilot = {}
    for study, width in (("P-A", 12), ("P-C", 2)):
        for comparison in ("full/X-L", "fog/X-L", "fog/X-V"):
            n = np.zeros((7, width, 2), dtype=np.int8)
            n[:, 0] = 1
            n[0, 1] = 1
            n[1:3, 1, 0] = 1
            t = np.roll(n, 1, axis=1) if comparison == "fog/X-V" else n.copy()
            pilot[study, comparison] = np.stack([n, t])
    return pilot


@pytest.mark.parametrize("maps", [7, 23])
def test_blocked_intervals_match_scalar_on_repeated_occurrences(maps):
    rng = np.random.default_rng(45)
    counts = power._bootstrap_counts(maps)
    draws = np.random.default_rng(0).choice(maps, (10_000, maps))
    np.testing.assert_array_equal(counts, [np.bincount(d, minlength=maps) for d in draws])

    # Sample with replacement from just four pilot maps, then thin per occurrence.
    n = rng.integers(0, 2, size=(4, 12, 2), dtype=np.int8)[rng.integers(4, size=(3, maps))]
    t = np.stack([n * (rng.random(n.shape) < p) for p in (.5, .9)])
    intervals = power._panel_intervals(n, t, counts)
    decisions = power._panel_checks(n, t, counts)
    for i, b in itertools.product(range(2), range(3)):
        native, candidate = n[b], t[i, b]
        diff = candidate - native
        retained = 2 * native * candidate - native
        delta = [stats.interval(diff[..., j]) for j in range(2)]
        retention = [[x / 2 for x in stats.interval(retained[..., j])] for j in range(2)]
        np.testing.assert_array_equal(intervals[i, b], [delta, retention])
        scalar = gates.checks(native.sum(1), candidate.sum(1), delta, retention)
        assert decisions[i][b] == scalar


def test_joint_draws_and_shared_thinning():
    pilot = pilot_fixture()
    draws = np.random.Generator(np.random.PCG64(17)).choice(7, (3, 24))
    batch = next(power._batches(pilot, panels=3, maps=24, block=3))
    for key, (n, variants) in batch.items():
        np.testing.assert_array_equal(n, pilot[key][0, draws])
        np.testing.assert_array_equal(variants["empirical"], pilot[key][1, draws])
        np.testing.assert_array_equal(variants["perfect"], n)
        assert not variants["zero"].any()
        assert np.all(variants["degraded"] <= variants["competent"])
        assert np.all(variants["competent"] <= n)
        for scenario in ("competent", "degraded"):
            kept = variants[scenario]
            assert np.all(kept[..., 1] <= kept[..., 0])
            assert np.all(kept[..., 0][n[..., 1] == 1] == kept[..., 1][n[..., 1] == 1])
            if key[1] == "fog/X-V":
                np.testing.assert_array_equal(kept, batch[key[0], "fog/X-L"][1][scenario])
        # Duplicated pilot draws must have fresh uniforms per occurrence.
        wins = variants["degraded"][..., 0, 0]
        assert any(len(set(wins[draws == i])) > 1 for i in range(7))


def test_mock_power_is_reproducible_reports_mcse_and_each_degraded_cell():
    pilot = pilot_fixture()
    result = power._simulate(pilot, panels=7, maps=30, block=3)
    repeat = power._simulate(pilot, panels=7, maps=30, block=5)
    assert result == repeat
    json.dumps(result, allow_nan=False)
    assert result["status"] == "INCONCLUSIVE" and result["reasons"]
    scenarios = result["scenarios"]
    assert scenarios["perfect"]["joint"]["pass_rate"] == 1
    assert scenarios["empirical"]["joint"]["pass_rate"] == 0
    assert scenarios["zero"]["joint"]["pass_rate"] == 0
    assert scenarios["empirical"]["marginal"]["P-C/fog/X-V"]["reasons"]["military_retention FAIL"]
    for cell, estimates in result["pilot"].items():
        assert estimates["civvis"]["native_maps"] == 7
        assert estimates["civvis"]["delta"]["half_width_pp"] >= 0
        bad = scenarios["degraded"]["marginal"][cell]
        single = result["individual"][cell]
        assert single["non_pass_rate"] == (7 - bad["passes"]) / 7
        assert single["mcse"] == bad["mcse"]
        for peer, rate in single["marginal"].items():
            case = "degraded" if peer == cell else "competent"
            assert rate == scenarios[case]["marginal"][peer]
        assert single["joint"]["pass_rate"] <= bad["pass_rate"]
        assert scenarios["zero"]["marginal"][cell]["passes"] == 0
    rate = scenarios["competent"]["joint"]
    p = rate["pass_rate"]
    assert rate["mcse"] == pytest.approx(np.sqrt(p * (1 - p) / 7))


def test_sparse_pilot_blocks_power_and_preserves_failure_reasons():
    pilot = pilot_fixture()
    pilot["P-C", "full/X-L"][:] = 0
    report = power._simulate(pilot, panels=2, maps=25, block=2)
    assert report["status"] == "INCONCLUSIVE"
    assert "P-C/full/X-L" in " ".join(report["reasons"])
    cell = report["scenarios"]["perfect"]["marginal"]["P-C/full/X-L"]
    assert cell["reasons"]["military_support INCONCLUSIVE"] == 2
    assert cell["inconclusive"] == 2


def test_locked_design_and_settings():
    assert gates.SPEC["power"]["panels"] == 2000
    assert gates.SPEC["confirmation"]["maps"] == 500
    assert gates.SPEC["power"]["pilot_maps"] == 100
    with pytest.raises(TypeError):
        gates.SPEC["power"]["panels"] = 2000
    with pytest.raises(TypeError):
        gates.SPEC["bootstrap"]["quantiles"][0] = .025


def test_registered_cli_diagnostic_cannot_rescue_a_failure(tmp_path, capsys):
    rows = list(registered_rows())
    rows.extend(dict(r, executor="X-R") for r in list(rows) if r["executor"] == "X-V")
    for row in rows:
        if row["case"]["study"] == "C" and row["executor"] == "X-V":
            row["ttm"] = arm()
    path = tmp_path / "pairs.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    assert gates.main(["registered", str(path)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["registered"] == "FAIL" and result["replication"] == "PASS"
    assert result["cells"]["C/fog/X-R"]["status"] == "DIAGNOSTIC"
    assert result["cells"]["C/fog/X-V"]["registered"] == "FAIL"
    path.write_text('{"case": null, "case": null}\n')
    assert gates.main(["registered", str(path)]) == 2
    assert "integrity HOLD" in capsys.readouterr().err


def test_pilot_salts_depend_on_domain_seat_and_replicate():
    pairs = list(records("P-A", [760001, 760010]))
    rosters = {"P-A": {760001, 760010}}
    inputs = set()
    for row in pairs:
        key = row["case"]
        gates._validate_case(key, rosters)
        inputs.add(key["opponent_seed_salt"] ^ key["seed"] ^ (1 - key["seat"]))
    assert len(inputs) == 24 and {x >> 56 for x in inputs} == {0xB2}
    for bad in (0, pairs[1]["case"]["opponent_seed_salt"], next(iter(inputs))):
        with pytest.raises(ValueError, match="salt"):
            gates._validate_case(dict(pairs[0]["case"], opponent_seed_salt=bad), rosters)


def test_aspirations_are_not_extra_gates():
    rows = list(records("C", stats.DEV))
    for i, row in enumerate(rows):
        if i % 10 >= 8:
            row["ttm"] = arm(row["case"]["seat"], 4)
    result = gates._summarize(rows)
    assert result["status"] == "PASS" and result["military"]["count_ratio"] == .8
    assert result["aspirations"] == {"gap": True, "military": False}
