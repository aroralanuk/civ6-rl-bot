# Native Python step profile

The named Domination profile replayed the 64 × 8 matched schedule under CPython 3.12 on Linux arm64. The release wheel passed preflight for all 64 boards and the raw singleton before sampling. Docker granted the profiler `SYS_PTRACE`. This test measures where the Python caller spends time. The throughput comparison ran separately on macOS arm64 without a profiler.

Keep idle samples. The caller releases the GIL and normally sleeps in Rayon while workers run. The first native trace without idle waits retained just 35 samples, including startup. The [100 Hz flame graph](pyspy.svg) includes these waits. The table uses independent folded traces and restricts the denominator to the line in `Replay.sample` calling `env.step`. This excludes imports and resets.

| Rate | Step stacks | Inside Rust VecEnv::step | All remaining stacks | Remaining share |
|---|---:|---:|---:|---:|
| 100 Hz | 997 | 985 | 12 | 1.20% |
| 400 Hz | 4,118 | 3,999 | 119 | 2.89% |

Both estimates are under 5%. The remaining stacks include **all** conversion work visible on this thread, Python dispatch, unclassified symbols and lock acquisition. A waiting stack also contains the outer PyO3 trampoline. Counting it as conversion would charge the entire simulation to PyO3. Sample share is an estimate. The profiler itself changes throughput, especially at high rates.

The earlier implementation called a NumPy ufunc for each of five boolean arrays. In that build, 93 of 1,096 step samples at 100 Hz and 240 of 4,100 at 400 Hz were outside the simulator. A 999 Hz stress run increased this to 1,980 of 9,865. The final implementation normalizes unsigned byte views in Rust and interns the dictionary keys. An interrupted measurement during machine sleep produced warnings of up to 18 seconds of sampling delay and was discarded in full.

## Reproduce

Generate the schedule using the step benchmark, then copy it to `$CARGO_TARGET_DIR/step1/schedule.json` on the profiling machine. From `civvis-rl` with the release wheel and py-spy installed, run

```sh
python scripts/bench_scaling.py --preflight
for rate in 100 400; do
    py-spy record --native --idle --rate "$rate" --format raw -o "/tmp/step-$rate.raw" -- \
        python scripts/bench_scaling.py --point 64x8
done
py-spy record --native --idle -o results/pyspy.svg -- python scripts/bench_scaling.py --point 64x8
```

Filter each raw stack for the step call, then sum its trailing sample count. In this release build the matching frames are `Replay.sample (bench_scaling.py:70)` and the Rust symbol ending in `6VecEnv4step`. A generic signature containing `civvis_env::vec::BatchError` alone does not identify a simulator frame. Inspect the symbols again after changing the script or toolchain.
