"""Synthetic Task 29 wire records only. No campaign, roster or constructors."""
from copy import deepcopy
from itertools import product

import pytest

from scripts.av2 import causes, screen_starts
from scripts.av2.causes import digest


SEEDS = tuple(range(760100, 760112))


def _seal(spec):
    build, d = spec["build"], spec["design"]
    spec["build_sha256"] = digest(build)
    spec["executor_sha256"] = digest([build["repo_commit"], d["executor"], d["settings"]])
    spec["design_sha256"] = digest(d)
    spec["seed_plan_sha256"] = digest([spec["seeds"], d["study"], d["modes"], d["config"]])
    return digest(spec)


@pytest.fixture(scope="module")
def specs():
    # Rust struct field order, sorted JSON maps. The build and its small M
    # vocabulary stand in for independently authenticated release inputs.
    build = dict(repo_commit="a"*40, clean=True, civvis_commit=causes.PIN, submodule_clean=True,
                 cargo_lock_sha256="b"*64, civvis_lock_sha256="c"*64, scripts_config_sha256="d"*64,
                 binary_sha256="e"*64, rustc="synthetic", platform="fixture", profile="release",
                 rustflags="", features=causes.FEATURES, rules_fingerprint="synthetic")
    draft = causes.read(causes.ROOT / "tools/ttm/tests/fixtures/av2_screen1.json")
    runs = {}
    for panel in draft["panels"]:
        for name, t in draft["variants"].items():
            profile, mode = t["profile"], t.get("mode", "U")
            seats = ["Advanced" if profile == "U" else "Learner", panel["opp"], "Basic"]
            config = dict(players=2, width=28, height=18, max_turns=panel["max_turns"], city_states=0,
                          barbarians=False, map_script="pangaea", speed="online", civs=["Rome", "Rome"],
                          victory="domination", seats=seats, opponents_fog_honest=True, opponent_seed_salt=0,
                          order_cap=64, k_max=512, max_decisions=0)
            settings = dict(contrast_sha256=draft["design_sha256"], intervention_diagnostics=1)
            if profile != "U":
                config.update(order_cap=t["cap"] or 4294967295, k_max=t["k"] or 4294967295)
                settings["teacher"] = {k:t[k] for k in ("extra", "fresh_per_turn", "mode")}
            settings["treatment"] = t
            design = dict(study="screen1", config=config, modes=[True], arms=["N", mode], variant=name,
                          executor=mode, profile=profile, contract="civvis-rl/2",
                          encoder="DominationEncoder" if profile == "M" else "none",
                          vocabulary=["unit:a", "unit:b"] if profile == "M" else [], settings=settings)
            spec = dict(schema="av2.run/1", build=build, build_sha256=None, executor_sha256=None,
                        command="interventions", workers=1, protocol_sha256="1"*64, split_sha256="2"*64,
                        inputs_sha256={}, design=design, design_sha256=None, seeds=list(SEEDS),
                        seed_plan_sha256=None)
            runs[_seal(spec)] = spec
    return dict(sorted(runs.items(), reverse=True))


@pytest.fixture(scope="module")
def markers(specs):
    return [f"av2_controls start {seed} {arm} seat={seat} fog=true"
            for run in sorted(specs)
            for seed, seat in product(SEEDS, (0, 1))
            for _ in range(2 if specs[run]["design"]["config"]["max_turns"] == 100 else 1)
            for arm in specs[run]["design"]["arms"]]


def test_fresh_serial_sweep_matches_every_constructor_in_dispatch_order(specs, markers):
    starts = screen_starts.project(SEEDS, specs)
    assert len(specs) == 112 and len(starts) == len(markers) == 8064
    assert {s["arm"] for s in starts} == set("NULRV")
    pairs = [(run, seed, seat, rep) for run in sorted(specs)
             for seed, seat in product(SEEDS, (0, 1))
             for rep in range(1 if specs[run]["design"]["config"]["seats"][1] == "Basic" else 2)]
    assert len(pairs) == 4032
    for i, (run, seed, seat, rep) in enumerate(pairs):
        native, other = starts[2*i:2*i+2]
        d = specs[run]["design"]
        key = native["key"]
        assert native == dict(run_sha256=run, variant=d["variant"], key=key, arm="N")
        assert other == dict(native, arm=d["executor"])
        assert (key["seed"], key["seat"], key["replicate"]) == (seed, seat, rep)
        assert key["opp"] == d["config"]["seats"][1] and key["fog_honest"] is True
        if rep:
            # Identical adjacent pairs cannot establish which replicate ran.
            assert markers[2*i-2:2*i] == markers[2*i:2*i+2]
            assert starts[2*i-2]["key"]["opponent_seed_salt"] != key["opponent_seed_salt"]
    stderr = "diagnostic\n" + "\n".join(markers) + "\n"
    assert screen_starts.verify(SEEDS, specs, stderr) == 8064
    assert screen_starts.verify(SEEDS, specs, (stderr + "wrote av2_report.json\n").encode()) == 8064


@pytest.mark.parametrize("seeds", [SEEDS[:-1], SEEDS[::-1], SEEDS[:-1] + SEEDS[-2:-1],
                                    SEEDS[:-1] + (float(SEEDS[-1]),), SEEDS[:-1] + (760112,)])
def test_exact_ordered_panel_required(specs, seeds):
    with pytest.raises(ValueError):
        screen_starts.project(seeds, specs)


