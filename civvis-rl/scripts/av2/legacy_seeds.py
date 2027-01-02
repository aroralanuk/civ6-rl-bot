"""Reconstruct BASE map schedules without importing the wheel or constructing games."""

import importlib.util
import json
import os
import subprocess
import sys
import tomllib
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
POLICY = json.loads((HERE / "allocations.json").read_text())
HISTORICAL = POLICY["approved"]["task15"]
# The seven ordered generator outputs on the pinned libraries, including all
# 64 menu cases. A changed draw must not silently produce different rosters.
REPLAY_SHA256 = POLICY["approved"]["replay_sha256"]
TRAIN = (100000, 999999)
RESERVED = range(800000, 900000)
MASK = (1 << 64) - 1


def episode_seed(base, row, episode, train=TRAIN):
    """C5 uses an inclusive high endpoint, including for narrowed BASE probes."""
    if any(type(x) is not int or not 0 <= x <= MASK for x in (base, row, episode, *train)):
        raise ValueError("invalid C5 input")
    lo, hi = train
    if hi < lo:
        raise ValueError("invalid training range")
    return lo + _mix(base ^ (row << 32) ^ episode) % (hi - lo + 1)


def _mix(x):
    z = (x + 0x9E3779B97F4A7C15) & MASK
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK
    return z ^ (z >> 31)


def c5_stream(base, rows, episodes):
    """Same arithmetic on uint64 arrays for the large conservative bounds."""
    inputs = np.arange(episodes, dtype=np.uint64) ^ base
    inputs = inputs ^ (np.arange(rows, dtype=np.uint64)[:, None] << 32)
    return set((100000 + _mix(inputs).ravel() % 900000).tolist())


def _git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def _historical(path):
    return _git("show", f"{HISTORICAL}:civvis-rl/{path}")


def _rust_replay(tmp):
    """Prune a copy of the historical lock to proptest's dependency closure."""
    cargo = tmp / "Cargo.toml"
    cargo.write_text("""[package]
name = "custody-replay"
version = "0.0.0"
edition = "2021"
[[bin]]
name = "replay"
path = "legacy_seeds.rs"
[dependencies]
proptest = { version = "=1.11.0", default-features = false, features = ["std"] }
""")
    (tmp / "legacy_seeds.rs").write_bytes((HERE / "legacy_seeds.rs").read_bytes())
    lock = tmp / "Cargo.lock"
    lock.write_bytes(_historical("Cargo.lock"))

    def packages():
        return {(p["name"], p["version"], p["checksum"])
                for p in tomllib.loads(lock.read_text())["package"] if "source" in p}

    locked = packages()
    env = {k: v for k, v in os.environ.items() if not k.startswith("PROPTEST_")}

    def run(command, *flags):
        return subprocess.check_output(
            ["cargo", command, "--offline", "--quiet", "--manifest-path", str(cargo), *flags],
            cwd=ROOT, text=True, env=env,
        )

    run("tree")
    if not packages() <= locked:
        raise ValueError("unlocked replay dependency")
    groups = {}
    for line in run("run", "--locked", "-j1").splitlines():
        name, seed = line.split()
        groups.setdefault(name, []).append(int(seed))
    if len(groups) != 5 or any(len(rows) != 64 for rows in groups.values()):
        raise ValueError("incomplete proptest replay")
    return groups


