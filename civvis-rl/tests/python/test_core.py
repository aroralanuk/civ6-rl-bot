"""Public extension contract. All games use training seeds."""

import json
import multiprocessing
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import MappingProxyType

import numpy as np
import pytest

from civvis_rl import EnvPanic, VecEnv, new_out_buffers

BASIC = {"seats": ["Learner", "Basic", "Basic"]}


def test_C16_manifest_records_effective_settings():
    config = MappingProxyType({**BASIC, "opponent_seed_salt": 9})
    env = VecEnv(config, 2, base_seed=7, num_threads=1)
    manifest = env.manifest
    assert manifest["contract"] == "civvis-rl/2"
    assert manifest["civvis_commit"] == "0e087d42e7e21ccba2bf941a528bf305fc9da50f"
    assert manifest["rules_fingerprint"] == manifest["readback"]["rules_fingerprint"]
    assert manifest["config"]["opponent_seed_salt"] == 9
    assert manifest["seats"] == BASIC["seats"]
    assert manifest["num_threads"] == 1
    assert manifest["num_envs"] == 2
    assert manifest["seeds"]["base"] == 7
    assert manifest["profile"] == "domination"
    assert manifest["config"]["cap_policy"] == "ForceEndTurn"
    assert manifest["config"]["autopilot"] == ["oligarchy", "agoge", "discipline"]
    assert manifest["config"]["produce_allowlist"] is None
    assert manifest["config"]["verdict_rewards"]["win"] == 1.0
    assert manifest["crate_versions"]["civvis-py"]
    assert all(manifest[k] for k in ("rustc", "os", "arch", "cpu"))
    assert len(manifest["cand_vocab"]) == env.spec["cand_vocab_size"] > 0
    manifest["cand_vocab"].clear()
    assert env.manifest["cand_vocab"]
    assert VecEnv(manifest["config"], 1).manifest["config"] == manifest["config"]


def test_C2_configured_seats_and_stall_rewards():
    config = {
        "seats": ["Learner", "Learner", "Basic"],
        "order_cap": 1,
        "cap_policy": "Stall",
        "autopilot": [],
        "produce_allowlist": "ancient_classical",
        "verdict_rewards": {"stall": -2.5, "stall_other": 0.5},
    }
    manifest = VecEnv(config, 1).manifest
    settings = manifest["config"]
    assert "legion" in settings["produce_allowlist"]
    assert settings["autopilot"] == []
    env = VecEnv(settings, 1, profile=manifest["profile"])
    assert env.manifest["config"] == settings
    assert env.reset([100001])["seat"][0] == 0
    assert env.step([0])["seat"][0] == 1
    found = next(
        i
        for i, action in enumerate(env.candidates_json(0))
        if json.loads(action)["type"] == "found_city"
    )
    result = env.step([found])
    assert result["terminated"][0]
    assert result["verdict"][0, :2].tolist() == [6, 5]
    assert result["reward"][0, :2].tolist() == [0.5, -2.5]


@pytest.mark.parametrize(
    "config",
    [
        {"seaats": []},
        {"seats": ["Learner", "Learner", "Learner"]},
        {"seats": ["Learner", "unknown", "Basic"]},
        {"cap_policy": "invalid"},
        {"autopilot": ["invalid"]},
        {"produce_allowlist": "typo"},
        {"verdict_rewards": {"win": float("inf")}},
        {"verdict_rewards": {"unknown": 0}},
        {"width": "28"},
        {"width": -1},
    ],
)
def test_invalid_config(config):
    with pytest.raises(ValueError):
        VecEnv(config, 1)


def test_unknown_profile():
    with pytest.raises(ValueError, match="profile"):
        VecEnv(None, 1, profile="typo")
    with pytest.raises(ValueError, match="raw"):
        VecEnv({"cap_policy": "Stall"}, 1, profile="raw")


@pytest.mark.parametrize("value", [True, np.bool_(True)])
def test_config_rejects_bool_rewards(value):
    with pytest.raises(ValueError, match="loss"):
        VecEnv({"verdict_rewards": {"loss": value}}, 1)


