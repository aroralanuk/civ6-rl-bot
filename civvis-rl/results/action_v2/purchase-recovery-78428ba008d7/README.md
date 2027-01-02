# Tasks 26–29 · When can a scripted planner recover a failed purchase?

**On the staged board, one replan restored deployment only when a gold purchase was available.** The script adopted Theocracy, requested a Pikeman with faith and tried to move the purchased unit to a visible adjacent hill. If the faith order was missing or refused, the observed executor cancelled the obsolete move before trying the same purchase with gold.

| Faith purchase | Gold alternative | Legacy or zero replans | One replan allowed |
|---|---|---|---|
| Offered and applied | Either | Deployed in 4 decisions | Deployed in 4 decisions |
| Omitted | No | No unit, 2 decisions | No unit, 2 decisions |
| Omitted | Yes | No unit, 2 decisions | Deployed in 4 decisions |
| Refusal injected | No | No unit, 3 decisions | No unit, 3 decisions |
| Refusal injected | Yes | No unit, 3 decisions | Deployed in 5 decisions |

These are 18 branches of one engineering position on map 100123. The table counts EndTurn and refused submissions. An omitted purchase consumes no decision. The [fixture](../../../tools/ttm/tests/support/faith_continuations.rs) starts each branch with the same teacher-only F menu, observed position and intended orders. After adoption it withholds only the designated purchase offers. An injected refusal leaves the board unchanged and masks the rejected order.

The observed planner sees the current decision view and a fixed visible goal. It never receives the treatment label. The test verifies the debit, the new unit's identity, the submitted movement ID and final occupancy. The exact action sequence also rules out a second charge or an attempt to move a unit that was never created.

**What changed at the first split?** The [six matched cases](legacy.json) use the legacy selection loop (L) and the observed executor with zero (V0) or one (V1) extra proposal. L takes the predicted unit ID from an isolated successful buy. V uses a temporary ID while planning and must verify which unit was created. When the purchase fails, L still checks for the planned move and finds no offer. V cancels it. Neither submits the stale move. L and V0 end the turn with the same gameplay fingerprint.

For each matched case, the test compares the ordered menus, refusals and view digests through the last decision shared with L. With a gold alternative after a failed faith order, that decision is EndTurn for L and V0 and a gold buy for V1. This isolates a benefit of the scripted retry. It does not show that AdvancedAI would choose it.

