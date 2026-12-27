# Tasks 26 and 27 · When visibility updates change the board

**Observed mechanism.** Visibility refresh timing accounts for the 62
early board differences in the [original preflight](../reference-6530ca21e623/unresolved.json).
Every comparison had a later difference in the successful action log.
The interventions establish the mechanism at the first board difference.
They do not establish a cause for the later choice or final outcome.

## Matched replay

The 62 rows shared 26 distinct teacher batches on 21 C development maps.
All were omniscient. E+ exact and expanded each supplied 26 rows. F+ exact
and expanded each supplied five. Count each batch once for the experiment.

1. The [probe](../../../tools/ttm/examples/av2_boundary.rs) ran one native
   game per batch at clean revision `44fb2743988bdb7c7d60418ba53d2213f0d30aaf`
   with CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f`. It replayed
   the teacher's successful orders on a rolling copy with independent BasicAI
   controllers. Prior decision boundaries matched on log, gameplay, fog memory
   and the decision view with notes removed. The original scalar and native
   fingerprints at the target and the native terminal fingerprint matched
   the stored reference records.
2. On two copies of the same native pre-turn snapshot, it applied the same
   ordered requests individually or inside `Game::with_deferred_visibility`.
   The latter corresponds to the omniscient planner's batched visibility
   updates. There were 404 successful actions and zero fallback ends in the
   selected batches. The [reader](../../../scripts/av2/boundary.py) recomputed
   the chained log digest from the original serialized action bytes.
3. Immediate refresh reproduced the scalar material fingerprints. Deferred
   refresh reproduced the native ones. Neither local replay wrote the
   planner's new notes. Notes and the raw view containing them differed
   from native in all 26 local deferred replays. Neither is evidence that
   the learner could distinguish two states. No learner sees these forks.

| Earliest change | Batches | Original rows |
|---|---:|---:|
| Teacher's remembered tiles, same gameplay digest | 25 | 60 |
| Remembered tiles and explored terrain | 1 | 2 |

The remaining gameplay difference is specifically `/players/1/explored`
on map 10007, seat 1, turn 25. The 11 orders there include movement and
EndTurn. The experiment locates a batch effect. Individual orders were
not independently varied.

**Subsequent log split.** At the final common successful prefix, 1–67 turns
later, the exact-next order was absent. There were 56 executable omissions
and six cases unavailable in the view, covering 40 CongressVote, ten Fortify,
ten Trade and two ProposeDeal requests. The [report](report.json) retains
the proof digest per batch and the two distinct event sequences per arm.

## Scope and custody

All 26 starts reconciled on a separate development ledger. No pilot,
confirmation or blind data entered this check. The report digest commits
the build, ledger, raw reference streams and each proof. The Python reader
rechecks all markers, source records, local effects and later splits.
For the frozen six-worker panel Rust requires this exact 17th input on
dispatch and resume. The 16-input design is preserved for independent
single-worker panels. The [joined preflight](preflight.json) has zero
unexplained first differences. Independent review, producer validation
and the 600-start attribution run are separate gates. Confirmation stays
on HOLD. No change to the simulator or the learner's update cadence follows.

## Reproduce without creating games

From `civvis-rl/` with the project environment and local archives installed,
use the commands below. The scratch directory contains copies of historical
ledgers. Never use it for dispatch or reservation.

```bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
base="$(cd ../artifacts/action_v2 && pwd -P)"
pack="$base/457ab36d6c7362715bdc5cbf5b8ba08b358c967075db8a1c5afd5e15adb05bac"
src="$base/6530ca21e623638bd36abc85be6cae883f3b6c2fb056d0829160b0c01ebdc5c1"
controls="$base/34e139886c4f7ac6385ae4a269bc42e0f0ef9154c37c04bc27928899058521ef"
result=results/action_v2/visibility-457ab36d6c73
(cd "$result" && shasum -a 256 -c SHA256SUMS)
(cd "$pack" && printf '%s  SHA256SUMS\n' "${pack##*/}" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
cmp "$pack/boundary-01/report.json" "$result/report.json"
python -m scripts.av2.boundary --root "$pack/boundary-01" --first "$src/reference/first.jsonl" --verify
scratch=$(mktemp -d)
mkdir "$scratch/controls" "$scratch/reference"
cp "$src"/{protocol.json,split.json,exclusions.json,ledger.jsonl} "$scratch/"
(cd "$scratch" && shasum -a 256 protocol.json > protocol.sha256)
cp "$controls"/controls/{pairs,witnesses}.jsonl "$scratch/controls/"
cp "$src"/reference/{pairs.jsonl,first.jsonl,capabilities.json} "$scratch/reference/"
for spec in "$src"/reference/*/run.json; do
    run=$(basename "$(dirname "$spec")")
    mkdir "$scratch/reference/$run"
    cp "$spec" "$scratch/reference/$run/"
done
rc=0
python -m scripts.av2.causes --root "$scratch" --reference-check > "$scratch/before.json" || rc=$?
test "$rc" -eq 2
cmp "$scratch/before.json" results/action_v2/reference-6530ca21e623/unresolved.json
cp -R "$pack/boundary-01" "$scratch/visibility"
python -O -m scripts.av2.causes --root "$scratch" --reference-check | cmp - "$result/preflight.json"
test ! -e "$scratch/causes-inputs.json"
cmp "$scratch/ledger.jsonl" "$src/ledger.jsonl"
```

For a future fresh Task 27 campaign, stage only the reference and control
files as specified in its guard. Also copy `$pack/boundary-01` to
`$trial/attempt/visibility` before preflight. The campaign root retains its
own new engineering ledger and initializer. Require separate clearance
of the unresolved producer review before binding and reservation.
