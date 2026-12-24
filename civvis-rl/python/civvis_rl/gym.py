"""Gymnasium interfaces for one learner per game.

Use the bool `cand_mask` for policy logits. For a Discrete space's sample()
pass mask=obs["cand_mask"].astype(np.int8). An empty mask means no decision.
"""

from __future__ import annotations

from collections.abc import Mapping
from operator import index
from typing import Any

import gymnasium as gym
import numpy as np
from gymnasium import spaces
from gymnasium.vector import AutoresetMode, VectorEnv
from gymnasium.vector.utils import batch_space

from . import VecEnv

_Batch = dict[str, np.ndarray]


def _observation_space(spec: dict[str, Any]) -> spaces.Dict:
    """Use C6 dtypes and trailing dimensions, including raw's empty axes."""

    def box(key: str, low: float, high: float) -> spaces.Box:
        dtype, shape = spec["keys"][key]
        return spaces.Box(low, high, shape[1:], dtype)

    limit = float(np.finfo(np.float32).max)
    return spaces.Dict(
        {
            "spatial": box("spatial", -limit, limit),
            "global": box("global", -limit, limit),
            "cand_feats": box("cand_feats", -limit, limit),
            "cand_id": box("cand_id", -1, spec["cand_vocab_size"]),
            "cand_tiles": box("cand_tiles", -1, np.iinfo(np.int32).max),
            "cand_kind": box("cand_kind", -1, np.iinfo(np.int16).max),
            "cand_mask": box("cand_mask", 0, 1),
            "cand_count": box("cand_count", 0, spec["k_max"]),
        }
    )


def _single(batch: _Batch) -> _Batch:
    # A Box with scalar shape () still expects an ndarray.
    return {key: np.asarray(value[0]) for key, value in batch.items()}


def _map_seed(seed: int, policy: dict[str, Any]) -> int:
    """Preserve declared map seeds for C5 and map other RNG inputs into train."""
    value = index(seed)
    if value < 0:
        raise ValueError("seed must be nonnegative")
    for split in ("train", "dev", "blind"):
        lo, hi = policy[split]
        if lo <= value <= hi:
            return value
    lo, hi = policy["train"]
    return lo + value % (hi - lo + 1)


class CivvisVectorEnv(VectorEnv):
    """One Rust batch. Sample only live rows and skip info["autoreset"] transitions.

    A scalar reset seed expands to seed+i. Train and dev seeds select those
    maps directly. The core enforces the blind lock. Seeds outside all three
    splits map into train. Omit seed for automatic training seeds (C5).

    info["episode_id"] leaves "episode" free for Gym's RecordEpisodeStatistics.
    A probe may already be done on reset, in which case info["terminated"]
    is true and its candidate mask is empty.
    """

    single_observation_space: spaces.Dict

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        num_envs: int = 8,
        profile: str = "domination",
        **kw: Any,
    ) -> None:
        core = VecEnv(config, num_envs, profile=profile, **kw)
        manifest = core.manifest
        seats = manifest["seats"]
        if seats.count("Learner") != 1:
            raise ValueError(
                "Gymnasium requires exactly one Learner seat, use CivvisAEC for self-play"
            )
        self.metadata = {"autoreset_mode": AutoresetMode.NEXT_STEP}
        self._learner = seats.index("Learner")
        self._seeds = manifest["seeds"]
        self._core: VecEnv | None = core
        self.num_envs = num_envs
        spec = core.spec
        self.single_observation_space = _observation_space(spec)
        self.single_action_space = spaces.Discrete(spec["k_max"])
        self.observation_space = batch_space(self.single_observation_space, num_envs)
        self.action_space = batch_space(self.single_action_space, num_envs)

    def _result(self, batch: _Batch) -> tuple[_Batch, _Batch]:
        obs = {key: batch[key] for key in self.single_observation_space}
        info = {
            key: batch[key]
            for key in ("seat", "turn", "overflow", "refused", "autoreset")
        }
        info["episode_id"] = batch["episode"]
        info["verdict"] = batch["verdict"][:, self._learner].copy()
        return obs, info

    def reset(
        self,
        *,
        seed: int | list[int] | None = None,
        options: dict[str, Any] | None = None,
    ) -> tuple[_Batch, _Batch]:
        if self._core is None:
            raise gym.error.ClosedEnvironmentError()
        if isinstance(seed, int):
            super().reset(seed=seed)
            seed = [seed + i for i in range(self.num_envs)]
        if seed is not None and len(seed) != self.num_envs:
            raise ValueError(f"expected {self.num_envs} reset seeds, got {len(seed)}")
        ids = None
        if options and "reset_mask" in options:
            mask = options["reset_mask"]
            if not isinstance(mask, np.ndarray) or mask.dtype != np.bool_:
                raise TypeError("reset_mask must be a bool array")
            if mask.shape != (self.num_envs,) or not mask.any():
                raise ValueError(
                    f"reset_mask must select at least one of {self.num_envs} rows"
                )
            ids = np.flatnonzero(mask).tolist()
            if seed is not None:
                seed = [seed[i] for i in ids]
        seeds = None if seed is None else [_map_seed(s, self._seeds) for s in seed]
        batch = self._core.reset(seeds, env_ids=ids)
        obs, info = self._result(batch)
        info["terminated"] = batch["terminated"]
        info["truncated"] = batch["truncated"]
        return obs, info

    def step(
        self, actions: np.ndarray | list[int] | tuple[int, ...]
    ) -> tuple[_Batch, np.ndarray, np.ndarray, np.ndarray, _Batch]:
        if self._core is None:
            raise gym.error.ClosedEnvironmentError()
        batch = self._core.step(actions)
        obs, info = self._result(batch)
        rewards = batch["reward"][:, self._learner].copy()
        return obs, rewards, batch["terminated"], batch["truncated"], info

    def close_extras(self) -> None:
        # Drop the Rust worker pool even if the adapter stays referenced.
        self._core = None


class CivvisEnv(gym.Env):
    """Single game with the same mask and seeding as CivvisVectorEnv.

    Only use lenient=True with conformance checkers that sample unmasked
    Discrete indices. Training keeps the default strict C8 validation.
    """

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        profile: str = "domination",
        lenient: bool = False,
        *,
        base_seed: int = 0,
    ) -> None:
        if not isinstance(lenient, bool):
            raise TypeError("lenient must be a bool")
        self._vector = CivvisVectorEnv(config, 1, profile, base_seed=base_seed)
        self.action_space = self._vector.single_action_space
        self.observation_space = self._vector.single_observation_space
        self._lenient = lenient
        self._count = 0

    def _result(self, obs: _Batch, info: _Batch) -> tuple[_Batch, dict[str, Any]]:
        self._count = int(obs["cand_count"][0])
        # Gym requires identical step info after resetting twice with the same seed.
        return _single(obs), {
            key: a[0].item() for key, a in info.items() if key != "episode_id"
        }

    def reset(
        self, *, seed: int | None = None, options: dict[str, Any] | None = None
    ) -> tuple[_Batch, dict[str, Any]]:
        super().reset(seed=seed)
        return self._result(*self._vector.reset(seed=seed, options=options))

    def step(self, action: int) -> tuple[_Batch, float, bool, bool, dict[str, Any]]:
        if self._lenient and self._count:
            action = index(action) % self._count
        obs, reward, terminated, truncated, info = self._vector.step([action])
        row, details = self._result(obs, info)
        return row, float(reward[0]), bool(terminated[0]), bool(truncated[0]), details

    def close(self) -> None:
        self._vector.close()
