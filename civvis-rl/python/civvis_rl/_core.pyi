from collections.abc import Mapping
from typing import Any, final

import numpy as np
import numpy.typing as npt

__all__ = ["VecEnv", "EnvPanic", "new_out_buffers"]

_Batch = dict[str, np.ndarray]
_Indices = npt.NDArray[np.int64] | list[int] | tuple[int, ...]
_Seeds = npt.NDArray[np.uint64] | list[int] | tuple[int, ...]

class EnvPanic(RuntimeError):
    reports: list[dict[str, Any]]
    result: _Batch

@final
class VecEnv:
    def __new__(
        cls,
        config: Mapping[str, Any] | None,
        num_envs: int,
        *,
        profile: str = "domination",
        num_threads: int | None = None,
        base_seed: int = 0,
        allow_blind_seeds: bool = False,
        dump_dir: str | None = None,
    ) -> VecEnv: ...
    @property
    def spec(self) -> dict[str, Any]: ...
    @property
    def manifest(self) -> dict[str, Any]: ...
    def reset(
        self,
        seeds: _Seeds | None = None,
        env_ids: _Indices | None = None,
        out: _Batch | None = None,
    ) -> _Batch: ...
    def step(self, actions: _Indices, out: _Batch | None = None) -> _Batch: ...
    def candidates_json(self, env_id: int) -> list[str]: ...
    def raw_legal_json(self, env_id: int) -> list[str]: ...
    def terminal_info(self, env_id: int) -> dict[str, Any]: ...
    def state_hash(self) -> npt.NDArray[np.uint64]: ...
    def snapshot(self, env_id: int) -> bytes: ...
    def restore(self, env_id: int, data: bytes) -> None: ...
    def fork_env(self, src: int, dst: int) -> None: ...

def new_out_buffers(spec: dict[str, Any]) -> _Batch: ...
