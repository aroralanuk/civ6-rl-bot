# Dedication and peace offers at nine purchase decisions

**The Settler forecast failed.** In the four primary trials with both offers enabled, the teacher bought a Settler every time. It moved none of them. The [forecast](protocol.md) predicted three arrivals at (3,10). A different turn supplied a positive control. The teacher proposed peace, queued a Scout, bought a Builder and moved that Builder to the requested tile.

**Disposition — retain HOLD.** These are 144 one-turn continuations on nine selected decisions from two engineering maps. Each decision appears under 16 settings. The four Builder moves repeat one decision. No ordinary purchase rate, policy learning, later peace acceptance or game outcome was measured. No release menu, planner, checkpoint veto or simulator rule changed.

## Where the Settler plans stopped

The primary comparison on 100123 seat 1 holds pantheons off. Both earlier payments repeated under all four dedication and peace settings at both budgets, giving 16 paid Settlers. Each cost 160 gold, reduced population from four to three and produced one live Settler at (4,10) with two moves.

| New offers | Open T51 | Blocked T56 with one extra plan |
|---|---|---|
| Neither | Missing Free Inquiry | Missing Free Inquiry |
| Dedication only | Missing peace proposal | Missing peace proposal |
| Peace only | Missing Free Inquiry | Missing Free Inquiry |
| Both | Peace proposal refused | Peace proposal refused |

On T56 the purchase itself triggered a sighting in all eight primary trials. The first plan ended there. With no extra call the turn closed. The extra plan used the correct actor, Settler 27. On T51 the initial purchase was exact. With both offers, Free Inquiry applied, the peace proposal was refused, and an extra plan repeated the blocked proposal before reaching Settler 26.

The [post-purchase menus](menus.csv) explain why the absence of movement is informative. For the two original decisions, all 50 subsequent recorded menus across the eight masks and both budgets offered a direct step to (3,10) for the actual Settler at index 14 and Scout production at index 20. The teacher proposed a `MoveTo` endpoint. The menu exposed a matching single `Move` step. Other units could reach the same tile, so the [follow-up check](menus.py) uses the actual paid ID. No such step was submitted. This describes the menu at each observation. It does not establish that both actions could have executed in sequence.

## When the added offers helped

On 100123 seat 0 open T62, the teacher requested a dedication, a bilateral peace proposal, Scout production, a Builder and a move. With both dedication and peace available, all five orders succeeded in each budget at either pantheon setting. The menu permitted the same outcome without a second plan. The 108-gold purchase created Builder 33. The projected request named 1048576. The executor selected the actual Builder at index 8 and moved it from (16,5) to (15,6). A later move by unit 2 to the same tile earned no credit for the Builder.

This meets the secondary forecast of an additional payment outside the two original decisions. The joint setting with pantheons off added one Builder at each budget. Peace alone changed zero of 18 physical histories against mask zero. In all selected initial plans a dedication came before peace.

| Single switch across 72 matched pairs | Pairs with new menu entries before or at the split | Different submitted orders | Extra paid purchases | Extra paid-unit steps |
|---|---:|---:|---:|---:|
| Dedication | 72 | 50 | 5 | 4 |
| Bilateral peace proposal | 72 | 24 | 5 | 4 |
| Pantheon | 24 | 24 | 9 | 0 |
| One additional planning call allowed | 0 | 14 | 9 | 0 |

Each comparison reuses the same assignments. The columns across rows cannot be added to estimate separate benefits. Every first change in submitted order replaced a synthetic EndTurn with a planned order, sometimes a refused one. V1 used its additional call in 70 of 72 trials. Five trials ended with the planner's own EndTurn. The remaining 139 required a synthetic EndTurn. There were no automatic orders.

## Proposal timing and the public view

Of 214 peace requests, 148 were cancelled, 24 were absent from the menu and 18 were prevented repeats. Ten repeats followed an unavailable order and eight followed a refusal. The simulator received **24 proposals**. It refused 19 and queued five. Each queue added a zero-transfer offer with the exact parties and an eight-turn expiry while war continued. Only those five proceeded to Scout production, although Scout was available immediately before and after all 24 attempts.

