"""Gymnasium interfaces for one learner per game.

Use the bool `cand_mask` for policy logits. For a Discrete space's sample()
pass mask=obs["cand_mask"].astype(np.int8). An empty mask means no decision.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from operator import index
from typing import Any

import gymnasium as gym
import numpy as np
from gymnasium import spaces
from gymnasium.vector import AutoresetMode, VectorEnv
from gymnasium.vector.utils import batch_space

from . import EnvPanic, VecEnv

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


def _split(seed: int, policy: dict[str, Any]) -> str | None:
    if seed < 0:
        raise ValueError("seed must be nonnegative")
    for split in ("train", "dev", "blind"):
        lo, hi = policy[split]
        if lo <= seed <= hi:
            return split
    return None


def _map_seed(seed: int, policy: dict[str, Any]) -> int:
    """Preserve declared map seeds for C5 and map other RNG inputs into train."""
    value = index(seed)
    if _split(value, policy) is not None:
        return value
    lo, hi = policy["train"]
    return lo + value % (hi - lo + 1)


def _training_seed(rng: np.random.Generator, policy: dict[str, Any]) -> int:
    lo, hi = policy["train"]
    return int(rng.integers(lo, hi, endpoint=True))


def _episode_seed(policy: dict[str, Any], row: int, episode: int) -> int:
    """C5 for None entries in a mixed list. Rust takes all seeds or none."""
    # Match crates/env/src/seed.rs so a mixed reset is a single atomic call.
    mask = (1 << 64) - 1
    x = policy["base"] ^ (row << 32) ^ episode
    z = (x + 0x9E3779B97F4A7C15) & mask
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & mask
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & mask
    lo, hi = policy["train"]
    return lo + (z ^ (z >> 31)) % (hi - lo + 1)


class CivvisVectorEnv(VectorEnv):
    """One Rust batch. Sample only live rows and skip info["autoreset"] transitions.

    A scalar seed expands to seed+i within one split. Explicit lists choose
    each map independently. Seeds outside all splits map into train. Omitted
    seeds, None entries and NEXT_STEP resets use the native C5 training
    sequence.

    For vector workers, set base_seed=worker_id << 48 with a unique
    16-bit worker ID. C5 uses bits 32–47 for up to 65,536 rows and bits
    0–31 for the first 2**32 episodes per row. Shifting by 32 would
    overlap the row ID. Maps can still repeat by chance across 900,000
    training seeds.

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
        self._next_episode = np.zeros(num_envs, dtype=np.uint64)
        self._core: VecEnv | None = core
        self.num_envs = num_envs
        spec = core.spec
        self.single_observation_space = _observation_space(spec)
        self.single_action_space = spaces.Discrete(spec["k_max"])
        self.observation_space = batch_space(self.single_observation_space, num_envs)
        self.action_space = batch_space(self.single_action_space, num_envs)

    def _record_episodes(
        self, batch: _Batch, reports: Sequence[dict[str, Any]] = ()
    ) -> None:
        # C11: healthy rows may autoreset during a panic. Poisoned rows
        # are zeroed even on later masked resets, so never rewind a counter.
        np.maximum(self._next_episode, batch["episode"] + 1, out=self._next_episode)
        for report in reports:
            self._next_episode[report["env_id"]] = report["episode"] + 1

    def _result(self, batch: _Batch) -> tuple[_Batch, _Batch]:
        self._record_episodes(batch)
        obs = {key: batch[key] for key in self.single_observation_space}
        info = {
            key: batch[key]
            for key in ("seat", "turn", "overflow", "refused", "autoreset")
        }
        info["episode_id"] = batch["episode"]
        info["verdict"] = batch["verdict"][:, self._learner].copy()
        return obs, info

    def _reset_seeds(
        self, seed: int | Sequence[int | None] | None, rows: Sequence[int]
    ) -> list[int] | None:
        if seed is None:
            return None
        if isinstance(seed, int):
            split = _split(seed, self._seeds)
            if any(_split(seed + i, self._seeds) != split for i in rows):
                raise ValueError(f"seed {seed} expands across a split boundary")
            return [_map_seed(seed + i, self._seeds) for i in rows]
        if len(seed) != self.num_envs:
            raise ValueError(f"expected {self.num_envs} reset seeds, got {len(seed)}")
        if all(seed[i] is None for i in rows):
            return None
        seeds = []
        for i in rows:
            value = seed[i]
            if value is None:
                value = _episode_seed(self._seeds, i, int(self._next_episode[i]))
            seeds.append(_map_seed(value, self._seeds))
        return seeds

    def reset(
        self,
        *,
        seed: int | np.integer | Sequence[int | None] | None = None,
        options: dict[str, Any] | None = None,
    ) -> tuple[_Batch, _Batch]:
        if self._core is None:
            raise gym.error.ClosedEnvironmentError()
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
        if isinstance(seed, np.integer):
            seed = index(seed)
        seeds = self._reset_seeds(seed, range(self.num_envs) if ids is None else ids)
        try:
            batch = self._core.reset(seeds, env_ids=ids)
        except EnvPanic as error:
            self._record_episodes(error.result, error.reports)
            raise
        if isinstance(seed, int):
            super().reset(seed=seed)
        obs, info = self._result(batch)
        info["terminated"] = batch["terminated"]
        info["truncated"] = batch["truncated"]
        return obs, info

    def step(
        self, actions: np.ndarray | list[int] | tuple[int, ...]
    ) -> tuple[_Batch, np.ndarray, np.ndarray, np.ndarray, _Batch]:
        if self._core is None:
            raise gym.error.ClosedEnvironmentError()
        try:
            batch = self._core.step(actions)
        except EnvPanic as error:
            self._record_episodes(error.result, error.reports)
            raise
        obs, info = self._result(batch)
        rewards = batch["reward"][:, self._learner].copy()
        return obs, rewards, batch["terminated"], batch["truncated"], info

    def close_extras(self) -> None:
        # Drop the Rust worker pool even if the adapter stays referenced.
        self._core = None


