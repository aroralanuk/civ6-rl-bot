# Tasks 27–29 · What changed when the teacher could replan

**A recovered order can help one opening and hurt another.** We compared
six treatments on the same three-turn engineering map, 100123, playing
both seats against BasicAI. These are matched diagnostic examples.
They give no estimate of win rate, learning or throughput.

In both seats the first three decisions matched the corresponding
zero-replan control. At decision four on turn one, both zero-budget
planners fell back to ending the turn. The two planners with a budget of
two extra plans per turn made the following choices.

| Teacher seat | New choice | Result at turn three | Zero-budget outcome |
|---|---|---|---|
| 0 | Move Warrior 2 to (15, 5) | Military power 14 | Military power 20 |
| 1 | Found with Settler 3 | City founded on turn 1, score 10 | City founded on turn 3, score 7 |

On seat 0 the two replanners made identical selections for all 13
decisions. Both differed from the legacy matcher on the fourth choice.
The legacy matcher moved the warrior to (16, 6). On seat 1 the
replanners first differed on decision six. The observed planner ended
the turn and the native planner started Scout production. Their final
scores matched despite different game hashes. After a difference, later
choices are unmatched unless the entire prior prefix agrees.

## What the counters mean

M uses the frozen learner menu. F uses the diagnostic menu enumerated
from the player view. L follows the legacy matching rules. R uses the
native planner and V plans from observed state. R and V both receive
the same F menu. The table sums both seats. A recovery is an additional
plan with an exact request or a completed movement. A rejected fork
can still have produced a useful action.

| Menu and planner | Extra plans allowed per turn | Covered / requested | Decisions | Recovered / extra plans | Forks kept / discarded |
|---|---:|---:|---:|---:|---:|
| M, L | 0 | 19 / 22 | 19 | 0 / 0 | 6 / 0 |
| F, L | 0 | 22 / 22 | 22 | 0 / 0 | 6 / 0 |
| F, V | 0 | 12 / 23 | 19 | 0 / 0 | 1 / 5 |
| F, V | 2 | 17 / 33 | 23 | 3 / 4 | 3 / 7 |
| F, R | 0 | 14 / 25 | 20 | 0 / 0 | 0 / 6 |
| F, R | 2 | 19 / 35 | 23 | 3 / 4 | 0 / 10 |

M missed three explicit EndTurn orders. M and F with L reached the same
final gameplay hashes as native in both seats. All 19 M selections
passed the encoding check. All F selections were unencoded. The
[matched report](analysis.json) contains the ordered proposals, first
choice splits, terminal states, costs and hashes. No learner sample
was emitted.

The [earlier M study](../replanning-97ee2412ef1b/README.md) rejected all
126 R/V forks. The F trials demonstrate that the V verifier can retain
checkpoints. A separate staged V test committed a four-order proposal and
rolled back the same proposal when the immediate EndTurn feedback lost
one extra gold. A five-order R test reproduced gameplay, log and fog
memory but differed on AI notes. Excluding notes on scratch copies
restored agreement. An additional one-gold debit still failed comparison.
The live R verifier remains strict. The test does not identify the cause of
every R rollback or prove private movement-memory equivalence.

## Purchase and attribution checks

The [replay fixture](../../../tools/ttm/tests/av2_replay.rs) compared
Builder and Warrior production with the guard staying or moving away.
All four branches used two successful setup orders with identical starting
funding. Only the Builder queue and a vacated center produced a quote
and a successful purchase. The other three refused without changing the
fingerprint. The [deployment check](../replay-55351eb399f9/README.md)
again spent 80 staged gold and moved the newly created Warrior to (17, 4).
Research filled the control order and exposes a cue. These are scripted
simulator checks. They do not validate the proposed learning task.

The attribution fixture retained all nine earlier witnesses. A shared
debit now preserves an earlier resource discrepancy until the balances
converge. A shared Fortify does not consume an unrelated producer's
first invalidated consumer. The historical melee reader now checks each
miss category by its original precedence. Agreement with the historical
677 of 687 remains a question for the complete Task 27 development replay.

## Reference scope

