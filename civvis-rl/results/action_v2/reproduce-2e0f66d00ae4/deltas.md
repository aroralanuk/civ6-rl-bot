# Task 24 · C BasicAI 250

**Diagnostic PASS. Confirmation HOLD.** Both seats on dev 10000–10049. All eleven conditions use the fog-aware teacher. The independent legacy CLI also runs omniscient.

BASE `f5f79281e73f58de9de0bd2375b855b87bd73bd2` · simulator `0e087d42e7e21ccba2bf941a528bf305fc9da50f` · driver `4cb71109097d33f84b813d9187a104832872a157`.

## Exact comparisons

The legacy recording at `dac37d07701601445a3973df41c94cad6af4458b` used executable `529c497d6fd247f3`. The new BASE executable identifies itself as `02a361e1d41403a2`. Only the source and executable identities are expected to differ. Each summary includes winner, turn, verdict and both players’ score, cities and power in teacher-first order. Coverage includes all requested tails, refusal payloads and fallback counts.

| Compared rows | Summary matches | Coverage matches |
|---|---:|---:|
| Historical vs BASE, fog N | 100/100 | — |
| Historical vs BASE, fog M | 100/100 | 100/100 |
| Historical vs BASE, omniscient N | 100/100 | — |
| Historical vs BASE, omniscient M | 100/100 | 100/100 |
| BASE vs standalone M | 100/100 | 100/100 |
| BASE N vs unrestricted log U, including zero skips and refusals | 100/100 | — |

## Paired fog outcomes

| Condition | Wins | Military wins | Military losses | No winner | Δ wins vs N (pp) |
|---|---:|---:|---:|---:|---:|
| native | 18 | 14 | 0 | 82 | +0 |
| control | 18 | 14 | 0 | 82 | +0 |
| without_purchases | 7 | 6 | 0 | 93 | -11 |
| menu_production | 10 | 10 | 1 | 89 | -8 |
| sites_only | 10 | 10 | 2 | 88 | -8 |
| queue_only | 15 | 11 | 0 | 85 | -3 |
| substitute | 13 | 12 | 0 | 87 | -5 |
| trace | 1 | 1 | 24 | 76 | -17 |
| units+buildings+trace | 3 | 3 | 25 | 74 | -15 |
| units+buildings+policy+noauto+trace | 2 | 2 | 26 | 72 | -16 |
| units+buildings+policy+noauto+routes+govs+land+formation+trace | 1 | 1 | 0 | 99 | -17 |

| Full-log condition | Orders | Skips | Refusals | Substitution attempts |
|---|---:|---:|---:|---:|
| control | 830914 | 0 | 0 | 0 |
| without_purchases | 1094955 | 182173 | 79836 | 0 |
| menu_production | 832227 | 40954 | 2906 | 0 |
| sites_only | 824502 | 40683 | 2830 | 0 |
| queue_only | 839814 | 104 | 0 | 0 |
| substitute | 842430 | 92 | 49 | 743 |

## Archive and tracing

The exploratory ZIP targeted 503c2733a2a1504a6b59f2f9200f5f05d9842d25. Its checksum and all 16 unpacked members matched.
The derived CSV, counts including map bootstrap intervals, and nine trace lines are checked against frozen byte digests. Any differences are listed below.

Map 10028, seat 1, turn 137 produced 9 trace entries. Trace on/off and archived text matched in 1/1 checks. The check includes the decision menus, choices, final gameplay and log hashes, outcomes and coverage. The projected purchases come from a cloned log replay. No diagnostic probe guided a decision.

- `T137: buy pikeman in 16 with faith, shadow government Some("theocracy"), real Some("oligarchy"), legal on real board Err("faith cannot purchase that unit"), menu includes order false`
- `T137: buy missionary in 5 with faith, shadow government Some("theocracy"), real Some("oligarchy"), legal on real board Err("city has no majority religion"), menu includes order false`
- `T137 bought missionary id 129 city 5, then Move { unit: 129, to: (3, 8) } absent in menu`
- `T137 bought missionary id 129 city 5, then Move { unit: 129, to: (2, 8) } absent in menu`
- `T137 bought pikeman id 128 city 16, then Attack { unit: 128, target: (5, 9) } absent in menu`
- `T137: buy pikeman in 41 with faith, shadow government Some("theocracy"), real Some("oligarchy"), legal on real board Err("faith cannot purchase that unit"), menu includes order false`
- `T137: buy missionary in 5 with faith, shadow government Some("theocracy"), real Some("oligarchy"), legal on real board Err("city has no majority religion"), menu includes order false`
- `T137 bought missionary id 131 city 5, then Move { unit: 131, to: (3, 8) } absent in menu`
- `T137 bought pikeman id 130 city 41, then Attack { unit: 130, target: (1, 7) } absent in menu`

These paired dev results test final summaries. They cannot establish trajectory equality, assign causality to the government difference or certify an unseen-map win rate. The sites-only arm checks all item membership. Refused follow-up orders remain in the denominator.

## Runtime

Pilot forecast for remaining games was 825.3 s at 4 workers. The sweep used 3476.0 CPU s in 918.6 wall s. Timings are for this diagnostic allocation only.

## Deviations

No unexplained differences. The expected build and revision changes are recorded above.
