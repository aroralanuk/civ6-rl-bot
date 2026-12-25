"""Compare public adapters to their libraries and to independent games."""

import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from gymnasium.error import ResetNeeded
from gymnasium.utils.env_checker import check_env
from gymnasium.utils.env_match import check_environments_match
from gymnasium.vector import AutoresetMode, SyncVectorEnv
from pettingzoo.test import api_test

from civvis_rl import EnvPanic, VecEnv
from civvis_rl.aec import CivvisAEC
from civvis_rl.gym import CivvisEnv, CivvisVectorEnv, _map_seed

SELF_PLAY = {"seats": ["Learner", "Learner", "Advanced"]}


def test_gymnasium_check_env():
    check_env(CivvisEnv(lenient=True), skip_render_check=True)


def test_check_environments_match():
    check_environments_match(
        CivvisEnv(lenient=True), CivvisEnv(lenient=True), num_steps=200, seed=100_137
    )


def test_vector_matches_single_envs():
    config = {"max_turns": 3}
    seeds = [100_500 + i for i in range(4)]
    vector = CivvisVectorEnv(config, num_envs=4)
    assert vector.metadata["autoreset_mode"] == AutoresetMode.NEXT_STEP
    # Fold each vector slot into its single game's C5 base for subsequent resets.
    singles = [CivvisEnv(config, base_seed=i << 32) for i in range(4)]
    batch, _ = vector.reset(seed=seeds)
    assert vector.observation_space.contains(batch)
    for i, single in enumerate(singles):
        initial, _ = single.reset(seed=seeds[i])
        for key, arr in initial.items():
            np.testing.assert_array_equal(arr, batch[key][i], strict=True)

    done = np.zeros(4, dtype=bool)
    resets = 0
    saw_mixed_reset = False
    for t in range(10):
        actions = np.where(done, -1, 0).astype(np.int64)
        # Stagger two games so active and resetting rows share a batch.
        if t == 0:
            actions[::2] = 1
        batch, rewards, term, trunc, info = vector.step(actions)
        np.testing.assert_array_equal(info["autoreset"], done)
        if done.any() and not done.all():
            saw_mixed_reset = True
        assert vector.observation_space.contains(batch)
        for i, single in enumerate(singles):
            if done[i]:
                resets += 1
                obs, _ = single.reset()
                expected = 0.0, False, False
            else:
                obs, reward, terminated, truncated, _ = single.step(actions[i])
                expected = reward, terminated, truncated
            assert (rewards[i], term[i], trunc[i]) == expected
            assert batch.keys() == obs.keys()
            for key, arr in obs.items():
                np.testing.assert_array_equal(arr, batch[key][i], strict=True)
        done = term | trunc
    assert resets >= 4
    assert saw_mixed_reset


@pytest.mark.parametrize("adapter", [CivvisEnv, CivvisVectorEnv])
def test_gym_requires_one_learner(adapter):
    with pytest.raises(ValueError, match="exactly one"):
        adapter(SELF_PLAY)


def test_C8_strict_by_default_and_modulo_only_for_checker():
    with pytest.raises(TypeError, match="lenient"):
        CivvisEnv(lenient="False")
    strict = CivvisEnv()
    checker = CivvisEnv(lenient=True)
    obs, _ = strict.reset(seed=100_001)
    checker.reset(seed=100_001)
    count = int(obs["cand_count"])
    assert 0 < count < strict.action_space.n
    with pytest.raises(ValueError) as exc:
        strict.step(count)
    assert exc.value.args == (0, count, count)
    expected = strict.step(1)
    actual = checker.step(count + 1)
    np.testing.assert_equal(expected, actual)


def test_C2_gym_reads_learner_reward_even_when_terminal_seat_is_minus_one():
    config = {
        "seats": ["Basic", "Learner", "Basic"],
        "order_cap": 1,
        "cap_policy": "Stall",
    }
    env = CivvisEnv(config)
    env.reset(seed=100_001)
    obs, reward, terminated, truncated, info = env.step(1)
    assert terminated and not truncated and not obs["cand_mask"].any()
    assert reward == -1 and info["verdict"] == 5


