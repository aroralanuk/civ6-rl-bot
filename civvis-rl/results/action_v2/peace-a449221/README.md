# Which requests came before a peace proposal?

**A wider list of the simulator’s ordinary actions still misses the teacher’s peace proposal.** The teacher asks the other major to agree to peace. The enumerated `MakePeace` action would end the war on the spot. Substituting it changes the game.

There is an earlier obstacle. All 56 plans proposing peace first asked for a dedication. In the nine decisions tested with the teacher, the plan stopped before peace every time. The records therefore establish a difference in the available actions. They cannot establish that offering peace would have moved either Settler.

[Original engineering study](../earned-c1a143c/README.md) · [Ordered decisions and counts](report.json) · [Recount](audit.py) · [Regression checks](check.py)

## What the closed histories show

This retrospective check reads the [signed run excerpt](../earned-c1a143c/receipts.txt.gz) published at `4d71cf6`. It counts each original proposal once, including unused requests. Only nine proposals have matched trial continuations. The second column below is a subset of the first.

| Observation | All passive proposals | Proposals selected for trials |
|---|---:|---:|
| Plans inspected | 256 | 9 |
| Plans proposing peace | 56 | 9 |
| Of those, dedication came first | 56 | 9 |
| Of those, pantheon also came first | 39 | 3 |
| Plans requesting a purchase | 38 | 9 |
| Purchase requests | 55 | 10 |
| Purchases before the peace proposal | 20 | 4 |
| Purchases after the peace proposal | 35 | 6 |
| Plans requesting purchases on both sides | 17 | 1 |

Every peace proposal named the other major, with zero gold in either direction and no friendship, open borders or alliance. Every purchase plan contained one such proposal. The 20 purchases before peace comprised 17 plots and three Settlers. The 35 later requests were 32 plots, two Builders and one Settler. These are counts of requests in plans. Some plans contain multiple requests. The open history on map 100139 seat 0 alone contributes 34 of the 56 peace proposals.

The trial records contain 36 first plans and 18 retries. All 54 peace requests were cancelled. Across all 112 indexed menus, no peace proposal, dedication or pantheon was offered. The teacher never submitted a peace proposal, so there is no observed simulator refusal or settlement. The two paid Settlers preceded peace. Their requested movements followed it.

### Why the order matters

- On map 100123 seat 1, each paid continuation next requested Free Inquiry, peace, Scout production and movement. A peace offer on its own could go unused because the dedication is absent. Adding a dedication alone would leave the exact peace request unrepresented.
- On 100139 seat 0 open, turn 80, the teacher proposed Fertility Rites, a plot, a dedication, **two Congress votes**, peace, production and a Settler after Mining and Code of Laws. This was the only peace plan with an intervening order between dedication and peace. The first inaccessible action was the pantheon. Neither payment can be inferred from its place in the plan.
- For the other 47 proposals containing peace there are no trial menus. These histories cannot tell us whether the plan would reach peace or whether the deal would be accepted. Repeated observations of passive play do not estimate normal game frequency.

## Why ordinary enumeration misses the order

At CIVVIS `0e087d42`, [AdvancedAI’s diplomacy code](../../../../third_party/CIVVIS/src/ai/advanced/diplomacy.rs) applies `ProposeDeal` with `peace: true` on a disposable board. The [observed planner](../../../tools/ttm/src/lab/observed.rs) reads the resulting ordinary orders from that board’s log. The [enumerator](../../../../third_party/CIVVIS/src/game/actions/legal.rs) offers `MakePeace` under eligible war conditions and sets `peace: false` on both of its enumerated proposals. The [application code](../../../../third_party/CIVVIS/src/game/actions/diplomacy.rs) places a proposal in the pending list. Acceptance can conclude peace later. Direct `MakePeace` calls the settlement routine immediately.

The [raw menu](../../../crates/env/src/raw.rs) and [F and F+](../../../tools/ttm/src/lab/supplements.rs) use that enumeration. F+ adds movement and production choices. [Legacy M](../../../crates/domination/src/menu.rs) restricts the available kinds further. The [earned-balance extension](../../../tools/ttm/tests/support/av2_narrow.rs) added purchases only. Enlarging the cap or enabling the existing diplomacy family cannot generate this missing order.

## Requirements for a matched follow-up

1. Hold the purchase extension and the two paid prefixes fixed. Cross dedication off/on with an exact bilateral peace proposal off/on under each original planning budget. Preserve order, mandatory decisions, refusal masks, limits and automation. Recompute the public offers after every step. Count cases where a setting never had an opportunity to act.
2. Enumerate dedications from `DEALS`. A separate offer builder could use the current public `MakePeace` eligibility for a met, living rival major and exclude an unexpired peace proposal in either direction. Construct the zero-gold proposal independently of the teacher. Never submit the direct settlement as a replacement. The [player view](../../../../third_party/CIVVIS/src/game/player_view.rs) clears war records, so eligibility inferred this way may disagree with authoritative timing. Record any refusal and keep it masked.
3. For an accepted proposal action verify the new matching pending deal **and continuing war**. Keep the opponent's later acceptance separate. Check the subsequent city queue, actual purchased ID and displacement before crediting movement.
4. Test pantheons separately with `EMPIRE`. Check the public blocked set and preserve the [application result](../../../../third_party/CIVVIS/src/game/religion.rs). [Fertility Rites](../../../../third_party/CIVVIS/data/beliefs.json) can grant a Builder. Trace it separately from purchased units and record any [unexpected creation](../../../tools/ttm/src/lab/memory.rs) that invalidates a plan.

## Reproduce without a simulation

Run from the repository root using Python 3.10 or later. The checks use the standard library and read the earlier excerpt. They reject changed input, ambiguous ordering and a different diplomatic payload. The sibling study's [verifier](../earned-c1a143c/verify.py) handles the signed evidence and historical controls.

```sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/peace-a449221
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python -B "$folder/check.py"
python -B "$folder/audit.py" | cmp - "$folder/report.json"
```

Independent read-only reviews matched the counts and the simulator distinction. The four checks here are separate from the earlier signed regression. No new starts, menu changes, learning or campaign activation. **HOLD remains in place.**
