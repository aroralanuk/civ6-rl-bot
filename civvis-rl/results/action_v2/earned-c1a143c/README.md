# Will the teacher spend gold it earned?

**Yes. On two decisions, the teacher bought a Settler when the menu offered it. Neither Settler moved.** Both decisions came from map 100123, seat 1. Each repeated at two planning budgets, giving four payments. The original menu produced zero payments. Giving the teacher one more chance to plan changed no submitted order.

The other seven decisions explain why adding purchases has limited reach. The expanded menu already contained the requested purchases, but the teacher asked for an unavailable dedication or pantheon first. The executor cancelled the remaining orders. An unavailable dedication also stood between the two paid Settlers and their intended move.

[Protocol](protocol.md) · [Search histories](search.csv) · [36 trial turns](turns.csv) · [Purchase requests and debits](purchases.csv) · [Player comparisons](player.csv) · [Direct recount](recount.json) · [Report](report.json)

## What we compared

The [earlier teacher comparison](../choice-deb5545/README.md) found no voluntary Warrior purchase at 80 gold. We took the same six eligible histories **before** the scripted buy. The learner selected only EndTurn while the Basic opponent, visibility, automation and economy continued. We made no balance edits. From turn 18 a fresh V planner saw each pending player view. We kept the first proposal containing any purchase and the first containing a unit purchase, counting a shared decision once. Subsequent passive turns never used a trial's outcome.

Across 260 waits we inspected 256 proposals. Four waits were before turn 18. All six histories reached a first unit request within the 80-wait limit. Map 100139 seat 1 retained both original terrain exclusions. The blocked and open labels refer to the earlier setup. Both start this search with a clear city centre.

| Map and seat | Setup | First purchase proposal | First unit proposal | First interruption on Expanded |
|---|---|---|---|---|
| 100123 / 0 | Blocked | Plot T57 | Builder T58 | Dedication at both decisions |
| 100123 / 0 | Open | Plot T57 | Builder T62 | Dedication at both decisions |
| 100123 / 1 | Blocked | Settler T56 | Same | Sighting after payment |
| 100123 / 1 | Open | Settler T51 | Same | Dedication after payment |
| 100139 / 0 | Blocked | Settler T51 | Same | Pantheon |
| 100139 / 0 | Open | Plot T54 | Plot and Settler T80 | Pantheon at both decisions |

The [forecast](protocol.md) held within its stated scope. **One** history proposed a plot and later a Settler. The other two plot-first histories next proposed Builders. The first unit purchase on the remaining three histories was already a Settler. These proposals came from passive histories with changing threats and board conditions. A payment with 260 gold and a cancelled request with 405 gold illustrate why this comparison cannot identify a spending threshold.

## Where execution stopped

At each of nine decisions, we compared Stock (the legacy M menu) with Expanded (M plus public purchases). The extension retained the original ordering, caps and refusal masks. The [fixture](../../../tools/ttm/tests/support/av2_earned.rs) checked the additions independently against the public legal action list. V0 gets one proposal. V1 may call the planner once more. All four settings started with the same proposal and public view at each decision.

The nine initial proposals included **ten purchase requests** across four plots, two Builders and four Settlers. Mining and Code of Laws executed first in every case. At the third menu all ten exact purchases were present on Expanded and absent on Stock. Four dedication requests and three pantheon requests came first on seven decisions, cancelling eight purchases. Nothing was submitted to the simulator for those eight requests. Only the two remaining Settler requests were reached.

| Setting | Trial turns | Extra calls | Indexed orders | Paid Settlers | Actor bindings | Newborn steps |
|---|---:|---:|---:|---:|---:|---:|
| Stock V0 | 9 | 0 | 27 | 0 | 0 | 0 |
| Stock V1 | 9 | 9 | 27 | 0 | 0 | 0 |
| Expanded V0 | 9 | 0 | 29 | 2 | 1 | 0 |
| Expanded V1 | 9 | 9 | 29 | 2 | 1 | 0 |

All 36 turns closed with an indexed fallback EndTurn. No simulator refusals, automatic ends or planner commits occurred. The 18 extra calls left all indices, submitted actions, menus and immediate effects unchanged within each menu. The [58 ledger entries](purchases.csv) include both budgets, both menus and repeated or cancelled requests. A blank index means no submission. Offsets and indices start at zero.

### A birth and a cancelled move

