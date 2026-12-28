# Did replanning change the teacher's next action?

**Eight recovered plans changed the first choice against both controls. They came from two openings.** Each opening appears four times across planner and budget settings. These are three-turn engineering games. They establish a change in behavior, with no estimate of strategic gain. Screen1 and promotion remain on HOLD.

## Follow one decision

At turn 1, seat 0, decision 3 (zero-based), all three arms had the same observed prefix. The extra plan chose a different destination for unit 2. The original proposals differed, too. An unindexed action or a difference earlier in the path breaks the comparison, even when later game hashes agree.

| Engineering map | Legacy L | Zero extra plans | With an extra plan |
|---|---|---|---|
| 100123 | Move to (16, 6) | EndTurn | Move to (15, 5) |
| 100139 | Move to (3, 9) | EndTurn | Move to (3, 8) |

These changes occurred under both R, which uses the native planner, and V, which plans on a redacted view. Each used checkpoint memory with either one or two extra plans allowed. The teacher is scripted or simulator-controlled in this evidence. No network was trained.

## Denominators

On the capped learner menu M, 32 of 38 extra plans recovered an order. The engineering grid lacks a fresh-memory, zero-budget comparison for 13 plans, including 11 recoveries. The remaining 25 plans have a matching memory policy in the zero-budget arm. **21 of 25** recovered an order somewhere in the new plan. The first selection of each of those 21 plans breaks down as follows.

| First selection relative to the matched prefix | M | Uncapped view F |
|---|---:|---:|
| Different from both legacy and zero-budget | 8 | 2 |
| Same as legacy, different from zero-budget | 6 | 2 |
| Earlier divergence prevents at least one comparison | 7 | 2 |
| Recovered plans | 21 | 6 |

F uses an older engineering trial with only map 100123, both seats, and two positive-budget planners. Six of eight extra plans recovered an order. Treat the columns separately. A recovery requires at least one verified request or arrival in a plan. It need not be the plan's first action. A new choice, a recovered request, an earlier build and a win are different measurements.

## What the verifier checks

[The compact report](report.json) contains the input commitments, native path digests, individual M witnesses and matched F comparisons. The directory name identifies the original comparison reader at `394fdab`. The [offline verifier](verify.py) runs the subsequent turn-order and automation checks from `c8d9bb4`.

| Closed producer records | Cases | Events | Decisions | Direct native matches |
|---|---:|---:|---:|---:|
| Capped M release | 36 | 890 | 337 | 36 |
| F planner trials with M and F controls | 12 | 297 | 126 | 12 |
| U replay trials | 10 | 140 | 108 | 6 |

All 58 records passed. All 54 BasicAI cases matched the independent [direct CIVVIS paths](../../../tools/ttm/tests/fixtures/av2_native_paths.json). Four RandomAI cases had no such independent controls. The eight distinct native paths were consistent across repeated cases. U counts replay attempts. The menu trials count indexed decisions.

The older F fixture serialized its events through a JSON value that reordered action fields. Directly hashing the stored order fails for 81 of 129 successful orders (46 moves, 12 research choices, 12 civic choices and 11 production choices). The verifier recovers CIVVIS declaration order on temporary copies, requires identical field values and checks all 129 against the next log digest. The normal dispatcher check continues to require the recorded wire order.

## Reproduce offline

With the two immutable directories named in `report.json` under `artifacts/action_v2`, run from `civvis-rl/` with the project's Python environment.

```sh
(cd results/action_v2/screen-receipts-394fdab && shasum -a 256 -c SHA256SUMS)
python -O results/action_v2/screen-receipts-394fdab/verify.py ../artifacts/action_v2
```

The verifier checks each selected file against its committed inventory, validates the original engineering identities and compares the complete derived report. No new game or roster is needed. These archives do not contain the 72 independent Screen1 controls, a live Screen1 dispatch or long-horizon evidence. A future screen must check those separately and count all treatments, including cases with no teacher choices.

[Previous engineering release](../attribution-a36ae33f3696/README.md) · [Study plan](../../../plans/action-interface-v2.md) · [Panel reader](../../../scripts/av2/screen_panel.py)
