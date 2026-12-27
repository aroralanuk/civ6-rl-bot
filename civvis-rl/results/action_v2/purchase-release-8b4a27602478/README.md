# Task 29 · Purchase recovery in the release build

**The release reproduced all 18 scripted branches.** On one staged position, the legacy executor and the observed executor with no extra plan both ended without a unit after a missing or refused faith purchase. One extra plan let the observed executor buy the Pikeman with gold and move it onto the hill, provided the gold option was available.

| Initial faith offer | Gold offered | Legacy decisions | Observed, no replan | Observed, one extra plan |
|---|---|---|---|---|
| Available | Either | 4, deployed | 4, deployed | 4, deployed |
| Missing | No | 2, no unit | 2, no unit | 2, no unit |
| Missing | Yes | 2, no unit | 2, no unit | 4, deployed |
| Refusal injected | No | 3, no unit | 3, no unit | 3, no unit |
| Refusal injected | Yes | 3, no unit | 3, no unit | 5, deployed |

Counts include EndTurn and refused submissions. A missing offer costs no submission. The [six matched comparisons](report.json) and ordered [debug branches](../purchase-recovery-78428ba008d7/branches.txt) agree. The [fixture](../../../tools/ttm/tests/support/faith_continuations.rs) supplies resources, technology, terrain and a scripted plan. All branches start from clones of the same position on engineering map 100123. They give no independent estimate of win rate, natural support, what AdvancedAI would propose or what a neural policy can learn.

## What was verified

- Release `53154992e701fc1365b4f4d3c8cdee273fb9101e` passed 25 protocol and 16 executor tests. The [receipts](checks.json) reconcile 11 starts on each of 100123 and 100139. These 22 engineering starts bring the total across [the earlier checks](../purchase-recovery-78428ba008d7/README.md) and this release to 163. The dispatcher did not run.
- The first preflight stopped before any reservation. Its historical synthetic fixture used debug reports without `native_mismatches`. The [offline check](../../../tests/av2_executor_history.sh) now runs the seven original tests with their original reader. The current reader reproduced the separate 36-case release report byte for byte and rejected each of 108 copies with that counter removed. No historical records changed.
- An offline checker rejected five corrupt copies, covering reported recovery, movement, constructor identity, revision and filtered tests. It also rejected an attempt to disable its assertions.
- **HOLD.** The full Task 28 comparison still requires the reviewed revision, 22 test starts, 72 dispatcher starts, an audit of changed choices and a zero-start resume. The Task 27 development replay, Task 29 screen and learning study have separate prerequisites.

## Verify the closed evidence

From `civvis-rl/` with the project Python environment and local public archives installed, run the commands below. The history check requires the original Git revision. The remaining checks use the closed bundle and tracked files. None creates a game.

```bash
set -euo pipefail
export AV2_ARTIFACTS="${AV2_ARTIFACTS:-$PWD/../artifacts/action_v2}"
export PYTHONDONTWRITEBYTECODE=1
bundle="$AV2_ARTIFACTS/8b4a2760247873362a6de0b07ecd52bed714c47be256f0446c500cea2bd80743"
summary="results/action_v2/purchase-release-8b4a27602478"
(cd "$bundle" && printf '%s  SHA256SUMS\n' "${bundle##*/}" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
(cd "$summary" && shasum -a 256 -c SHA256SUMS)
bash tests/av2_executor_history.sh
cmp "$summary/checks.json" "$bundle/paired-confirmed.json"
run="$bundle/paired-release-02/attempt-01"
python -O -m scripts.av2.interventions --faith-continuations --root "$run" | cmp - "$summary/report.json"
rg '^av2_faith_(continuation|legacy) ' "$run/tests/av2_executor.log" | cmp - results/action_v2/purchase-recovery-78428ba008d7/branches.txt
```
