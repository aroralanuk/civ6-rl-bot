# Did recording turn order change play?

**All 22 paired histories and six separate native controls reproduced the preceding release.** The new evidence identifies who could act at EndTurn. Across these three-turn openings both majors stayed alive and Free Cities stayed dormant. Screening, confirmation and promotion remain on **HOLD**.

[Verified counts](report.json) · [Recheck the sealed records](verify.py) · [Proposed decisions](diagnosis/decision.md) · [Treatment map](diagnosis/designs.json) · [22 development examples](diagnosis/witnesses.json) · [Study plan](../../../plans/action-interface-v2.md)

## What was measured

The engineering fixtures on map 100123 ran both teacher seats. The menu pairs use Basic. Replay and separate native controls include Basic and independently salted Random opponents. Each pair starts its own native game. The archived paths were committed before the rehearsal. The six separate controls ran after the paired fixtures and provided a second check. Screen1 still needs its own independent controls committed before treatments.

| Stream | Cases | Events | Observed turns or orders | Pre-selection records |
|---|---:|---:|---:|---:|
| Separate native games | 6 | 42 | 36 | 0 |
| Paired menu games | 12 | 297 | 237 | 0 |
| Paired replay games | 10 | 140 | 120 | 30 |
| Total | 28 | 479 | 393 | 30 |

The [pre-run forecast](#reproduction) required exactly those counts and the three original history digests. The reader first verified each complete trace, including all clock attachments. It then removed only the seat clock, replay eligibility and the four existing timers for comparison to the [preceding unclocked release](../effects-a13d728/README.md#which-dispatcher-histories-changed). The new native commitments include the clocks. All 22 native arms matched their separate controls. All 126 menu decisions, 108 replay decisions and nine menu replans survived comparison. The earlier Scout refresh remains visible in both releases.

This verifies the recorded paths on short openings. No natural elimination, liberation, reactivation or refusal occurred here. Staged simulator states and synthetic mutations exercise those boundaries. A compatible action can establish that a loss was possible without proving which player was lost.

## Why selection needs its own observation

CIVVIS selects a successor before incoming upkeep. A move can capture the last Settler of a cityless player. A later loyalty revolt can restore Free Cities. The same three flags at both ends of a batch can therefore hide a real change in eligibility. A policy change followed by EndTurn cannot explain the same skip.

The [replay producer](../../../tools/ttm/src/lab/interventions/batch.rs) records the absolute survival flags immediately before a successful explicit or fallback EndTurn. When a strike ends the game before closure it records null. The [clock reader](../../../scripts/av2/screen_cadence.py) checks successful orders against that boundary, chains actual turns and seats, and maps the two major flags into teacher order for summaries. Opaque native batches expose only their boundaries. A [refused EndTurn](../../../scripts/av2/replay_receipts.py) cannot justify an immediate successful retry on an unchanged board. Older unclocked receipts retain their own format.

## Execution and limits

- Release `21af7d12f832` supplied six independent control starts. Three clock tests and six native precondition tests used zero starts. Both releases use CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f`.
- At `1963cd9e8a0f`, the locally signed engineering selection for accepted Tasks 20–26 and Task 29 passed 41 targets, comprising 2,526 Python and 67 Rust tests. All 188 starts reconciled in order, 159 on 100123 and 29 on 100139. Including the six separate controls gives **194 engineering starts**. The 44 starts for the paired histories are included in the 188. The local test signature gives no authority for a study.
- The complete signed run took **1,207.73 seconds**. This exceeds the five-minute warm target. The run included compilation and shared the host with a separate release build. A warm, exclusive timing measurement remains outstanding.
- The standalone offline suite passed 3,099 tests at that revision. Subsequent synthetic checks exposed 24 accepted contradictions. Rejecting those earlier in verification changed the expected diagnostic in three prior tests. Direct checks still exercise the later native-path and Random comparisons. The final reader at `9e15cd32e353` passed **3,126 tests in 35 modules** and rechecked the original release records. The signed result applies to the earlier revision. Test totals overlap.
- The [offline verifier](verify.py) rejects eight changes to copies of the release evidence, including false final Free Cities flags in each stream. The [draft checker](diagnosis/check.py) expands all 56 treatments, checks the 69 registered comparisons, reconciles six request-count examples and checks the sources for 22 witnesses. It checks structure and counts. The proposed mechanisms still need paired experiments.
- All results concern development or engineering. The live handler remains pending. The 72 independent controls and 8,064 paired starts in the registered Screen1 design are prospective. No study roster, training result, performance comparison or promotion follows from this rehearsal.

## Reproduction

The local archive contains 118 files. The SHA-256 of its `SHA256SUMS` manifest is `5e482ddc4b66f2a1a42eac22c8ea270e9fc5050d524335d713260b202518301a`. It includes `forecast.md`, `previous.log`, the build and schedule records, ledger evidence, recorded streams, the source diff and the earlier failing checks. The rechecker also uses the preceding local releases. From the repository root with the archived evidence mounted, these commands run without starting a game.

~~~sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/clock-21af7d12f832
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python "$folder/diagnosis/check.py"
python "$folder/verify.py" "$AV2_ARTIFACTS" | cmp - "$folder/report.json"
~~~

The [design cross-check](diagnosis/check.py) uses repository files alone. The raw evidence stays in the local archive.
