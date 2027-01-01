# Buying the requested item after a refused peace proposal

**Task 29 · Engineering only · HOLD**

After the simulator refused a peace offer, the teacher could still queue a Scout and buy the exact item it had requested next. The executor had to look up that item again. In every case, **the original purchase index was outside the refreshed menu**.

The [protocol](protocol.md) covered three decisions on map 100123, seat 0. Each decision was repeated under two offer masks and two planning budgets. All twelve assignments shared the same earlier histories as the [Accord controls](../accord-7cca004/README.md). Each arm started independently. No treatment affected the starting state of a later decision.

## What changed

| Interrupted plan | Assignments | Scout queued | Purchase offered after Scout | Paid in that plan | Paid later |
|---|---:|---:|---:|---:|---:|
| Stop at the refusal | 12 | 0 | No such decision | 0 | 0 |
| Recheck Scout only | 12 | 12 | 12 | 0 | 0 |
| Recheck Scout and purchase | 12 | 12 | 12 | 12 | 0 |

All three arms had the same initial proposals and submitted the same orders through the refusal. They selected Mining, Code of Laws and a dedication before proposing peace. The refusal used an indexed attempt, left war in place and added no deal. The proposal stayed masked. The two arms that continued had identical observations and menus immediately after city 5 changed its empty production queue to Scout.

| Decision | Scout index | Menu size before → after Scout | Purchase index before → after | Immediate result in each full continuation |
|---|---:|---:|---:|---|
| Blocked T57 | 15 | 40 → 32 | 33 → 28 | Plot (18,4), gold 276.5 → 251.5 |
| Blocked T58 | 8 | 33 → 25 | 28 → 23 | Builder 33 at (16,5), gold 281 → 173 |
| Open T57 | 15 | 40 → 32 | 33 → 28 | Plot (18,4), gold 276.5 → 251.5 |

Indices start at zero. All [24 menu comparisons](menus.csv) lost the same eight entries. Five production choices preceded the purchase. Gold purchases of Scouts, Slingers and Warriors followed it. The surviving choices kept their relative order. Looking up the exact action on the new menu located it five places earlier in both arms.

The [immediate effects](histories.csv) confirm eight 25-gold plot purchases. The tile changed from unowned to city 5, and the city gained the tile. In four other forks the quoted 108 gold bought one new, unlinked Builder with two movement points. Each fork reused ID 33. Population stayed at five. The 632 gold total sums repeated forks of three decisions. No individual game spent that total.

## What the extra plan did

V0 allowed one plan. V1 allowed a second. Mask 3 included purchase, dedication and peace offers. Mask 7 also allowed pantheons. The [paired comparisons](comparisons.csv) found identical menus, submitted orders, refusals and observed effects in all 18 mask comparisons and all 18 budget comparisons. A blank first difference means the histories agreed on that measure.

All 18 additional V1 plans requested peace first. The executor prevented that repeat and cancelled the remaining 78 requests. The second call changed the [request ledger](requests.csv) and the plan credited with the fallback EndTurn. It never submitted a purchase or moved a unit.

A check after the run found that the **very next request was offered in all 18 cases**. At T58 the full continuation proposed moving projected Builder 1048576 to (16,4) and improving a farm. After the purchase the second plan named Builder 33 for those orders. The menu offered its move at index 8. Both sequences stayed cancelled. Before considering a broader rule, test whether skipping a previously refused optional request while planning can preserve the next valid order. The present fixture did not try that change.

The three arms made 60, 72 and 84 indexed attempts respectively. Each arm used 18 plans and rolled back all 18. Each turn ended through a synthetic EndTurn. All six [forecast checks](report.json) passed. The [opt-in fixture](../../../tools/ttm/src/lab/executor/continuation.rs) releases at most two requests in the interrupted plan. Normal cancellation and checkpoint checks remain unchanged.

## Which refusals might merit a recheck?

A [retrospective check](boundaries.py) on the 144 earlier Accord trials identified 19 opportunities in six of nine decisions. It used an indexed refusal of an ordinary zero-transfer peace offer, unchanged public observations on the same seat and turn, continuing war, the refreshed menu minus that proposal and a unique offer for the next planned production order at an owned city. It used no fixed map, date, action index or observation digest. Sixteen occurred on the first plan and three on the second. After production the proposals called for eight plots, four Builders and seven Settler routes. The twelve purchase cases were the ones tested here.

**A disappearing offer alone is insufficient.** All 19 had the same public view and refreshed menu as a counterpart that never offered peace. The other five submitted proposals created pending deals and also left the same menu as their counterparts. Explicit refusal feedback distinguishes these cases. The retrospective rule identifies where to inspect the next order. It cannot establish an empty queue, safe execution of later orders or general performance. The original [Settler checks](../step-c6d2908/README.md) remain separate.

This experiment measures immediate effects in selected engineering histories. It establishes no later Builder work, diplomatic agreement, strategic benefit or learned behavior. Tasks 27 and 28 remain open. Keep screening and promotion on hold.

## Reproduction

The protocol was frozen at `33e7cf0` on `88fdd96` with CIVVIS `0e087d42`. The locally signed Tasks 20–26 and 29 regression ran at `4b9fd48`. All 3,393 Python and 67 Rust tests passed across 56 targets. The 188 starts matched the schedule in order, 159 on 100123 and 29 on 100139. The new observations came from existing forks. The separate offline suite passed 3,966 tests with overlapping coverage.

The signed run reproduced six earlier streams byte for byte, covering [scripted deployment](../deployment-268b9ce/README.md), [teacher choices](../choice-deb5545/README.md), [earned balances](../earned-c1a143c/README.md), [offer changes](../accord-7cca004/README.md), [earlier continuations](../continuation-8f8ee12/README.md) and [movement checks](../step-c6d2908/README.md). All 22 short pairs matched the six independent native controls.

The [four new case records](receipts.txt.gz) contain twelve Scout and Full pairs on one opening and three empty cases. Their uncompressed SHA-256 is `46f898528d3526b50dd0c58960d92ab5a5ae38d5dbe9013680d6edde71fb7525`. Stop comes from the authenticated earlier trial. The [primary reader](../../../scripts/av2/purchase_recheck.py) and [independent recount](recount.py) agreed on all 36 histories. The two appendix suites passed 19 tests. Both readers rejected all 106 altered copies in the [consistency check](check.py) and credited zero payments when every arm used the cancellation control. Two separate reviewers checked the recorded menus, purchases and second plans directly against the closed log and Accord controls. Neither found a discrepancy.

Run from the repository root without starting a game.

```sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/purchase-88fdd96
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python -B -m unittest discover -s "$folder" -p 'test_*.py'
python -B "$folder/verify.py"
python -B "$folder/check.py"
```

With the local archive installed, `python -B "$folder/verify.py" "$AV2_ARTIFACTS"` additionally verifies the 84 files under `3069f2429a128ccac9dc4e6701ea30952a3b03824533bdc41ef36056765db798`, the signed task list, source patch, ledger, starts and earlier observations.
