# Matched-action performance · PASS

Three-way parity passed for 64 decisions on each train seed 500000–500063.
Times are means over whole schedules divided by decision count. Resets and hashing are excluded.

| Profile | Envs × threads | Arm | µs/decision |
|---|---:|---|---:|
| Domination | 64 × 8 | t_raw · CIVVIS | 63.192 |
| Domination | 64 × 8 | t_rust · VecEnv | 56.324 |
| Domination | 64 × 8 | t_py · double buffers | 50.345 |
| Domination | 64 × 8 | Python fresh arrays | 53.739 |
| Raw | 1 × 1 | Rust VecEnv | 122.793 |
| Raw | 1 × 1 | Python double buffers | 126.874 |

Rust VecEnv overhead vs raw CIVVIS was -10.87%.

| Gate | Measured | Limit | Result |
|---|---:|---:|---|
| ffi_overhead | -10.62% | 5.00% | PASS |
| total_wrapper_overhead | -20.33% | 10.00% | PASS |
| fixed_overhead_us | 4.08 | 50.00 | PASS |

## Python decisions per second

Each point uses 2 timed schedules after one warm-up with double buffers.
Smaller batches take a prefix of the 64 trajectories. At 128 the same 64 run twice in parallel.

| Envs | 1 thread | 2 | 4 | 8 | 12 |
|---:|---:|---:|---:|---:|---:|
| 1 | 4828 | 4849 | 4854 | 4868 | 4797 |
| 8 | 4725 | 8098 | 10797 | 11235 | 11161 |
| 32 | 4009 | 7816 | 13561 | 18043 | 12143 |
| 64 | 3944 | 7373 | 13641 | 19965 | 12543 |
| 128 | 3840 | 7528 | 13627 | 20853 | 13159 |

Each spawned process replays the first 32 trajectories on four threads.
Throughput uses total decisions over the interval from the first start to the last finish.

| Processes | Decisions/s |
|---:|---:|
| 1 | 13451 |
| 2 | 24224 |
| 3 | 27725 |

## Simulation with CPU probe inference

Decisions per second include input preparation and one forward pass per batch.
Recorded actions keep the work identical. The policy uses seed 0 and no optimizer.

| Torch threads | Envs | 1 simulator thread | 2 | 4 | 8 | 12 |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 3663 | 3806 | 3799 | 3786 | 3699 |
| 1 | 8 | 4336 | 7066 | 9247 | 9204 | 9094 |
| 1 | 32 | 3866 | 6837 | 11104 | 14105 | 9991 |
| 1 | 64 | 3682 | 6482 | 10958 | 15004 | 10320 |
| 1 | 128 | 3641 | 6744 | 11348 | 16098 | 10979 |
| 4 | 1 | 3690 | 3790 | 3773 | 3751 | 3781 |
| 4 | 8 | 4184 | 6787 | 8906 | 9043 | 8800 |
| 4 | 32 | 3759 | 6846 | 11318 | 14265 | 10526 |
| 4 | 64 | 3723 | 6723 | 11579 | 15980 | 10784 |
| 4 | 128 | 3694 | 6968 | 12016 | 17562 | 11456 |