The setup supplies a civic, technology, funds and terrain. Successful orders use CIVVIS. The refusal is synthetic. These cases show how an available alternative affects recovery. They cannot estimate frequency, win-rate effects or learning performance. The [early purchase experiment](../../../plans/action-interface-v2.md#early-purchase-experiment) still needs legal openings, independent support checks and a trained policy.

## When may a plan survive?

The original executor accepted three altered EndTurn observations as exact. Each changed one city field, either food, production saved on another build or a strategic resource commitment. The backup attack fired despite those same changes or altered research or civic progress. The [new checks](../../../tools/ttm/src/lab/executor.rs) compare the acting player and owned cities, matching locally projected city IDs to observed IDs. They exclude the engine's four fog bookkeeping fields from the player comparison. They never compare private rival records.

With the fix, an unchanged EndTurn result lets the planner retain its checkpoint. An unexpectedly surviving target still permits the backup attack when all other support is unchanged. A change to gold or any of the five fields above prevents both. The [12 matched menu trials](../menu-trials-066767ff3836/README.md) retained the same timing-independent report. Newly revealed or vanished objectives still require separate testing. Hidden controller movement memory cannot be read back directly.

## What the preflight proves

The strengthened Task 26 reader validated 1,800 paired cases, including 200 scripted histories and 2,383 first omission witnesses. The closed panel exercises learner-first differences. AI offsets are tested with synthetic cases. The new Task 27 preview passes the full manifest through the report reader, which checks the exact build, executable, protocol, input commitments, design, 1,233 vocabulary entries via the design digest, and ordered schedule. A preview creates no run. Its digest is specific to the executable. Reusing a different executable and swapping two vocabulary entries while recomputing the hashes both failed before dispatch. The archived ledger stayed unchanged.

Use the [guarded procedure](../../../plans/action-interface-v2.md#task-27--classify-first-divergence-and-causal-chains) on a fresh release before a development run. For a read-only rehearsal, run the following from a clean pinned checkout in `civvis-rl/` with the Task 25, 26 and visibility archives installed.

```bash
set -euo pipefail
export AV2_ARTIFACTS="${AV2_ARTIFACTS:-$PWD/../artifacts/action_v2}"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$PWD/target}"
cargo build --locked --release -p civvis-ttm --features v2-lab --bin v2lab
bash tests/av2_reference_binding.sh "$CARGO_TARGET_DIR/release/v2lab"
```

## Verification and scope

The [release and debug evidence](checks.json) covers 119 physical engineering starts, including 22 on the intentionally failing regression. The [additional legacy comparison](legacy.json) covers 22 debug starts. All 141 starts used the engineering allocation on 100123 or 100139. Each reservation reconciled with independently observed constructors. Branches cloned within a test do not start a new game.

- Release `f28e11c7eea7f7d4219077e2fcf72239bb3498a4` passed eight attribution unit tests, 25 protocol tests, seven guarded attribution tests, 16 executor tests and the matched menu test. Its 12 V rows match the original debug fixture. The three-turn menu report matches the prior [analysis](../menu-trials-066767ff3836/analysis.json) byte for byte.
- The first comparison with the [old engineering receipt](../engineering-84c162740bbd/README.md) stopped because the current reader reports an additional `melee` field. Both three-turn logs have zero melee requests, zero such misses and no retained melee action. Re-reading both with the current decoder gave the same empty breakdown, nine witnesses, design and outcome excluding wall time. The old receipt remains unchanged. This check provides no evidence about the historical 677/687 result.
- Debug `bd34c59f375291d50e75cd2da684c659374b943b` added six L controls. The 12 V rows in [the combined log excerpt](branches.txt) match the release. All 16 executor tests passed. The added L controls have only been exercised in debug.
- The AV2 Python suite passed 1,370 tests, with 1,160 selected tests also passing from an exported source tree without Git or Cargo. The old adoption fixture is still readable. It lacks L/V controls and fails the new continuation check.
- CIVVIS stayed pinned at `0e087d42e7e21ccba2bf941a528bf305fc9da50f`. The [reference study](../reference-6530ca21e623/README.md) remains diagnostic. No new development campaign, confirmation, blind evaluation, throughput comparison or learner training was run.

The local immutable evidence bundle is `78428ba008d7694f362c7333b2558c673f91486cb7367a3aa1f32bef368d80c8`. With the environment above, verify both the bundle and the tracked extracts.

```bash
bundle="$AV2_ARTIFACTS/78428ba008d7694f362c7333b2558c673f91486cb7367a3aa1f32bef368d80c8"
summary="results/action_v2/purchase-recovery-78428ba008d7"
(cd "$bundle" && printf '%s  SHA256SUMS\n' "${bundle##*/}" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
(cd "$summary" && shasum -a 256 -c SHA256SUMS)
cmp "$summary/checks.json" "$bundle/support-checked.json"
cmp "$summary/legacy.json" "$bundle/paired-checked.json"
cmp "$summary/branches.txt" "$bundle/paired-controls/branches.txt"
python -m pytest -q -p no:cacheprovider tests/python/test_av2_faith.py
```

For the next reviewed Task 28 release, keep the full guarded schedule and use `python -m scripts.av2.interventions --faith-continuations --root "$OUT"` on its completed test receipts. This reader verifies the staged control summaries. Custody and comparison of the 72 dispatcher starts remain separate gates.
