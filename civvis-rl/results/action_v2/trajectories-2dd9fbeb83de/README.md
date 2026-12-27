# Task 26 · When did the player-view teacher fall behind?

**Development diagnosis · HOLD.** The fog-aware teacher already had
1.28 fewer cities per game by turn 25 when limited to exact player-view
offers. All 100 games in each arm reached that checkpoint. Expanding missing
movement requests into offered steps closed the mean city gap at turns 25
and 50. By turn 250 that arm still averaged 143.41 less military power than
native play.

## Fog-aware teacher versus BasicAI

Values are mean teacher cities and military power over the same 50 maps
and both seats. F uses the player-view enumerator. F expanded supplies the
movement fallback. F+ adds both reachable movement destinations and legal
district and wonder sites. F+ exact has no expansion fallback.

| Turn | Native cities | F exact | F expanded | F+ exact | Native power | F exact | F expanded | F+ exact |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 25 | 2.10 | 0.82 | 2.10 | 2.10 | 53.11 | 36.97 | 53.11 | 53.07 |
| 50 | 3.85 | 1.38 | 3.85 | 3.85 | 100.61 | 57.57 | 103.15 | 102.57 |
| 100 | 4.37 | 1.99 | 4.31 | 4.36 | 333.94 | 142.53 | 314.03 | 338.38 |
| 150 | 5.33 | 2.42 | 5.16 | 5.21 | 560.98 | 240.58 | 524.15 | 559.63 |
| 250 | 6.07 | 2.53 | 5.55 | 5.99 | 869.39 | 323.78 | 725.98 | 869.38 |

The corresponding win totals were 18, 4, 12 and 20. See the
[paired outcomes and intervals](../effects-091fce174b49/README.md).
The F+ comparison cannot isolate which added offers mattered. Separate
movement from placement on the same background before making that choice.

## Economic outcomes and exposure

Each row uses all 100 teacher games. Earlier endings carry their final
state forward. The last column counts games reaching turn 250, including
those ending on that turn. It is an exposure measure. Restricting the
means to those games would exclude many losses and some early wins.

| Teacher | Arm | Final population | Gold spent | Faith spent | Reached 250 |
|---|---|---:|---:|---:|---:|
| Fog | Native | 92.35 | 13,723.36 | 2,526.35 | 82 |
| Fog | F exact | 36.19 | 4,667.56 | 891.88 | 50 |
| Fog | F expanded | 75.83 | 10,767.88 | 2,392.99 | 88 |
| Fog | F+ exact | 91.70 | 13,701.34 | 2,519.75 | 80 |
| Omniscient | Native | 92.30 | 18,163.98 | 2,314.96 | 88 |
| Omniscient | F exact | 23.82 | 3,456.33 | 577.81 | 44 |
| Omniscient | F expanded | 73.69 | 11,408.19 | 1,619.88 | 94 |
| Omniscient | F+ exact | 89.87 | 15,433.55 | 2,249.41 | 89 |

Spending measures positive debits on successful unit, building, district
and tile purchases. It depends on game duration and available resources.
The snapshots store only combined thousandths. The separate terminal
counters reconcile to that total for each player in each arm. A unit of
gold and a unit of faith can have different strategic value.

## Reproduction

[Machine-readable results](trajectories.json) cover 1,800 pairs from the
[frozen reference study](../reference-6530ca21e623/README.md). Each of
18 cells includes five horizons with both players, the paired treatment
difference, the change in teacher lead and counts at risk. The comparator
field identifies the control. E0 uses unrestricted replay U. All other
arms use native N. The build, rules, pair stream and witness stream are
bound by SHA-256. These retrospective means establish no learner win rate
or statistical equivalence.

From `civvis-rl/` with the closed local evidence archive available, run

```sh
src=../artifacts/action_v2/6530ca21e623638bd36abc85be6cae883f3b6c2fb056d0829160b0c01ebdc5c1
out=results/action_v2/trajectories-2dd9fbeb83de
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python -m scripts.av2.reference_effects --root "$src" --trajectories | cmp - "$out/trajectories.json"
```
