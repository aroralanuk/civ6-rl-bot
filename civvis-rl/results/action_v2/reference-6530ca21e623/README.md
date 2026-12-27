# Task 26 · Full-action Env reference

**Development panel complete. Attribution on HOLD at the initial handoff.**
The scalar Env reproduced every successful log and summary when a diagnostic
driver supplied each order. The enumerated controls all departed from their
native logs. Adding reachable movement and production sites recovered aggregate
wins in both teacher modes. Those controls used up to thousands of candidates
per decision. They establish neither a suitable training interface nor an
advantage over AdvancedAI.

## Design and provenance

- The clean release was `d9e6289cde2b73492fd51ce5d24237a31ff65f3d`, with
  CIVVIS pinned to `0e087d42e7e21ccba2bf941a528bf305fc9da50f`. The [manifest](manifest.json)
  records the build, approved split, nine run IDs, input digests and local
  inventory. The original version 1 producer is preserved.
- C used BasicAI, T250, 50 development maps, both seats, both teacher modes
  and nine variants. The release checks used 83 engineering starts.
  Nine calibration shards plus 441 further shards used 3,600 development
  starts. All 451 reservations reconciled. Resuming used zero starts and
  reproduced the same pairs. [Verification](verified.json) covers 1,800
  comparisons, 7,646 events and 12,542,240 decisions.
- All 1,800 native summaries matched the frozen historical comparison.
  The 900 fog control fingerprints matched the archived Task 25 sources.
  Native N and unrestricted replay U agreed at the terminal gameplay and
  action-log endpoints on all 200 keys. AI notes and raw view digests differed
  on all 200. Earlier equality cannot be inferred from these endpoints.
- An overlapping compilation on 27 December 2026 between 04:57:09 and
  05:01:16 UTC and an unexplained 8 h 20 min clock discrepancy across six E0
  jobs disqualify these timings for performance comparisons. The recorded
  resource totals include calibration. Retain every game for outcome analysis.
  The campaign used no pilot, blind or confirmation maps.

## Outcomes

Each cell reports wins / military-capital wins out of 100, followed by the
paired difference in total wins in percentage points and the 95% interval
resampled over whole maps. Both seats stay together. The comparator is U for
E0 and N otherwise. N and U recorded 18 / 14 fog and 12 / 9 omniscient.
See [analysis](analysis.json) for all 18 comparisons, unrounded intervals,
retention, draws, losses, growth, military power, branching and action counts.

| Interface | Fog-aware | Omniscient |
|---|---|---|
| E0 · scripted Env | 18 / 14 · 0 [0, 0] | 12 / 9 · 0 [0, 0] |
| E · exact | 3 / 2 · −15 [−23, −8] | 0 / 0 · −12 [−18, −6] |
| E · expanded | 13 / 13 · −5 [−13, 3] | 6 / 5 · −6 [−11, −1] |
| E+ · exact | 20 / 16 · +2 [−3, 7] | 13 / 10 · +1 [−2, 5] |
| E+ · expanded | 20 / 16 · +2 [−3, 7] | 13 / 10 · +1 [−2, 5] |
| F · exact | 4 / 2 · −14 [−22, −7] | 0 / 0 · −12 [−18, −6] |
| F · expanded | 12 / 12 · −6 [−14, 1] | 5 / 4 · −7 [−12, −3] |
| F+ · exact | 20 / 15 · +2 [−3, 7] | 11 / 10 · −1 [−6, 4] |
| F+ · expanded | 20 / 15 · +2 [−3, 7] | 11 / 10 · −1 [−6, 4] |

E uses the actual board. F builds offers on the player view. Both are
uncapped laboratory comparisons. The plus variants supplement enumeration
using reachable MoveTo destinations and district and wonder sites. Expanded
execution allows movement to be decomposed into steps. E0 and the plus arms
passed the recorded diagnostic count checks and strict ±10 point interval
rule. Unsupplemented E and F were inconclusive on that interval rule and
failed the total win count check. All comparisons share maps. The study
does not test a promoted profile or provide independent validation.

The fog-aware F+ exact arm retained 15 of 18 native wins and 10 of 14 native
military wins. It made 785,439 decisions, with 566,668 menus over 512 offers
(72.1%) and a peak of 3,065. Measure selection, overflow and replanning
before carrying either supplement into a finite learner menu.

## What still diverges

E0 matched 200/200 logs and summaries. It is a privileged control. Every
other pair had an executable exact-next order missing from enumeration.
The 1,600 first such omissions were 676 MoveTo, 566 Fortify, 164 Trade,
142 CongressVote, 40 TradeRoute and 12 ProposeDeal. The [projection audit](projection.json)
also checks the first witness for each omission class. Its 2,383 witnesses
include short movements and refused attempts and can repeat a case.

At reader revision `a14ebc190c02feea6e7e674368326556916181bf`, the
[initial preflight](unresolved.json) classified 200 scripted matches, 1,366
executable omissions and 172 unavailable view actions. It blocked 62 pairs
with a difference **before** the first log split. They share 26 distinct
omniscient teacher batches. All 26 differ in fog memory. Map 10007, seat 1,
turn 25 also differs in gameplay. Reproduce the exact matched batches
before assigning a mechanism. Keep the later log breaks separate. A
successful clone application or a matching final win cannot explain this
earlier difference.

## Offline reproduction

Use the project virtual environment from `civvis-rl/` with the local archives
installed. This procedure uses copies for the joined check. It never
reserves a game. The initial preflight exits 2 on the retained blockers.
The separate archive file `coordinator/rerun.md` documents reconstruction
at the original producer revision.

```bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
base="$(cd ../artifacts/action_v2 && pwd -P)"
src="$base/6530ca21e623638bd36abc85be6cae883f3b6c2fb056d0829160b0c01ebdc5c1"
controls="$base/34e139886c4f7ac6385ae4a269bc42e0f0ef9154c37c04bc27928899058521ef"
report=results/action_v2/reference-6530ca21e623
for folder in "$src" "$controls"; do
    expected=${src##*/}
    if [[ "$folder" = "$controls" ]]; then
        expected=ac87a24f1fd7ee2dd4a8f7898a6e5e76c4761a821fd5a3e7e733914d1c90f9e6
    fi
    (cd "$folder" && printf '%s  SHA256SUMS\n' "$expected" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
done
(cd "$report" && shasum -a 256 -c SHA256SUMS)
python -m scripts.av2.custody reconcile --root "$src"
python -m scripts.av2.reference --root "$src" | cmp - "$report/projection.json"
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
python -m scripts.av2.causes --root "$scratch" --reference-check > "$scratch/check.json" || rc=$?
test "$rc" -eq 2
cmp "$scratch/check.json" "$report/unresolved.json"
```