def _hypothesis_replay(tmp):
    """Keep the exact class source used in Hypothesis's derandomization digest."""
    import hypothesis

    if hypothesis.__version__ != "6.178.0":
        raise ValueError("historical replay requires hypothesis==6.178.0")
    explicit, implicit = [], []

    class ThreeSteps:
        spec = None

        def __init__(self, config, n, num_threads):
            self.episode = -1

        def reset(self, seeds):
            explicit.extend(seeds)
            self.episode += 1
            self.remaining = 3
            return {"cand_count": np.ones(2, dtype=int)}

        def step(self, actions, out=None):
            if not self.remaining:
                seeds = [episode_seed(0, row, self.episode + 1) for row in (0, 1)]
                implicit.extend(seeds)
                self.episode += 1
                self.remaining = 3
            elif any(actions):
                raise ValueError("invalid action")
            else:
                self.remaining -= 1
            batch = {} if out is None else out
            batch["cand_count"] = np.full(2, int(self.remaining > 0))
            return batch

        def state_hash(self):
            return self.remaining

    # Only import the reviewed, immutable historical blob. Remove its sole
    # extension import and substitute the counter above for both environments.
    source = _historical("tests/python/test_hypothesis.py")
    if sha256(source).hexdigest() != "edb2e93e97de5931494538192b6a1e4e87eaef5157e34caffe07fac39c62c6a8":
        raise ValueError("unexpected historical state machine")
    path = tmp / "stateful_replay.py"
    path.write_bytes(source.replace(b"from civvis_rl import VecEnv, new_out_buffers", b""))
    spec = importlib.util.spec_from_file_location("stateful_replay", path)
    module = importlib.util.module_from_spec(spec)
    module.VecEnv = ThreeSteps
    module.new_out_buffers = lambda spec: {}
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
        module.TestVecEnv().runTest()
    finally:
        del sys.modules[spec.name]
    return {"9015e26/explicit": sorted(set(explicit)), "9015e26/implicit": sorted(set(implicit))}


def _isolated_hypothesis(tmp):
    # Hypothesis samples constants from every loaded local module, even with
    # derandomize=True. run_path releases this helper's module before drawing,
    # leaving only the original test visible to the constants collector.
    script = """
import json, runpy, sys
from pathlib import Path
replay = runpy.run_path(sys.argv[1])["_hypothesis_replay"]
print(json.dumps(replay(Path.cwd())))
"""
    return json.loads(subprocess.check_output(
        [sys.executable, "-IB", "-c", script, str(Path(__file__).resolve())],
        cwd=tmp, env={**os.environ, "HYPOTHESIS_STORAGE_DIRECTORY": str(tmp / "hypothesis")},
    ))


# Half-open ranges. Cover the *whole* declared horizon, including rejected
# openings, already completed rows and the readback at (row, episode) = (0, 0).
STREAMS = {
    "early full-range probe fit": (0, 32, 10000),
    "early full-range probe evaluation": (1 << 63, 32, 10000),
    "determinism, all slots through last active row": (0, 50, 10000),
    "wheel, including timed GIL loop (guard required)": (0, 64, 10000),
    "Rust vector tests and C5 reference vectors": (42, 8, 51),
    "Rust differential, 300 steps plus initial": (100600, 8, 301),
    "wheel config": (7, 1, 1),
    "wheel mixed resets": (47, 3, 3),
    "wheel allocator, state machine and actor": (535278, 2, 2),
    "previous full-range probe readback": (219, 1, 1),
}
ADAPTER_SEEDS = (0, 1, 2, 5, 123, 456, 100001, 100137)


def expand(blocks):
    return {s for lo, hi in blocks for s in range(lo, hi)}


def bounded_uses():
    """Conservative engineering reservations, not a claim that every ID ran."""
    ids = set()
    for blocks in POLICY["fixed"].values():
        ids.update(expand(blocks))
    # BASE's dedicated fit/eval blocks. Other reserved learner maps must
    # remain unavailable even to the guard unless a C5 stream needs them.
    ids.update(expand(POLICY["legacy_learner"][1:]))
    # Stream prefixes overlap. The largest base-zero reservation also covers
    # single-vector workers with base=row<<32, all golden and bench constructors.
    for base, rows, episodes in STREAMS.values():
        if base == 0 and rows < 64 and episodes <= 10000:
            continue
        ids.update(c5_stream(base, rows, episodes))
    # Gym and AEC single-game adapters draw from NumPy after an explicit
    # reset, unless a native base was specified. Includes external checkers.
    for seed in ADAPTER_SEEDS:
        ids.add(seed if seed >= TRAIN[0] else TRAIN[0] + seed)
        ids.update(np.random.default_rng(seed).integers(*TRAIN, size=512, endpoint=True).tolist())
    return ids