@pytest.mark.parametrize("fault", ["partial", "extra", "duplicate", "wrong_id"])
def test_one_run_per_template(specs, fault):
    runs = specs.copy()
    run, spec = runs.popitem()
    if fault == "extra":
        runs[run] = spec
        runs["0"*64] = spec
    elif fault == "duplicate":
        copy = deepcopy(next(iter(runs.values())))
        copy["inputs_sha256"] = {"other": "4"*64}
        runs[_seal(copy)] = copy
    elif fault == "wrong_id":
        runs["0"*64] = spec
    with pytest.raises(ValueError):
        screen_starts.project(SEEDS, runs)


@pytest.mark.parametrize("field", ["build_sha256", "design_sha256", "executor_sha256", "seed_plan_sha256"])
def test_inner_commitments_checked_even_with_matching_run_id(specs, field):
    runs = specs.copy()
    spec = deepcopy(runs.popitem()[1])
    spec[field] = "0"*64
    runs[digest(spec)] = spec
    with pytest.raises(ValueError):
        screen_starts.project(SEEDS, runs)


@pytest.mark.parametrize("fault", ["pin", "unclean", "bad_hash", "bad_input", "empty_vocab", "mode"])
def test_internally_consistent_sweep_still_requires_the_registered_contract(specs, fault):
    runs = {}
    for spec in deepcopy(specs).values():
        d = spec["design"]
        if fault == "pin":
            spec["build"]["civvis_commit"] = "0"*40
        elif fault == "unclean":
            spec["build"]["clean"] = False
        elif fault == "bad_hash":
            spec["split_sha256"] = "not a digest"
        elif fault == "bad_input":
            spec["inputs_sha256"] = {"": "0"*64}
        elif fault == "empty_vocab":
            d["vocabulary"] = []
        elif fault == "mode" and d["variant"] == "M":
            d["arms"][1] = d["executor"] = "R"
            d["settings"]["teacher"]["mode"] = d["settings"]["treatment"]["mode"] = "R"
        runs[_seal(spec)] = spec
    with pytest.raises(ValueError):
        screen_starts.project(SEEDS, runs)


@pytest.mark.parametrize("path,value", [
    ("workers", 2), ("workers", True), ("command", "screen"), ("schema", "av2.run/2"),
    ("split_sha256", "3"*64), ("protocol_sha256", "4"*64), ("build.binary_sha256", "5"*64),
    ("inputs_sha256", {"other": "6"*64}), ("seeds", list(SEEDS[::-1])), ("unbound", 0),
    ("design.study", "screen2"), ("design.modes", [False, True]), ("design.modes", [1]),
    ("design.arms", ["N", "M"]), ("design.executor", "V"), ("design.profile", "F"),
    ("design.encoder", "none"), ("design.vocabulary", ["unit:b", "unit:a"]),
    ("design.contract", "civvis-rl/3"), ("design.settings.contrast_sha256", "0"*64),
    ("design.settings.intervention_diagnostics", True), ("design.settings.treatment.automation", 1),
    ("design.settings.teacher.mode", "V"), ("design.settings.teacher.extra", 1),
    ("design.config.seats", ["Advanced", "Random", "Basic"]), ("design.config.max_turns", 250),
    ("design.config.opponent_seed_salt", 1), ("design.config.opponents_fog_honest", False),
    ("design.config.max_decisions", 1), ("design.config.order_cap", 128),
    ("design.config.k_max", 1024), ("design.config.width", 30),
])
def test_rehashed_mixed_or_changed_run_rejected(specs, path, value):
    runs = specs.copy()
    run = next(r for r, s in runs.items() if s["design"]["variant"] == "M"
               and s["design"]["config"]["seats"][1] == "Random")
    spec = deepcopy(runs.pop(run))
    target = spec
    *parents, field = path.split(".")
    for part in parents:
        target = target[part]
    target[field] = value
    runs[_seal(spec)] = spec
    with pytest.raises(ValueError):
        screen_starts.project(SEEDS, runs)


@pytest.mark.parametrize("fault", ["missing", "extra", "reordered", "wrong_seat", "wrong_seed",
                                   "wrong_arm", "fog", "joined", "foreign", "malformed", "prefix", "garbled"])
def test_exact_constructor_markers_required(specs, markers, fault):
    lines = markers.copy()
    if fault == "missing":
        lines.pop()
    elif fault == "extra":
        lines.append(lines[-1])
    elif fault == "reordered":
        lines[:2] = lines[1::-1]
    elif fault == "wrong_seat":
        lines[0] = lines[0].replace("seat=0", "seat=1")
    elif fault == "wrong_seed":
        lines[0] = lines[0].replace(str(SEEDS[0]), str(SEEDS[1]))
    elif fault == "wrong_arm":
        i = next(i for i, line in enumerate(lines) if " R " in line)
        lines[i] = lines[i].replace(" R ", " V ")
    elif fault == "fog":
        lines[0] = lines[0].replace("true", "false")
    elif fault == "joined":
        lines[0] += lines[1]
    elif fault == "foreign":
        lines.append(lines[0].replace("av2_controls", "av2_other"))
    elif fault == "malformed":
        lines.append("av2_controls  start ???")
    elif fault == "prefix":
        lines[0] = "unexpected " + lines[0]
    elif fault == "garbled":
        lines.append(lines[0].replace("av2_controls", "???"))
    with pytest.raises(ValueError):
        screen_starts.verify(SEEDS, specs, "\n".join(lines) + "\n")