class CivvisEnv(gym.Env):
    """Single game. Call reset() after termination or truncation.

    reset(seed=s) selects the first map and seeds later training maps.
    Supplying base_seed pins unseeded resets to the native C5 sequence
    instead, for matching a particular vector row.

    Only use lenient=True with conformance checkers that sample unmasked
    Discrete indices. Training keeps the default strict C8 validation.
    """

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        profile: str = "domination",
        lenient: bool = False,
        *,
        base_seed: int | None = None,
        allow_blind_seeds: bool = False,
        dump_dir: str | None = None,
    ) -> None:
        if not isinstance(lenient, bool):
            raise TypeError("lenient must be a bool")
        self._vector = CivvisVectorEnv(
            config,
            1,
            profile,
            base_seed=0 if base_seed is None else base_seed,
            allow_blind_seeds=allow_blind_seeds,
            dump_dir=dump_dir,
        )
        self._base_seed = base_seed
        self._map_rng: np.random.Generator | None = None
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
        self,
        *,
        seed: int | np.integer | None = None,
        options: dict[str, Any] | None = None,
    ) -> tuple[_Batch, dict[str, Any]]:
        seed = None if seed is None else index(seed)
        map_seed = seed
        if seed is None and self._map_rng is not None:
            map_seed = _training_seed(self._map_rng, self._vector._seeds)
        obs, info = self._vector.reset(seed=map_seed, options=options)
        super().reset(seed=seed)
        if seed is not None and self._base_seed is None:
            self._map_rng = self.np_random
        return self._result(obs, info)

    def step(self, action: int) -> tuple[_Batch, float, bool, bool, dict[str, Any]]:
        if not self._count:
            raise gym.error.ResetNeeded("Call reset() before stepping CivvisEnv")
        if self._lenient:
            action = index(action) % self._count
        obs, reward, terminated, truncated, info = self._vector.step([action])
        row, details = self._result(obs, info)
        return row, float(reward[0]), bool(terminated[0]), bool(truncated[0]), details

    def close(self) -> None:
        self._vector.close()
