"""Matched-action benchmark gates. The Rust bench runs preflight before timing."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import platform
from statistics import fmean
from time import perf_counter_ns

import numpy as np
from civvis_rl import VecEnv, new_out_buffers

ROOT = Path(__file__).resolve().parents[1]
TARGET = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
SCHEDULE = TARGET / "step1" / "schedule.json"
LIMITS = {"ffi_overhead": 0.05, "total_wrapper_overhead": 0.10, "fixed_overhead_us": 50}
STEPS = 64
SCALE_REPEATS = 2
BATCHES = (1, 8, 32, 64, 128)
THREADS = (1, 2, 4, 8, 12)


def validate_case(case, profile, n, threads):
    indices = np.asarray(case["indices"])
    if (case["profile"] != profile or case["threads"] != threads
            or case["seeds"] != list(range(500_000, 500_000 + n))
            or indices.shape != (STEPS, n) or indices.dtype.kind not in "iu"
            or indices.min() < 0 or indices.max() >= 512):
        raise ValueError(f"expected the recorded {profile} {n}x{threads} schedule")


class Replay:
    def __init__(self, case, n=None, threads=None):
        self.case = case
        n = n or len(case["seeds"])
        # Use schedule prefixes for small batches and repeat at 128.
        columns = np.arange(n) % len(case["seeds"])
        self.seeds = np.asarray(case["seeds"], dtype=np.uint64)[columns]
        indices = np.asarray(case["indices"], dtype=np.int64)
        self.rows = np.ascontiguousarray(indices[:, columns])
        self.env = VecEnv(None, n, profile=case["profile"], num_threads=threads or case["threads"])
        self.buffers = [new_out_buffers(self.env.spec) for _ in range(2)]

    def parity(self):
        self.env.reset(self.seeds, out=self.buffers[1])
        count = 0
        for t, row in enumerate(self.rows):
            result = self.env.step(row, out=self.buffers[t % 2])
            if result["autoreset"].any() or result["refused"].any():
                raise ValueError(f"unexpected reset or refusal at step {t}")
            count += len(row)
        python = {"decisions": count, "hashes": self.env.state_hash().tolist()}
        if python != self.case["rust"] or python != self.case["raw"]:
            raise ValueError(f"{self.case['profile']} count or final hash mismatch")
        return python

    def sample(self, fresh=False, barrier=None, infer=None):
        batch = self.env.reset(self.seeds, out=self.buffers[1])
        if barrier is not None:
            barrier.wait(timeout=60)
        start = perf_counter_ns()
        for t, row in enumerate(self.rows):
            if infer is not None:
                infer(batch)
            batch = self.env.step(row) if fresh else self.env.step(row, out=self.buffers[t % 2])
        end = perf_counter_ns()
        if barrier is not None:
            barrier.wait(timeout=60)  # Keep the next reset outside every worker's timer.
        return start, end


def measure(replay, repeats, fresh=False, infer=None):
    replay.sample(fresh, infer=infer)  # Warm the trajectory, including both buffers.
    runs = [replay.sample(fresh, infer=infer) for _ in range(repeats)]
    return [end - start for start, end in runs]


def profile(replay, seconds=10):
    elapsed = decisions = 0
    while elapsed < seconds * 1e9:
        start, end = replay.sample()
        elapsed += end - start
        decisions += replay.rows.size
    print(f"Profiled {decisions} decisions in {elapsed / 1e9:.2f}s of steps")


def criterion_ns(name):
    path = TARGET / "criterion" / "step" / name / "step1" / "estimates.json"
    if path.stat().st_mtime_ns < SCHEDULE.stat().st_mtime_ns:
        raise ValueError(f"{path} predates the recorded schedule, rerun the step bench")
    value = json.loads(path.read_text())["mean"]["point_estimate"]
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"invalid Criterion mean for {name}")
    return value


def failed_gates(metrics):
    return [name for name, limit in LIMITS.items()
            if not math.isfinite(metrics[name]) or metrics[name] > limit]


def summarize(rust, python):
    means = {**rust, **{arm: fmean(samples) for arm, samples in python.items()}}
    raw, wrapper, py = means["raw_civvis"], means["rust_vecenv"], means["py_vecenv"]
    metrics = {
        "us_per_decision": {
            arm: ns / (1000 * STEPS * (1 if arm in ("rust_raw", "py_raw") else 64))
            for arm, ns in means.items()
        },
        "rust_wrapper_overhead": (wrapper - raw) / raw,
        "ffi_overhead": (py - wrapper) / wrapper,
        "total_wrapper_overhead": (py - raw) / raw,
        "fixed_overhead_us": (means["py_raw"] - means["rust_raw"]) / (1000 * STEPS),
    }
    return {**metrics, "failed_gates": failed_gates(metrics)}


def point(n, threads, processes, steps, samples):
    return {
        "num_envs": n, "num_threads": threads, "processes": processes,
        "samples_ns": samples,
        "decisions_per_second": n * steps * processes * 1e9 / fmean(samples),
    }


def worker(case, n, barrier):
    replay = Replay(case, n, 4)
    replay.sample()
    return [replay.sample(barrier=barrier) for _ in range(SCALE_REPEATS)]


def inference_grid(case, batches=BATCHES, threads=THREADS):
    """Measure the probe forward pass plus simulation on the same recorded actions."""
    import torch
    from civvis_rl.probe_ppo import ProbePolicy

    torch.manual_seed(0)
    model = ProbePolicy(Replay(case, 1, 1).env.spec["cand_vocab_size"]).eval()
    points = []
    with torch.inference_mode():
        for torch_threads in (1, 4):
            torch.set_num_threads(torch_threads)
            for n in batches:
                rows = np.arange(n)

                def infer(batch):
                    model(model.inputs(batch, rows))

                for count in threads:
                    samples = measure(Replay(case, n, count), SCALE_REPEATS, infer=infer)
                    points.append({**point(n, count, 1, len(case["indices"]), samples),
                                   "torch_threads": torch_threads})
    return points


def process_point(case, n, processes):
    # Each spawned process owns a fresh Rayon pool. Synchronize after every
    # reset, then time the interval from the first start to the last finish.
    ctx = mp.get_context("spawn")
    with ctx.Manager() as manager, ProcessPoolExecutor(processes, mp_context=ctx) as pool:
        barrier = manager.Barrier(processes)
        jobs = [pool.submit(worker, case, n, barrier) for _ in range(processes)]
        runs = [job.result() for job in jobs]
    samples = [max(end for _, end in group) - min(start for start, _ in group)
               for group in zip(*runs)]
    return point(n, 4, processes, len(case["indices"]), samples)


def markdown(report):
    us = report["us_per_decision"]
    status = "FAIL" if report["failed_gates"] else "PASS"
    lines = [
        f"# Matched-action performance · {status}",
        "",
        f"Three-way parity passed for {STEPS} decisions on each train seed 500000–500063.",
        "Times are means over whole schedules divided by decision count. Resets and hashing are excluded.",
        "",
        "| Profile | Envs × threads | Arm | µs/decision |",
        "|---|---:|---|---:|",
        f"| Domination | 64 × 8 | t_raw · CIVVIS | {us['raw_civvis']:.3f} |",
        f"| Domination | 64 × 8 | t_rust · VecEnv | {us['rust_vecenv']:.3f} |",
        f"| Domination | 64 × 8 | t_py · double buffers | {us['py_vecenv']:.3f} |",
        f"| Domination | 64 × 8 | Python fresh arrays | {us['py_fresh']:.3f} |",
        f"| Raw | 1 × 1 | Rust VecEnv | {us['rust_raw']:.3f} |",
        f"| Raw | 1 × 1 | Python double buffers | {us['py_raw']:.3f} |",
        "",
        f"Rust VecEnv overhead vs raw CIVVIS was {report['rust_wrapper_overhead']:+.2%}.",
        "",
        "| Gate | Measured | Limit | Result |",
        "|---|---:|---:|---|",
    ]
    for name, limit in LIMITS.items():
        status = "FAIL" if name in report["failed_gates"] else "PASS"
        fmt = ".2f" if name.endswith("_us") else ".2%"
        lines.append(f"| {name} | {report[name]:{fmt}} | {limit:{fmt}} | {status} |")
    lines += [
        "",
        "## Python decisions per second",
        "",
        f"Each point uses {SCALE_REPEATS} timed schedules after one warm-up with double buffers.",
        "Smaller batches take a prefix of the 64 trajectories. At 128 the same 64 run twice in parallel.",
        "",
        "| Envs | 1 thread | 2 | 4 | 8 | 12 |",
        "|---:|---:|---:|---:|---:|---:|",
    ]
    for n in BATCHES:
        row = [f"{p['decisions_per_second']:.0f}" for p in report["scaling"] if p["num_envs"] == n]
        lines.append(f"| {n} | " + " | ".join(row) + " |")
    lines += [
        "",
        "Each spawned process replays the first 32 trajectories on four threads.",
        "Throughput uses total decisions over the interval from the first start to the last finish.",
        "",
        "| Processes | Decisions/s |",
        "|---:|---:|",
    ]
    for p in report["multiprocessing"]:
        lines.append(f"| {p['processes']} | {p['decisions_per_second']:.0f} |")
    lines += [
        "",
        "## Simulation with CPU probe inference",
        "",
        "Decisions per second include input preparation and one forward pass per batch.",
        "Recorded actions keep the work identical. The policy uses seed 0 and no optimizer.",
        "",
        "| Torch threads | Envs | 1 simulator thread | 2 | 4 | 8 | 12 |",
        "|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for threads in (1, 4):
        for n in BATCHES:
            row = [f"{p['decisions_per_second']:.0f}" for p in report["inference_scaling"]
                   if p["torch_threads"] == threads and p["num_envs"] == n]
            lines.append(f"| {threads} | {n} | " + " | ".join(row) + " |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check", action="store_true", help="run after cargo bench -- --save-baseline step1")
    modes.add_argument("--preflight", action="store_true", help="verify counts and final hashes only")
    modes.add_argument("--point", choices=["64x8"], help="profile the recorded Python replay")
    args = cli.parse_args(argv)
    schedule = SCHEDULE.read_bytes()
    cases = json.loads(schedule)
    validate_case(cases["matched"], "domination", 64, 8)
    matched = Replay(cases["matched"])
    if args.point:
        profile(matched)
        return 0

    validate_case(cases["fixed"], "raw", 1, 1)
    fixed = Replay(cases["fixed"])
    parity = {}
    for name, replay in (("matched", matched), ("fixed", fixed)):
        parity[name] = {
            "seeds": replay.case["seeds"],
            "raw_civvis": replay.case["raw"],
            "rust_vecenv": replay.case["rust"],
            "py_vecenv": replay.parity(),
        }
    print("PARITY OK 64/64 envs and 1/1 raw", flush=True)
    if args.preflight:
        return 0

    rust = {arm: criterion_ns(arm) for arm in ("raw_civvis", "rust_vecenv", "rust_raw")}
    python = {
        "py_vecenv": measure(matched, 10),
        "py_fresh": measure(matched, 10, fresh=True),
        "py_raw": measure(fixed, 100),
    }
    report = {
        "manifest": {k: v for k, v in matched.env.manifest.items() if k != "cand_vocab"},
        "python": platform.python_version(), "numpy": np.__version__,
        "schedule_sha256": sha256(schedule).hexdigest(),
        "steps_per_env": STEPS, "parity": parity,
        "criterion_mean_ns_per_schedule": rust,
        "python_samples_ns_per_schedule": python,
        "limits": LIMITS, **summarize(rust, python),
        "scaling": [
            point(n, threads, 1, STEPS, measure(Replay(cases["matched"], n, threads), SCALE_REPEATS))
            for n in BATCHES for threads in THREADS
        ],
        "multiprocessing": [process_point(cases["matched"], 32, p) for p in (1, 2, 3)],
        "inference_scaling": inference_grid(cases["matched"]),
    }
    results = ROOT / "results"
    results.mkdir(exist_ok=True)
    (results / "perf_scaling.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    (results / "perf_scaling.md").write_text(markdown(report))
    status = "FAILED" if report["failed_gates"] else "OK"
    print(f"THIN {status} ffi={report['ffi_overhead']:.2%} "
          f"total_vs_raw={report['total_wrapper_overhead']:.2%} "
          f"fixed={report['fixed_overhead_us']:.2f}us")
    return int(bool(report["failed_gates"]))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise SystemExit(f"Benchmark aborted: {error}") from error
