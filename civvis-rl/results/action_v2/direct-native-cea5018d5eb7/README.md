# Task 28 · Direct CIVVIS controls for the engineering histories

**All four short native paths matched CIVVIS in debug and release.** This closes a gap in the original [engineering audit](../engineering-84c162740bbd/README.md). On 100139, seat 1, agreement with the legacy run alone could miss a defect common to all nine treatments.

The [fixture](../../../tools/ttm/tests/fixtures/av2_native_paths.json) came from the closed release at `a14ebc1`. Before using it as a control, the [Rust test](../../../tools/ttm/tests/av2_native_paths.rs) independently played those four cases through `run_game_observed`, with fog-aware AdvancedAI against BasicAI. It uses the project configuration and hash functions. The pin controls the simulation, including its own turn-limit finalizer. The fixture never selects a seed or controller.

Each path contains the initial state, six completed seat turns and the final draw. All 32 states per build matched on gameplay, successful log and raw teacher-view hashes. In every case the last update changed gameplay without appending an order. Teacher-first score, city and power summaries matched. The raw view is a diagnostic and gives no guarantee of learner tensor equality.

- The [receipts](checks.json) reconcile four engineering starts for each build. Use a separate four-start reservation for `av2_native_paths`, with both seats on 100123 followed by both seats on 100139. This adds four starts to Task 28’s fast list, bringing it to 26. The executor test and dispatcher retain their 22 and 72 starts.
- The current reader accepts all 36 original records and reproduces the summary byte for byte. It rejected all [112 mutations](faults.json), even when all nine controls shared each edit. State edits preserved both sides of each interior join. The archived debug evidence still lacks a required counter. All 108 incomplete turn reports remain rejected.
- This check concerns the native arm through three turns only. Keep the executor review, guarded dispatcher rerun, zero-start resume and independent movement-memory checks separate. No strategic, throughput or learning claim follows.

## Offline verification

Run in `civvis-rl/` with the project environment and local engineering archives. This checks only saved data.

```bash
set -euo pipefail
export AV2_ARTIFACTS="$(cd ../artifacts/action_v2 && pwd -P)" PYTHONPATH="$PWD"
export PYTHONDONTWRITEBYTECODE=1
pack="$AV2_ARTIFACTS/cea5018d5eb7269ce54d0a8364f2b5d42516871835cb25d1c477197091bb37a5"
report="results/action_v2/direct-native-cea5018d5eb7"
(cd "$pack" && printf '%s  SHA256SUMS\n' 'cea5018d5eb7269ce54d0a8364f2b5d42516871835cb25d1c477197091bb37a5' | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
(cd "$report" && shasum -a 256 -c SHA256SUMS)
cmp "$pack/paths.json" tools/ttm/tests/fixtures/av2_native_paths.json
python "$pack/recheck.py" | cmp - "$report/checks.json"
python "$pack/faults.py" | cmp - "$report/faults.json"
bash tests/av2_executor_history.sh
```
