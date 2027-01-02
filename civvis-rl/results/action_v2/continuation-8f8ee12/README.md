# After a refused peace proposal, can the teacher still move the Settler?

**Yes, on these two decisions.** In three of four matched trials, checking the next two orders let the teacher queue a Scout and move the paid Settler from (4,10) to (3,10). Ordinary cancellation produced zero queues and zero moves. The fourth trial stopped at a sighting before any peace attempt. It matched its control exactly.

The [new prediction](protocol.md) passed. The [earlier prediction](../accord-7cca004/README.md) that offering dedication and peace alone would recover three moves still failed. These four pairs repeat two decisions from the same opening on map 100123, seat 1. **Screening and promotion remain on HOLD.**

## What changed

Both sides used the same purchase, dedication and bilateral offers, with pantheons off. The observed teacher had one plan in V0 and could call the planner once more in V1. Every turn started from an independent fork of the corresponding pending decision. The [engineering option](../../../tools/ttm/src/lab/executor/continuation.rs) is restricted to these two public views. Registered execution still cancels the rest of the plan after a refusal.

The teacher submitted the same five indexed orders through each refusal, including the same 160-gold Settler purchase. The simulator returned `invalid diplomatic deal`. War continued, no offer entered the pending list, the observation stayed unchanged and the menu masked the failed request. The experiment released only the immediately following production and movement requests from that plan. It retained the original failed order and never applied it to the speculative board.

| Decision | Planning allowance | What the teacher did | Paid Settler before EndTurn |
|---|---|---|---|
| Blocked T56 | V0 | Sighting after purchase ended the plan. No refusal to act on. | 27 stayed at (4,10) |
| Blocked T56 | V1 | Plan 2 named 27 directly, proposed peace, queued the Scout after refusal and moved. | 27 reached (3,10), `step_changed` |
| Open T51 | V0 | Plan 1 resolved temporary ID 1048576 to 26, queued the Scout and moved. | 26 reached (3,10), `arrival` |
| Open T51 | V1 | Same move on plan 1. Plan 2's repeat peace request was prevented. | 26 reached (3,10), `arrival` |

Each control and treatment paid once and used one population. City 5's queue was empty before Scout production. After it succeeded at index 20, the menu shrank from 47 to 39 options at T51 and from 48 to 40 at T56. The executor checked the updated menu and submitted the adjacent `Move` at index 14 for the correct Settler. Warrior 4 could also reach that tile, as could Builder 7 at T51. All indices and request offsets are zero-based. Plans start at one.

**One arrival still failed the executor's prediction check.** Each move spent the Settler's two movement points. On T56 V1 the [executor](../../../tools/ttm/src/lab/executor.rs) recorded the physical arrival, then stopped with `step_changed` and counted a partial expansion. The immediate observation matched the next decision. The receipt cannot distinguish a failed application on the redacted clone from a [state comparison](../../../tools/ttm/src/lab/memory.rs) failure. Keep the veto. A future diagnostic should record the clone application result and first differing public field at each comparison.

The [eight turns](turns.csv) contain 22 indexed orders under cancellation and 28 under rechecking. Both sides used six plans, rolled back all six, committed no planner memory and ended each turn with a synthetic EndTurn. Rollback discards speculative planner state. Executed game effects persist. No later plan earned credit for a movement. The [paired measurements](pairs.csv) separate arrival from status and the [full request ledger](requests.csv) retains all 130 entries including cancellations.

## What public observations reveal about the war

A single public view lacks a declaration date. The [timing check](../../../scripts/av2/war_timing.py) followed consecutive passive turns of two living majors. When the defender's declaration counter rose by one as peace changed to war, the intervening opponent turn identified the date. Seat 0 first observed seat 1's declaration after the turn number advanced. Seat 1 observed seat 0's declaration on the same numbered turn. Gaps or ambiguous histories can leave the estimate uncertain.

The six eligible histories contributed 266 observations, 256 planner frames and [56 peace proposals](timing.csv). Two histories were excluded for terrain. The classifier used no archived dates, simulator logs or outcomes. Only after classification did [the scorer](timing.py) compare the estimates with the [earlier declarations](../accord-7cca004/peace_age.csv). Neither method changed the menu or the teacher.

| Method | Exact dates | Correct side of the eight-turn minimum | Refused while young | Queued after minimum reached |
|---|---:|---:|---:|---:|
| Consecutive public observations and seat order | 56/56 | 56/56 | 19/19 | 5/5 |
| First observation of war alone | 3/56 | 54/56 | 19/19 | 4/5 |

The first-seen rule missed two age-eight boundaries. On 100139 seat 0 open T54, war began at T46 and first appeared at T47. The proposal queued. The other boundary, 100123 seat 0 open T61, had no trial. Of nine selected decisions, eight generated the 24 submissions across repeated settings. The remaining 47 proposal frames were never tried. All 19 refusals came at ages zero through five, and the five queues at ages eight and nine. Only one submission tested the exact minimum. None tested ages six or seven. The refusal error was generic. Elapsed time alone cannot establish legality, acceptance or a treaty.

## Boundaries for a broader test

The [earlier 19 refusals](refusals.csv) cover six decisions. Every one cancelled Scout production even though it was offered. The following requests comprised eight plots, four Builders and seven Settler routes. Across those seven menus, eleven steps reached the right destination with a different unit. All 19 peace-disabled counterparts had the same closing state and menu. A genuine indexed refusal distinguishes these histories from a missing offer.

The strongest untested case is map 100139 seat 0 blocked T51 with all three families enabled and one extra plan. The first plan created free Builder 27. The second bought Settler 28. Each used the same temporary ID for a different unit. Both could reach (4,9) before production. A future check needs to verify the post-production menu, paid unit, free unit and first applicable plan independently. Nothing here establishes a general recovery rate, later settlement, win effect or safe reuse of planner memory.

## Reproduction and scope

The [protocol](protocol.md) was fixed at `bd48262` on `8f8ee12`, with CIVVIS `0e087d42`. One signed engineering run at `bbeb277` passed 3,158 Python and 67 Rust tests in 52 targets. All 188 ordered starts reconciled, 159 on 100123 and 29 on 100139. The paired comparison forked the existing decisions with zero additional starts. All four earlier streams reproduced byte-for-byte, including the complete 144-turn public offer study. The 22 short paired histories still matched six independent native controls.

The offline suite passed 3,731 tests at the signed revision and 3,737 after `bf472d7` separated the refused request from the later plan stop. These counts overlap. No Rust code changed between them. The separate [direct measurement](measure.py) at `f0a1b0f` read the actual indexed steps without using the stop labels. The [consistency checks](check.py) rejected 27 altered copies of the observations. Independent reviewers checked the matched proposals and movements, traced the T56 status and reconstructed the public dates. The [report](report.json) records the revisions, test counts and results. The [compressed evidence](receipts.txt.gz) contains four new case records. The original control records remain in the [preceding study](../accord-7cca004/receipts.txt.gz).

Run the following from the repository root. These commands start no games.

```sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/continuation-8f8ee12
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python -B -m unittest discover -s "$folder" -p 'test_*.py'
python -B "$folder/verify.py"
python -B "$folder/check.py"
```

With the local archives, `python -B "$folder/verify.py" "$AV2_ARTIFACTS"` also verifies all 88 files under `3e6c4e79c6fc2d94638df17e6bdccb2965188c9c3ea1ddffae65ca2eed747090`, the signed task list, source patches, controls and starts. The uncompressed four-record digest is `8e630de1fd345e0df281d5a1febccc90fc1ad1514ab8386c4e3f926bc834def4`.
