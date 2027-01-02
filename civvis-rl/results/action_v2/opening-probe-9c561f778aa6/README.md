# Task 29 · Can the draft opening reach a real purchase?

**Three of four engineering openings reached both deployments.** On each
one, the script spent 60 gold on a Scout and moved that new Scout to an
initially visible hill. The fourth never offered a safe flat exit from the
center. The result demonstrates a prerequisite for the learning probe.
It gives no estimate of policy skill or support on new maps.

| Map and seat | Funded turn | Comparisons tried | Hill reached in both branches, row and column | Builder moves offered, blocked / open | Newly visible tiles, blocked / open |
|---|---:|---:|---|---:|---:|
| 100123, 0 | 13 | 7 | (4, 19) | 0 / 4 | 4 / 0 |
| 100123, 1 | 11 | 5 | (9, 8) | 2 / 6 | 3 / 0 |
| 100139, 0 | 13 | 7 | (7, 7) | 0 / 6 | 5 / 0 |
| 100139, 1 | None by T250 | 0 | No purchase | — | — |

The [design](design.md) fixed both seats on both engineering maps before
the first run. All four used BasicAI, Basic free cities, fog, the observed
F menu, K 512, a 64-order cap and a 250-turn horizon. F supplies a scalar
list of orders. Its features differ from the future seven-tensor policy
interface. The [prior item-identity problem](../purchase-labels-186b918e0f2c/README.md)
still needs a learner-side solution.

## What enabled the purchase

The [draft script](../../../scripts/av2/purchase_opening.py) founded the city
and trained a Builder. It staged the Builder two rings away on visible
flat land. At each candidate fork it tried two independent moves.

- **Blocked** moved the distant Builder. The garrison still occupied the
  center. The script needed to clear it before buying.
- **Open** moved the garrison. The first scripted choice after setup was
  the purchase. Both branches had spent one order at that point.

A comparison without an affordable match returned to the unchanged parent.
On the three qualifying comparisons the exact purchase was absent before
clearance and refused on isolated copies of both blocked states. The
[Rust evaluator](../../../tools/ttm/examples/av2_opening_probe.rs) checked
the quote against the actual debit, identified the unique new unit at the
center and required that unit to arrive on the hill. The observed script
also required an available flat alternative. Both branches passed on all
three keys, for six deployments per build. These are paired decisions on
two maps.

On 100139 seat 1, the Builder appeared on turn 6. Four adjacent vacancies
were hills. None was a safe flat. The script ended 245 turns with the
Builder still at the center. This is a setup failure and stays in the
denominator. We kept the original terrain condition.

## What could fool the learning test

Research remained available in all four views on each qualifying pair.
The sets of Research, Civic and production choices matched. **The Builder
still provides a shortcut.** All three blocked setups had fewer available
Builder moves, less remaining Builder movement and more newly visible
tiles than their open counterparts. This establishes covariation in the
recorded examples. No model was fitted or tested for exploiting it.

Before crediting a learner, keep the four views together. A policy should
clear the garrison in the common and blocked states and buy in the open
and cleared states. The Builder is unmoved in common and open, and moved
in blocked and cleared. A rule based solely on the Builder's position
or remaining movement must give the wrong answer in at least one state
of each pair. Measure all four predictions on the same frozen policy
alongside autonomous play. Report the cue audit and the unconditional
sequence score separately. The recorded intent checks are scripted
controls. They are never learner scores or training data.

## Verification

The [metrics](metrics.json) cover debug and release binaries built from
`8c0a5d296c294f7daedb4ecdb4adcbcd03457ca4` with CIVVIS
`0e087d42e7e21ccba2bf941a528bf305fc9da50f`. The script and draft
registration matched `ad4d9b01cd074fd2b193ccade0880bc292c084a0`.
Each build ran the same four starts. The eight reservations, constructor
markers and actual uses reconciled. A release preflight looked in the
debug directory and stopped before reserving a game. The corrected
preflight checked the release binary. All four complete public transcripts
were byte-identical between builds, covering 337 exchanges per build.
No timing claim follows.

The [compressed fixture](../../../tests/fixtures/av2_opening_probe.jsonl.gz)
includes the failed case. Run these offline checks from `civvis-rl/` to
recompute every draft choice and compare the reported outcomes. They use
no simulator or seed allocation.

```bash
set -euo pipefail
python -m pytest -q -p no:cacheprovider tests/python/test_av2_purchase_opening.py
here=results/action_v2/opening-probe-9c561f778aa6
(cd "$here" && shasum -a 256 -c SHA256SUMS)
```

The following additional check needs the local archive. It rechecks the
source, binaries, schedules, ledgers and both raw transcripts.

```bash
set -euo pipefail
id=9c561f778aa6c91e9d5feddf2761fc733be3e66d58827ee4094b5940a78d9079
bundle="${AV2_ARTIFACTS:-../artifacts/action_v2}/$id"
(cd "$bundle" && printf '%s  SHA256SUMS\n' "$id" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
PYTHONPATH=. python "$bundle/opening-probe.rinmNx0c/audit.py" | cmp - results/action_v2/opening-probe-9c561f778aa6/metrics.json
```

**HOLD.** These exploratory starts do not qualify the draft for learning,
make its opening representative, or unlock any reserved role. Task 35A
still needs the frozen proposal, public encoding, disjoint support check,
hidden-state controls and independent scoring before Task 35B.
