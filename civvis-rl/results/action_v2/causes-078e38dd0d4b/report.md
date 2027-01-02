# Task 27 · Basic 250 development audit

Run `078e38dd0d4b7e6f75cf9895aefc80d150e035016bff340d072428ddcb152092` · **no unexplained reference break** for reference attribution. All 600 development starts reconcile. Independent reference clearance, task acceptance and confirmation remain on HOLD.

On fog, 677 of 687 missed melee orders met Task 24's missing-unit rule. This matches the historical 677 of 687. The numerator excludes ended turns, past-K orders and refusals. Of 0 attacks after advancement, 0 lacked an owned actor at the cutoff. A matching number can still identify a different birth. 0 of 100 fog cases differ from Task 24 in attack counts or terminal game and log hashes. The matrix lists these separately from reference breaks.

All 200 native and M summaries and Task 16 coverage records matched the frozen pairs. Legacy coverage includes expansion arrivals measured after advance. Exact effects exclude substitutions, partial movement and no-ops.

| Mode | Cases | Turns | Requests | Legacy covered | Exact applied | Effects | Expansion steps | Pre-advance arrivals | Advanced tails | Decisions | Refusals |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| full | 100 | 23696 | 1034961 | 344773 | 341622 | 8590 | 3601 | 3151 | 336 | 345224 | 0 |
| fog | 100 | 23161 | 1323085 | 347383 | 344116 | 9244 | 3637 | 3267 | 697 | 347818 | 65 |

## First breaks

The first request difference includes changed or skipped orders. A consequential difference needs a surviving change at an aligned boundary or a changed termination. Private AI attempts remain unknown. Prior drift and post-treatment misses are separate flags. Producer links identify dependencies. Only a matched one-change replay tests a terminal effect.

| Mode | Primary | Requests | First in game | First in turn | Consequential in game |
|---|---|---:|---:|---:|---:|
| full | advanced | 336 | 20 | 100 | 0 |
| full | missing | 48212 | 0 | 0 | 0 |
| full | id_collision | 26 | 0 | 0 | 0 |
| full | missing_target | 1687 | 0 | 0 | 0 |
| full | wrong_target | 1 | 0 | 0 | 0 |
| full | mandatory | 4 | 0 | 0 | 0 |
| full | view_unavailable | 183451 | 0 | 0 | 0 |
| full | unlisted | 35061 | 80 | 83 | 0 |
| full | family | 424338 | 0 | 23233 | 100 |
| full | same_front | 22 | 0 | 0 | 0 |
| full | repeat_city | 202 | 0 | 0 | 0 |
| full | ambiguous | 2 | 0 | 0 | 0 |
| full | partial | 333029 | 0 | 0 | 0 |
| full | exact | 8590 | 0 | 0 | 0 |
| fog | advanced | 697 | 35 | 144 | 0 |
| fog | missing | 99455 | 0 | 0 | 0 |
| fog | wrong_owner | 17 | 0 | 0 | 0 |
| fog | id_collision | 35 | 0 | 0 | 0 |
| fog | missing_target | 1376 | 0 | 0 | 0 |
| fog | wrong_target | 1 | 0 | 0 | 0 |
| fog | view_unavailable | 276134 | 0 | 0 | 0 |
| fog | authority_unavailable | 65 | 0 | 0 | 0 |
| fog | unlisted | 75869 | 65 | 68 | 0 |
| fog | family | 522964 | 0 | 22662 | 100 |
| fog | same_front | 70 | 0 | 0 | 0 |
| fog | repeat_city | 2169 | 0 | 0 | 0 |
| fog | overflow | 129 | 0 | 54 | 0 |
| fog | ambiguous | 1 | 0 | 0 | 0 |
| fog | partial | 334859 | 0 | 0 | 0 |
| fog | exact | 9244 | 0 | 0 | 0 |

## Matched interventions

At most one eligible request is changed per case. A movement endpoint bundles admission and enumeration. Unknown means no eligible switch. Each cell shows **changed / unchanged / unavailable** across all cases in that row. Missing, opaque or unaligned boundaries cannot establish a match. The successful order may follow a refused or skipped intervention.

| Mode | Gate | Cases | First success | First success board | Next turn | Next turn board | Terminal log | Terminal board | Terminal summary |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| full | family | 20 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 20 / 0 / 0 | 3 / 17 / 0 |
| full | move_to_endpoint | 80 | 80 / 0 / 0 | 0 / 80 / 0 | 80 / 0 / 0 | 0 / 80 / 0 | 80 / 0 / 0 | 0 / 80 / 0 | 0 / 80 / 0 |
| fog | family | 35 | 35 / 0 / 0 | 35 / 0 / 0 | 35 / 0 / 0 | 35 / 0 / 0 | 35 / 0 / 0 | 35 / 0 / 0 | 5 / 30 / 0 |
| fog | move_to_endpoint | 65 | 65 / 0 / 0 | 0 / 65 / 0 | 65 / 0 / 0 | 0 / 65 / 0 | 65 / 0 / 0 | 0 / 65 / 0 | 0 / 65 / 0 |