def test_config_checks_production_names():
    with pytest.raises(ValueError, match="archerr"):
        VecEnv({"produce_allowlist": ["archer", "archerr"]}, 1)
    env = VecEnv({"produce_allowlist": ["archer"], "autopilot": ["discipline"]}, 1)
    assert env.manifest["config"]["produce_allowlist"] == ["archer"]
    assert env.manifest["config"]["autopilot"] == ["discipline"]


def test_C4_partial_reset_and_next_step():
    env = VecEnv({**BASIC, "max_decisions": 1}, 2, profile="raw")
    env.reset([100001, 100002])
    assert env.step([0, 0])["truncated"].all()
    done = env.state_hash()
    fresh = env.reset(
        np.array([100003], dtype=np.uint64),
        env_ids=np.array([1], dtype=np.int64),
    )
    assert fresh["episode"].tolist() == [0, 1]
    assert env.state_hash()[0] == done[0]
    assert not fresh["truncated"].any()
    assert not fresh["reward"].any()
    stepped = env.step([-1, 0])
    assert stepped["autoreset"].tolist() == [True, False]
    assert stepped["episode"].tolist() == [1, 1]
    assert stepped["truncated"].tolist() == [False, True]
    assert not stepped["reward"][0].any()


def test_C5_seed_order_matches_selected_ids():
    env = VecEnv(BASIC, 2)
    env.reset([100001, 100002])
    initial = env.state_hash()
    env.reset([100001, 100002], env_ids=[1, 0])
    np.testing.assert_array_equal(env.state_hash(), initial[::-1])
    for invalid in ([0, 0], [0, -1], [0, 2]):
        with pytest.raises(ValueError):
            env.reset([100003, 100004], env_ids=invalid)
        np.testing.assert_array_equal(env.state_hash(), initial[::-1])


def test_C5_blind_seeds_refused():
    env = VecEnv(None, 2)
    env.reset()
    before = env.state_hash()
    for locked in (20100, 20199):
        with pytest.raises(ValueError, match="blind"):
            env.reset(np.array([100002, locked], dtype=np.uint64))
        np.testing.assert_array_equal(env.state_hash(), before)


def test_C8_invalid_index_value_error_no_env_advanced():
    env = VecEnv({"k_max": 5}, 2)
    count = int(env.reset()["cand_count"][1])
    assert len(env.candidates_json(1)) == count == 5
    before = env.state_hash()
    for bad in (count, -1):
        with pytest.raises(ValueError) as exc:
            env.step(np.array([0, bad], dtype=np.int64))
        assert exc.value.args == (1, bad, count)
        np.testing.assert_array_equal(env.state_hash(), before)


@pytest.mark.test_profiles
@pytest.mark.parametrize("in_place", [False, True])
def test_C11_env_panic_exception_and_recovery(tmp_path, in_place):
    env = VecEnv(BASIC, 5, profile="test_panic", dump_dir=str(tmp_path))
    twin = VecEnv(BASIC, 5, profile="raw")
    out = new_out_buffers(env.spec) if in_place else None
    seeds = np.arange(100300, 100305, dtype=np.uint64)
    env.reset(seeds)
    twin.reset(seeds)
    actions = np.zeros(5, dtype=np.int64)
    for _ in range(9):
        env.step(actions, out)
        twin.step(actions)

    expected = twin.step(actions)
    with pytest.raises(EnvPanic) as exc:
        env.step(actions, out)
    [report] = exc.value.reports
    assert (report["env_id"], report["seed"], report["episode"]) == (3, 100303, 0)
    assert "injected menu fault" in report["message"]
    assert len(report["last_actions"]) == 10
    assert isinstance(report["dump_path"], str)
    dump = json.loads(Path(report["dump_path"]).read_text())
    assert dump["contract"] == "civvis-rl/2"
    assert dump["learner_actions"] == [{"type": "end_turn"}] * 10
    healthy = [0, 1, 2, 4]
    for key, data in expected.items():
        actual = exc.value.result[key]
        if in_place:
            assert actual is out[key]
        np.testing.assert_array_equal(actual[healthy], data[healthy])
        np.testing.assert_array_equal(actual[3], -1 if key == "seat" else 0)

    with pytest.raises(RuntimeError, match="poisoned"):
        env.step(actions)
    recovered = env.reset(env_ids=[3])
    assert recovered["episode"].tolist() == [0, 0, 0, 1, 0]
    np.testing.assert_array_equal(recovered["turn"][healthy], expected["turn"][healthy])
    env.step(actions)


