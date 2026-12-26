"""P0-8 on the installed extension. Keep both native imports out of collection."""

import gc
import multiprocessing as mp
import os
import resource
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

BASIC = {"seats": ["Learner", "Basic", "Basic"]}
BASE_SEED = 535_278  # C5 constructor readback uses fixture 750479.


@pytest.mark.parametrize("order", ["torch_first", "ext_first", "torch_first_debug"])
def test_allocator(order):
    _run(order)


@pytest.mark.parametrize("method", ["fork", "spawn", "forkserver"])
def test_C13_child_episode(method):
    _run(method)


def _run(case):
    command = [sys.executable, "-X", "faulthandler"]
    env = os.environ.copy()
    env.pop("PYTHONOPTIMIZE", None)  # Keep assertions in the standalone script.
    if case == "torch_first_debug":
        command.extend(["-X", "dev"])
        env["PYTHONMALLOC"] = "debug"
    # The process group includes the multiprocessing children. A native
    # deadlock can prevent even Python's own timeout handlers from running.
    with subprocess.Popen(
        [*command, __file__, case], env=env, start_new_session=True
    ) as process:
        try:
            status = process.wait(timeout=300)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            pytest.fail(f"{case} hung for 300 seconds")
        assert status == 0, f"{case} exited with status {status}"


def _episode(seed):
    import torch
    from civvis_rl._core import VecEnv, new_out_buffers

    # Rust reads torch actions and writes a torch-owned turn counter via NumPy.
    env = VecEnv(BASIC, 1, num_threads=1, base_seed=BASE_SEED)
    actions = torch.zeros(1, dtype=torch.int64).numpy()
    turn = torch.zeros(1, dtype=torch.int32)
    out = new_out_buffers(env.spec)
    out["turn"] = turn.numpy()
    env.reset([seed], out=out)
    assert turn.item() == 1
    for _ in range(100):
        batch = env.step(actions, out=out)  # EndTurn
        if batch["terminated"][0]:
            assert turn.item() > 1 and not batch["truncated"][0]
            return
    raise AssertionError(f"seed {seed} did not terminate within 100 turns")


def _churn():
    import torch
    from civvis_rl._core import VecEnv

    env = VecEnv(BASIC, 1, num_threads=1, base_seed=BASE_SEED)
    batch = env.reset([100000])
    peaks = []
    for _ in range(5):
        for _ in range(60):
            held = torch.from_numpy(batch["spatial"])
            expected = held.clone()
            done = batch["terminated"][0] or batch["truncated"][0]
            del batch  # Only torch now retains the Rust allocation.
            # Keep churn on the same fixture even if a game ends early.
            batch = env.reset([100000]) if done else env.step([0])
            assert torch.equal(held, expected)
            del held, expected
        gc.collect()
        # ru_maxrss is bytes on macOS and KiB on Linux.
        scale = 1 if sys.platform == "darwin" else 1024
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peaks.append(round(rss * scale / 1e6, 1))
    print(f"Peak RSS after each 60 steps (MB) {peaks}")


def _children(method):
    import torch

    # Populate heaps, the interner and torch before forking at a quiescent point.
    _episode(100000)
    torch.randn(256, 256) @ torch.randn(256, 256)
    ctx = mp.get_context(method)
    children = [
        ctx.Process(target=_episode, args=(seed,)) for seed in range(100001, 100005)
    ]
    for child in children:
        child.start()
    for child in children:
        child.join()
        assert child.exitcode == 0, f"{method} child {child.pid} exited {child.exitcode}"


if __name__ == "__main__":
    case = sys.argv[1]
    if case == "torch_first_debug":
        assert sys.flags.dev_mode and os.environ["PYTHONMALLOC"] == "debug"
    if case.startswith("torch_first"):
        import torch
        assert "civvis_rl._core" not in sys.modules
        import civvis_rl._core as core
    else:
        import civvis_rl._core as core
        assert "torch" not in sys.modules
        import torch

    print(f"{case} torch={torch.__version__} extension={core.__file__}", flush=True)
    torch.set_num_threads(1)
    if case in ("fork", "spawn", "forkserver"):
        _children(case)
    else:
        _churn()
        with ThreadPoolExecutor(max_workers=8) as pool:
            games = [pool.submit(_episode, seed) for seed in range(100000, 100008)]
            y = torch.randn(256, 256)
            for _ in range(100):
                y = torch.tanh(y @ y.T / 256)
            for game in games:
                game.result()
