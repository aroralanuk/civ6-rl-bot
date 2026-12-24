"""Compare public adapters to their libraries and to independent games."""

import subprocess
import sys

import numpy as np
import pytest
from gymnasium.utils.env_checker import check_env
from gymnasium.utils.env_match import check_environments_match
from gymnasium.vector import AutoresetMode
from pettingzoo.test import api_test

from civvis_rl import VecEnv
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
