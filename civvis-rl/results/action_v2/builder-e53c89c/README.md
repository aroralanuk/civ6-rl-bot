# Task 29 · A single missing Builder offer

**Four recorded controls, four unrun settings.** At turn 58 on 100123, seat 0, blocked branch, the teacher wanted to buy a Builder. All four [archived controls](../purchase-88fdd96/README.md) already offered that purchase. Two settings permitted the executor to attempt it. Each paid 108 gold, leaving 173, and observed Builder 33. The other two settings ended without a purchase.

The [offline audit](builder_controls.py) verifies the original ten requests and the five submitted orders up to and including Scout production. It checks the refusal, the unchanged war and pending deals, and both menu transitions. All four settings use mask 3, which adds dedication and a bilateral peace proposal to the expanded purchase menu.

| Decision | Exposed actions | Builder index | Change |
|---|---:|---:|---|
| Peace proposal | 34 | 28 | Submitted at index 33, refused |
| Scout production | 33 | 28 | Only the refused proposal disappeared |
| Recorded purchase opportunity | 25 | 23 | Five production choices and three military purchases disappeared |
| Proposed omission | 24 | Absent | Remove just the formation-zero gold Builder for city 5 |

Indices start at zero. The earlier purchase index 28 is outside the refreshed menu. Removing index 23 preserves the order of every other entry, including EndTurn at zero and the Settler that follows the Builder. The [check results](controls.json) commit to the exact ordered lists. The last row is a list derived offline. There is no simulated outcome for it.

## Proposed comparison

| Permission after Scout | Extra plans | Recorded with the offer | Without the offer |
|---|---:|---|---|
| Stop | 0 | No submission | Unrun |
| Stop | 1 | No submission | Unrun |
| Recheck the purchase | 0 | Paid 108 gold | Unrun |
| Recheck the purchase | 1 | Paid 108 gold | Unrun |

Both one-call controls proposed the same masked peace request again and stopped. The [additional exception](../retry-da0c0c9/README.md) that lets one request follow this repeat must remain off for the comparison. Otherwise the experiment also changes the execution rule.

For a single-decision omission, keep the exact offer absent on every call at the refreshed decision until the next physical attempt. Rebuild normally thereafter. Preserve the original history, proposal, budget, attempt charge and refusal mask. Check all four present settings against these records before comparing treatments. Retain changed indices, automatic orders, failures, any later purchases and the complete fresh proposals. A legacy comparison needs its own matching prefix and menu. None is established here.

Report assignments, requests reached, available actions, submissions, immediate debits, new actors and extra planning calls separately. A purchase cannot be selected from an absent offer. Its local execution contrast is unreachable there. No unrun outcome earns a zero. A civilian birth does not test the military slot, newborn deployment, learning or wins. The [P0 requirements](../../../plans/action-interface-v2.md#71-cheap-tests-before-production) remain separate.

## Reproduce offline

From this directory with the project Python, run

```sh
python -B -m unittest test_builder_controls
python -B builder_controls.py | cmp - controls.json
```

These checks read the committed purchase receipts. They grant no permission to run the proposed comparisons, train or screen.
