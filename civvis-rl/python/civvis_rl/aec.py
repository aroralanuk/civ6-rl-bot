"""PettingZoo agent-environment cycle for one or more learner seats."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
from gymnasium import spaces
from pettingzoo import AECEnv  # type: ignore[import-untyped]

from . import VecEnv
from .gym import _Batch, _map_seed, _observation_space, _single


class CivvisAEC(AECEnv):
    """Each learner acts when CIVVIS requests a decision, possibly repeatedly.

    The "observation" field matches CivvisEnv. Off-turn agents see zeros.
    Only the learner due to act at truncation sees its final bootstrap view.
    Every agent receives its own outcome at episode end, then takes step(None).
    Reset shares CivvisVectorEnv's seed policy. Train and dev seeds pass
    through, blind seeds are locked, and other RNG seeds map into train.
    """

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        profile: str = "domination",
    ) -> None:
        self.metadata = {"name": "civvis", "render_modes": []}
        core = VecEnv(config, 1, profile=profile)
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
        self, seed: int | None = None, options: dict[str, Any] | None = None
    ) -> None:
        if self._core is None:
            raise RuntimeError("CivvisAEC is closed")
        seeds = None if seed is None else [_map_seed(seed, self._seeds)]
        batch = self._core.reset(seeds)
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
            row = self._row.copy()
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
