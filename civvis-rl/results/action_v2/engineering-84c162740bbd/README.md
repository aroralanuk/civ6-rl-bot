# Tasks 27 and 28 · Guarded engineering replay

**Task 27 passed its short replay. Task 28 remains on HOLD.** The release
reproduced all 36 native histories and four legacy histories. Of the 32
R/V histories, 26 differed from the original debug fixtures. The release
auditor stopped as specified. Each first difference and pair of trace hashes
is preserved in the [audit](executor.json). The source of these changes
requires separate diagnosis. No thresholds or archived expectations changed.

## Scope

- Clean checkout `a14ebc190c02feea6e7e674368326556916181bf`, CIVVIS
  `0e087d42e7e21ccba2bf941a528bf305fc9da50f`, release, one test thread
  and one dispatcher worker. All starts used the engineering role.
- A single locked Cargo invocation built the library tests, five integration
  targets and the lab dispatcher. The release drivers reused the named
  executables after rechecking hashes, source, locks and build log. The
  package includes the original commands and the diff from the frozen driver.
  The 14 selected library checks and six intervention and contrast tests
  used zero starts. Formatting and strict release Clippy passed.
- Task 27 ran seven tests with four starts. The [replay](causes.json) joined
  the original choices. The movement substitution at request four changed
  the action log. The next successful order, next turn and terminal board
  matched. This is one fixture. The 600-start development run remains on hold.
- Task 28 ran 25 protocol and 16 executor tests with 22 starts. The dispatcher
  used 72 more starts for nine treatments on two maps in both seats, three
  turns each. Both ledgers reconcile. Resume reproduced the rows without
  starting another game. The audit rejected all 153 mutated cases.
- Across 890 events the release checked 337 selected indices with no ambiguity,
  30 extra plans and 24 recoveries. Of the 30 proposals, 18 had a different
  choice from the zero-extra-plan control and 12 had no matching comparison.
  Against L, 15 differed, six agreed and nine were unmatched. These counts
  cannot establish a win-rate improvement. No capture occurred in this panel.
- The [staged Theocracy fixture](faith.json) observed a refusal before
  adoption, a paid purchase, a unique birth and deployment. Repeat and
  unfunded controls failed to deploy. This exercises the simulator and
  scripted driver only. The early gold purchase learning experiment is separate.

## Offline recheck

Use the project virtual environment in `civvis-rl/` with the archived raw
evidence, frozen guard and calibration inputs installed. This replays the
original audit, including its differences. It makes no reservations.

```bash
set -euo pipefail
export AV2_ARTIFACTS="$(cd ../artifacts/action_v2 && pwd -P)"
export PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1
pack="$AV2_ARTIFACTS/84c162740bbd46356c6a85e6ce62a7f5dee8e417cc3ce43d8eafd5a9d3baba4d"
kit="$AV2_ARTIFACTS/10bbd5e3783b4575ee53c8dc8cc0f2f9e1ecc6d861c1beefc3f35e503c6e3797"
for bundle in "$kit" "$pack"; do
    (cd "$bundle" && printf '%s  SHA256SUMS\n' "${bundle##*/}" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
done
python "$pack/recheck-engineering.py"
d=results/action_v2/engineering-84c162740bbd
cmp "$pack/release27-01/engineering/verified.json" "$d/causes.json"
cmp "$pack/release28-01/attempt-01/coordinator-audit.json" "$d/executor.json"
cmp "$pack/faith-01.json" "$d/faith.json"
(cd "$d" && shasum -a 256 -c SHA256SUMS)
```
