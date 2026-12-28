# Tasks 26–29 · The cost of losing a movement destination

**On one opening, the teacher could move its Settler to exactly the right
tile and still lose the chance to found its city that turn.** The missing
destination caused the teacher to discard the rest of its plan. A test-only
translation recovered the rest of the plan with the original menu.

This is a first-turn engineering result on map 100123. It measures two
seats on the same board. It provides no estimate of strategic equivalence,
map support or learning.

## Paired decision

The [eight opening branches](../../../tools/ttm/tests/support/av2_endpoint.rs)
use copies of one stock Micro-Duel start before any staged purchases.
BasicAI acts first for seat 1. In every branch V plans from a sanitized
player view. The F menu keeps its complete ordered prefix. The treatment
appends only the reachable MoveTo orders from the F+ enumerator. No production
sites are added. V can have zero or two extra plans. A plan includes the
initial call. Orders count all submitted indices including EndTurn.

| Seat | Extra plans allowed | F orders / plans used | F plus destinations, orders / plans used | End of first turn |
|---|---:|---:|---:|---|
| 0 | 0 | 4 / 1 | 5 / 1 | Warrior stays put under F and moves to (16, 6) with destinations |
| 0 | 2 | 5 / 2 | 5 / 1 | Warrior moves to (15, 5) under F and (16, 6) with destinations |
| 1 | 0 | 4 / 1 | 6 / 1 | Only the destination branch founds a city |
| 1 | 2 | 7 / 3 | 7 / 2 | Both found on the same tile and queue a Scout |

Mining, Code of Laws and the intended Settler destination agree. Both arms
spend one index on the move. The direct order and a one-step expansion
arrive at the same position. Immediately afterward, the full gameplay
fingerprint, notes, fog memory, planner input and original menu agree. The
successful logs differ because Move and MoveTo are distinct typed orders.

The [executor](../../../tools/ttm/src/lab/executor.rs) conservatively cancels
the tail after an expanded arrival. A destination alone cannot prove that
a path consumed the planned movement or revealed the same information. The
direct order passes the normal checks and retains the next instruction. On
seat 1 with replanning, the final gameplay and memory fingerprints agree
again.

## Can the same menu do it?

Yes on this opening. We recorded a [second prediction](adjacent-prediction.md)
after seeing the [first comparison](endpoint-predictions.md). It kept F
unchanged and translated the proposed adjacent MoveTo to the offered
Move inside a test planner. This required an owned, unlinked Settler,
a visible empty destination and equal projected states after applying
each order to separate copies of the observed view. The proposal could
contain only research or civic choices ahead of the move. The test
rejects linked, conditional, distant, occupied and exhausted examples.

All four translated continuations matched the destination branch in
orders and plans used. The first three indices and actions matched F.
After the move, every following state matched the destination branch in
gameplay, fog memory, notes and planner input. The typed logs still differed.
Seat 1 founded its city with no replanning. With two extra calls available,
it queued the Scout after using just one extra call.

This isolates one avoidable plan cancellation. The translation lives in
test code. Keep conservative cancellation for general paths until a
separate test covers new sight, partial movement, refusals and multiple
turns on fresh engineering maps. One map cannot establish how often
translation helps or whether a broader menu improves win rates.

## Checks on the evidence

- The [fog regression](../../../crates/domination/tests/av2_memory_privacy.rs)
  staged a remembered Hungarian rival and changed only private levy metadata.
  Remembered strength changed from 0.20 to 0.25 before the fix. The
  [encoder](../../../crates/domination/src/encoder.rs) now applies the same
  rival redaction as V. The full learner row and offered actions agree
  after the private change. A visible Corps formation still raises strength.
  Tensor shapes and the simulator pin are unchanged.
- The [fork regression](../../../tools/ttm/tests/av2_replay.rs) exposed
  foreign proposals accepted at an empty log prefix and a winning final
  step that received no arrival credit. Replay now checks the origin
  before mutation and counts terminal arrivals. Recomputing board digests
  has an unmeasured cost in the laboratory.
- The [replay reader](../../../scripts/av2/replay_receipts.py) reconstructs
  coverage from requests, actual attempts and successful logs. It checks
  substitutions, partial movement, refusals, omitted actions, turn history
  and judge boundaries. The previous ten independent pairs supplied 113
  requests, 108 attempts and 140 events across two opponents. Debug and
  release agree. The receipt cannot prove that an unrecorded offer existed.
