# Task 27 · Why the legacy teacher misses attacks

**Development diagnosis complete.** The constrained teacher planned attacks with units it had never bought. In fog, 673 of the 677 absent attacker IDs trace to an unexecuted purchase. That mechanism alone cannot account for lost games. In eight of the 14 games where the native teacher won militarily and the constrained teacher did not, the latter missed zero melee requests.

[Case summaries](summary.json) · [One change per case](interventions.csv) · [Missed melee requests](melee.csv) · [Turn 137](turn137.json) · [Paired trajectories](trajectories.json) · [Original report](report.md) · [Full counters](matrix.json) · [Run definition](run.json)

## Scope and disposition

One serial dispatch compared AdvancedAI against BasicAI on the 50 development maps of panel C, with both teacher seats, full information and fog, and a 250-turn cap. Each of the 200 keys has three independent starts. N runs native AdvancedAI, M executes the frozen teacher through the legacy learner menu, and M-toggle changes one opportunity on that same constrained path. This is a teacher diagnostic. No policy was trained.

All 600 starts, 50 shards, 200 outcomes, 260,293 events and 1,800 reference comparisons reconciled. The 200 pairs matched the frozen summaries and coverage. All 100 fog cases matched the archived M game and log hashes and each historical melee reason. Full mode has historical summaries and coverage only. The original report preserves its release-time HOLD. Independent review and reproduction support the descriptive findings. Formal upstream clearance, screening, promotion and confirmation remain on hold.

| Teacher mode | Route | CIVVIS wins | Opponent wins | No winner | Military wins | Military losses | Cap draws |
|---|---|---:|---:|---:|---:|---:|---:|
| Full | N | 12 | 0 | 88 | 9 | 0 | 88 |
| Full | M | 0 | 17 | 83 | 0 | 20 | 80 |
| Fog | N | 18 | 0 | 82 | 14 | 0 | 82 |
| Fog | M | 1 | 23 | 76 | 1 | 24 | 75 |

The [judge](../../../crates/domination/src/verdict.rs) can record military elimination without a CIVVIS winner. Three full M games and one fog M game ended that way. Native wins include three full and four fog peaceful transfers. The sole M military win in fog, map 10020 seat 1, was a native peaceful transfer. M retained zero of the same 14 native fog military victories.

## What the interventions tested

The first measurable request difference on every game was the projected change from no government to Chiefdom on turns 4–7. The menu prefix and count agreed at that boundary, while the projected order budget was one lower. The first eligible intervention often preceded that request.

| Intervention | Full | Fog | Changed terminal board | Changed summary | Changed winner, verdict or capital history |
|---|---:|---:|---:|---:|---:|
| Replace a single Settler step with the requested adjacent MoveTo | 80 | 65 | 0 | 0 | 0 |
| Restore the omitted Chiefdom action | 20 | 35 | 55 | 8 | 0 |

All 145 movement comparisons had identical measured state fields apart from the log hash after the next order, at the turn boundary and at termination. This tests one-step movement. In the remaining 55 cases, an earlier EndTurn had already happened automatically. Restoring Chiefdom changed three full and five fog summaries. Seven remained draws. On 10026 seat 1 in fog the teacher lost on turn 196 instead of 174. No intervention in this panel tested a purchase to terminal outcome.

## What the missing IDs mean

Of 1,418 fog melee requests, M covered 731. Among 687 misses, 677 actors were absent, zero were owned by a rival, four had no moves left and six had other failures. None were classified as past the cap, past K or refused. Each occurred after an earlier difference within the plan. Real-board and player-view clone errors agreed. These are repeated requests on 50 maps, not independent samples of game outcomes.

| Projected origin | Absent actor | Other misses | Total |
|---|---:|---:|---:|
| Faith purchase | 618 | 1 | 619 |
| Gold purchase | 55 | 0 | 55 |
| Movement | 4 | 2 | 6 |
| Opponent batch | 0 | 7 | 7 |

- **674 distinct purchases** occurred in the projected plans of 45 keys on 36 maps. Each had a positive projected debit, zero actual debit and an unexecuted buy. The first invalidated follow-up was an attack 485 times, a move 104 times, a link 83 times and an unlink twice. Standalone purchase probes survived for 460. The other 214 have embedded producer descriptions only.
- **Theocracy** was a linked prerequisite on all 619 faith buys. Four also depended on occupancy of the city centre. Three of those have unit combination as the selected root, leaving 616 government roots. Of the 55 gold buys, 53 fell outside the menu family and two had queue dependencies.
- **Identity can fail both ways.** At 10039/0 turn 185, projected Cuirassier 140 collided with a live Builder. At 10005/0 and 10033/0, projected Heavy Chariots 67 and 72 were absent. Later attacks by 65 and 70 matched the respective birth records and targets. Those later matches never earn retrospective coverage. The remaining two missing movement-origin IDs have no such corroboration.
- **Win retention is a separate question.** All 677 absent IDs had visible unit targets. The two fog misses targeting cities failed adjacency. Only five lost native military wins contained purchase-linked melee misses. In three games M requested no melee attacks. In five more it covered all 43. One remaining game had a movement-origin miss.

