# Why an arriving Settler failed verification

**Task 29 · engineering only · HOLD**

The Settler arrived. The first mismatch was a rival Warrior that dropped out of the player's view. A separate check on the second map showed why a temporary unit ID must stay within its plan. The same number referred first to a free Builder and then to a paid Settler. The executor moved the Settler and left the Builder in place.

Both predictions in the [protocol](protocol.md) held. The earlier [offer-only forecast](../accord-7cca004/README.md) still failed. These five records cover three selected decisions on two maps. V0 allows the original plan only. V1 permits one additional plan. Each continuation retains the ordinary refusal mask, the current menu and the checkpoint veto.

## Public movement check

| Map, seat and branch | Turn | Budget | Paid actor | Result on the board | Public comparison |
|---|---:|---|---:|---|---|
| 100123, 1, blocked | 56 | V0 | 27 | No move after the purchase sighting | Skipped |
| 100123, 1, blocked | 56 | V1 | 27 | (4,10) → (3,10) | Failed at immediate feedback |
| 100123, 1, open | 51 | V0 | 26 | (4,10) → (3,10) | Passed |
| 100123, 1, open | 51 | V1 | 26 | (4,10) → (3,10) | Passed |
| 100139, 0, blocked | 51 | V1 | 28 | (5,8) → (4,9) | Passed |

The four [earlier trials](../continuation-8f8ee12/README.md) repeated without a change to their recorded orders. At T56, buying Settler 27 triggered a sighting before the first plan could verify the birth. V1's second plan used the observed ID directly. The simulator refused the peace proposal. After Scout production, the executor selected the offered adjacent `Move` at index 14 for the planned `MoveTo`. Both the public clone and immediate feedback put Settler 27 at (3,10) with zero movement points left, down from two.

The clone still contained seat 0's Warrior 2 at (7,10). Its prior tile had been visible and was now out of sight. Feedback contained units 4, 7 and 27. The clone contained those three plus 2. The [comparison](../../../tools/ttm/src/lab/memory.rs) checks roster sizes first, so the result was `roster_changed`. The first differing field was `units.present` for ID 2. This identifies what the player could no longer see. It cannot establish what happened to the Warrior outside view or whether every later comparison would pass.

The executor counted one arrival and one partial expansion, reported `step_changed` and discarded the speculative state. The next observation had the same digest as immediate feedback. Its [separate comparison](checks.csv) was diagnostic only, since the first failure had already stopped the guard. Both T51 controls on this map reached the same destination while Warrior 2 remained visible at (6,9). The [five records](steps.csv) distinguish a skipped check from a completed one.

## Two births and a shared destination

On 100139 seat 0, blocked T51, the comparison used the existing mask 7 V1 decision. All 19 planned requests agreed. The first six indexed attempts through the refusal had identical menus, payments and immediate effects. Plans start at one. Offsets and menu indices start at zero.

| Plan and offset | Projected ID | Observed unit | Immediate evidence |
|---|---:|---|---|
| 1, 2 | 1048576 | Builder 27 at (4,8) | Fertility Rites spent 12.5 faith, leaving 33.5. The grant triggered `unexpected_creation` and cancelled the rest of plan 1. |
| 2, 0 | 1048576 | Settler 28 at (5,8) | City 5 bought a Settler. Gold fell from 260 to 100 and population from three to two. Only this plan bound the handle. |

In [plan 1](requests.csv) the cancelled route used projected Settler 1048577. [Plan 2](births.csv) used a fresh projection. After dedication the simulator refused a bilateral peace offer at offset 2. War continued without a pending deal. Both arms masked the refused offer. The control submitted a fallback EndTurn. The treatment could recheck only the next two requests against current offers.

1. The 42-entry menu exposed Scout production at index 17. City 5 queued the Scout.
2. The refreshed 34-entry menu offered **both** Builder 27 at index 9 and Settler 28 at index 11 a step to (4,9). The executor matched the paid Settler to the route and moved it there. Its movement fell from two to zero. The Builder remained at (4,8). Its later requested move to (5,8) stayed cancelled.

The control made seven indexed attempts and cancelled 13 requests. The treatment made nine and cancelled 11. Both paid once, recorded one refusal, ended with one synthetic EndTurn and rolled back both plans. Neither committed planner memory. The additional Scout queue and paid move used the same two planning calls as the control.

## What to carry forward

Use an actor's observed birth, its plan and the current offer to verify a move. Record physical arrival separately from agreement with the public forecast. The [engineering gate](../../../tools/ttm/src/lab/executor/continuation.rs) is limited to the three registered observations. Ordinary execution still cancels after refusal. This comparison measured neither future settlement nor wins, and it does not justify relaxing the veto or opening Screen1.

## Reproduction

The protocol was fixed at `b4ff692` on `c6d2908` with CIVVIS `0e087d42`. The locally signed engineering suite ran once at `a0d2a4e`. It passed 3,258 Python and 67 Rust tests across 54 targets. All 188 starts reconciled in order, 159 on 100123 and 29 on 100139. The additional comparison forked an existing decision. The [scripted purchases](../deployment-268b9ce/README.md), [teacher choices](../choice-deb5545/README.md), [earned purchases](../earned-c1a143c/README.md), [public offers](../accord-7cca004/README.md) and [prior continuations](../continuation-8f8ee12/README.md) reproduced byte for byte. All 22 short matched pairs still agreed with their six independent native controls.

The offline suite passed 3,831 tests on the signed revision. Review found that a later player mismatch could be reported despite a known earlier unit discrepancy. The [reader](../../../scripts/av2/step_audit.py) at `f13f296` rejects those contradictions. It passed 3,837 overlapping offline tests. No Rust changes or additional starts were needed. The [independent recount](recount.py) agreed on all five assignments. Its ten synthetic tests passed. The [consistency checks](check.py) rejected 27 altered copies and preserved a control with no move. Two separate reviewers also reconciled the closed observations against the earlier decisions without using the project readers.

The [four case records](receipts.txt.gz) retain two empty cases, four earlier checks and one new trial. Their uncompressed SHA-256 is `81a6d18eab44ebd16ee097be9a6be148cef552e5f973e3dd5483b7eba6272aa1`. The [report](report.json) separates the public measurements from the signed run and test totals. The earlier records cannot independently reproduce fields they did not store, including the rival roster. Those observations depend on the authenticated Rust recording.

Run these checks from the repository root without starting games.

```sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/step-c6d2908
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python -B -m unittest discover -s "$folder" -p 'test_*.py'
python -B "$folder/verify.py"
python -B "$folder/check.py"
```

With the local evidence installed, `python -B "$folder/verify.py" "$AV2_ARTIFACTS"` additionally verifies the 80 files under `1fcf40b31b0c8c79d2db6b161c7a45681c589d7b3306aaf14e30a8ea8922433a`, the signed task list, source patches, ledger, ordered starts and historical controls.