| Map / seat | History | Turn | Age of war | Refused | Queued | Paid order across the 16 settings |
|---|---|---:|---:|---:|---:|---|
| 100123 / 0 | Blocked | 57 | 4 | 4 | 0 | None |
| 100123 / 0 | Blocked | 58 | 5 | 4 | 0 | None |
| 100123 / 0 | Open | 57 | 4 | 4 | 0 | None |
| 100123 / 0 | Open | 62 | 9 | 0 | 4 | 4 Builders |
| 100123 / 1 | Blocked | 56 | 0 | 2 | 0 | 16 Settlers |
| 100123 / 1 | Open | 51 | 1 | 4 | 0 | 16 Settlers |
| 100139 / 0 | Blocked | 51 | 5 | 1 | 0 | 4 Settlers |
| 100139 / 0 | Open | 54 | 8 | 0 | 1 | 1 plot |
| 100139 / 0 | Open | 80 | 34 | 0 | 0 | 4 plots |

The [simulator](../../../../third_party/CIVVIS/src/game/actions/diplomacy.rs) enforces a minimum war duration of eight turns at this speed. The [public view](../../../../third_party/CIVVIS/src/game/player_view.rs) preserves war status but clears war records. We dated each declaration afterward using the previous histories. A seat-zero rival acts after the world turn changes, a seat-one rival before it. The 19 refused proposals all preceded the minimum. The five queued offers all met it. The generic error `invalid diplomatic deal` cannot identify every failed condition. Additional restrictions may still apply to older wars.

The original open and blocked Settler cases were first eligible by age on T58 and T64. The T54 proposal on 100139 met the minimum exactly. Using the learner's first wartime turn as the declaration date would place that boundary one turn late. The [timing table](peace_age.csv) includes 27 early proposals among 56 earlier passive plans. Six of nine selected decisions were early. The 47 untested proposals have no submission evidence.

## Belief grants and the extra call

The three decisions on 100139 requested Fertility Rites before dedication. It cost 12.5 faith and granted a free Builder in all 24 trials that enabled pantheons. The executor reported `unexpected_creation` and cancelled each remaining plan. The free Builders never moved. The extra call allowed nine subsequent payments. The purchase offers already existed before the belief choice. These payments depended on the teacher’s order of execution, with no evidence that a pantheon is required to buy anything.

- **Blocked T51** bought Settler 28 for 160 gold in all four pantheon-on V1 settings. A free Builder had already appeared. The Settler never moved, although its step to (4,9) was offered on all seven recorded menus after payment.
- **Open T54** queued peace, produced a Scout and bought a 25-gold plot only under mask 7 with V1.
- **Open T80** bought a 35-gold plot in all four pantheon-on V1 settings. With dedication enabled, the first Congress vote, Military Advisory, was absent. The Border Control Treaty vote, peace and the Settler purchase were cancelled. The final menu still offered the Settler at index 28. War age alone could not make the teacher reach the proposal.

Overall, the [payment record](purchases.csv) contains 36 Settlers, four Builders and five plots. Another 177 purchase requests were cancelled. All four displacements by paid units came from the T62 Builder. The 24 free Builders are separate.

## Design and controls

The [protocol](protocol.md) fixed nine decisions and the forecast before execution. They came from the [earlier earned-balance search](../earned-c1a143c/README.md). Six passive histories supplied a first purchase request and a first unit request, sometimes on the same turn. Two histories on 100139 seat 1 were ineligible because of terrain and stayed excluded. No additional search took place.

The [fixture](../../../tools/ttm/tests/support/av2_accord.rs) forked each pending decision sixteen ways. Mask 0 retains the expanded purchase menu. Add 1 for public dedication choices, 2 for a bilateral peace proposal and 4 for pantheon choices. V0 uses one proposal. V1 permits a second. All trials start from the same state and first proposal within each decision. Mining and Code of Laws remain the first two indexed choices. Beginning at the next choice the fixture recomputes the [optional offers](../../../tools/ttm/tests/support/av2_accord_offers.rs) after every order. The list uses the current public view. The private declaration date and the teacher's plan never enter offer generation.

The [pair comparisons](pairs.csv) change one switch at a time, holding the other three fixed. That gives 72 pairs for each of dedication, peace, pantheon and budget. The last matched menu is the one facing the first different submission. A refused submission still counts as an attempt. Changes in index and source are distinct from changes in the submitted order. Deltas are the on arm minus the off arm over the whole remaining turn. A changed prefix precludes a later matched-decision claim.