# Restrict the comparison to inherited schedule sources. Watch entire source
# directories so newly added generators are detected; only explicitly audited
# AV2-only test files added since BASE are exempt.
SOURCES = [
    "crates/env/src/seed.rs", "crates/env/src/vec.rs", "crates/env/src/vec/slot.rs",
    "crates/env/src/config.rs", "crates/env/benches", "crates/env/tests",
    "crates/domination/tests", "crates/domination/src/testing.rs", "crates/domination/src/probes.rs",
    "crates/py/src/config.rs", "crates/py/src/lib.rs", "tests/python", "tools/golden/src",
    "tools/ttm/src/main.rs", "tools/ttm/src/play.rs", "python/civvis_rl", "python/requirements-dev.txt",
    "scripts/rollout_hashes.py", "scripts/determinism.sh", "scripts/portability.sh",
    "scripts/ttm.md", "scripts/bench_scaling.py", "fuzz/FINDINGS.md", "fuzz/fuzz_targets",
]
AUDITED_ADDITIONS = frozenset({
    "crates/domination/tests/av2_memory_privacy.rs",
    "crates/env/tests/av2_trace.rs",
    "tests/python/accord_pairs_cases.py",
    "tests/python/test_av2_accord.py",
    "tests/python/test_av2_baseline.py",
    "tests/python/test_av2_birth_steps.py",
    "tests/python/test_av2_boundary.py",
    "tests/python/test_av2_causes.py",
    "tests/python/test_av2_causes_dispatch.py",
    "tests/python/test_av2_choice.py",
    "tests/python/test_av2_choice_effects.py",
    "tests/python/test_av2_choice_turn.py",
    "tests/python/test_av2_continuation.py",
    "tests/python/test_av2_continuations.py",
    "tests/python/test_av2_controls.py",
    "tests/python/test_av2_custody.py",
    "tests/python/test_av2_deployment.py",
    "tests/python/test_av2_deployment_effects.py",
    "tests/python/test_av2_diagnosis_controls.py",
    "tests/python/test_av2_engineering_pairs.py",
    "tests/python/test_av2_execution.py",
    "tests/python/test_av2_faith.py",
    "tests/python/test_av2_faith_attack.py",
    "tests/python/test_av2_fast.py",
    "tests/python/test_av2_founding.py",
    "tests/python/test_av2_gates.py",
    "tests/python/test_av2_horizon.py",
    "tests/python/test_av2_interventions.py",
    "tests/python/test_av2_menu_trials.py",
    "tests/python/test_av2_purchase_opening.py",
    "tests/python/test_av2_purchase_recheck.py",
    "tests/python/test_av2_purchase_rollouts.py",
    "tests/python/test_av2_purchase_steps.py",
    "tests/python/test_av2_reference.py",
    "tests/python/test_av2_reference_effects.py",
    "tests/python/test_av2_refresh.py",
    "tests/python/test_av2_refresh_controls.py",
    "tests/python/test_av2_replay_fixture.py",
    "tests/python/test_av2_replay_receipts.py",
    "tests/python/test_av2_replay_variants.py",
    "tests/python/test_av2_retention.py",
    "tests/python/test_av2_retry.py",
    "tests/python/test_av2_retry_steps.py",
    "tests/python/test_av2_screen_cadence.py",
    "tests/python/test_av2_screen_control_starts.py",
    "tests/python/test_av2_screen_evidence.py",
    "tests/python/test_av2_screen_pairs.py",
    "tests/python/test_av2_screen_panel.py",
    "tests/python/test_av2_screen_receipts.py",
    "tests/python/test_av2_screen_shards.py",
    "tests/python/test_av2_screen_starts.py",
    "tests/python/test_av2_settler_steps.py",
    "tests/python/test_av2_step_audit.py",
    "tests/python/test_av2_strike.py",
    "tests/python/test_av2_trajectories.py",
    "tests/python/test_av2_turn_receipts.py",
    "tests/python/test_av2_war_timing.py",
    "tests/python/test_purchase_tensors.py",
})


def _changed_schedules(base, blobs):
    candidates = set()
    for args in (
        ("diff", "--name-only", "--relative", base, "--", *SOURCES),
        ("diff", "--cached", "--name-only", "--relative", base, "--", *SOURCES),
        ("ls-files", "--others", "--exclude-standard", "--", *SOURCES),
    ):
        candidates.update(_git(*args).decode().splitlines())
    return sorted(path for path in candidates if path in blobs or path not in AUDITED_ADDITIONS)


