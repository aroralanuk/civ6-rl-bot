# Tasks 27–29 · Production after founding on the capped menu

**All eight forecast decisions changed. The other 28 histories matched.**
An observed teacher with a spare plan put a Scout in the new city's
queue one turn sooner. The capped menu already offered that Scout. This
fix required one more planning call in each changed history and zero
additional submitted decisions over the three turns.

The [forecast](../founding-1ede8900778d/README.md) at `796856d`
specified which histories, decisions, cities and menus should trigger
the refresh. It left the item, next action and outcomes open. We tested
release `7a7a78aa28d94096c4f90b44f6289c310c14098a` against the
[previous release](../engineering-84c162740bbd/README.md). These are
repeated engineering examples on **three openings across two maps**.
Keep training readiness and strategic performance open.

## What changed in play

M is the capped legacy menu. V plans from the isolated player view.
R uses the native planner as a reference. L follows the legacy teacher.
The number after V below counts additional calls allowed per turn.
Decision indices start at zero.

| Map and seat | Decision | V settings affected | First successful Scout order |
|---|---:|---|---|
| 100123, seat 1 | 5 | 2 checkpoint, 2 fresh | Turn 2 → 1 |
| 100139, seat 0 | 6 | 1 checkpoint, 2 checkpoint, 2 fresh | Turn 3 → 2 |
| 100139, seat 1 | 4 | 1 checkpoint, 2 checkpoint, 2 fresh | Turn 2 → 1 |

Each changed history matched the earlier release through the last
choice before the listed decision, including its proposals and results. The city had been founded in
that plan, its queue was empty and four production choices were offered.
At the same state and menu, V declined its pending EndTurn, replanned
and chose Scout. The observed queue changed from empty to one Scout.
Env then ended the turn automatically. The unused end request consumed
no decision. Each changed game still took nine decisions.

| Across the complete panel | Before | After |
|---|---:|---:|
| Submitted decisions, all 36 histories | 337 | 337 |
| Additional plans, R and V combined | 30 | 38 |
| Additional plans with an exact order or arrival | 24 | 32 |
| V plans passing checkpoint verification | 0 of 63 | 2 of 71 |
| R and V matched through every choice and terminal state | 3 of 16 | 11 of 16 |

All eight changed histories now match their R counterparts at every
choice. Both verified V plans occurred on turn 2 of 100123, seat 1,
one under fresh planning and one with checkpoint retention. A successful
check in fresh mode does not imply cross-turn retention. These histories
cannot establish the value of retaining private movement memory.

All five remaining R/V differences started at the same state and offered
menu. R selected Scout and V ended the turn on its last permitted plan.
Four were zero-budget controls. In the fifth, 100123 seat 1, V had
already used its single extra plan. R made internal native refreshes.
The budgets therefore constrain different planners. For each changed
history the [verification record](verification.json) also gives the first
difference versus L and the zero-budget V control. Several diverge before
the trigger. Only the matched pre-fix comparison isolates this refresh.

**The 36 game summaries were unchanged.** All eight changed histories
had different final game, log and diagnostic view digests. Completing the unit,
learning the sequence and winning more games remain open questions.

## Attribution checks

A staged CIVVIS order reassigned Pingala and displaced Magnus without
spending another title. The previous effect checker reported no change.
It now compares governor assignments, route endpoints and city
investments. Equal-count route swaps and isolated investment changes
are synthetic comparison checks. In the frozen 100 fog-aware BasicAI
games at 250 turns, 54 had a reassignment request and all had a route
request. The menu covered none of the 455 reassignment requests or
58,597 route requests. These counts give no estimate of the effect on wins.

At `d01b7824a0bdaec4f1c1003ed0244bf6a05ebeab`, a failed reconstruction
retains a witness for that plan. A later request cannot borrow its
projected birth, partner, queue, strike target or economic effect.
The real board can still supply an observed actor. Six corruptions are
covered by the [reader tests](../../../tests/python/test_av2_causes.py).
Keep the 600-start M replay on hold pending economic eligibility and
combat-blocker review.

The two readers accepted the same preview of the 600-start campaign
at `d01b782` and rejected a substituted visibility proof and an altered
batch. The frozen inputs, pins and ledger remained unchanged. This
preview does not authorize the campaign. Later revisions must verify
their own prospective run manifest.

## Reproducibility

The release recorded 890 events. Each of the 36 native arms matched
an independently played CIVVIS path at reset, six AI batches and the
separate terminal state. The 18 scripted purchase continuations matched
the [earlier controls](../purchase-recovery-78428ba008d7/README.md)
byte for byte. The release guard still reports **HOLD** relative to the
original debug fixture. Of the [previous 26 differences](../replanning-97ee2412ef1b/README.md),
21 retained the same evidence and five changed as forecast. Three new
differences bring the count to 29. The comparison above preserves the
original guard, controls and thresholds.

| Activity | Engineering starts |
|---|---:|
| Executor tests | 22 |
| 36 independent native and menu pairs | 72 |
| Direct native controls | 4 |
| Attribution before the fix, after the fix and in release | 12 |
| Identical resume of all 36 pairs | 0 |
| **Reconciled total** | **110** |

The separate Task 29 check at `400f390` used synthetic records.
`scripts.av2.screen_pairs.verify_sweep` matches one fresh, serial
schedule against the raw constructor log and the two ordered streams
of pair uses and outcomes. It requires both starts of every pair,
including the exact RandomAI replicate and opponent salt. It rejects a
missing final start before reading either stream. It also rejects two
streams with the same incorrect replicate order. Caller checks for run
authorization, provenance, events and gameplay remain mandatory. No
screening or confirmation maps were played.

At `400f390`, all 1,626 Action V2 Python tests passed. A standalone
export without Git or Cargo passed 1,247 selected tests. The seven
attribution tests passed in the clean release. Rustfmt and strict
Clippy passed for the checked TTM targets.

From `civvis-rl/`, use the project Python environment. The first command
uses only committed fixtures. The compact M fixture contains all 36 new
histories and the eight changed prior histories. A separate digest from
the earlier release binds the 28 unchanged histories.

```bash
set -euo pipefail
export PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1
python -m pytest -q -p no:cacheprovider tests/python/test_av2_{menu_trials,turn_receipts,causes,screen_starts,screen_pairs}.py
```

To reconstruct the [report](verification.json) offline, use the local
542-file bundle below and the earlier `84c162740bbd…` archive.
Both retain the original constructor records, raw observations and
release metadata. These commands start no games.

```bash
set -euo pipefail
export PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1
export AV2_ARTIFACTS="${AV2_ARTIFACTS:-$PWD/../artifacts/action_v2}"
id=a2bcf9fa3d2b3d4102dfb4d1032c338fe2483393f3e777389e2c8ceede7c9b16
bundle="$AV2_ARTIFACTS/$id"
out=results/action_v2/founding-a2bcf9fa3d2b
(cd "$out" && shasum -a 256 -c SHA256SUMS)
(cd "$bundle" && printf '%s  SHA256SUMS\n' "$id" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
python "$bundle"/objectives.*/extract.py | cmp - <(gzip -dc tests/fixtures/av2_founding_m.jsonl.gz)
python "$bundle"/objectives.*/compare.py "$bundle/m-founding-01/attempt-01" | cmp - "$bundle/m-founding-01/founding.json"
python "$bundle"/objectives.*/audit.py | cmp - "$out/verification.json"
```
