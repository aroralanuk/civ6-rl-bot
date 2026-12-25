"""Small CPU PPO checks of the learner interface. Run with python -m civvis_rl.probe_ppo."""

import argparse
from dataclasses import dataclass

import numpy as np
import torch
from torch import nn
from torch.distributions import Categorical
from torch.nn import functional as F
from torch.nn.utils.rnn import pad_sequence

from . import VecEnv

PROFILES = {"found_city_t1": "probe_found_city", "hills_pointer": "probe_hills"}
KINDS, MOVE, HILLS = 88, 0, 3  # CIVVIS action_space::KINDS and obs_tensor::PLANES


class ProbePolicy(nn.Module):
    def __init__(self, cand_vocab_size, *, cand_feats=True, gather=True):
        super().__init__()
        self.cand_feats, self.gather = cand_feats, gather
        self.state = nn.Sequential(nn.Linear(48 + 41, 32), nn.Tanh())
        self.value = nn.Linear(32, 1)
        self.payload = nn.Embedding(cand_vocab_size + 1, 16)
        width = (144 if cand_feats else KINDS) + (41 if gather else 0)
        self.score = nn.Sequential(nn.Linear(32 + 16 + width, 64), nn.Tanh(), nn.Linear(64, 1))

    def inputs(self, batch, rows=None):
        """Compact rollouts to live rows and their longest menu. Keep full test inputs."""
        if rows is None:
            rows, k = slice(None), batch["cand_mask"].shape[1]
        else:
            k = batch["cand_count"][rows].max()
        spatial = torch.from_numpy(batch["spatial"][rows])
        state = torch.cat([torch.from_numpy(batch["global"][rows]), spatial.mean((2, 3))], 1)
        mask = torch.from_numpy(batch["cand_mask"][rows, :k])
        ids = torch.from_numpy(batch["cand_id"][rows, :k]).clamp_min(0)
        if self.cand_feats:
            features = torch.from_numpy(batch["cand_feats"][rows, :k])
        else:
            kind = torch.from_numpy(batch["cand_kind"][rows, :k]).long().clamp_min(0)
            features = F.one_hot(kind, KINDS).float()
        if self.gather:
            r, c = torch.from_numpy(batch["cand_tiles"][rows, :k, 2:]).unbind(-1)
            tile = spatial[torch.arange(len(spatial))[:, None], :, r, c]
            tile.masked_fill_(((r < 0) | (c < 0)).unsqueeze(-1), 0)
            features = torch.cat([features, tile], -1)
        return {"state": state, "mask": mask, "ids": ids, "features": features}

    def forward(self, obs):
        hidden = self.state(obs["state"])
        context = hidden[:, None, :].expand(-1, obs["mask"].size(1), -1)
        candidates = torch.cat([context, self.payload(obs["ids"]), obs["features"]], -1)
        logits = self.score(candidates).squeeze(-1).masked_fill(~obs["mask"], -torch.inf)
        return logits, self.value(hidden).squeeze(-1)


def ppo_step(model, optimizer, obs, actions, old_logp, returns, advantage):
    logits, value = model(obs)
    policy = Categorical(logits=logits)
    ratio = (policy.log_prob(actions) - old_logp).exp()
    gain = torch.minimum(ratio * advantage, ratio.clamp(0.8, 1.2) * advantage)
    loss = -gain.mean() + 0.5 * F.mse_loss(value, returns) - 0.005 * policy.entropy().mean()
    optimizer.zero_grad()
    loss.backward()
    nn.utils.clip_grad_norm_(model.parameters(), 0.5, error_if_nonfinite=True)
    optimizer.step()


def save_checkpoint(path, model, optimizer, config):
    torch.save(
        {
            "model_state_dict": model.state_dict(),
            "optimizer_state_dict": optimizer.state_dict(),
            "config": config,
        },
        path,
    )


def load_checkpoint(path, model, optimizer):
    data = torch.load(path, map_location="cpu", weights_only=True)
    model.load_state_dict(data["model_state_dict"])
    optimizer.load_state_dict(data["optimizer_state_dict"])
    return data["config"]


@dataclass
class Step:
    """The valid decisions in one vector step, keyed by their original env rows."""

    obs: dict[str, torch.Tensor]
    actions: torch.Tensor
    old_logp: torch.Tensor
    value: torch.Tensor
    rows: np.ndarray
    rewards: torch.Tensor
    live: torch.Tensor


def active(batch):
    return np.flatnonzero(batch["cand_count"] > 0)


def _probe_step(env, orders):
    batch = env.step(orders)
    if batch["truncated"].any():
        raise ValueError("Probe episode truncated. Set max_decisions=0 to disable the limit.")
    return batch


def _next_decision(env, batch):
    """Skip NEXT_STEP and rejected openings, but bound a misconfigured run."""
    skipped = 0
    while not (rows := active(batch)).size:
        skipped += 1
        if skipped == 64:
            raise ValueError("Probe saw no learner decision in 64 batches. Check k_max and order_cap.")
        batch = _probe_step(env, np.zeros(len(batch["seat"]), dtype=np.int64))
    return batch, rows