On 100123 seat 1, Stock fell back to EndTurn at index 0. Expanded selected the Settler at index 40, paid 160 gold and reduced city 5 from population four to three. Each verified birth was at (4,10) with two movement points.

- **Blocked, turn 56.** Gold fell from 285 to 125. Unit 27 appeared. The executor stopped on `sighting` after applying the order and before binding the projected ID. The observation does not identify which change triggered the sighting.
- **Open, turn 51.** Gold fell from 260 to 100. Unit 26 appeared. The executor recorded an exact purchase and a binding, then stopped at the missing Free Inquiry dedication.

In both V1 continuations the second proposal used the actual Settler ID for `MoveTo(3,10)`. It first requested Free Inquiry, a peace deal and Scout production. The last menu lacked both Free Inquiry and the deal. Scout production was available at index 20. Six one-step Settler moves were available, including the intended destination at index 14. The renewed plan stopped at Free Inquiry in both cases. One request was unoffered and the other was a prevented repeat.

The [post-run comparison](recount.py) checks those menus and the cancelled suffix. It cannot establish that the same offers would persist after an earlier order. A useful next test would vary dedication and peace offers independently on these exact post-purchase views, preserving the original menu as a control. Check Scout production and the actual Settler movement after each applied order. The three pantheon interruptions need their own comparison.

## Why the earlier checkpoint failed

The [separate player audit](../../../tools/ttm/tests/support/av2_player_diff.rs) reconstructed the **original 80-gold study**. It compared the acting player's public record using the executor's four fog exclusions. All 267 pre-action comparisons and all 249 non-EndTurn post-action comparisons agreed, including 69 moves. The 36 automatic endings had no projected close.

Only `agenda_view` differed after the 18 indexed ends at the turn 15 to 16 wrap on 100123 seat 1. The entry for seat 0 was explicitly neutral on both sides before EndTurn. The projection changed it to −1 and the observation stayed at 0. These 18 comparisons repeat four distinct public trajectories among 12 across all 54 audits.

The [simulator](../../../../third_party/CIVVIS/src/game.rs) updates Trajan's territorial stance at the wrap. A [redacted rival city](../../../../third_party/CIVVIS/src/game/player_view.rs) retains only its centre in the owned-tile list. That difference is consistent with the direction of the projection error. The audit did not measure the hidden territory totals or prove the cause. The [executor](../../../tools/ttm/src/lab/executor.rs) checks the player before the city economy. Keep the veto. These observations cannot establish safe planner-memory reuse.

## Verification and scope

The protocol was committed at `eaea300` on parent `c1a143c`. The signed engineering source was `baade1a4e343a0f8c23a3bf5caf325ab27ef9ada` with CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f`.

- The local engineering signature covered Tasks 20–26 and 29. All 48 scheduled targets passed, with 2,957 Python and 67 Rust tests. The three-worker run used one Rust test thread and took 1,200 seconds including compilation. All 188 starts reconciled in order, 159 on 100123 and 29 on 100139. The new forks required no additional starts.
- All 42 offline modules passed 3,530 tests with four workers. These overlap the signed suite. The [reader](../../../scripts/av2/earned.py) also rejected 15 inconsistent copies of the observed evidence, including collapsed passive turns, an incorrect birth and a missing debit.
- The previous scripted and teacher excerpts matched byte for byte. Eight opening records, six purchase controls and 22 short paired histories reconciled against the prior evidence, including six independent native controls. Separate read-only reviews of the closed log confirmed the payment and player comparisons. The additional menu checks in the [recount](recount.json) are retrospective.

From the repository root, verify the tracked observations without starting games.

```sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/earned-c1a143c
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python "$folder/recount.py" | cmp - "$folder/recount.json"
python "$folder/verify.py" > /dev/null
```

With the local archives, the [full check](verify.py) verifies the signature, source patch, ledger, earlier controls and all 79 files under inventory `dd816653eda36b0fdb59e871095c923b69ebd6bda250a760cf98f702646c0af4`.

```sh
python "$folder/verify.py" "$AV2_ARTIFACTS" | cmp - "$folder/report.json"
```

**Engineering only.** The six histories come from three map and seat combinations on two maps. This establishes local demand and payment under a passive setup. Natural frequency, learnability, strategic benefit and victory retention remain unmeasured. Screen1, learning, confirmation and promotion remain on HOLD.
