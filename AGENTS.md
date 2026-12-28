# Action Interface V2 subtasks

Run independent work in parallel by default. Follow the dependency graph and
the CPU and custody rules in `civvis-rl/plans/action-interface-v2.md` sections
8 and 10. For already authorized concurrent assignments, use separate worktrees
from the accepted integration tip. Keep each assignment's outputs separate.

- From the repository root, source `civvis-rl/scripts/av2.sh`. Eligible jobs
  default to four workers. Share the host allocation across concurrent jobs.
  Set `AV2_WORKERS` to a smaller allocation before previewing a run. Use
  `AV2_WORKERS=1` for serial work. Keep each map's inner thread count at one.
- From `civvis-rl/`, run independent Python fixtures together with
  `python -m scripts.av2.offline` or append module names such as
  `causes causes_dispatch strike`. The signed fast suite remains required.
- For new parallel-capable commands, use the same worker budget for preview,
  dispatch and verification. Partition by whole map, preserve ordered receipts
  and keep one coordinator responsible for reservations and publication.
- Preserve serial evidence contracts, exclusive benchmarks and frozen
  campaigns. Worker defaults grant no authority to start games, alter an
  active run, or skip approval, resource or evidence checks.