def test_C4_vector_masked_reset_and_truncation():
    env = CivvisVectorEnv({"max_decisions": 1, "k_max": 7}, 2)
    first, _ = env.reset(seed=100_001)
    obs, info = env.reset(
        seed=[100_003, 100_001], options={"reset_mask": np.array([False, True])}
    )
    assert info["episode_id"].tolist() == [0, 1]
    for key, arr in obs.items():
        np.testing.assert_array_equal(arr[0], first[key][0], strict=True)
        np.testing.assert_array_equal(arr[1], first[key][0], strict=True)
    assert obs["cand_mask"].shape == (2, 7)
    with pytest.raises(ValueError) as exc:
        env.step([0, 7])
    assert exc.value.args == (1, 7, 7)
    final, _, term, trunc, _ = env.step([0, 1])
    assert trunc.all() and not term.any()
    assert not final["cand_mask"].any() and final["spatial"].any()


def test_C4_done_on_reset_has_no_learner_action():
    # A zero order cap triggers PolicyStall before the first decision.
    config = {"order_cap": 0, "cap_policy": "Stall"}
    env = CivvisVectorEnv(config, num_envs=1)
    obs, info = env.reset(seed=100_001)
    assert info["terminated"][0] and not info["truncated"][0]
    assert info["verdict"][0] == 5 and not obs["cand_mask"].any()
    obs, reward, term, trunc, info = env.step([-1])
    assert info["autoreset"][0] and info["episode_id"][0] == 1
    assert term[0] and not trunc[0] and reward[0] == 0
    assert info["verdict"][0] == 5 and not obs["cand_mask"].any()

    aec = CivvisAEC(config)
    aec.reset(seed=100_001)
    obs, reward, terminated, truncated, info = aec.last()
    assert terminated and not truncated and reward == 0
    assert info["verdict"] == 5 and not obs["action_mask"].any()
    aec.step(None)
    assert not aec.agents


@pytest.mark.parametrize("config", [{"max_decisions": 1}, {"max_turns": 1}])
def test_single_requires_reset_before_first_step_and_after_done(config):
    env = CivvisEnv(config)
    with pytest.raises(ResetNeeded):
        env.step(0)
    env.reset(seed=100_001)
    _, _, terminated, truncated, _ = env.step(0)
    assert terminated or truncated
    with pytest.raises(ResetNeeded):
        env.step(0)
    env.reset()
    assert not env.step(0)[-1]["autoreset"]


def test_single_rejects_step_when_reset_itself_terminates():
    env = CivvisEnv({"order_cap": 0, "cap_policy": "Stall"}, lenient=True)
    _, info = env.reset(seed=100_001)
    assert info["terminated"]
    with pytest.raises(ResetNeeded):
        env.step(0)


def test_sync_workers_keep_distinct_reproducible_maps_after_autoreset():
    env = SyncVectorEnv([lambda: CivvisEnv({"max_decisions": 1})] * 2)

    def next_maps():
        env.reset(seed=1)  # SyncVectorEnv assigns seeds 1 and 2.
        _, _, _, truncated, _ = env.step([0, 0])
        assert truncated.all()
        obs, *_ = env.step([0, 0])
        return obs["spatial"].copy()

    maps = next_maps()
    assert not np.array_equal(maps[0], maps[1])
    np.testing.assert_array_equal(next_maps(), maps)
    env.close()


def test_reading_gym_rng_metadata_does_not_reseed_native_maps():
    env = CivvisEnv()
    _ = env.np_random_seed  # Gym lazily initializes its generator on read.
    obs, _ = env.reset()
    native = VecEnv(None, 1).reset()
    np.testing.assert_array_equal(obs["spatial"], native["spatial"][0])


def test_aec_worker_base_seed_matches_native_unseeded_resets():
    env = CivvisAEC(SELF_PLAY, base_seed=47)
    reference = VecEnv(SELF_PLAY, 1, base_seed=47)
    for _ in range(2):
        env.reset()
        view = env.observe(env.agent_selection)["observation"]
        np.testing.assert_array_equal(view["spatial"], reference.reset()["spatial"][0])


def test_aec_explicit_seed_controls_subsequent_maps():
    env = CivvisAEC(SELF_PLAY)

    def next_map(seed):
        env.reset(seed=seed)
        env.reset()
        return env.observe(env.agent_selection)["observation"]["spatial"]

    first = next_map(1)
    assert not np.array_equal(next_map(2), first)
    np.testing.assert_array_equal(next_map(1), first)


@pytest.mark.parametrize("seed", [10_045, 9_999, 999_999])
def test_scalar_seed_cannot_expand_across_splits(seed):
    env = CivvisVectorEnv(num_envs=8)
    with pytest.raises(ValueError, match="split"):
        env.reset(seed=seed)
    _, info = env.reset(seed=100_001)
    assert info["episode_id"].tolist() == [0] * 8


