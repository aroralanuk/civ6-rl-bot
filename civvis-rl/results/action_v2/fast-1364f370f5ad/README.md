# Tasks 20–26 focused regression

At `d9e6289cde2b73492fd51ce5d24237a31ff65f3d`, all eight signed check targets passed. **The suite missed its five-minute goal.** It took 839.41 seconds on a warm release build. The lab package refreshes its revision stamp on every Cargo invocation. Cargo reported 4m 35s, 4m 37s and 4m 33s for three separate lab targets. Preserve build freshness and individual test results in any batching experiment. These diagnostic timings include compilation and shared host activity. They give no simulation or training throughput estimate.

The [audit](integrity.json) covers 204 Python tests and 51 Rust tests. All 130 engineering starts matched the reserved order, 107 on 100123 and 23 on 100139. That includes 20 trace, 27 control and 83 reference starts. The run used release mode, one Rust test thread, two Cargo build jobs, `v2-lab` for TTM and `trace,audit,testing` for Env.

- All 52 trace records matched the Task 23 fixture.
- Four control outcomes and 32 witnesses matched Task 25. The control outcome comparison excluded the run identifier and elapsed wall times.
- All 36 reference outcomes and 106 witnesses matched the earlier Task 26 release check. The reference outcome comparison excluded elapsed wall times. Twelve mutations of the saved evidence were rejected.
- A temporary local test signer authenticated the task list. The signer confers no authority over the blind or confirmation panels.

This checkpoint covers the focused regression only. The full development panel, causal explanation, executor review and learning and performance gates remain separate. Confirmation is on HOLD.

## Offline verification

From `civvis-rl/` with the project Python environment active, use the local artifact store from this run. The directory is the digest of the inventory covering 37 files. The archived schedule records the original build paths and commands. The following commands validate the existing evidence without creating a game or writing into the archive.

```bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.
id=1364f370f5ade2576a3eadcf4f0ba272ddc400b425edf089936935f2e8987eb4
a="../artifacts/action_v2/$id"
r=results/action_v2/fast-1364f370f5ad
(cd "$r" && shasum -a 256 -c inventory.sha256)
(cd "$a" && printf '%s  SHA256SUMS\n' "$id" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
python -m scripts.av2.custody reconcile --root "$a/engineering"
python "$a/audit_suite.py" "$a" "$a/controls25" "$a/reference26" | cmp - "$r/integrity.json"
```

The same inventory contains a separate read-only check of the Task 28 debug handoff against the Task 26 short controls. This uses the original debug archive `bb142d93cfbee17ed84f4d4669b8fe1f6fc4afded9f9c26a914401417c2217ed` and reference checkpoint `0be2d16fa2a0562e2a424aa5ced759258b308bf10b9cfd80ea9c51d3125a158d`. The checker verifies both inventories and uses temporary copies for extraction. Reproduce the recorded 36 cases, 854 events, 18 common control comparisons and 215 physical starts across the original attempts with the following command in the same shell.

```bash
python "$a/supplement/recheck28.py" ../artifacts/action_v2 | cmp - "$a/supplement/recheck-archive-02.log"
```
