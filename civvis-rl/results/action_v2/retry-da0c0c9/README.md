# What a fresh plan can still execute after a peace refusal

**Engineering result, 1 January 2027.** Rechecking one request recovered an exact order in all 18 paired assignments. The assignments repeat three decisions on one map and seat. The separate founding test located the source of an extra production point on both new 100139 forks. Only one fork matched the original history. Keep ordinary cancellation and the checkpoint veto. Screening remains on HOLD.

The [Task 27 review](development.md) accepts the previously closed development diagnosis for that run alone. Tasks 28 and 29 remain open.

## The additional order

The [protocol](protocol.md) fixed three decisions on 100123 seat 0, two offer settings and three first-plan policies. Each control and treatment used V1, the observed teacher with one extra plan. Each pair received the same full proposals, including cancelled requests. Both plans began from the same observations as their corresponding control plans.

In every case the simulator refused an indexed, zero-transfer peace proposal at plan 1 offset 3. War continued, no deal appeared and the refusal cost one attempt. The fresh second plan repeated the proposal at offset 0. Both arms prevented the repeat without submitting it. The control then ended the turn. The [opt-in executor](../../../tools/ttm/src/lab/executor/continuation.rs) could check **only offset 1** against the current menu. It kept normal execution checks, cancelled the remaining suffix and rolled back both plans.

| First plan after refusal | Decision | Pairs | Newly executed order on plan 2 | Menu index |
|---|---|---:|---|---:|
| Stop | Both T57 branches | 4 | Queue Scout in city 5 | 15 |
| Stop | Blocked T58 | 2 | Queue Scout in city 5 | 8 |
| Queue Scout | Both T57 branches | 4 | Buy (18,4) for 25 gold | 28 |
| Queue Scout | Blocked T58 | 2 | Buy Builder 33 for 108 gold | 23 |
| Queue Scout and buy | Both T57 branches | 4 | Builder 7 finishes a Farm | 13 |
| Queue Scout and buy | Blocked T58 | 2 | Paid Builder 33 moves from (16,5) to (16,4) | 8 |

The [paired effects](retry.csv) show 316 additional gold spent across the repeated forks. Builder 7 used one charge, from three to two, on (13,5) blocked and (14,5) open. Neither Farm occupied the purchased tile. Builder 33 finished its move with one movement point. Both such trials recorded one forgotten move despite exact immediate feedback. The next Farm was offered at index 10 and stayed cancelled.

| Count across 18 turns | Control | Recheck |
|---|---:|---:|
| Indexed attempts | 108 | 126 |
| Prevented repeats | 18 | 18 |
| Cancelled requests, plan 2 | 78 | 60 |
| Cancelled requests, both plans | 156 | 138 |
| Synthetic ends | 18 | 18 |
| Rollbacks / commits | 36 / 0 | 36 / 0 |

All seven [forecast checks](report.json) passed. Results agreed across masks 3 and 7. The [request table](requests.csv) contains the 282 treatment ledger entries, including synthetic endings. Plans start at one. Attempt indices and request offsets start at zero.

## Limits of the comparison

- **The trigger matters.** Six peace-disabled controls also produced a prevented repeat with the same final observation and menu. Their first request was unoffered. The [Rust fixture](../../../tools/ttm/tests/support/av2_retry.rs) required unchanged histories in those controls. The six [retry records](receipts.txt.gz) cover the refused settings only.
- **Plan attribution matters.** A [supplemental comparison](adjacent.py) matched the six new Scout orders and six new purchases to their first-plan counterparts in the [previous study](../purchase-88fdd96/README.md). All 12 matched on the immediate starting state, menu, index, action, feedback, payment and effect proof. The test changed permission to act after a blocked retry. It neither changed the planner nor supplied an extra planning call.
- **The next order remains untested.** A retrospective [lookup at the closing menu](tails.csv) found 16 of 18 next requests literally offered. In two T58 cases the proposal used projected Builder 1048576. Substituting the verified paid ID 33 for inspection located index 8. Warrior 2 could reach the same tile at index 4. The lookup submitted nothing. Empty lists mean no matching entries, and blank cells mean inapplicable or unavailable evidence.
- These dependent histories measure immediate execution. They establish no safe rule for releasing a whole suffix, typical frequency, learned behavior or effect on military wins.

