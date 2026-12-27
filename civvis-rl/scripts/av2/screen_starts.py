"""Offline constructor accounting for one proposed fresh, serial Task 29 sweep (HOLD).

The caller authorizes the split, authenticates the command, build (including M's
vocabulary), protocol and inputs, establishes freshness and checks each outcome
and use record. No resume or parallel ordering can be inferred here.
"""
from collections.abc import Mapping, Sequence
from hashlib import sha256
import re

from . import interventions
from .causes import FEATURES, PIN, digest, require

_BUILD_FIELDS = [
    "repo_commit", "clean", "civvis_commit", "submodule_clean", "cargo_lock_sha256",
    "civvis_lock_sha256", "scripts_config_sha256", "binary_sha256", "rustc", "platform",
    "profile", "rustflags", "features", "rules_fingerprint",
]
_UNBOUNDED = 2**32 - 1
# Recognize suspect start lines before checking their entire contents. A
# damaged prefix or foreign tag must not make an extra start disappear.
_START = re.compile(r"av2_controls\b|av2_\w+\W*start|\bstart\b.*\bseat=.*\bfog=", re.I)


def _hex(value, size=64):
    return isinstance(value, str) and len(value) == size and re.fullmatch("[a-f0-9]+", value)


def _bindings(spec):
    """Check wire shape once. Every projected run commits to these same inputs."""
    build = spec.get("build")
    require(isinstance(build, dict) and list(build) == _BUILD_FIELDS
            and build["clean"] is True and build["submodule_clean"] is True
            and build["civvis_commit"] == PIN and build["features"] == FEATURES
            and _hex(build["repo_commit"], 40) and all(_hex(v) for k, v in build.items() if k.endswith("_sha256"))
            and build["scripts_config_sha256"] != sha256(b"").hexdigest()
            and all(isinstance(build[k], str) and build[k] for k in ("rustc", "platform", "rules_fingerprint"))
            and isinstance(build["profile"], str) and isinstance(build["rustflags"], str), "invalid build stamp")
    protocol, split, inputs = (spec.get(k) for k in ("protocol_sha256", "split_sha256", "inputs_sha256"))
    require(_hex(protocol) and _hex(split) and isinstance(inputs, dict)
            and all(isinstance(k, str) and k and _hex(v) for k, v in inputs.items())
            and list(inputs) == sorted(inputs), "invalid run inputs")
    return build, protocol, split, inputs


def _design(plan, panel, name, vocabulary):
    # contrasts::design and MenuControl::template. Structs retain field order,
    # while settings and its JSON objects serialize in sorted key order.
    t = plan["variants"][name]
    profile, mode = t["profile"], t.get("mode", "U")
    settings = dict(contrast_sha256=plan["design_sha256"], intervention_diagnostics=1)
    if profile != "U":
        settings["teacher"] = {k: t[k] for k in ("extra", "fresh_per_turn", "mode")}
    settings["treatment"] = dict(sorted(t.items()))
    config = dict(players=2, width=28, height=18, max_turns=panel["max_turns"], city_states=0,
                  barbarians=False, map_script="pangaea", speed="online", civs=["Rome", "Rome"],
                  victory="domination", seats=["Advanced" if profile == "U" else "Learner", panel["opp"], "Basic"],
                  opponents_fog_honest=True, opponent_seed_salt=0, order_cap=t.get("cap", 64) or _UNBOUNDED,
                  k_max=t.get("k", 512) or _UNBOUNDED, max_decisions=0)
    return dict(study=plan["study"], config=config, modes=[True], arms=["N", mode], variant=name,
                executor=mode, profile=profile, contract="civvis-rl/2",
                encoder="DominationEncoder" if profile == "M" else "none",
                vocabulary=vocabulary if profile == "M" else [], settings=settings)


def project(seeds, specs):
    """Return one {run_sha256, variant, key, arm} per planned physical start.

    Supply sorted, independently authorized Screen1 IDs and the complete mapping
    of Rust run digests to decoded RunSpecs, preserving their wire field order.
    """
    require(isinstance(seeds, Sequence), "expected an ordered screen1 sequence")
    seeds = list(seeds)
    plan = interventions.contrast_plan()
    keys = list(interventions.screen_keys(seeds))
    require(seeds == sorted(seeds) and plan["promotion"] == "HOLD", "unexpected screen1 scope or order")
    require(isinstance(specs, Mapping) and len(specs) == 112, "incomplete screen1 sweep")
    vocabulary = None
    for run, spec in specs.items():
        require(isinstance(spec, dict) and digest(spec) == run and isinstance(spec.get("design"), dict),
                "invalid RunSpec or digest")
        if spec["design"].get("profile") == "M":
            vocabulary = spec["design"].get("vocabulary")
    require(isinstance(vocabulary, list) and vocabulary and all(isinstance(v, str) and v for v in vocabulary)
            and len(set(vocabulary)) == len(vocabulary), "invalid M vocabulary")
    build, protocol, split, inputs = _bindings(next(iter(specs.values())))

    # Recreate Inputs::resolve independently. Exact set equality checks even
    # rehashed changes and duplicate treatments under a different run ID.
    expected = {}
    for panel in plan["panels"]:
        for name in plan["variants"]:
            d = _design(plan, panel, name, vocabulary)
            spec = dict(schema="av2.run/1", build=build, build_sha256=digest(build),
                        executor_sha256=digest([build["repo_commit"], d["executor"], d["settings"]]),
                        command="interventions", workers=1, protocol_sha256=protocol, split_sha256=split,
                        inputs_sha256=inputs, design=d, design_sha256=digest(d), seeds=seeds,
                        seed_plan_sha256=digest([seeds, d["study"], d["modes"], d["config"]]))
            expected[digest(spec)] = (name, panel["opp"], d["arms"])
    require(specs.keys() == expected.keys(), "changed, mixed or duplicate screen1 runs")
    return [dict(run_sha256=run, variant=name, key=key.copy(), arm=arm)
            for run, (name, opp, arms) in sorted(expected.items())
            for key in keys if key["opp"] == opp for arm in arms]


def verify(seeds, specs, stderr):
    """Return the number of matching start markers in the complete stderr log.

    Markers expose only seed, arm, seat and fog. Adjacent Random replicate
    pairs are identical, as are some whole runs. Matching their sequence cannot
    establish run, opponent, replicate, salt, successful construction or completion.
    """
    starts = project(seeds, specs)
    if isinstance(stderr, bytes):
        stderr = stderr.decode()
    require(isinstance(stderr, str), "expected stderr text or bytes")
    markers = [line for line in stderr.split("\n") if _START.search(line)]
    require(len(markers) == len(starts), f"expected {len(starts)} constructor markers, found {len(markers)}")
    for i, (start, line) in enumerate(zip(starts, markers, strict=True), 1):
        key = start["key"]
        require(line == f"av2_controls start {key['seed']} {start['arm']} seat={key['seat']} fog=true",
                f"unexpected constructor marker at start {i}")
    return len(starts)
