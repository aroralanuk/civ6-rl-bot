"""End-to-end checks of the CPU probes on training maps."""

import json

import numpy as np
import pytest
import torch

from civvis_rl import VecEnv
from civvis_rl.probe_ppo import (
    ProbePolicy, evaluate, hills_baselines, load_checkpoint, ppo_step, rollout, save_checkpoint,
)


def found_city(env):
    return next(
        i for i, action in enumerate(env.candidates_json(0))
        if json.loads(action)["type"] == "found_city"
    )


@pytest.mark.parametrize("profile", ["probe_found_city", "probe_hills"])
def test_probe_generated_maps_stay_in_their_allocation(profile):
    # Base 219 uses readback maps in the historical exclusion list.
    for split, bounds, readback in [
        (None, [750000, 759999], 758609),
        ("fit", [712000, 729999], 722609),
        ("eval", [730000, 749999], 748609),
    ]:
        config = {} if split is None else {"probe_split": split}
        env = VecEnv(config, 1, profile=profile, base_seed=219)
        assert env.manifest["seeds"]["train"] == bounds
        assert env.manifest["readback_seed"] == readback
        assert env.manifest["config"]["probe_split"] == (split or "fixture")
    with pytest.raises(ValueError, match="probe_split"):
        VecEnv({"probe_split": "unknown"}, 1, profile=profile, base_seed=219)


def test_probe_smoke():
    city = VecEnv(None, 1, profile="probe_found_city")
    city.reset([100001])
    first = city.step([found_city(city)])
    assert not first["terminated"][0] and first["reward"][0, 0] == 0
    end = city.step([0])
    assert end["terminated"][0] and end["verdict"][0, 0] == 10
    assert end["reward"][0].tolist() == [1, 0, 0]
    city.reset([100001])
    assert city.step([0])["verdict"][0, 0] == 11

    hills = VecEnv(None, 5, profile="probe_hills")
    # No hills, all hills, then three copies of a mixed opening board.
    batch = hills.reset([100001, 100201, 100003, 100003, 100003])
    assert batch["verdict"][:, 0].tolist() == [12, 12, -1, -1, -1]
    assert batch["terminated"].tolist() == [True, True, False, False, False]
    assert not batch["cand_mask"][:2].any() and not batch["reward"].any()
    moves = np.flatnonzero(batch["cand_kind"][2] == 0)
    rows, cols = batch["cand_tiles"][2, moves, 2:].T
    high = batch["spatial"][2, 3, rows, cols] == 1
    assert (high.sum(), moves.size, batch["cand_count"][2]) == (4, 12, 21)
    np.testing.assert_allclose(hills_baselines(batch, np.array([2])), [[4 / 12, 4 / 21]])
    end = hills.step([0, 0, int(moves[high][0]), int(moves[~high][0]), 0])
    assert end["autoreset"].tolist() == [True, True, False, False, False]
    assert end["terminated"][2:].all()
    assert end["verdict"][2:, 0].tolist() == [10, 11, 11]
    assert end["reward"][2:, 0].tolist() == [1, 0, 0]
    # Base 0, row 0, episode 1 maps to fixture 752465 under C5.
    reference = VecEnv(None, 1, profile="probe_hills")
    reference.reset([752465])
    assert hills.state_hash()[0] == reference.state_hash()[0]

    # The no-pointer actor must assign every move the same probability.
    model = ProbePolicy(hills.spec["cand_vocab_size"], cand_feats=False, gather=False)
    batch = hills.reset([100001, 100201, 100003, 100003, 100003])
    _, obs, actions, _, returns, _ = rollout(hills, model, batch, 3)
    assert len(actions) == 3
    assert model(obs)[0][0, moves].unique().numel() == 1
    assert returns.tolist() == [float(i in moves[high]) for i in actions.tolist()]


@pytest.mark.parametrize("probe", [rollout, evaluate])
def test_probes_reject_truncated_episodes(probe, monkeypatch):
    env = VecEnv({"max_decisions": 1}, 2, profile="probe_found_city")
    model = ProbePolicy(env.spec["cand_vocab_size"])
    # EndTurn finishes the first row. The second action hits the decision limit.
    monkeypatch.setattr(torch.distributions.Categorical, "sample", lambda self: torch.tensor([0, 1]))
    with pytest.raises(ValueError, match="max_decisions=0"):
        if probe is rollout:
            rollout(env, model, env.reset([100001, 100002]), budget=2)
        else:
            evaluate(env, model, episodes=1)


def test_policy_distinguishes_seed_100001_produce_and_research():
    torch.manual_seed(0)
    env = VecEnv(None, 1, base_seed=535278)
    env.reset([100001])
    batch = env.step([found_city(env)])
    orders = [json.loads(a) for a in env.candidates_json(0)]
    units = {a["item"]["unit"]: i for i, a in enumerate(orders) if a["type"] == "produce"}
    research = [i for i, a in enumerate(orders) if a["type"] == "research"]
    assert set(units) == {"builder", "scout", "slinger", "warrior"}
    assert len(research) == 5
    # Even without destination and scalar features the payload must reach the actor.
    for full in (True, False):
        model = ProbePolicy(env.spec["cand_vocab_size"], cand_feats=full, gather=full)
        logits, _ = model(model.inputs(batch))
        assert torch.isfinite(logits[0, :len(orders)]).all()
        assert logits[0, list(units.values())].unique().numel() == 4
        assert logits[0, research].unique().numel() == 5


def test_cpu_optimizer_update_and_checkpoint_roundtrip(tmp_path):
    torch.manual_seed(0)
    env = VecEnv(None, 4, profile="probe_found_city")
    config = {"cand_vocab_size": env.spec["cand_vocab_size"]}
    model = ProbePolicy(**config)
    optimizer = torch.optim.Adam(model.parameters(), lr=0.003)
    batch = env.reset([100001, 100002, 100003, 100004])
    _, *transitions = rollout(env, model, batch, 16)
    obs = transitions[0]
    assert (~obs["mask"]).any()
    assert torch.isneginf(model(obs)[0][~obs["mask"]]).all()
    before = [p.detach().clone() for p in model.parameters()]
    ppo_step(model, optimizer, *transitions)
    assert any(not torch.equal(old, p) for old, p in zip(before, model.parameters()))

    path = tmp_path / "policy.pt"
    save_checkpoint(path, model, optimizer, config)
    copy = ProbePolicy(**config)
    resumed = torch.optim.Adam(copy.parameters())
    assert load_checkpoint(path, copy, resumed) == config
    for a, b in zip(model(obs), copy(obs)):
        assert torch.equal(a, b)
    ppo_step(model, optimizer, *transitions)
    ppo_step(copy, resumed, *transitions)
    for a, b in zip(model.parameters(), copy.parameters()):
        assert torch.equal(a, b)


@pytest.mark.parametrize("evaluation", [False, True])
def test_probe_rejects_a_stream_with_no_decisions(evaluation):
    # EndTurn and at most one move can never give the hills probe a choice
    # between a flat and a hill destination. Bound the test even on regression.
    env = VecEnv({"k_max": 2}, 1, profile="probe_hills")
    model = ProbePolicy(env.spec["cand_vocab_size"])

    class Bounded:
        reset = env.reset
        attempts = 0

        def step(self, orders):
            self.attempts += 1
            assert self.attempts <= 64, "probe kept resetting without a decision"
            return env.step(orders)

    with pytest.raises(ValueError, match="no learner decision"):
        if evaluation:
            evaluate(Bounded(), model, 1)
        else:
            rollout(Bounded(), model, env.reset(), 1)
