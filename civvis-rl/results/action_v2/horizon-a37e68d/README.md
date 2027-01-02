# Task 28 · Three-turn executor and founding audit

**Accepted for bounded development on the pinned simulator. Screening and promotion remain on HOLD.** All 36 histories matched the [last reviewed release](../attribution-a36ae33f3696/README.md#task-28--why-the-original-forecast-fails). Starting with the original three-turn limit recovered all four historical openings. On both 100139 seats, hidden coal explains the extra production point immediately after founding. Keep the economic veto and the original failed forecast.

The [protocol](protocol.md) fixes the comparisons and records a pre-dispatch correction to one hash label. The [observer](../../../tools/ttm/src/lab/executor/horizon.rs) reads immediate attempt records on just four fog-honest V0 histories. It replays the public projection separately and changes resources only on diagnostic copies. No diagnostic data enters the proposal, candidate list, checkpoint or learner inputs.

## Four matched founding decisions

The [founding records](receipts.txt.gz) and [complete histories](executor/cases.jsonl.gz) jointly match the historical fixture through 20 indexed orders, 291 ordered offers, 40 before/after stamps and six Basic AI batches. Both the original and the previously reviewed histories have these same prefixes. The [independent recount](recount.py) also checks city identity and the removal and restoration of each sole unrevealed owned resource.

| Map / seat | Turn, city and center | Orders / offers | Basic batches | Resource | Native production before → removed → restored |
|---|---|---:|---:|---|---|
| 100123 / 0 | T2, 5 at (15,6) | 5 / 75 | 1 | Antiquity site (14,7) | 5 → 5 → 5 |
| 100123 / 1 | T3, 6 at (4,9) | 7 / 101 | 3 | Aluminum (4,8) | 6 → 6 → 6 |
| 100139 / 0 | T2, 5 at (3,8) | 5 / 75 | 1 | Coal (3,9) | 6 → 5 → 6 |
| 100139 / 1 | T1, 5 at (19,8) | 3 / 40 | 1 | Coal (19,7) | 6 → 5 → 6 |

On 100139, coal raised tile production from one to three. Its removal made seat 0 work (2,9) and seat 1 work (20,7), each worth two. Restoring coal reversed both switches. The [public model](../../../../third_party/CIVVIS/src/game/city.rs) stayed at five. The [new observation](../../../../third_party/CIVVIS/src/game/player_view.rs) reconciled the city's total to the native board, so its production adjustment went +1 → 0 → +1. The projection had begun before the city existed and did not have that correction. On 100123 the controls kept their production values. The aluminum change affected science.

All four founding plans rolled back. The two historical 100139 changes remain `exact → city_changed` at seat 0 T2 and `unit_changed → city_changed` at seat 1 T1. The economy check runs before the unit comparison. The separate projected 50 versus observed 70 Warrior HP discrepancy remains. Only 26 of the earlier 28 negative controls were unchanged. Explaining those two exceptions does not make the original prediction pass or establish later counterfactual outcomes.

### Why the earlier comparison lost three matches

The [longer run](../retry-da0c0c9/README.md#founding-and-public-production) used a limit of 250 and changed it to three only on copies made for hashing. Its three exclusions stand. On 100123 seat 1 we repeated the first fallback EndTurn, at zero-based decision 3, on two copies of the same pre-order board. The short replay reproduced the actual result exactly. Changing only the cap before the action reproduced the longer run. Both successful-order logs ended at `01bf9e3c2d9fd75a`.

| State at the T1 → T2 transition | Game fingerprint | Meteor sites |
|---|---|---|
| Before EndTurn, cap 3 | `162d988732cf75c7` | None |
| Observed after EndTurn, cap 3 | `cf4f1d275be6b163` | (13,4) |
| Same order with cap 250 | `bf6fcfbf1fb20760` | None |
| Cap reset to 3 after the action | `cd918a30f22641b6` | None |
| Also copy the meteor counter and site | `df634e537e5bbca5` | (13,4) |

Changing the cap affected this transition. The extra meteor was predicted. Copying its counter and improvement still left different gameplay and visible-state fingerprints. The remaining differences are unidentified. This comparison covers one wrap only.

## What the executor check establishes

The [36 outcomes](executor/fixtures.jsonl) cover the same four seat and map combinations for nine settings of the stock M profile. Each case pairs a native controller with legacy replay (L), native replanning on disposable boards (R), or observation-based replanning (V). All ran in fog against Basic AI with Basic Free Cities. The [direct controls](executor/direct.json) independently matched all 36 native histories at reset, after six AI batches and after the distinct finalizer, including the seat-relative summary. Finalization changed state hashes and preserved the action log.

The [parity check](parity.py) omits only `run_sha256`, `planning_ns`, `replan_ns`, `wall_ns` and `cpu_ns`. Both normalized panels hash to `18c462cd45604e9977ddcf9a895b725ae928e69d5ec0824552b4ddc65fadb1b9`. All 890 events, 337 indexed choices, 49 automatic orders and 108 reports matched. All 37 legacy choices matched. Fourteen endings were synthetic. The historical guard still reports HOLD against an older debug comparison. Its 30 case differences reproduce the already reviewed set exactly. There are zero new differences against the reviewed release.

- Teacher summaries matched native in 20 of 36 cases. All four L cases matched native final gameplay. Five of 16 R/V comparisons split at identical menus, with R choosing Scout and V choosing EndTurn. All 16 summaries agreed. Eight refreshes after production opened queued Scouts.
- There were 146 plans across 108 turns. Of those turns, 72 used one plan, 34 used two and two used three. The largest R/V frame had seven requests. The largest expansion took one step. At most two unchanged frames occurred in succession. The [bounds](executor/bounds.json) retain every limit and the timing definitions.
- Of 38 extra plans, 32 recovered at least one request somewhere in that plan. The 38 plans cost 91 proposed requests and 48 indexed decisions. Together the extra plans supplied 47 exact non-ending decisions. A requested EndTurn can count toward recovery. A synthetic close cannot. All six unsuccessful extra plans remain in the [recovery table](recoveries.csv).
- Thirteen extra plans lacked a zero-budget control with matching memory, including 11 recoveries. Seven more recoveries had an earlier divergence. **Fourteen recoveries shared the history and menu with both controls just before the first choice.** Eight chose differently from both and six matched only L. The eight changes are two openings repeated four ways. The ordered proposal sequences differed from both controls in all 14. These comparisons cannot isolate execution alone.
- The [physical checks](tables.py) found no duplicate visible state and physical order among 300 indexed R/V submissions in the same seat-turn. All 94 direct and 26 expanded Move submissions displaced the named owned unit to the selected tile. This uses the event's public fingerprint. The executor also checks the planner's view digest. These histories cannot prove suppression of every possible repeated failure.
- Fourteen plans committed, 12 L and two V. The other 132 rolled back. Of 135 observed displacements, 118 occurred on discarded plans. The executor retained external movement records, blocked six reversals and prevented six repeats. All eight fresh versus checkpoint comparisons agreed on actions and summaries at the two-extra-plan budget. All 32 bindings were unambiguous. Nineteen native checkpoint mismatches remain recorded. The pin keeps private controller memory inaccessible. Exact reconciliation remains unknown.

No refusal, capture, partial movement or overflow occurred in this panel. Separate [executor fixtures](../../../tools/ttm/tests/av2_executor.rs) exercised refusals and limits, birth rebinding, hidden live and cached changes, sightings, conditional strikes, district defenses, economic vetoes, linked reversals and automatic progress. The 18 faith records matched the earlier evidence byte for byte. The short histories do not establish natural frequency, benefit in later turns, throughput on other workloads or learned behavior.

## Release and custody

Integration `e53c89c30672a83142106bba8fcebe4c9265fd74` used CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f`. The [release wrapper](release.sh) and [allocation check](guard.py) retained the previous schedules, required equality of the allocation apart from the separately pinned exclusion commitment, and left confirmation held. The historical rehearsal reproduced seven synthetic tests with the archived reader, checked all 36 complete release cases and rejected all 108 incomplete turn reports.

| Guarded Task 28 phase | Physical starts | Result |
|---|---:|---|
| Protocol and executor tests | 22 | 25 protocol and 16 executor tests passed |
| Paired dispatcher | 72 | 18 shards, 36 pairs, empty learner samples |
| Resume | 0 | Byte-identical output, empty stderr and unchanged ledger |
| Independent direct controls | 4 | One test passed, 32 states across four paths |
| **Total** | **98** | **49 starts per map, all in the reserved order** |

One worker ran these phases. Nine calibration samples gave a nearest-rank p99 of 38.2765 ms, within the 60-second watchdog. The entire dispatcher used 5.958904 CPU seconds and 6.210642 elapsed seconds. This corresponds to 5.37 recovered plans per total dispatcher CPU second across all settings. All 72 CPU boundary samples were unavailable. No per-arm cost estimate is supported.

The separate signed engineering regression covered Tasks 20–26 and 29. It passed 3,581 Python and 67 Rust tests across 60 targets and reconciled 188 starts, 159 on 100123 and 29 on 100139. The independent offline run passed 4,154 tests in 54 modules with overlapping coverage. Another 36 focused tests checked the release readers and guards. Independent reviewers separately checked the founding records, complete histories and physical start accounting. No screening, fit, tune or confirmation work ran.

## Reproduce without starting games

Run from the repository root using the project environment. The public check uses the tracked files. The last command additionally verifies the 264-file local archive `2c0a5155aa798da48ef24e6812bb7df96ff70b635555733c6ba8c6648f4af654` and its earlier dependencies, including the signed regression, build commitments, reservations, raw shards and historical comparisons.

```sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/horizon-a37e68d
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python -B "$folder/verify.py"
PYTHONPATH="$PWD/civvis-rl" python -B -m unittest discover -s "$folder" -p 'test_*.py'
python -B "$folder/verify.py" "$AV2_ARTIFACTS"
```

[Machine-readable report](report.json) · [Task 29 Builder controls](../builder-e53c89c/README.md) · [Execution checklist](../../../../tasks/todo.md)