def inventory(base, pin):
    """For prepare only. Missing ancestry or generators cannot yield a verified split."""
    _git("merge-base", "--is-ancestor", base, "HEAD")
    if _git("ls-tree", base, "../third_party/CIVVIS").split()[2].decode() != pin:
        raise ValueError("BASE gitlink changed")
    blobs = {}
    for entry in _git("ls-tree", "-r", base, "--", *SOURCES).decode().splitlines():
        info, name = entry.split("\t")
        blobs[name] = info.split()[2]
    changed = _changed_schedules(base, blobs)
    if np.__version__ != "2.5.5" or sys.version_info[:2] != (3, 12):
        raise ValueError("use Python 3.12 and numpy==2.5.5")
    with TemporaryDirectory() as work:
        tmp = Path(work)
        replay = _rust_replay(tmp)
        replay.update(_isolated_hypothesis(tmp))
    reserved = {name: len(set(ids).intersection(RESERVED)) for name, ids in replay.items()}
    burns = bounded_uses()
    for ids in replay.values():
        burns.update(ids)
    protected = expand(POLICY["legacy_learner"]) - burns
    return {
        "source": "BASE", "changed_schedules": changed, "base_blobs": blobs,
        "task15": HISTORICAL, "versions": {"numpy": np.__version__, "python": sys.version.split()[0],
                                          "hypothesis": "6.178.0", "proptest": "1.11.0"},
        "task15_sha256": {p: sha256(_historical(p)).hexdigest() for p in (
            "Cargo.lock", "crates/env/tests/props.rs", "crates/domination/tests/props.rs",
            "tests/python/test_hypothesis.py")},
        "proptest_rng": {"env": 100415, "domination": 100515, "menu": 100321, "cases": 64},
        "hypothesis": {"max_examples": 32, "stateful_step_count": 16, "episode_steps": 3,
                       "derandomize": True, "local_modules": ["stateful_replay"]},
        "replay": replay, "reserved_counts": reserved,
        "c5_base_rows_episodes": STREAMS, "adapter_pcg64": {"seeds": ADAPTER_SEEDS, "draws": 512},
        "base_probe_readbacks": [
            {"base": b, "train_inclusive": [lo, hi], "seed": episode_seed(b, 0, 0, (lo, hi))}
            for b in (0, 219, 1 << 63)
            for lo, hi in ((712000, 729999), (730000, 749999), (750000, 759999))
        ],
        "sha256": {p.name: sha256(p.read_bytes()).hexdigest()
                   for p in [Path(__file__), HERE / "legacy_seeds.rs", HERE / "custody.py"]},
        "protected_only": sorted(protected), "denied": sorted(burns | protected),
    }


# Include this expression at the preconstruction boundary in a disposable
# engineering checkout only. The input is immutable, and each attempt is logged
# under a cross-process lock before control can return to the game builder.
GUARD = b'''{
    use std::io::Write as _;
    let allowed = include_bytes!("legacy-allow.u8").get(seed as usize) == Some(&1);
    let mut log = std::fs::OpenOptions::new().append(true).open(
        std::env::var_os("AV2_LEGACY_LOG").expect("missing legacy audit log")
    ).expect("open legacy log");
    log.lock().expect("lock legacy log");
    writeln!(log, "{{\\"seed\\":{seed},\\"allowed\\":{allowed}}}").expect("log legacy attempt");
    log.sync_data().expect("sync legacy log");
    assert!(allowed, "unreserved legacy construction");
}
'''


def guard_mask(audit):
    mask = bytearray(1000000)
    for seed in audit["denied"]:
        if seed in range(*POLICY["fixed"]["dev"][0]) or TRAIN[0] <= seed <= TRAIN[1]:
            mask[seed] = 1
    for seed in audit.get("protected_only", ()):
        mask[seed] = 0
    return bytes(mask)


def checked_log(path, audit, expected_hash):
    """The custodian separately verifies completeness against the job matrix."""
    mask = guard_mask(audit)
    digest = sha256()
    with path.open("rb") as f:
        for line in f:
            entry = json.loads(line)
            seed = entry.get("seed")
            if (not line.endswith(b"\n") or entry.get("allowed") is not True
                    or type(seed) is not int or not 0 <= seed < len(mask) or not mask[seed]):
                return False
            digest.update(line)
        return f.tell() > 0 and digest.hexdigest() == expected_hash
