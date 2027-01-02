# Would a fresh teacher buy the Warrior?

**No teacher requested the Warrior in any of the 42 matched comparisons.** Adding the legal 80-gold purchase changed the menu but left every order and immediate result unchanged. When the script supplied the Warrior first, the teacher moved it in all 42 continuations. The old hill was available at the first move in every case. The teacher chose a different route every time.

[Protocol](protocol.md) · [Secondary predictions](expectations.md) · [Paired choices](pairs.csv) · [Turn histories](turns.csv) · [Gold projections](treasury.csv) · [Report](report.json) · [Recount](recount.json)

## What changed at the decision

The [scripted comparison](../deployment-268b9ce/README.md) established that a purchase and a move to a particular hill could succeed. Here the script stopped after clearing the capital. The teacher received neither a purchase request nor the hill as a target. We used the same six histories in three conditions.

| Condition | Starting decision | Indexed orders | Automatic ends | Teacher buys | New Warrior moved |
|---|---|---:|---:|---:|---:|
| Stock | Original M menu, 80 gold | 189 | 28 | 0 | No birth |
| One | Append the legal Warrior purchase, keep existing indices | 189 | 28 | 0 | No birth |
| Paid | Fork after the script paid 80 gold and verified the birth | 245 | 28 | 0 | 42/42 |

Each condition used seven fresh teachers per history. L uses the legacy executor. R checks a native proposal on a disposable board. V plans from a redacted player view. R and V each had zero, one or two additional plans. The comparison began partway through the turn with no inherited planner memory. It ended when that teacher turn closed.

The six histories came from three openings on two maps, with two setup branches per opening. Both branches had a clear city centre at the decision. Map 100139 seat 1 failed the terrain check in both branches, excluding 42 settings. The 126 measured continuations share these six starting points. The 42 Paid continuations reuse six supplied births.

