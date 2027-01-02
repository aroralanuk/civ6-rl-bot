# Tasks 27 and 29 · Replay at the order and turn boundaries

**Engineering check only.** Both teacher seats reproduced the archived
native logs, game fingerprints and summaries on one three-turn BasicAI map.
The staged purchase test connected an enabling move to the birth and
successful movement of the same warrior. No policy selected these actions.

## What changed the outcome of a request?

The starting city had a military guard. The evaluator staged 100,000 gold.
With the guard in place the teacher's current view offered neither a purchase
nor a quote. The authoritative game refused the order and preserved the
fingerprint. The following changes were observed on copies of that state.

| Intervention | Observed result |
|---|---|
| Move the guard from (16, 5) to (17, 5) | The updated view offered a warrior for 80 gold. |
| Buy the warrior | The debit was 80 gold and one new owned warrior appeared at the center. |
| Deploy that warrior | The same unit arrived at the selected, initially visible adjacent tile (17, 4). |
| Keep the first move and omit the purchase | Gold stayed unchanged. The requested deployment failed with `not your unit`. |

The [receipt](replay.json) records evaluator evidence. The lab replays
a successful proposal suffix and intentionally retains stale requests in
this control. Missing requests, substitutions, failed attempts, successful
orders and actual arrivals have separate counts. Fallback ends belong to
the judge's batch and never become requests. Neither the proposal log nor
the privileged birth and identity checks are available to learners.

This isolates a mechanism. The amount was staged, the movement choices
were scripted and no competing research choice was required. Natural
support, exploration, generalization and the registered P0 learning gate
remain unmeasured. The independent [historical analysis](../reconciliation-e5fd489a7786/README.md)
and [economic trajectories](../trajectories-2dd9fbeb83de/README.md)
give context for experiments on real openings.

## Checks at both boundaries

Both cases used public engineering map 100123 with fog-aware AdvancedAI
against BasicAI. The teacher retained a separate planning fork from
turn to turn. A second driver replayed the stock orders independently.
The test compared proposal, order sequence, progress, actual board,
fallback, and opponent effects, then checked the finalizer and five
terminal carries. A production deletion changed both successful logs
and recorded the omitted requests without crediting production.

| Teacher seat | Requests | All-seat successes | Judge batches | Score, teacher first | Result |
|---|---:|---:|---:|---|---|
| 0 | 11 | 23 | 6 | 7 to 16 | Turn-cap draw |
| 1 | 11 | 23 | 6 | 10 to 7 | Turn-cap draw |

The cap recorded a draw at turn 4 in each case. The gameplay fingerprint
changed when the cap was finalized. The action log stayed identical.
The [reader](../../../scripts/av2/replay_fixture.py) matched both gameplay
fingerprints and the log, verdict, scores, military power, spending and
judge count against nine repeats per seat in the [Task 28 archive](../engineering-84c162740bbd/README.md).
There are two unique case keys on a single map. The comparisons involve
native N only. A separate Task 28 comparison localized the R/V differences to changes in
reports or decisions. No private checkpoint survived in those cases.

## Reproduce the evidence offline

From `civvis-rl/` with the two closed local archives installed, use

```sh
set -eu
artifacts="$(cd ../artifacts/action_v2 && pwd -P)"
evidence="$artifacts/55351eb399f990525a14adbf860293dbd4a108eea69dc95b8e0dcda59180cbd3"
prior="$artifacts/84c162740bbd46356c6a85e6ce62a7f5dee8e417cc3ce43d8eafd5a9d3baba4d"
for bundle in "$prior" "$evidence"; do
  (cd "$bundle" && printf '%s  SHA256SUMS\n' "${bundle##*/}" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
done
out=results/action_v2/replay-55351eb399f9
(cd "$out" && shasum -a 256 -c SHA256SUMS)
PYTHONPATH="$PWD" python "$evidence/close.py" "$evidence" | cmp - "$evidence/checked.json"
for build in smoke-04 final-release; do
  python -O -m scripts.av2.replay_fixture --root "$prior/release28-01/attempt-01" \
    --log "$evidence/$build/av2_replay/stdout.log" | cmp - "$out/replay.json"
done
```

## Verification and limits

- Rust release `5290fdd1e47e4d601cbf836222a19ecc19dbc7c3` used the unchanged
  simulator `0e087d42e7e21ccba2bf941a528bf305fc9da50f` and one test thread.
  The normalized receipt matches debug `7b472a200bf2587ce93a09f40efcf83e1d9159be` byte for byte. The
  offline reader was checked at `fac746779a03ac9c1aee21efb8a8d80b7099bd41`.
- The final release passed the seven attribution tests and the replay
  test. All nine retained attribution witnesses, the design and the outcome
  after excluding wall time matched the Task 27 engineering fixture.
  The latest release used four starts for attribution and one for replay.
  The full evidence bundle accounts for 22 starts across ten ledgers,
  including development of these tests. Every start used the engineering
  role and map 100123. Forks in the test reuse the starting board.
- All 949 Python AV2 tests passed. The 510-test portability subset also
  passed from a source export with Git and Cargo absent from PATH.
  Another 45 Rust checks ran without games. The replay target exposed
  zero tests outside the lab feature. Formatting and strict Clippy passed. A preliminary
  cross-language test refused a dirty build as designed. The clean checkout
  passed with no override.
- The attribution fixture contains no missed melee attacks. The revised
  dependency code still needs corrections for shared debits, first invalidated
  consumers, secondary actors, purchase eligibility and combat blockers. The 600-start attribution run, new
  screen, confirmation and training remain on HOLD. Neither the historical
  data nor the learner contract changed.