## Founding and public production

**The two-seat historical forecast failed.** The 250-turn opening forks reproduced all 20 indexed choices, 291 ordered menu entries, 40 action-log stamps, city IDs and sites from the [three-turn archive](../../../tests/fixtures/av2_founding_m.jsonl.gz). Diagnostic copies changed only the cap for hashing. Just 29 of 40 before/after observations matched on both gameplay and visible-state fingerprints. The [per-step comparison](paths.csv) retains every mismatch.

| Map / seat | City and site | First difference after cap adjustment | Production before → removed → restored |
|---|---|---|---|
| 100123 / 0 | 5 at (15,6) | Before T2 founding, step 4 | 5 → 5 → 5 |
| 100123 / 1 | 6 at (4,9) | After T1 EndTurn, step 3 | 6 → 6 → 6 |
| 100139 / 0 | 5 at (3,8) | Before T2 founding, step 4 | 6 → 5 → 6 |
| 100139 / 1 | 5 at (19,8) | Complete match through T1 founding | 6 → 5 → 6 |

The [audit-only interventions](resources.csv) removed and restored the sole unrevealed owned resource in each new opening. On 100139, coal raised tile production from one to three. Without it the city worked a different tile producing two. The [worked tiles and production ledgers](founding.csv) show (3,9) switching to (2,9) on seat 0 and (19,7) switching to (20,7) on seat 1. Both public models stayed at five while the observation correction changed from +1 to zero and back. The newly projected city lacked that correction. Neither 100123 control changed production.

This identifies coal as the cause of the **matched seat 1 founding discrepancy** and explains both new 100139 measurements. The seat 0 historical case remains unresolved. The [original failed forecast](../attribution-a36ae33f3696/README.md) and seat 1's separate 50 versus 70 HP mismatch remain. Each new founding plan rolled back. Hidden resources were used only after the decision on diagnostic copies.

All three exclusions first appear across the initial world-turn transition. The simulator uses the horizon in [meteor scheduling](../../../../third_party/CIVVIS/src/game/goody_huts.rs) and [disaster rates](../../../../third_party/CIVVIS/src/game/disasters.rs). Changing the cap for hashing cannot undo earlier events. These stamps do not identify the exact cause. A future comparison should preserve the original three-turn horizon from initialization and inspect the first turn transition before attributing seat 0.

## Reproduction

The protocol and pre-run controls were recorded in `19cbf4d`, `7203995` and `90a9b30` on `da0c0c9`. CIVVIS stayed at `0e087d42`. The locally signed engineering suite at `7a6eafc` covered Tasks 20–26 and 29. It passed 3,532 Python and 67 Rust tests across 59 targets. All 188 ordered starts reconciled, 159 on 100123 and 29 on 100139. The separate offline run passed 4,105 tests in 53 modules with overlapping coverage. Thirty result-side tests passed and 72 inconsistent excerpts were rejected.

The [verifier](verify.py) checks both [retry](receipts.txt.gz) and [founding](founding.txt.gz) digests. The [independent recount](recount.py) recomputes all 18 retry rows from the recorded orders. The full archive check also verifies the signed schedule, source and ledger, 22 engineering pairs against six independent controls, and byte equality of seven earlier streams covering deployment, choices, earned purchases, public offers, continuations, movement and purchases.

Run from the repository root for read-only checks with zero starts.

```sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/retry-da0c0c9
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python -B -m unittest discover -s "$folder" -p 'test_*.py'
python -B "$folder/verify.py"
python -B "$folder/check.py"
```

With local archives installed, `python -B "$folder/verify.py" "$AV2_ARTIFACTS"` additionally verifies the 112-file package `726ef3d9be72d644ed99998d7055b7e96a08b1cbdd3293422d01b5dcc6605d1f`. The [separate review](development.json) names the original 419-file Task 27 archive.