Independent checks of the [Task 26 panel](../reference-6530ca21e623/README.md)
verified the 1,800 pairs, 900 fog control comparisons and 36 outcome
intervals. Scripted Env matched unrestricted replay on all 200 keys.
All 1,600 enumerated histories diverged. The [visibility intervention](../visibility-457ab36d6c73/README.md)
reproduced 62 early state differences across 26 distinct batches. All 26
changed remembered tiles. One batch also changed exploration. In the later
log splits, 56 executable orders were unlisted and six trades were
unavailable in the player view.

The local intervention applied both timing choices to the same native
pre-state. It also checked the immediate replay from the rolling prefix.
There is no paired deferred intervention from that rolling prefix. The
result identifies a mechanism sufficient to reproduce the first observed
differences. It leaves hidden bookkeeping, later choices and their
outcomes open. Version 1 projected hashes cannot certify model-input
parity. Timing overlaps and clock discontinuities exclude this reference
campaign from training-throughput comparisons.

## Evidence and reproduction

The [constructor audit](starts.json) covers all 120 starts in 14 records,
including failed tests and repeat checks, exclusively on engineering maps.
The release at `904041a` passed seven attribution, one replay and 16
executor tests across 27 starts. The first debug menu run used 12 starts.
The expanded debug run at `371be2f` used 24 starts and reproduced the
six earlier pairs after removing timing and run identifiers. The reader
at `a0d8f70` rejected 120 altered records. It reproduced the report both
with and without Python optimization.

The archive retains the failing shared-debit assertion and the initial
opening test that requested an unavailable building. Rome had its free
Monument, so the corrected test uses an offered civilian unit. It also
retains a single-test selection miscount, a truncated pair marker in the
first executor wrapper and the historical reader's newly added empty
melee partition. The original logs reconciled. The guard correction
required an empty partition and identical prior fields before continuing.

The last attribution check at `489384b` also rejects a changed board,
decision number or producer link in subsequent requests after an automatic
end. A lost projection stays unknown for the rest of the proposal. Six
contradictory inputs first passed, then failed as intended. A synthetic
test with two purchases had incorrectly placed its second plan after
EndTurn in the same turn. It now puts that plan on the next turn.

The complete Python suite passed 1,294 tests. A tracked export passed
981 focused tests with Git and Cargo off PATH. The Rust suite at
`a0d8f70` passed 52 additional checks without game starts. The parent
branch advanced during the clean clone run. The only changes by
`489384b` were the Python attribution reader and its tests. The full
Python checks, artifact comparisons, formatting and strict Clippy ran
again on that revision. CIVVIS remains
at `0e087d42e7e21ccba2bf941a528bf305fc9da50f`.

Run from `civvis-rl/` with the local evidence archives installed. These
commands read completed evidence only.

```bash
set -euo pipefail
d=results/action_v2/menu-trials-066767ff3836
p=../artifacts/action_v2/066767ff383635dbb6f7652c5f25f255e82370562cfa3b61da75f052b26ecb3f
eng=../artifacts/action_v2/84c162740bbd46356c6a85e6ce62a7f5dee8e417cc3ce43d8eafd5a9d3baba4d
(cd "$d" && shasum -a 256 -c SHA256SUMS)
for a in "$p" "$eng"; do
  (cd "$a" && printf '%s  SHA256SUMS\n' "${a##*/}" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
done
python -I -B "$p/reference-audit/portable.py" .. | cmp - "$p/reference-audit/audit.json"
PYTHONPATH=. python "$p/post-check.py" "$p" | cmp - "$d/starts.json"
python -O -m scripts.av2.menu_trials --root "$eng/release28-01/attempt-01" \
  --log "$p/matched-01/av2_menu_trials/stdout.log" | cmp - "$d/analysis.json"
PYTHONPATH=. python "$p/mutations.py" "$p" "$eng/release28-01/attempt-01" | cmp - "$p/mutations.log"
```

**HOLD.** Keep the screen, confirmation and training closed. Test the
economic and military trade-off on matched games after the attribution
and executor review gates clear. Keep the two-seat examples separate
from the statistical panel.
