# What changed when the teacher could buy a unit or refresh its plan?

**Development diagnostics · 28 December 2026 · HOLD for screening and learning**

Two isolated Pikemen could damage their intended defenders. In five short openings, granting one extra plan at the missed decision started Scout production immediately. These results identify two different failure modes. The Pikemen required choices missing from the legacy interface. The Scout was offered throughout, and the teacher had omitted it from its plan.

Neither check measures an improvement in wins. The [matched historical games](#which-victories-survived) explain why a successful attack or a higher total win count would be insufficient evidence for that claim.

[Attack and queue records](report.json) · [Paired histories and counters](retention.json) · [Offline rechecker](verify.py) · [Study plan](../../../plans/action-interface-v2.md)

## Two attacks against the original targets

One guarded replay reproduced the [historical fog game](../causes-078e38dd0d4b/README.md) on 10028, seat 1, turn 137. The unchanged legacy teacher finished with game fingerprint `ebee03e3abb1cacd` and log fingerprint `04ac4f23b61c6397`. Neither purchase occurred in that game. The two tests started on **separate copies** of the observed decision states. They cannot be combined into a single sequence.

| City | Buy → attack offsets | Projected → born ID | Original defender | Defender HP | Pikeman HP | Attack index in view / legacy menu |
|---|---|---|---|---:|---:|---:|
| 16 | 16 → 28 | 128 → 127 | Slinger 36 at (5,9) | 100 → 26 | 100 → 90 | 19 / 19 |
| 41 | 31 → 35 | 130 → 127 | Warrior 37 at (1,7) | 100 → 63 | 100 → 80 | 16 / 17 |

1. On the original board, Oligarchy left the purchase unavailable. The [earlier controls](../causes-078e38dd0d4b/turn137.json) independently checked the refusal and the first switch to Theocracy. On each copy adoption and the subsequent purchase were visible as legal player actions. Neither was offered by the legacy learner menu. Direct application paid the quoted 153 faith from 893.95 and created a single Pikeman with two moves.
2. For city 16 the buy was at decision 1361. Three successful orders separated it from decision 1364. Both paths queued a Trebuchet in city 5, queued a Pikeman in city 16 and moved unit 55 to (−1,11). For city 41 both requests were at decision 1364. No other order intervened.
3. At the attack boundary the original projected ID was absent. Trying it on the unchanged branch and the enabled branch produced the same refusal and no game or log change. Binding the actual newborn kept the original target and left the attack available in the legacy menu. The simulator applied the attack. Both defenders survived.
4. The city 41 hill move in the earlier deployment probe was a different continuation. The city 16 probe had no eligible hill. Neither attack required a hill move. This test establishes local damage only, with no evidence of a capture, a learned policy, or strategic recovery.

The [Rust probe](../../../tools/ttm/tests/av2_faith_attack.rs) and [reader](../../../scripts/av2/faith_attack.py) check decision clocks, the three-order bridge, unit identities, the sole hostile occupant, typed log bytes and gameplay fingerprints. A game fingerprint alone cannot authenticate a particular HP reading. The replay check also pins the raw receipt independently to SHA-256 `82286392626721dc5b7407219d212ab1c6cfcf0d443b70679b7d54306f33d088`.

## Five Scout decisions on the original histories

The [earlier comparison](../screen-receipts-394fdab/README.md) found five cases where the privileged replanner R chose Scout and the observed replanner V ended the turn. Increasing the budget from the opening changed earlier choices in three cases. This time the two V runs followed the same history through the specific decision at which V had exhausted its allowance. Only the second run could plan once more at that decision.

| Seed / seat | Extra plans normally permitted | Original Scout | With one refresh | Changed decision indices |
|---|---:|---|---|---|
| 100123 / 0 | 0 | T3 D7 | T2 D6 | 6–8 |
| 100123 / 1 | 0 | Absent at T3 cap | T3 D8 | 8 |
| 100123 / 1 | 1 | T2 D6 | T1 D5 | 5–7 |
| 100139 / 0 | 0 | T3 D7 | T2 D6 | 6–8 |
| 100139 / 1 | 0 | T2 D5 | T1 D4 | 4–6 |

All 36 prior events, including 29 indexed decisions, agreed across pairs. The city was newly founded and its queue was empty. Both arms had the same five offers. The extra plan replaced EndTurn at index 0 with Scout at index 2. All five orders succeeded and immediately changed the queue to `[Scout]`. Automatic EndTurn followed. Four comparisons moved production forward one turn. The fifth added production on the last turn. Total plans rose from 17 to 22, with 45 decisions per arm.

All five terminal fingerprints differed and all five summaries agreed. These short probes establish queue changes. They cannot establish completed units, better strategy, or that allowing extra plans everywhere is beneficial. The two unexpected city-yield reports in the [original forecast audit](../attribution-a36ae33f3696/README.md) still count as forecast failures.

[Restricted fixture](../../../tools/ttm/tests/av2_refresh.rs) · [Archived-prefix comparison](../../../scripts/av2/refresh.py)

## The wins lost without missing a melee order

On the historical development panel, native AdvancedAI played BasicAI on 50 maps in both seats under fog. The 250-turn limit ended 82 games without a winner. Native won 18 games, 14 by military capital acquisition. M, the legacy menu with the original executor, won one different game. Of the 14 lost wins, 11 became draws and three became losses. The [verdict code](../../../crates/domination/src/verdict.rs) can record a loss after peaceful transfer or elimination. It does not by itself establish an enemy capture.

Eight of the fourteen had no missed melee request. Three proposed no melee, ranged or city strikes. The other five covered 43 of 43 melee orders. Only three of those five covered every type of strike counted here. On 10011 seat 1, all 20 strikes were covered, M had higher army power at turn 150 with both games active, and M still drew.

All fourteen had less M population, purchase spending and military power at turn 100, with both games still at risk in each pair. The direction can reverse. On 10014 seat 0, M had higher military power at turn 50. Only four of the eight zero-miss pairs were both at risk by turn 150, and none by 250. Later means include the final state for games that already ended. Spending combines gold and faith purchase debits in thousandths. It measures the amount spent without equating their strategic value.

The eight zero-miss games covered 1,313 of 3,008 production requests. Across 1,035 audited district requests, the player view had the requested item but lacked its requested site 901 times. Repeated proposals can contribute many requests to these counts. They tell us neither the number of unique opportunities nor the number of completed builds forgone.

### Which victories survived?

We joined all 1,100 [historical condition records](../reconciliation-e5fd489a7786/README.md) to the closed replay by both map and teacher seat before selecting subgroups. Each count below uses verdict 0. A new win on a different seat is a replacement. The last two columns separate cases by the number of missed melee requests under the original M.

| Historical condition | Military wins / 100 | Original wins retained / 14 | Replacements | Zero misses / 8 | With misses / 6 |
|---|---:|---:|---:|---:|---:|
| Native | 14 | 14 | 0 | 8 | 6 |
| Unrestricted replay | 14 | 14 | 0 | 8 | 6 |
| Replay without unit and building purchases | 6 | 4 | 2 | 2 | 2 |
| Exact membership for every production item | 10 | 8 | 2 | 5 | 3 |
| Queue restrictions only | 11 | 11 | 0 | 5 | 6 |
| Exact membership and queue restrictions | 10 | 8 | 2 | 4 | 4 |
| Alternative sites with queue restrictions | 12 | 7 | 5 | 4 | 3 |
| M | 1 | 0 | 1 | 0 | 0 |
| M plus unit and building purchases | 3 | 1 | 2 | 1 | 0 |
| Previous plus policy controls, autopilot off | 2 | 0 | 2 | 0 | 0 |
| Previous plus routes, governors, plots and formations | 1 | 0 | 1 | 0 | 0 |

**Correction to the [frozen Task 24 description](../reproduce-2e0f66d00ae4/README.md).** The legacy menu won one military victory, preserving **zero of the 14** original military wins. Its win on 10020 seat 1 replaced a native board win classified as verdict 4. The original signed-off files and their inventory remain unchanged.

Three comparisons matter for the next experiment.

- Restoring purchases to the legacy menu retained just 10005 seat 1, a game in which the legacy teacher proposed no strikes. The two other wins were replacements. Removing purchases from unrestricted replay still preserved four original wins. These comparisons change different sets of background choices, so their difference cannot measure an interaction.
- Adding queue restrictions to exact item membership retained the same total number of wins while losing 10027 seat 0 and gaining 10040 seat 1. Substituting sites increased total military wins from ten to twelve while reducing retention from eight to seven.
- Among the six lost games with missed melee orders, 40 of 41 misses were linked to projected purchases. **35 of 40 were later than the paired native finish.** The five earlier misses occurred on 10040, at turns 173 and 174 in seat 0 and turns 102–104 in seat 1. The two histories had already separated. These dates describe the order of events on different trajectories. They cannot identify what caused the loss.

The [retention reader](../../../scripts/av2/retention.py) checks the projected producer of each missed melee request against the complete per-case purchase count. The outcome-selected groups above share 13 maps. They are useful for choosing counterexamples and cannot qualify a candidate.


## Which dispatcher histories changed?

We checked 22 engineering pairs on 100123. The 12 menu pairs and 10 replay pairs each played a new native game first. Six additional control games used both seats against BasicAI and two RandomAI streams. All 22 native paths matched those controls, including batches, fallback and finalization. This comparison checks independent resets of the same native implementation.

The first check required all 22 histories to reproduce the [older fixtures](../screen-receipts-394fdab/README.md) after removing only timing fields. **That check failed.** All ten replay histories and eleven menu histories matched. The remaining case was seat 1, `F-V-2-checkpoint`. The two records agree on the first 13 events, including five indexed choices. At decision 5, both see the same game, log, view and five offers.

| Observation | Earlier menu fixture | Signed run |
|---|---|---|
| Turn 1, plan 2, after founding and moving | Applies EndTurn at index 0 | Declines EndTurn with `production_opened` |
| First Scout order | Turn 2, decision 6, index 8 | Turn 1, decision 5, index 2 on plan 3 |
| Queue in city 5 | Empty → Scout | Empty → Scout |
| Total indexed choices | 10 | 10 |
| Verdict and score | Draw, 10–7 | Draw, 10–7 |

The [earlier run](../menu-trials-066767ff3836/README.md) predates the [production refresh](../founding-7c14c4f63575/README.md). Here the observed planner had a spare plan. This differs from the five capped-menu interventions, which added a plan at an exhausted budget. After refreshing, all ten action and index pairs and their pre- and post-state fingerprints match `F-R-2-checkpoint`. The two planners' final fingerprints also match. Total menu replans grew from eight to nine across the twelve cases. Their 297 events and 126 decisions and the replay cases' 140 events and 108 decisions reconciled.

We kept the failed comparison and reviewed the changed case after observing it. The [verifier](verify.py) pins both complete normalized histories, checks the unchanged prefix and the exact queue effects, and requires every other history to match. The [receipt](report.json) records the change. These findings do not establish a benefit from the dispatcher or predict win retention.

## Verification and scope

The simulator stayed at `0e087d42e7e21ccba2bf941a528bf305fc9da50f`. We separated the three revisions used for verification.

- The diagnostic binaries at `a13d728` ran six independent controls, ten scalar Scout starts and one historical development replay. The first reader at `5fbb2e3` and the stricter checks at `5ef6fec` agreed on the local effects. The early preflight detected a changed allocation digest before any reservation. The ledger reader had changed. We verified identical roles and exclusions, bound the historical replay to its original public allocation and used separate fresh ledgers.
- The signed engineering suite at `5ef6fec` passed **2,400 tests** across 41 targets, comprising 67 Rust and 2,333 Python tests. All 188 starts reconciled in order, 159 on 100123 and 29 on 100139. This includes the 44 starts for the dispatcher pairs above. The suite covered 20–26 and current work on 29. A disposable local coordinator key signed the engineering list. Its private key was discarded before execution. This verifies the engineering procedure only. It grants no study authorization or Task 27–28 acceptance.
- The subsequent turn-record changes passed Rust formatting, release compilation, Clippy on the lab test targets and two zero-start Rust tests at `ed1d233`. The first full Python pass exposed a diagnostic mismatch when a carried snapshot claimed to be live. We separated the timing and survival checks. **2,981 offline tests in 35 modules** passed at `b933457`. The clock changes have no signed gameplay run. The two test totals overlap.

### Turn order when a major disappears

A player may lose a city to Free Cities during upkeep, close a turn while eliminated, miss future turns and return after liberation. The [producer](../../../tools/ttm/src/lab/controls.rs) now records absolute turn, active seat, survival flags and finish status at both ends of each Screen1 playing event. These records stay outside the learner. The [reader](../../../scripts/av2/screen_cadence.py) chains all boundaries, handles a possible fallback and cross-checks the teacher-relative snapshots. Refusals must preserve the clock.

A lone EndTurn must select the next eligible seat. A longer AI batch can take the last Free City before ending, then an incoming loyalty revolt can reactivate Free Cities. The two survival readings alone cannot identify that sequence. For a replay with known orders, Fortify then EndTurn cannot explain a skipped Free Cities turn. The reader requires evidence of a successful city decision before allowing that exception. A city decision makes the transition plausible. It cannot prove the identity of the city or the cause of the revolt.

### Reproduce the receipts

The four closed schedules consumed **204 engineering starts and one historical development start**. The preflight had no starts. The 163-file local archive contains the signed records, schedules, ledgers, failed comparisons, diagnostic receipts, build identities, source changes and later test logs. Its inventory SHA-256 is `5862fd68f1a7876a4b911e813a5dff1cc9244a80c343321beafbe06fbe791a9a`. No binaries or private signing keys are required for verification.

Run from the repository root with the closed local archives available. The final command verifies the four ledgers, native controls, paired histories, Scout and attack evidence. It streams all 260,293 events from the earlier 600-start replay and rechecks the historical joins. It starts no games.

```bash
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
(cd civvis-rl/results/action_v2/effects-a13d728 && shasum -a 256 -c inventory.sha256)
python civvis-rl/results/action_v2/effects-a13d728/verify.py "$AV2_ARTIFACTS"
```

**Screen1 remains on HOLD.** These short fixtures use engineering keys. The live handler remains pending. The 72 independent controls and 8,064 paired starts would each need their own authorization and evidence. No screen, confirmation, blind evaluation or learning result is claimed.