@pytest.mark.test_profiles
def test_C11_dump_replays_fault(tmp_path):
    env = VecEnv(BASIC, 1, profile="test_panic", dump_dir=str(tmp_path))
    env.reset([100303])
    found = next(
        i
        for i, action in enumerate(env.candidates_json(0))
        if json.loads(action)["type"] == "found_city"
    )
    env.step([found])
    for _ in range(9):
        env.step([0])
    with pytest.raises(EnvPanic) as exc:
        env.step([0])
    [report] = exc.value.reports
    dump = json.loads(Path(report["dump_path"]).read_text())

    replay = VecEnv(dump["config"], 1, profile=dump["profile"])
    assert replay.manifest["config"] == dump["config"] == env.manifest["config"]
    replay.reset([dump["seed"]])

    def step(action):
        index = list(map(json.loads, replay.candidates_json(0))).index(action)
        replay.step([index])

    *prefix, last = dump["learner_actions"]
    for action in prefix:
        step(action)
    with pytest.raises(EnvPanic) as repeated:
        step(last)
    assert repeated.value.reports == [{**report, "dump_path": None}]


@pytest.mark.test_profiles
def test_C11_reports_all_panics_without_dump_dir():
    env = VecEnv(BASIC, 2, profile="test_panic")
    env.reset([100303, 100303])
    for _ in range(9):
        env.step([0, 0])
    with pytest.raises(EnvPanic) as exc:
        env.step([0, 0])
    assert sorted(r["env_id"] for r in exc.value.reports) == [0, 1]
    assert all(r["dump_path"] is None for r in exc.value.reports)
    env.reset(env_ids=[0])
    with pytest.raises(RuntimeError, match="poisoned"):
        env.step([0, 0])
    env.reset(env_ids=[1])
    env.step([0, 0])


def test_C12_gil_released():
    env = VecEnv(BASIC, 64)
    out = env.reset()
    actions = np.zeros(64, dtype=np.int64)
    stop = threading.Event()
    count = 0

    def counter():
        nonlocal count
        while not stop.wait(0.001):
            count += 1

    # Suppress ordinary interpreter switching during this one-second test.
    interval = sys.getswitchinterval()
    worker = threading.Thread(target=counter)
    worker.start()
    try:
        sys.setswitchinterval(10)
        start = count
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            env.step(actions, out)
        assert count - start >= 20
    finally:
        sys.setswitchinterval(interval)
        stop.set()
        worker.join()