- The [faith fixture](../../../tools/ttm/tests/support/faith_continuations.rs)
  now compares the initial menu and projected actor across all 18 branches.
  It separately checks omitted and refused purchases. The observed planner
  with one extra call recovers in both failed-purchase conditions only when
  gold remains available. These are scripted cases.
- The closed visibility check binds all 26 batches and 404 successful
  orders to the recorded boundaries. It covers the 62 earlier differences
  on native snapshots. Deferred replay on a rolling scalar board and private
  attempts remain outside the evidence.

- The [executor](../../../tools/ttm/src/lab/executor.rs) now checks
  economic state before releasing a combat reserve and before retaining a
  plan that lacks an explicit EndTurn. The staged regressions exposed
  drift in research, civics, food, paused builds and strategic commitments.
  Access to the planner's private movement memory remains limited.
- The [causal reader](../../../scripts/av2/causes.py) requires a reconstructed
  projection and matching economic witnesses for exact credit. A governor
  assigned to a city can still be waiting for establishment. The records
  now identify assigned cities. Historical records are unchanged.
- The [menu reader](../../../scripts/av2/turn_receipts.py) now checks that
  each event starts at the preceding state and follows the right seat and
  decision clock. The draw finalizer preserves the log while changing the
  terminal board. The final accounting record makes no game transition.
  Both earlier 12-case comparisons reproduced byte for byte. The later
  12-case log passed against the revised 36-case capped-menu release.

## What is ready for learning

The [draft P0 opening](../../../scripts/av2/purchase_opening.json) reserves
an ordinary remote Builder move for the blocked case. Research, Civic and
production choices must match, and competing purchases must agree after
clearance. The original research-only cue is removed. Builder location,
movement and newly visible tiles can still provide cues. The exact revised
opening is stricter than the earlier engineering script. Its support
remains unmeasured.

The [sampled rollout arithmetic](../../../scripts/av2/purchase_rollouts.py)
retains both branches, all three fits and four repeats within each map.
In the specified synthetic case, 20 of 32 successful maps give 62.5%
success and a +37.5 percentage point advantage. The paired 95% interval
is [6.25, 65.625] points. The lower bound misses the strict 20-point target,
so the contrast is INCONCLUSIVE. An inconclusive shuffled control cannot
establish failure of that control. The scorer always leaves clearance on
HOLD. No policies were fitted.

## Verification and limits

The release tests at `8793a935d4c5aa1b88e55ecc039ad7d801c003e0` passed
7 attribution, 16 executor, 1 replay and 1 paired replay tests. The last
one repeated all ten earlier pairs, matching every normalized case and all
140 events after the origin check. The attribution preview matched the
frozen reference and rejected corrupted copies without running development
games. The four-start fixture had zero melee requests. Its only additional
diagnostic was an empty melee breakdown. The nine witnesses, design and
outcome excluding wall time matched the previous release.

The [ledger checks](verification.json) account for **154 physical starts
across 21 attempts**. These include repeated tests and 24 starts in
deliberate failing regressions. They do not represent 154 independent maps.
The Python checks at `ad4d9b01cd074fd2b193ccade0880bc292c084a0` passed
1,869 tests. An exported subset with a local extension wheel passed 1,490
without Git or Cargo on PATH. The closed 36-case audit also rejected 108
incomplete reports. All runs used the pinned CIVVIS revision
`0e087d42e7e21ccba2bf941a528bf305fc9da50f`. No timing comparison was made.

To repeat the offline checks from `civvis-rl/`, use the project environment
and the closed public engineering archives. The final commands require
the local content-addressed evidence bundle. Its checksums cover 408 files,
including scripts, raw outputs, reservations and failure logs.

```bash
set -euo pipefail
python -m pytest -q -p no:cacheprovider tests/python/test_av2_{menu_trials,turn_receipts,replay_receipts,purchase_opening,purchase_rollouts}.py
bash tests/av2_executor_history.sh
id=d59000c22fa6ec3580f55a27b868dd7e248a81fe905485ae353609831aa9012a
bundle="${AV2_ARTIFACTS:-../artifacts/action_v2}/$id"
(cd "$bundle" && printf '%s  SHA256SUMS\n' "$id" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
e="$bundle/continue.e3ckeZzJ"
bash "$e/verify-closed.sh" | cmp - results/action_v2/endpoints-d59000c22fa6/verification.json
bash "$e/verify-replay-pairs.sh"
```

**HOLD for promotion.** The 600-start attribution replay still requires
economic and combat reviews. Test rediscovery of an empty objective before
certifying replanning. The screen, independent confirmation and production
training remain closed.