@torch.no_grad()
def rollout(env, model, batch, budget):
    # A decision appears on reset or after a live step. Its reward appears
    # in the following step result. Ignore NEXT_STEP and invalid reset rows.
    steps, count = [], 0
    while count < budget:
        batch, rows = _next_decision(env, batch)
        orders = np.zeros(len(batch["seat"]), dtype=np.int64)
        obs = model.inputs(batch, rows)
        logits, value = model(obs)
        policy = Categorical(logits=logits)
        actions = policy.sample()
        orders[rows] = actions.numpy()
        batch = _probe_step(env, orders)
        rewards = torch.from_numpy(batch["reward"][rows, 0])
        live = torch.from_numpy(~batch["terminated"][rows])
        steps.append(Step(obs, actions, policy.log_prob(actions), value, rows, rewards, live))
        count += len(rows)

    # Bootstrap unfinished first turns at the rollout boundary.
    future = torch.zeros(len(batch["seat"]))
    rows = active(batch)
    if rows.size:
        future[rows] = model(model.inputs(batch, rows))[1]
    targets = []
    for step in reversed(steps):
        future[step.rows] = step.rewards + 0.99 * step.live * future[step.rows]
        targets.append(future[step.rows])

    # Menus have different widths at each step. Pad only to the longest in
    # this rollout, with a false mask for the extra positions.
    obs = {
        key: pad_sequence([row for step in steps for row in step.obs[key]], batch_first=True)
        for key in steps[0].obs
    }
    actions = torch.cat([step.actions for step in steps])
    old_logp = torch.cat([step.old_logp for step in steps])
    values = torch.cat([step.value for step in steps])
    returns = torch.cat(targets[::-1])
    return batch, obs, actions, old_logp, returns, returns - values


def train(env, model, decisions):
    optimizer = torch.optim.Adam(model.parameters(), lr=0.003)
    batch = env.reset()
    trained = 0
    while trained < decisions:
        batch, obs, actions, old_logp, returns, advantage = rollout(
            env, model, batch, min(512, decisions - trained)
        )
        # The last parallel step may contain more examples than the budget.
        n = min(len(actions), decisions - trained)
        for _ in range(3):
            for indices in torch.randperm(n).split(256):
                x = {k: v[indices] for k, v in obs.items()}
                ppo_step(
                    model, optimizer, x, actions[indices], old_logp[indices],
                    returns[indices], advantage[indices],
                )
        trained += n


def hills_baselines(batch, rows):
    moves = batch["cand_kind"][rows] == MOVE
    r, c = batch["cand_tiles"][rows, :, 2:].transpose(2, 0, 1)
    high = batch["spatial"][rows[:, None], HILLS, r, c] == 1
    hits = (moves & high).sum(1)
    return np.column_stack((hits / moves.sum(1), hits / batch["cand_count"][rows]))


@torch.no_grad()
def evaluate(env, model, episodes):
    """Sample the frozen policy. Greedy tie-breaking would favor the first legal move."""
    model.eval()
    batch = env.reset()
    baselines = np.zeros((len(batch["seat"]), 2))
    initial = True
    scores: list[np.ndarray] = []
    while len(scores) < episodes:
        batch, rows = _next_decision(env, batch)
        orders = np.zeros(len(batch["seat"]), dtype=np.int64)
        first = rows if initial else rows[batch["autoreset"][rows]]
        initial = False
        baselines[first] = hills_baselines(batch, first)
        logits, _ = model(model.inputs(batch, rows))
        orders[rows] = Categorical(logits=logits).sample().numpy()
        batch = _probe_step(env, orders)
        done = rows[batch["terminated"][rows]]
        scores.extend(np.column_stack((batch["reward"][done, 0], baselines[done])))
    return np.mean(scores[:episodes], axis=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", choices=PROFILES, required=True)
    parser.add_argument("--decisions", type=int, required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--no-cand-feats", action="store_true")
    parser.add_argument("--no-gather", action="store_true")
    parser.add_argument("--episodes", type=int, default=2048)
    parser.add_argument("--threads", type=int, default=6)
    args = parser.parse_args()
    if args.decisions <= 0 or args.episodes <= 0:
        parser.error("decisions and episodes must be positive")
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)

    def environment(split, seed):
        return VecEnv(
            {"probe_split": split}, 32, profile=PROFILES[args.probe],
            num_threads=args.threads, base_seed=seed,
        )

    env = environment("fit", args.seed)
    model = ProbePolicy(
        env.spec["cand_vocab_size"], cand_feats=not args.no_cand_feats, gather=not args.no_gather
    )
    train(env, model, args.decisions)
    del env
    torch.manual_seed(args.seed)
    success, move, all_cand = evaluate(environment("eval", args.seed ^ (1 << 63)), model, args.episodes)
    print(
        f"{args.probe} decisions={args.decisions} seed={args.seed} episodes={args.episodes} "
        f"cand_feats={model.cand_feats} gather={model.gather} success={success:.5f} "
        f"move_only_baseline={move:.5f} all_cand_baseline={all_cand:.5f}"
    )


if __name__ == "__main__":
    main()
