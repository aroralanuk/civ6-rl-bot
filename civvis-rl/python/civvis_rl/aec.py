"""PettingZoo agent-environment cycle for one or more learner seats."""

from __future__ import annotations

from collections.abc import Mapping
from operator import index
from typing import Any

import numpy as np
from gymnasium import spaces
from pettingzoo import AECEnv  # type: ignore[import-untyped]

from . import VecEnv
from .gym import _Batch, _map_seed, _observation_space, _single, _training_seed


class CivvisAEC(AECEnv):
    """Each learner acts when CIVVIS requests a decision, possibly repeatedly.

    The "observation" field matches CivvisEnv. Off-turn agents see zeros.
    Only the learner due to act at truncation sees its final bootstrap view.
    Every agent receives its own outcome at episode end, then takes step(None).
    As in CivvisEnv, reset(seed=s) seeds later training maps unless an
    explicit base_seed selects the native C5 sequence for unseeded resets.
    """

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        profile: str = "domination",
        *,
        base_seed: int | None = None,
        allow_blind_seeds: bool = False,
        dump_dir: str | None = None,
    ) -> None:
        self.metadata = {"name": "civvis", "render_modes": []}
        core = VecEnv(
            config,
            1,
            profile=profile,
            base_seed=0 if base_seed is None else base_seed,
            allow_blind_seeds=allow_blind_seeds,
            dump_dir=dump_dir,
        )
        self._base_seed = base_seed
        self._map_rng: np.random.Generator | None = None
        self._core: VecEnv | None = core
        manifest = core.manifest
        self._seeds = manifest["seeds"]
        self._seats = {
            f"seat_{i}": i
            for i, kind in enumerate(manifest["seats"])
            if kind == "Learner"
        }
        self.possible_agents = list(self._seats)
        self.agents: list[str] = []
        spec = core.spec
        views = {agent: _observation_space(spec) for agent in self.possible_agents}
        self._fields = tuple(views[self.possible_agents[0]])
        self.observation_spaces = {
            agent: spaces.Dict(
                {
                    "observation": view,
                    "action_mask": spaces.MultiBinary(spec["k_max"]),
                }
            )
            for agent, view in views.items()
        }
        self.action_spaces = {
            agent: spaces.Discrete(spec["k_max"]) for agent in self.possible_agents
        }

    def observation_space(self, agent: str) -> spaces.Space:
        return self.observation_spaces[agent]

    def action_space(self, agent: str) -> spaces.Space:
        return self.action_spaces[agent]

    def reset(
        self,
        seed: int | np.integer | None = None,
        options: dict[str, Any] | None = None,
    ) -> None:
        if self._core is None:
            raise RuntimeError("CivvisAEC is closed")
        seeds = None
        if seed is not None:
            seeds = [_map_seed(index(seed), self._seeds)]
        elif self._map_rng is not None:
            seeds = [_training_seed(self._map_rng, self._seeds)]
        batch = self._core.reset(seeds)
        if seed is not None and self._base_seed is None:
            self._map_rng = np.random.default_rng(index(seed))
        self.agents = self.possible_agents.copy()
        self._cumulative_rewards = dict.fromkeys(self.agents, 0.0)
        self._set_turn(batch)

    def _set_turn(self, batch: _Batch) -> None:
        terminated = bool(batch["terminated"][0])
        truncated = bool(batch["truncated"][0])
        self.terminations = dict.fromkeys(self.agents, terminated)
        self.truncations = dict.fromkeys(self.agents, truncated)
        self.rewards = {
            agent: float(batch["reward"][0, seat])
            for agent, seat in self._seats.items()
        }
        self.infos = {
            agent: {"verdict": int(batch["verdict"][0, seat])}
            for agent, seat in self._seats.items()
        }
        self._accumulate_rewards()

        seat = int(batch["seat"][0])
        if truncated:
            # C6 reports seat=-1 after a cutoff. An EndTurn may have handed
            # the board to a different learner before the cutoff was reached.
            assert self._core is not None
            seat = self._core.terminal_info(0)["current_player"]
        self._owner = f"seat_{seat}" if seat >= 0 else None
        self.agent_selection = self._owner or self.agents[0]
        self._row = _single({key: batch[key] for key in self._fields})

    def observe(self, agent: str) -> dict[str, Any]:
        if agent not in self._seats:
            raise KeyError(agent)
        if not self.agents:
            raise RuntimeError("reset CivvisAEC before observing")
        if agent == self._owner:
            row = {key: arr.copy() for key, arr in self._row.items()}
        else:
            row = {key: np.zeros_like(arr) for key, arr in self._row.items()}
        return {"observation": row, "action_mask": row["cand_mask"].astype(np.int8)}

    def step(self, action: int | None) -> None:
        if self._core is None:
            raise RuntimeError("CivvisAEC is closed")
        if not self.agents:
            raise RuntimeError("reset CivvisAEC before stepping")
        actor = self.agent_selection
        if self.terminations[actor] or self.truncations[actor]:
            self._was_dead_step(action)
            return
        if action is None:
            raise ValueError(f"{actor} must choose a candidate index")
        # Preserve the public turn and reward state when C8 rejects an action.
        batch = self._core.step([action])
        self._cumulative_rewards[actor] = 0.0
        self._set_turn(batch)
        self.infos[actor]["refused"] = bool(batch["refused"][0])

    def close(self) -> None:
        self._core = None
        self.agents = []