## Local purchase test

At 10028/1 in fog, turn 137, M stayed in Oligarchy. Both proposed faith purchases and both later attacks were unoffered. In two separate clones, first adopting Theocracy made each Pikeman buy possible. Each clone spent 153 of 893.95 faith and created its own unit 127. The proposed IDs were 128 and 130.

| City | Buy → attack offset | Birth position | Observed deployment |
|---|---|---|---|
| 16 | 16 → 28 | (5,8) | No qualifying hill. No movement attempted. |
| 41 | 31 → 35 | (2,6) | The actual newborn reached (3,5). |

These probes show local eligibility, payment and birth, with one successful deployment. Neither establishes the proposed attack, a capital capture or a policy improvement. Both start after divergence on one deliberately selected game. The two purchases did not occur together.

## Timing of the gap

The [five snapshots](trajectories.json) give teacher-first means over all 100 pairs per mode, carrying terminal states forward. At-risk counts describe continuing exposure. Spending combines gold and faith debits in thousandths for accounting only. Their strategic values differ.

| Turn | Both at risk in fog | Native / M cities | Native / M military power |
|---|---:|---:|---:|
| 25 | 100 | 2.10 / 2.01 | 53.1 / 49.4 |
| 50 | 100 | 3.85 / 3.54 | 100.6 / 77.1 |
| 100 | 99 | 4.37 / 3.66 | 333.9 / 185.3 |
| 150 | 91 | 5.33 / 3.66 | 561.0 / 285.8 |
| 250 | 63 | 6.07 / 3.21 | 869.4 / 356.7 |

The first purchase-linked fog melee miss occurred on turn 45. Of the 674 such misses, 590 occurred from turn 150 on. The power and city gaps were already visible at turn 25. Earlier purchases, placement, production, movement and planning can all affect those gaps. The [production table](report.md#production-gates) separates absent items from absent sites and queue restrictions. Its overlapping diagnostics cannot be added to estimate wins.

## Reading and reproducing the evidence

Join the two CSV files on `seed,seat,mode`. Step numbers are local to a case. Order offsets are zero-based within a proposal. A blank winner means no CIVVIS winner. Verdict codes 0, 1, 2 and 4 mean military win, military loss, cap draw and peaceful transfer. In the intervention table `first`, `first_effect` and `switch_step` are separate. `terminal_changed` compares the summary. In the melee table `historical` follows Task 24 precedence and `primary` records the finer diagnostic. A blank purchase probe on a buy means only the embedded record was retained. Blank numeric values are unavailable. Charged zero and a missing measurement have different meanings.

From the repository root with the project environment, verify the [compact inventory](SHA256SUMS), recompute the case breakdowns and recheck both local probes.

```bash
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
review=civvis-rl/results/action_v2/causes-078e38dd0d4b
python "$review/verify.py"
```

With the sealed run and the [original Task 24 archive](../reproduce-2e0f66d00ae4/README.md) installed alongside one another, verify every archived member, the ledger and preview, all ordered records and the derived files. All commands are read-only and use zero game starts.

```bash
archive="$AV2_ARTIFACTS/25df87924de83b9742dac72d8c97734b50a4f3dd763b27803e89e6a319e4a249"
python "$review/verify.py" --archive "$archive"
cd civvis-rl
python -m scripts.av2.causes --verify --root "$archive/integrated/attempt"
python -m scripts.av2.causes --root "$archive/integrated/attempt" --witness 10028 1 fog
```

The [run](run.json) fixes release `68e8614` and CIVVIS `0e087d42`. The [preflight](../attribution-a36ae33f3696/README.md) accounts for the four earlier engineering starts separately. The serial dispatch recorded 8,252.02 CPU seconds and 8,272.20 wall seconds. This is a diagnostic cost. The 62 [visibility comparisons](../visibility-457ab36d6c73/README.md) were reconciled to 26 matched batches. Task 25's two plain-log reconstruction exceptions remain separate. Individual private AI attempts remain unobserved. See the [implementation plan](../../../plans/action-interface-v2.md#task-27--classify-first-divergence-and-causal-chains) for the next gates.
