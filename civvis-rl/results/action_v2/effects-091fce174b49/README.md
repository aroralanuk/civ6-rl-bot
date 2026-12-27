# Tasks 26 and 29 · What changed when movement offers changed?

**Development diagnosis · HOLD.** The fog-aware teacher won 4 of 100
games on the raw player-view menu. It won 12 with fallback movement and
20 with supplemental offers. With the supplements present, the fallback
had no requests in either teacher mode. Treat its zero additional effect as
a lack of exposure. Dropping it from a constrained learner menu still
requires a separate test.

## Paired evidence

Each change below starts from the menu on the left. Totals are wins out
of 100. Gains and losses count paired CIVVIS wins gained or lost on the
same map and seat. Differences and 95% intervals are in percentage points.
The [full results](effects.json) include all 12 single changes and seven
interactions for each mode, with whole-map differences, win transitions,
end-state matches and fallback counts.

| Teacher | Change | Wins | Gained / lost | CIVVIS difference | Military-capital difference |
|---|---|---:|---:|---:|---:|
| Fog | F exact → F expanded | 4 → 12 | 11 / 3 | +8 [1, 15] | +10 [4, 16] |
| Fog | F exact → F+ exact | 4 → 20 | 17 / 1 | +16 [9, 23] | +13 [6, 20] |
| Fog | F expanded → F+ expanded | 12 → 20 | 13 / 5 | +8 [0, 16] | +3 [−4, 10] |
| Fog | F+ exact → F+ expanded | 20 → 20 | 0 / 0 | 0 [0, 0] | 0 [0, 0] |
| Omniscient | F exact → F expanded | 0 → 5 | 5 / 0 | +5 [1, 10] | +4 [1, 8] |
| Omniscient | F exact → F+ exact | 0 → 11 | 11 / 0 | +11 [6, 17] | +10 [5, 16] |
| Omniscient | F expanded → F+ expanded | 5 → 11 | 6 / 0 | +6 [2, 11] | +6 [2, 11] |
| Omniscient | F+ exact → F+ expanded | 11 → 11 | 0 / 0 | 0 [0, 0] | 0 [0, 0] |

- **Movement.** Raw F expanded recorded 2,622 fog expansion requests,
  2,278 submitted steps and 1,894 arrivals. Omniscient counts were 3,289,
  2,615 and 2,049. The executor can attempt zero or multiple steps per
  request. Across both modes and both menu sources, all 400 supplemented
  exact versus expanded comparisons had matching summary, terminal
  gameplay digest and successful-log length and digest.
- **Interaction.** On F, the difference in expansion effects with versus
  without the supplements was −8 [−15, −1] for fog CIVVIS wins and
  −5 [−10, −1] for omniscient wins. Military-capital estimates were
  −10 [−16, −4] and −4 [−8, −1]. The effects overlap because the fallback
  is contingent on a missing destination.
- **Player view.** Moving from E+ exact to F+ exact retained all 20 fog
  wins but lost one military-capital win. Only 77 of 100 successful-log
  digests and lengths matched. With the omniscient teacher, the change
  retained nine wins, lost four and gained two, with zero matching logs.
  These are comparisons of two offer sources with the teacher mode fixed.
  They cannot establish observation equivalence or certify fog safety.

## Scope and next decision

E enumerates on the actual board. F enumerates on the player view. The
plus setting adds reachable MoveTo destinations **and** district and
wonder sites together. Expanded execution tries individual movement steps
when an exact destination is absent. The panel cannot isolate the benefit
of adding destinations from that of adding sites. It also cannot show
which controls will remain useful after applying a candidate limit.

The smallest next comparison separates these two additions on an approved
development screen, with identical execution and overflow rules. Cross
each with fallback on and off. Count offers that survive the actual slice,
fallback demand and successful arrivals before interpreting win changes.
Keep the existing draft screen unchanged until the causal checkpoint.
The [original findings](../reference-6530ca21e623/README.md) document
substantial overflow risk and the separate native comparison.

## Methods and reproduction

The [reader](../../../scripts/av2/reference_effects.py) checks the archived
pair and event hashes, audits all nine designs and verifies native summaries
and terminal fingerprints across the eight enumerators. E0 has a separate
unrestricted replay control. The assignment digest covers the rules and
case keys. Initial-state equality is not separately observed. Every contrast
uses both seats on all 50 BasicAI T250 maps within one teacher mode. The
paired reducer resamples whole maps 10,000 times with seed 0 and reports
pointwise intervals. The comparisons share data, were chosen after seeing
the original results and carry no independent acceptance decision.

From `civvis-rl/` with the archived panel installed, run

```bash
set -euo pipefail
src=../artifacts/action_v2/6530ca21e623638bd36abc85be6cae883f3b6c2fb056d0829160b0c01ebdc5c1
result=results/action_v2/effects-091fce174b49
(cd "$result" && shasum -a 256 -c SHA256SUMS)
python -m pytest -q -p no:cacheprovider tests/python/test_av2_{fast,reference,reference_effects}.py
python -O -m scripts.av2.reference_effects --root "$src" | cmp - "$result/effects.json"
```

This reads the archived projections without constructing games.