def test_numpy_scalar_seeds_expand_like_python_ints():
    vector = CivvisVectorEnv(num_envs=2)
    obs, _ = vector.reset(seed=np.int64(5))
    expected = VecEnv(None, 2).reset([100_005, 100_006])
    np.testing.assert_array_equal(obs["spatial"], expected["spatial"])
    single, _ = CivvisEnv().reset(seed=np.uint64(5))
    np.testing.assert_array_equal(single["spatial"], expected["spatial"][0])


def test_mixed_seed_lists_follow_native_episode_ids_across_autoreset_and_mask():
    config = {"max_decisions": 1}
    env = CivvisVectorEnv(config, num_envs=3, base_seed=47)
    reference = VecEnv(config, 3, base_seed=47)
    obs, info = env.reset(seed=[None, 100_001, None])
    assert info["episode_id"].tolist() == [0, 0, 0]
    native = reference.reset()
    np.testing.assert_array_equal(obs["spatial"][[0, 2]], native["spatial"][[0, 2]])
    explicit = VecEnv(config, 1).reset([100_001])
    np.testing.assert_array_equal(obs["spatial"][1], explicit["spatial"][0])
    for _ in range(2):
        _, _, _, _, info = env.step([0] * 3)
        reference.step([0] * 3)
    assert info["autoreset"].all()
    info["episode_id"].fill(99)  # caller-owned info must not affect later seeds
    obs, info = env.reset(
        seed=[None, None, 100_001],
        options={"reset_mask": np.array([False, True, True])},
    )
    assert info["episode_id"].tolist() == [1, 2, 2]
    native = reference.reset(env_ids=[1, 2])
    np.testing.assert_array_equal(obs["spatial"][:2], native["spatial"][:2])
    np.testing.assert_array_equal(obs["spatial"][2], explicit["spatial"][0])


@pytest.mark.test_profiles
def test_mixed_reset_tracks_autoreset_even_when_another_row_panics():
    config = {"max_decisions": 10, "seats": ["Learner", "Basic", "Basic"]}
    env = CivvisVectorEnv(config, 2, profile="test_panic")
    env.reset(seed=[100_001, 100_002])
    env.step([0, 0])
    env.reset(seed=[100_303, None], options={"reset_mask": np.array([True, False])})
    for _ in range(9):
        env.step([0, 0])
    with pytest.raises(EnvPanic) as exc:
        env.step([0, 0])
    assert exc.value.result["autoreset"].tolist() == [False, True]
    env.reset(seed=[100_001, None])
    reference = VecEnv(config, 2, profile="test_panic")
    for _ in range(3):  # initial game, autoreset, mixed reset
        reference.reset()
    assert env._core.state_hash()[1] == reference.state_hash()[1]


