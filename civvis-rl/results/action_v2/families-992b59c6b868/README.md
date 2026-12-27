# Action kinds in the frozen BasicAI comparison

**The legacy menu credited 731 melee attacks in 77 games. The unrestricted teacher made 650 in 49 games.** The legacy menu still missed 687 of its own 1,418 attack requests and won only one game. The unrestricted teacher won 18. These are the same 50 development maps and two seats, with 250 turns and a fog-aware teacher. Once play diverges, the two teachers face different boards. A larger number of successful attacks says little about whether they captured the right capital.

The [88-row table](coverage.csv) joins the [Task 25 unrestricted replay](../controls-34e139886c4f/README.md) (U) and [historical learner menu](../../ttm_basic_t250.jsonl) (M) by action tag. All 100 native summaries matched exactly across the sources, including U. The registered study and the [Task 24 reproduction](../reproduce-2e0f66d00ae4/README.md) remain unchanged.

| V1 route | Tags in source | Tags requested in U | U requests | M requests | M credited |
|---|---:|---:|---:|---:|---:|
| Listed | 17 | 16 | 730,722 | 533,641 | 344,116 |
| Absent | 67 | 36 | 65,141 | 576,473 | 0 |
| Automatic government or policy choice only | 2 | 2 | 32,589 | 204,327 | 0 |
| Movement expansion only | 1 | 1 | 2,462 | 8,644 | 3,267 |
| Conditional capture fallback only | 1 | 0 | 0 | 0 | 0 |
| **Total** | **88** | **55** | **830,914** | **1,323,085** | **347,383** |

U counts successful logged teacher orders before any fallback. M counts orders in the teacher proposal, including requests left after automatic turn advancement. Credit follows [the original matcher](../../../tools/ttm/src/play.rs) including step expansion to a destination. Automatic actions can change the game without receiving direct request credit. A case count measures games with at least one occurrence. Cases overlap across tags. Neither requests nor seats are independent statistical samples.

## Questions for the causal checkpoint

- The pinned simulator dispatches 88 tags. Stock enumeration has constructors for 84. The reference supplements add `MoveTo` and more locations for `Produce`. Neither path constructs `Swap`, `DisbandUnit` or explicit-target `Upgrade`. None of the three appeared in either request stream. The distinct `UpgradeUnit` appeared 3,130 times in U. Keep the two upgrade actions separate. Absence here cannot establish irrelevance elsewhere.
- M requested 42,619 unit purchases and 80,244 building purchases. U requested 3,067 and 2,995 respectively. U also requested one district purchase. Test the original two-kind restriction separately from the full purchase group. Removing the simulator's entire purchases mask can also remove production and plot buying while leaving some purchases via another mask.
- For each attack, trace actor birth or transfer, ownership, target and available movement on the actual board. The table cannot identify why an attack failed. Preserve the 687 missed requests as a separate denominator when testing the earlier ownership hypothesis.

This is descriptive preparation for Tasks 27 and 29. The group column indexes [the planned interventions](../../../plans/action-interface-v2.md). Diplomacy and residual assignments remain provisional. No new study, feature selection or confirmation decision follows from these counts.

## Provenance and replay

The source inventory uses integration `d9e6289cde2b73492fd51ce5d24237a31ff65f3d` and CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f`. Its 54 checks cover source structure and mapping consistency. Constructor presence does not guarantee availability in a particular state. The [local evidence directory](../../../../artifacts/action_v2/992b59c6b8685bee2131d30b615319ffbdd6731c765a51a8cdf34c496cea95a2/) preserves the original mapping, 40 untested contrasts, QA, join and five regression tests. Its original checker references the research checkout. The portable join reads all 51 source blobs by commit and verifies both data digests without needing that checkout.

Run from `civvis-rl/` with both local evidence directories available. This reads existing data only.

```bash
id=992b59c6b8685bee2131d30b615319ffbdd6731c765a51a8cdf34c496cea95a2
d=../artifacts/action_v2/$id
(cd "$d" && printf '%s  SHA256SUMS\n' "$id" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS)
python -B "$d/test_join.py"
python -B "$d/join.py" | cmp - results/action_v2/families-992b59c6b868/coverage.csv
```

The CSV SHA-256 is `094ced069ac55f0a78e7989746780184c30a7ca849a37534e102823fbb0d2ebb`.