def _concurrent_calls():
    env = VecEnv({"seats": ["Learner", "Learner", "Basic"]}, 1, profile="raw")
    env.reset([100001])
    barrier = threading.Barrier(2)

    def play():
        barrier.wait(timeout=5)
        results = []
        for _ in range(50):
            row = env.step([0])
            results.append((int(row["turn"][0]), int(row["seat"][0])))
        return results

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(play) for _ in range(2)]
        turns = [turn for f in futures for turn in f.result()]
    assert sorted(turns) == [(1 + i // 2, i % 2) for i in range(1, 101)]


def _run_child(method, target, timeout):
    proc = multiprocessing.get_context(method).Process(target=target)
    proc.start()
    proc.join(timeout=timeout)
    if proc.is_alive():
        proc.kill()
        proc.join()
        pytest.fail(f"{method} child hung")
    assert proc.exitcode == 0


def test_C12_concurrent_calls_serialise():
    # A GIL deadlock would also prevent a timeout in this process.
    _run_child("spawn", _concurrent_calls, timeout=60)


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods(), reason="needs fork"
)
def test_C13_fork_guard():
    env = VecEnv(BASIC, 1)
    env.reset()

    def child():
        for call in (
            lambda: env.spec,
            lambda: env.manifest,
            env.reset,
            lambda: env.step([0]),
            env.state_hash,
        ):
            with pytest.raises(RuntimeError, match="process"):
                call()
        for env_id in (0, -1):
            for method, args in (
                (env.candidates_json, (env_id,)),
                (env.raw_legal_json, (env_id,)),
                (env.terminal_info, (env_id,)),
                (env.snapshot, (env_id,)),
                (env.restore, (env_id, b"")),
                (env.fork_env, (env_id, env_id)),
            ):
                with pytest.raises(RuntimeError, match="process"):
                    method(*args)
        fresh = VecEnv(BASIC, 1)
        fresh.reset()
        fresh.step([0])

    _run_child("fork", child, timeout=30)
    env.step([0])


def test_C14_civvis_env_var_refused(monkeypatch):
    monkeypatch.setenv("CIVVIS_FAKE", "")
    with pytest.raises(RuntimeError, match="CIVVIS_FAKE"):
        VecEnv(None, 1)


def test_C15_snapshot_and_fork():
    env = VecEnv(BASIC, 2, profile="raw")
    with pytest.raises(RuntimeError, match="reset"):
        env.snapshot(0)
    env.reset([100001, 100002])
    assert env.state_hash().dtype == np.uint64
    before = env.state_hash()
    data = env.snapshot(0)
    assert isinstance(data, bytes)
    env.fork_env(0, 1)
    assert env.state_hash().tolist() == [before[0]] * 2
    env.step([0, 0])
    left, right = env.state_hash()
    assert left == right != before[0]
    env.restore(0, data)
    assert env.state_hash().tolist() == [before[0], right]
    with pytest.raises(ValueError, match="snapshot"):
        env.restore(0, b"invalid")
    assert env.state_hash().tolist() == [before[0], right]
    for inspect in (env.candidates_json, env.raw_legal_json, env.terminal_info, env.snapshot):
        for invalid in (-1, 2):
            with pytest.raises(ValueError):
                inspect(invalid)


def test_C3_truncation_identifies_the_successor_in_self_play():
    env = VecEnv({"seats": ["Learner", "Learner", "Basic"], "max_decisions": 1}, 1)
    env.reset([100001])
    batch = env.step([0])  # EndTurn transfers control before the limit.
    assert batch["truncated"][0] and batch["seat"][0] == -1
    assert env.terminal_info(0)["current_player"] == 1


def test_C3_cutoff_keeps_attack_plane_without_offering_an_action():
    def approach(limit):
        env = VecEnv({"max_decisions": limit}, 1)
        env.reset([100100])
        found = next(
            i for i, a in enumerate(env.candidates_json(0))
            if json.loads(a)["type"] == "found_city"
        )
        env.step([found])
        for _ in range(53):
            batch = env.step([0])
        return batch

    live, cut = approach(0), approach(54)
    assert live["spatial"][0, 31].any() and cut["truncated"][0]
    for key in ("global", "spatial"):
        np.testing.assert_array_equal(live[key], cut[key])
    assert not cut["cand_mask"].any() and not cut["cand_feats"].any()
    assert (cut["cand_id"] == -1).all() and (cut["cand_tiles"] == -1).all()


def test_C3_raw_legal_and_terminal_info():
    env = VecEnv({**BASIC, "max_turns": 1}, 1, profile="raw")
    env.reset([100001])
    assert set(env.raw_legal_json(0)) == set(env.candidates_json(0))
    assert json.loads(env.candidates_json(0)[0]) == {"type": "end_turn"}
    assert env.step([0])["terminated"][0]
    assert env.terminal_info(0) == {
        "turn": 2, "winner": None, "victory_type": "draw", "current_player": 0
    }
    assert env.candidates_json(0) == env.raw_legal_json(0) == []
