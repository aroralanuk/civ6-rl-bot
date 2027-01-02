# Does a purchase survive Scout production after a refused peace offer?

**Task 29 · engineering only · HOLD**

Freeze this comparison on `88fdd96a1bbb18ae8f8f2a6b3292a0830a1b8631` with CIVVIS `0e087d42` before observing any new trial. Use only the same 188 engineering starts in the locally signed Tasks 20–26 and 29 regression. Fork existing pending decisions. Do not add a reset, alter any campaign, change the standard executor or relax checkpoint checks. Reproduce all six earlier receipt streams byte for byte, including the [movement check](../step-c6d2908/README.md).

## Assignment

The [previous audit](../continuation-8f8ee12/refusals.csv) found 19 assignments with an indexed peace refusal. In twelve, the next two requests in that plan were Scout production and a purchase. In the other seven, a Settler had already been bought. Exclude those seven from this comparison. The twelve assignments are three decisions on the same map and seat, each repeated under two offer masks and two planning budgets. They overlap and give no population estimate.

| 100123, seat 0 | Gold at start | Plan 1 offset 4 | Plan 1 offset 5 | Pre-production indices |
|---|---:|---|---|---|
| Blocked T57 | 276.5 | City 5 Scout | Buy plot (18,4) for 25 gold | 15, 33 |
| Blocked T58 | 281 | City 5 Scout | Buy a Builder for gold, formation 0 | 8, 28 |
| Open T57 | 276.5 | City 5 Scout | Buy plot (18,4) for 25 gold | 15, 33 |

Within each decision, use masks 3 then 7, V0 then V1 within mask. Both masks include purchases, dedication and bilateral peace proposals. Mask 7 also includes pantheons. V0 has one plan. V1 allows one further plan. The [Accord control](../accord-7cca004/README.md) fixes the public view, entire first proposal including cancelled orders, actual attempts, menus and effects through the refusal at offset 3. Use the passive path for later observations. Never feed a treatment into another decision.

## Three arms

1. **Stop** reproduces ordinary cancellation after the charged refusal.
2. **Scout** allows only the next Scout request in the interrupted plan.
3. **Full** also allows the next exact purchase in that plan, only after verified Scout production and a fresh check of the current public menu.

Require the same refused zero-transfer peace proposal to seat 1, unchanged observation, continued war, no new pending deal and a masked retry. Never apply the rejected order to the projection. Require exact matching on each permitted index, an owned city, a change to the requested queue front and a pending choice. No substitution, privileged state, lifted cap or added planning call. Stop the exception at any failure and after at most the permitted requests. Keep normal V1 behavior after the interruption and roll back the interrupted plan. Preserve masked offers, missing decisions, refusals, sightings, later plans, automatic orders and fallbacks.

Compare Stop with Scout at the refusal and Scout with Full on the same post-production observation and menu, before either arm acts there. Record absent post-production menus separately. Recompute plot price, verify the gold debit and both ownership records. For a Builder verify the quote, debit, unique owned birth and actual ID. Record later purchases and movement separately. Reconcile every request, including later proposals and cancellations, and verify whether the same actions and effects recur across masks and budgets. Count assignments and distinct decisions separately.

## Forecast

Predict all twelve Scout arms and all twelve Full arms queue the Scout. Predict that each refreshed menu in these arms still contains the originally proposed purchase. Predict eight exact plot acquisitions at 25 gold each and four unique Builder births at 108 gold each in Full on plan 1. Predict no paid purchase on a later plan in any arm, and no purchases in Stop or Scout. Each missing action, wrong charge, absent acquisition or extra payment falsifies the corresponding forecast. Report disagreements and keep HOLD. These local effects cannot establish successful diplomacy, later work by a Builder, strategic benefit or learning.