def test_C5_declared_map_seeds_pass_through():
    # Check evaluation ranges without starting a game on either split.
    policy = VecEnv(None, 1).manifest["seeds"]
    assert policy["dev"] == [10_000, 10_049]
    for split in ("train", "dev", "blind"):
        lo, hi = policy[split]
        for seed in (lo, (lo + hi) // 2, hi):
            assert _map_seed(seed, policy) == seed


def test_C5_checker_rng_seeds_select_training_maps():
    reference = VecEnv(None, 1).reset([100_123])
    single, _ = CivvisEnv().reset(seed=123)
    aec = CivvisAEC()
    aec.reset(seed=123)
    for obs in (single, aec.observe("seat_0")["observation"]):
        for key, value in obs.items():
            np.testing.assert_array_equal(value, reference[key][0], strict=True)


@pytest.mark.parametrize("adapter", [CivvisEnv, CivvisVectorEnv, CivvisAEC])
def test_C5_blind_seeds_are_not_treated_as_checker_seeds(adapter):
    with pytest.raises(ValueError, match="blind"):
        adapter().reset(seed=20_100)


def test_C6_vector_learner_columns_are_contiguous():
    env = CivvisVectorEnv(num_envs=4)
    _, initial = env.reset(seed=100_001)
    _, rewards, _, _, info = env.step([0] * 4)
    for column in (initial["verdict"], rewards, info["verdict"]):
        assert column.shape == (4,)
        assert column.flags.c_contiguous


def test_pettingzoo_api():
    env = CivvisAEC(SELF_PLAY)
    api_test(env, num_cycles=500)


def test_aec_observation_mutation_cannot_change_the_current_turn():
    env = CivvisAEC(SELF_PLAY)
    env.reset(seed=100_001)
    agent = env.agent_selection
    view = env.observe(agent)
    expected = {key: arr.copy() for key, arr in view["observation"].items()}
    for arr in view["observation"].values():
        arr.fill(0)
    view["action_mask"].fill(0)
    fresh = env.observe(agent)
    np.testing.assert_equal(fresh["observation"], expected)
    np.testing.assert_array_equal(fresh["action_mask"], expected["cand_mask"])


@pytest.mark.parametrize("adapter", [CivvisEnv, CivvisAEC])
def test_explicit_blind_opt_in_reaches_the_core_without_playing_a_game(adapter):
    env = adapter(allow_blind_seeds=True)
    core = env._vector._core if isinstance(env, CivvisEnv) else env._core
    assert core.manifest["seeds"]["allow_blind"] is True
    env.close()


@pytest.mark.test_profiles
@pytest.mark.parametrize("adapter", [CivvisEnv, CivvisAEC])
def test_adapter_writes_panic_dump_in_requested_directory(adapter, tmp_path):
    config = {"seats": ["Learner", "Basic", "Basic"]}
    env = adapter(config, profile="test_panic", dump_dir=str(tmp_path))
    env.reset(seed=100_303)
    for _ in range(9):
        env.step(0)
    with pytest.raises(EnvPanic) as exc:
        env.step(0)
    dump = Path(exc.value.reports[0]["dump_path"])
    assert dump.parent == tmp_path and dump.is_file()


def test_C2_aec_masks_peers_and_pays_each_outcome_once():
    env = CivvisAEC(
        {
            **SELF_PLAY,
            "order_cap": 1,
            "cap_policy": "Stall",
            "verdict_rewards": {"stall": -2.5, "stall_other": 0.5},
        }
    )
    env.reset(seed=100_001)
    assert env.agents == ["seat_0", "seat_1"]
    for active, peer in [("seat_0", "seat_1"), ("seat_1", "seat_0")]:
        assert env.agent_selection == active
        obs = env.observe(active)
        assert obs["observation"]["spatial"].any()
        assert obs["action_mask"].dtype == np.int8
        np.testing.assert_array_equal(
            obs["action_mask"], obs["observation"]["cand_mask"]
        )
        inactive = env.observe(peer)
        assert env.observation_space(peer).contains(inactive)
        assert not inactive["action_mask"].any()
        assert not any(a.any() for a in inactive["observation"].values())
        with pytest.raises(ValueError):
            env.step(int(obs["action_mask"].sum()))
        assert env.agent_selection == active
        env.step(0 if active == "seat_0" else 1)
    rewards = {}
    for agent in env.agent_iter(max_iter=2):
        obs, reward, terminated, truncated, info = env.last()
        assert terminated and not truncated and not obs["action_mask"].any()
        rewards[agent] = reward, info["verdict"]
        with pytest.raises(ValueError, match="None"):
            env.step(0)
        env.step(None)
    assert rewards == {"seat_0": (0.5, 6), "seat_1": (-2.5, 5)}
    assert not env.agents


@pytest.mark.parametrize("action,owner", [(0, "seat_1"), (1, "seat_0")])
def test_C3_aec_only_bootstraps_the_next_learner(action, owner):
    env = CivvisAEC({**SELF_PLAY, "max_decisions": 1})
    # The uncapped game still knows whose decision this is.
    reference = VecEnv(SELF_PLAY, 1)
    reference.reset([100_001])
    target = reference.step([action])
    assert owner == f"seat_{target['seat'][0]}"
    env.reset(seed=100_001)
    env.step(action)
    assert env.agents == ["seat_0", "seat_1"]
    for agent in env.agent_iter(max_iter=2):
        obs, _, terminated, truncated, _ = env.last()
        assert truncated and not terminated and not obs["action_mask"].any()
        view = obs["observation"]
        if agent == owner:
            for key in ("global", "spatial"):
                np.testing.assert_array_equal(view[key], target[key][0], strict=True)
        else:
            assert not any(a.any() for a in view.values())
        env.step(None)
    assert not env.agents


def test_stubtest():
    subprocess.run(
        [sys.executable, "-m", "mypy.stubtest", "civvis_rl._core"], check=True
    )
