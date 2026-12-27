# Task 27 · Testing attribution inputs before reserving games

**The frozen evidence passes both readers. The live replay remains on hold.**
The original Python reader could bind the [reference panel](../reference-6530ca21e623/README.md)
and [visibility report](../visibility-457ab36d6c73/README.md), but Rust
still rejected every `first_board_difference` event during dispatch.
That disagreement would have stopped the dispatcher after a reservation.

| Check on copies of the closed records | Observed result |
|---|---|
| Omit the visibility evidence | Python returned all 62 unresolved comparisons. |
| Supply the reviewed evidence to the old Rust reader at `bc3479c` | Exit 2 with a failed reference event. |
| Match the reviewed batches at `c3582b4` | Rust accepted all 62 comparisons exactly once. |
| Share plan resolution between the check and the workers at `4c2247d` | Both readers accepted the inputs. No shard was written. |
| Replace the first order count and update its receipt | Rust rejected the changed proof. |
| Shift the first batch offset by one | Rust rejected E+-exact, map 10003, seat 1, turn 36. |

The exception requires the original nine runs and pinned hashes for the pairs,
events and report. It matches the map, seat, turn, arm, order count, log equality
and whether gameplay changed. Only two comparisons on map 10007, seat 1,
turn 25 included a gameplay change. An independent single-worker reference
gets no exceptions. Unresolved attribution, a mismatch in E0, or a reference
without the required evidence still blocks evaluation.

The Rust tests exercised 13 altered boundary fields, a repeated witness,
missing witnesses and the full 26-batch join. The eight attribution unit
tests and 25 protocol tests passed. Formatting and strict Clippy passed
for the changed Rust targets. The integration check used debug builds,
the [closed input receipt](causes-inputs.json) and a disposable copy of
the reference ledger. Its hash stayed `804547238bc59e4fb275ded3c5dd7a5de2db67181edb7a5913f686cefad8f547`.
The schedule contains 600 entries. **Zero games were started or reserved.**

## Reproduce the offline check

Use a clean checkout and its pinned simulator with the project Python
environment active. Run from `civvis-rl/` with the local archives installed.
The [script](../../../tests/av2_reference_binding.sh) reads completed
studies and corrupts only disposable copies. It never uses the live
`causes` command.

```bash
set -euo pipefail
export AV2_ARTIFACTS="${AV2_ARTIFACTS:-$PWD/../artifacts/action_v2}"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$PWD/target}"
cargo build --locked -p civvis-ttm --features v2-lab --bin v2lab
bash tests/av2_reference_binding.sh "$CARGO_TARGET_DIR/debug/v2lab"
```

The check prints the run digest for the inspected executable. A separately
built test executable has a different identity even at the same revision.
Use the [Task 27 procedure](../../../plans/action-interface-v2.md#task-27--classify-first-divergence-and-causal-chains)
on the final release and its own fresh ledger before a real reservation.
Never copy the archived ledger or the receipt below into a live campaign.

The local archive `b96db7972ed665360330d835f0fcefca60781d525c72697b5ae333b977f7b002` retains build logs, both failing and passing
evidence, the schedule and the test script with its two deliberate
input changes. Verify it from the same directory.

```bash
p="$AV2_ARTIFACTS/b96db7972ed665360330d835f0fcefca60781d525c72697b5ae333b977f7b002"
(cd "$p" && printf '%s  SHA256SUMS\n' "${p##*/}" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
d=results/action_v2/reference-binding-b96db7972ed6
(cd "$d" && shasum -a 256 -c SHA256SUMS)
cmp "$p/preflight-evidence/causes-inputs.json" "$d/causes-inputs.json"
cmp "$p/preflight-evidence/av2_reference_binding.sh" tests/av2_reference_binding.sh
```