## Attack dependencies

The producer records the birth of the requested actor along the projected plan. Unresolved births are explicit. A later loss can supersede the birth as the nearest cause.

| Mode | Producer | Requests | Missed |
|---|---|---:|---:|
| full | buy | 268 | 268 |
| full | initial | 82 | 2 |
| full | move | 71 | 8 |
| full | opponent_batch | 277 | 6 |
| fog | buy | 674 | 674 |
| fog | initial | 74 | 0 |
| fog | move | 62 | 6 |
| fog | opponent_batch | 608 | 7 |

## Production gates

Item and site membership use the same city and typed item, including formation tier. Gates overlap. Effects here come from an isolated application on the real prefix.

| Gate | Full | Fog |
|---|---:|---:|
| advanced | 0 | 3 |
| bank_changed | 1655 | 6860 |
| changes.0 | 27539 | 29072 |
| changes.1 | 208 | 2560 |
| commitments_changed | 309 | 510 |
| family.building | 4434 | 6219 |
| family.district | 12449 | 11659 |
| family.project | 2676 | 3154 |
| family.repair | 1077 | 1010 |
| family.unit | 4616 | 6178 |
| family.wonder | 2495 | 3412 |
| foundation_changed | 12366 | 11504 |
| overflow | 0 | 1 |
| primary.exact | 103 | 163 |
| primary.missing | 0 | 146 |
| primary.overflow | 0 | 1 |
| primary.partial | 13721 | 15909 |
| primary.repeat_city | 202 | 2169 |
| primary.same_front | 22 | 70 |
| primary.unlisted | 10799 | 9854 |
| primary.view_unavailable | 2900 | 3320 |
| queue_changed | 24825 | 28096 |
| real.exact | 14447 | 18443 |
| real.item_absent | 2828 | 3383 |
| real.site_absent | 10472 | 9806 |
| real_apply | 24847 | 28166 |
| real_can | 24847 | 28166 |
| repeat_city | 208 | 2560 |
| same_front | 22 | 70 |
| site_changed | 12366 | 11504 |
| view.exact | 14049 | 18321 |
| view.item_absent | 2828 | 3383 |
| view.site_absent | 10870 | 9928 |
| view_apply | 24847 | 28166 |
| view_can | 24847 | 28166 |

## Reference residuals

0 case and variant joins require investigation. The matrix lists every blocking key. An observed omission explains the first break only. Subsequent differences in winners or trajectories require separate interventions.
Task 25’s two all-seat reconstruction failures remain diagnosed separately. The runs here used actual BasicAI batches.

| Variant | Mode | First mechanism | Cases |
|---|---|---|---:|
| E+-exact | fog | executable_unlisted | 100 |
| E+-exact | full | deferred_visibility | 25 |
| E+-exact | full | deferred_visibility_and_gameplay | 1 |
| E+-exact | full | executable_unlisted | 74 |
| E+-expanded | fog | executable_unlisted | 100 |
| E+-expanded | full | deferred_visibility | 25 |
| E+-expanded | full | deferred_visibility_and_gameplay | 1 |
| E+-expanded | full | executable_unlisted | 74 |
| E-exact | fog | executable_unlisted | 100 |
| E-exact | full | executable_unlisted | 100 |
| E-expanded | fog | executable_unlisted | 100 |
| E-expanded | full | executable_unlisted | 100 |
| E0 | fog | script_identity | 100 |
| E0 | full | script_identity | 100 |
| F+-exact | fog | executable_unlisted | 100 |
| F+-exact | full | deferred_visibility | 5 |
| F+-exact | full | executable_unlisted | 9 |
| F+-exact | full | view_unavailable | 86 |
| F+-expanded | fog | executable_unlisted | 100 |
| F+-expanded | full | deferred_visibility | 5 |
| F+-expanded | full | executable_unlisted | 9 |
| F+-expanded | full | view_unavailable | 86 |
| F-exact | fog | executable_unlisted | 100 |
| F-exact | full | executable_unlisted | 100 |
| F-expanded | fog | executable_unlisted | 100 |
| F-expanded | full | executable_unlisted | 100 |

## Reading the evidence

Each chains.jsonl record carries a full key, run digests, the first reference event locations, request steps, observed choices, producer links and one comparison or an explicit unknown. AI log offsets count successful entries from zero within a batch. Both states bracket the entire batch. Serialized view digests alone cannot verify learner input equality. Use the embedded offline command for the corresponding witnesses. A fresh simulation requires a new campaign reservation. Counts are descriptive, with both seats clustered on 50 development maps. No labels are learner inputs.