**Every continuation began by choosing Mining, Code of Laws and Scout production in city 5.** In One, the Warrior was last in the menu at all three decisions. Once the Scout was queued, the offer disappeared even though all 80 gold remained. The [land combat purchase rule](../../../../third_party/CIVVIS/src/game/actions.rs#L3563) checks the first queued unit as well as the city centre. A [Scout is military](../../../../third_party/CIVVIS/data/units.json).

All 42 Stock/One pairs matched on the original proposal actions, including unused tails, selected indices, immediate board, log and view fingerprints, and automatic orders. Among 217 [matched orders](paths.py) per condition, the first three choices per pair account for 126 longer menus. The remaining 91 orders matched without adjustment. Only the recorded menu lengths differed between paired executor reports. The extra offer never interrupted an automatic EndTurn, including on 100139 seat 0 after the remote Builder move.

The primary predictions held. V submitted zero Warrior purchases in six One histories at each budget. No teacher proposed any purchase on these real balances. There was no voluntary purchase on which to test binding or a retry.

## Where the supplied Warrior went

The [movement check](recount.py) follows the actual newborn and verifies displacement after each submitted step. Both setup branches and all seven settings agreed within each opening. Across the 42 continuations the newborns took 56 successful steps. None visited the scripted hill.

| Map / seat | Turn | Actual ID | Route from the capital | Scripted hill |
|---|---:|---:|---|---|
| 100123 / 0 | 17 | 11 | (16,5) → (15,6) | (16,6) |
| 100123 / 1 | 15 | 10 | (4,10) → (3,11) → (2,12) | (4,9) |
| 100139 / 0 | 17 | 12 | (4,8) → (4,9) | (3,9) |

The scripted result measures reachability. This comparison measures a fresh teacher's chosen route. It gives no evidence that the hill was strategically preferable.

## Would more gold change the proposal?

The 96 [treasury projections](treasury.csv) changed only gold on disposable copies of the public view. Each 80-gold frame reproduced the corresponding observed proposal. All reported Expansion. No projected order was submitted to a game or charged to a teacher turn.

| Gold samples | Frames | Requests relative to Scout production |
|---|---:|---|
| 80, 129, 130, 179, 180, 204, 205, 279, 280 | 54 | No purchase |
| 379, 380, 404, 405 | 24 | Scout → plot |
| 454, 455 | 12 | Scout → Settler |
| 800 | 6 | Five plot → Scout → Settler, one Settler → Scout → plot |

The exception at 800 was 100123 seat 1 in the blocked setup. There were 30 plot requests, 18 Settler requests and zero Warrior requests. The [secondary spending predictions](expectations.md) held at the sampled balances. The records do not establish an exact spending threshold, which spending rule fired, or the scores of rejected alternatives.

## What the executor retained

There were 623 indexed orders, 84 automatic EndTurns, 126 initial plans, zero extra plans, zero refusals and zero synthetic fallbacks. Each of the seven settings used 89 indices. Matching actions did not imply matching planner memory.

| Executor | Turns | Automatic ends | Indexed ends | Memory commits | Rollbacks |
|---|---:|---:|---:|---:|---:|
| L | 18 | 12 | 6 | 18 | 0 |
| R | 54 | 36 | 18 | 6 | 48 |
| V | 54 | 36 | 18 | 0 | 54 |

- In both seat-zero openings, the environment applied the only remaining order, EndTurn. R and V each marked 36 pending EndTurns as `advanced` and counted them as cancelled. L recorded the advance without incrementing its cancellation count.
- R marked all 18 indexed ends `exact`. Six passed the separate native checkpoint check, all in 100123 seat 1 blocked Stock and One. Twelve had a native mismatch. L retained its fork under the legacy rule.
- V successfully applied all 18 indexed ends on 100123 seat 1, then reported `closing_player_changed`. This is two endings per condition and budget. On the wrap to turn 16, the [player comparison](../../../tools/ttm/src/lab/executor.rs#L1261) differed after excluding fog-memory fields. It runs before the city economy check. The receipts do not identify the differing field. The [earlier city production discrepancy](../attribution-a36ae33f3696/README.md) had a different diagnostic.

Rollback discards tentative planner memory. Applied game orders stand. Keep the veto and compare redacted player fields immediately before and after the wrap in a future focused check. V's separate reconstruction records conditional targets, but the executor ledger retains only the action sequence for that comparison. Target equality and private movement memory remain unverified.

## Verification and scope

The [Rust fixture](../../../tools/ttm/tests/support/av2_choice.rs) and [Python verifier](../../../scripts/av2/choice.py) ran at `c19a2d67cdd570276defcf14293153e48a2873ff` with CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f`. The [protocol](protocol.md) was fixed at `95676ef`. The separate [predictions](expectations.md) were recorded at `4f07520` during the build before reading the results.

- The signed suite for Tasks 20–26 and 29 passed 2,976 tests across 48 targets, comprising 2,909 Python and 67 Rust tests. Three workers shared the allocation with one Rust test thread. All 188 starts reconciled, 159 on 100123 and 29 on 100139. The 12 existing opening starts covered these forks with zero additional resets. The run took 729.30 seconds including compilation, above five minutes. Warm performance remains unmeasured.
- The four-worker offline run passed 3,482 tests across 42 modules. The suites overlap. Tasks 27–28 and 30–49 were outside the signed list.
- Eight previous opening records reproduced byte for byte. The earlier label controls, 12 menu pairs and ten replay pairs reconciled against six archived native controls, covering 479 events, 393 clocks and 30 replay selections.
- The coordinator's [separate recount](recount.py) reads the [compressed observations](receipts.txt.gz) and prior deployment records directly. It also rejected 11 altered examples. Independent post-run review remains pending.

From the repository root, verify the [tracked manifest](inventory.sha256), recount and tables without running games.

```sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/choice-deb5545
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python "$folder/recount.py" | cmp - "$folder/recount.json"
python "$folder/verify.py" > /dev/null
```

With the local archives, the [full check](verify.py) also verifies the signed suite, ledger, source patch, earlier controls and all 75 files committed by inventory `5f2d87d4550593f3179e8b9aa0f1ca2b60293b5429ead6078bf8718692162dfe`.

```sh
python "$folder/verify.py" "$AV2_ARTIFACTS" | cmp - "$folder/report.json"
```

**Engineering only. Screen1, learning, confirmation and promotion remain on HOLD.** These short continuations establish neither autonomous setup nor win retention. The next comparison needs a decision at which a teacher actually proposes a purchase. Preserve the same history through that proposal, then vary offer and execution separately.
