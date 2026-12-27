#!/usr/bin/env bash
# Offline Task 28 preflight. Run with the project Python environment.
# Optionally stage verified public test inputs in a NEW absolute directory.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if (( $# > 1 )) || { (( $# == 1 )) && [[ "$1" != /* || -e "$1" || -L "$1" ]]; }; then
    echo "usage: $0 [new-absolute-input-directory]" >&2
    exit 2
fi
export GIT_NO_LAZY_FETCH=1 PYTHONDONTWRITEBYTECODE=1
unset PYTHONOPTIMIZE PYTEST_ADDOPTS PYTEST_PLUGINS
export PYTHONPATH=$PWD
assets=$(cd "${AV2_ARTIFACTS:-$PWD/../artifacts/action_v2}" && pwd -P)
kit="$assets/10bbd5e3783b4575ee53c8dc8cc0f2f9e1ecc6d861c1beefc3f35e503c6e3797"
history="$assets/84c162740bbd46356c6a85e6ce62a7f5dee8e417cc3ce43d8eafd5a9d3baba4d"
for pack in "$kit" "$history"; do
    (cd "$pack"
     printf '%s  SHA256SUMS\n' "${pack##*/}" | shasum -a 256 -c -
     shasum -a 256 -c SHA256SUMS >/dev/null)
done
tmp=$(mktemp -d "${TMPDIR:-/tmp}/av2-executor-history.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT

# The archived synthetic pipeline supplies old debug reports that lack
# native_mismatches. Run all seven tests with their original Python reader.
revision=a14ebc190c02feea6e7e674368326556916181bf
prior="$history/release28-01"
test "$(cat "$prior/integration")" = "$revision"
git -C .. archive "$revision" civvis-rl/scripts manifests | tar -xf - -C "$tmp"
(
    cd "$tmp/civvis-rl"
    export PYTHONPATH=$PWD
    python "$kit/release/recheck28.py" "$assets" --prepare "$tmp/inputs"
) > "$tmp/rehearsal.json"
cmp "$prior/archive-rehearsal.json" "$tmp/rehearsal.json"

# The verified release includes the full report schema and ordered menus.
# Require exact recovery of the original report with the current reader.
python -O -m scripts.av2.interventions --engineering --root "$prior/attempt-01" > "$tmp/report.json"
cmp "$tmp/report.json" "$history/execution28-01.json"
python - "$tmp/inputs/source/task28/task28-dispatch25" "$prior/attempt-01" <<'PY'
import sys
from pathlib import Path
from scripts.av2 import causes, execution, interventions

debug, release = map(Path, sys.argv[1:])
gaps = [execution._REPORT_COUNTERS - causes.fields(e)["executor"][1].keys()
        for file in debug.glob("executor/*/*/events.jsonl") for e in causes.lines(file)
        if e["status"] == "teacher_turn"]
causes.require(gaps == [{"native_mismatches"}] * 108, "unexpected debug report schema")
rejected = 0
for case in interventions.audited_cases(release).values():
    _, reports = interventions.verified_transcript(case)
    row = case["row"]
    variant = "M" if row["variant"] == interventions.LEGACY else row["variant"]
    settings = interventions.contrast_plan()["variants"][variant]
    for turn, report in reports.items():
        incomplete = dict(report)
        del incomplete["native_mismatches"]
        try:
            execution.validate_reports(row, settings, {**reports, turn: incomplete})
        except ValueError as exc:
            if str(exc) != "invalid executor report costs or plan count":
                raise
            rejected += 1
        else:
            raise RuntimeError("accepted an incomplete report")
causes.require(rejected == 108, "incomplete release regression")
print("Reproduced the 36-case report and rejected 108 incomplete turn reports.")
PY

if (( $# == 1 )); then
    python -c 'import shutil,sys; shutil.copytree(*sys.argv[1:])' "$tmp/inputs" "$1"
fi
