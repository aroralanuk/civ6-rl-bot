"""Offline constructor accounting for one proposed fresh, serial Task 29 sweep (HOLD).

The caller authorizes the split, authenticates the command, build (including M's
vocabulary), protocol and inputs, establishes freshness and checks each outcome
and use record. No resume or parallel ordering can be inferred here.
"""
from collections.abc import Mapping, Sequence
from hashlib import sha256
import re

from . import interventions
from .causes import FEATURES, PIN, compact, digest, require

_BUILD_FIELDS = [
    "repo_commit", "clean", "civvis_commit", "submodule_clean", "cargo_lock_sha256",
    "civvis_lock_sha256", "scripts_config_sha256", "binary_sha256", "rustc", "platform",
    "profile", "rustflags", "features", "rules_fingerprint",
]
_PREFIX = b"av2_screen1 start "
# Recognize suspect start lines before checking their entire contents. A
# damaged prefix or foreign tag must not make an extra start disappear.
_START = re.compile(r'av2_screen|"(?:run_sha256|opponent_seed_salt)"|'
                    r'av2_controls\b|av2_(?:\w+\W*|\S+\s*)start|\bstart\b.*\bseat=.*\bfog=', re.I)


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
    first = next(iter(specs.values()))
    require(isinstance(first, dict), "invalid RunSpec")
    build, protocol, split, inputs = _bindings(first)
    # This proves consistency across the sweep, never the authenticity of
    # these inputs. The outcome reducer also requires external commitments.
    runs = interventions.screen_manifests(
        seeds, ((run, compact(spec)) for run, spec in specs.items()), build_sha256=digest(build),
        protocol_sha256=protocol, split_sha256=split, inputs_sha256=inputs, workers=1)
    ordered = sorted((run, name, opp) for opp, entries in runs.items() for name, run in entries.items())
    return [dict(run_sha256=run, variant=name, key=key.copy(), arm=arm)
            for run, name, opp in ordered for key in keys if key["opp"] == opp
            for arm in ("N", plan["variants"][name].get("mode", "U"))]


def verified_starts(seeds, specs, stderr):
    """Return the exact projection verified against the physical start log.

    Require a complete fresh log. Legacy control lines are ambiguous across
    treatments and RandomAI replicates. A start records an attempted reset,
    independent of whether the arm completed or a result was published.
    """
    starts = project(seeds, specs)
    if isinstance(stderr, bytes):
        stderr = stderr.decode()
    require(isinstance(stderr, str) and stderr.endswith("\n"), "expected complete stderr")
    count = 0
    for line in stderr.split("\n"):
        if not _START.search(line):
            continue
        require(count < len(starts) and line.encode() == _PREFIX + compact(starts[count]),
                f"unexpected constructor marker at start {count+1}")
        count += 1
    require(count == len(starts), f"expected {len(starts)} constructor markers, found {count}")
    return starts


def verify(seeds, specs, stderr):
    """Count verified physical starts, including both arms of each pair."""
    return len(verified_starts(seeds, specs, stderr))