## Reading the evidence

| File | Unit of observation |
|---|---|
| [Primary Settlers](settlers.csv) | The 16 planned purchases and specific arrival predictions on 100123 seat 1 with the pantheon switch off. |
| [Trials](trials.csv) | Each of the 144 turns, with interruption by plan, actual plan count, payments, movements, deployments and pending deals. |
| [Requests](requests.csv) | Every plan and offset, including cancelled requests, repeated attempts, expanded movement steps and synthetic endings. An empty submissions list means no indexed attempt. |
| [Effects](effects.csv) | Actual dedication, belief, proposal and production submissions with immediate evidence, plus any other refusals. |
| [Purchases](purchases.csv) | Each purchase request joined to its actual payment and any displacement of the newborn. An empty debit on an unused request differs from a refused submission. |
| [Peace timing](peace_age.csv) | Each of 56 original proposals dated from the earlier passive history. Only the nine selected decisions have new trial evidence. |
| [Direct recount](recount.json) | The 16 treatment totals and 32 records of the original Settler decisions, including the pantheon-on replications. |

The [compressed excerpt](receipts.txt.gz) contains the actual menus, proposals, attempts, snapshots and immediate effects. The [report](report.json) includes every assignment and paired comparison. Use `comparison.forecast` for the complete score. It follows the actual Settler from the original purchase, requires both displacement to the specified tile and completion of the requested destination, and checks the sighting prediction. The signed reader's preliminary summary remains in `comparison.first_pass` so the scope of each check is visible.

## Verification and next test

The signed engineering run at `2b71d00de1c203e0150c51cfcacf6ffd7fd422c3` on CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f` passed 3,083 tests across 49 targets, comprising 3,016 Python and 67 Rust tests. Three workers shared the build allocation with one inner test thread. The separate two-worker offline pass covered 3,589 tests and overlaps the signed suite. The ledger reconciled all 188 planned starts, 159 on 100123 and 29 on 100139. No new starts were required for the forks. The earlier scripted, choice and earned-balance observations reproduced byte for byte. The 18 no-addition trials also matched their earlier Expanded controls.

The coordinator signed the local schedule for Tasks 20–26 and 29. This signature covers the engineering scope. Tasks 27 and 28 remain open. Subsequent checks preserved the release and the original forecast. A [direct recount](recount.py) agreed with the verified reader in all 16 settings. The [blocked-repeat check](repeats.py), [actor-specific score](score.py) and [menu audit](menus.py) have 24 supplemental tests. The [reader checks](check.py) rejected 20 altered copies of the actual observations. The [inventory](inventory.sha256) binds these files.

Three independent reviews authenticated the closed log against SHA-256 `89c77c2b2df7caa75e25760709d08f41ff063448f7854992bfb94dd57d86d854` and read the four comparison records. One checked the original decisions, payments and destinations. A second checked declaration timing, refusals and pending terms. A third checked belief grants and subsequent orders. All three agreed on these scoped findings. None of these reviews establishes campaign readiness.

From the repository root, the following checks use the tracked results without starting games.

```sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/accord-7cca004
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python -B -m unittest discover -s "$folder" -p 'test_*.py'
python -B "$folder/recount.py" | cmp - "$folder/recount.json"
python -B "$folder/verify.py"
python -B "$folder/check.py"
```

With the local archives, `python -B "$folder/verify.py" "$AV2_ARTIFACTS"` also verifies the schedule, signature, source patch, physical starts, earlier controls and all 82 files under inventory `a40980b7491fa65c8a6339e615d1c4b978d5e4729a608a7d7ff6603bc19c62c0`. The final package includes a note on the removal of one trailing blank line from the table writer. The signed run and all resulting tables stayed unchanged. The digest of the uncompressed four-record excerpt is `761d5c55018696375577f27e53e88e874c362f2e4a977d5194590ac29aff535c`.

**Smallest next comparison.** Keep the peace refusal and the actual current menu fixed. Compare stopping with rechecking the next order after that specific refusal, first on T51 and then on the T56 replan. Keep the refused action masked, preserve rollback and verify the real unit and menu again after any production order. A separate comparison could test how well a public observation history dates war. Suppressing a menu item alone still leaves an unoffered request that interrupts the plan. Neither treatment ran here.
