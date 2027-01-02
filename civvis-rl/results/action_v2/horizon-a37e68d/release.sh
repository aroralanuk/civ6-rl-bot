#!/bin/bash
# Invoke via av2_build run under the frozen release lock. Engineering only.
set -euo pipefail
set -C
test "$AV2_WORKERS" = 1
test "$CARGO_BUILD_JOBS" = 1
test "$RAYON_NUM_THREADS" = 1
unset AV2_FOUNDING_DIR
export W="$W/release-01"
here="$PWD/results/action_v2/horizon-a37e68d"
export KIT="$AV2_ARTIFACTS/10bbd5e3783b4575ee53c8dc8cc0f2f9e1ecc6d861c1beefc3f35e503c6e3797"
export CAL="$AV2_ARTIFACTS/0be2d16fa2a0562e2a424aa5ced759258b308bf10b9cfd80ea9c51d3125a158d"
prior="$AV2_ARTIFACTS/a36ae33f3696ff8246857230fa50a422f03a22aba79b778dcf35d3397a441842"
export PYTHONPATH="$PWD:$here:$KIT/release" PYTHONDONTWRITEBYTECODE=1
export E28="$W/inputs/source" H28="$W/inputs/source/task28/task28-handoff26"
export D28="$W/inputs/source/task28/task28-dispatch25" AV2_RUN28="$W/attempt-01"
rev=$(cat "$AV2_BUILD/revision")
test "$rev" = "$(git rev-parse HEAD)"
cmp "$AV2_BUILD/integration" "$AV2_BUILD/revision"
cmp target/release/v2lab "$AV2_BUILD/bin/v2lab"
python -c 'import os,sys; from scripts.av2 import baseline as b; b.source(b.RL,sys.argv[1]); sys.exit(any(k.startswith("CIVVIS_") for k in os.environ))' "$rev"
test -z "$(git status --porcelain --ignore-submodules=none -uall)"
verified_pack() {
    (cd "$1"
     printf '%s  SHA256SUMS\n' "$(basename "$1")" | shasum -a 256 -c -
     shasum -a 256 -c SHA256SUMS > "$W/$2.log")
}
if [[ $1 == preview ]]; then
    mkdir "$W"
    cp "$AV2_BUILD"/{integration,build-tests.log,build-lab.log,build.json} "$W/"
    cp "$W/build-tests.log" "$W/build.log"
    verified_pack "$KIT" kit
    verified_pack "$prior" prior
    verified_pack "$CAL" controls
    bash tests/av2_executor_history.sh "$W/inputs" | tee "$W/archive-rehearsal.log"
    python "$prior/engineering/falsify.py" > "$W/falsify.log"
    python "$here/guard.py" create "$W/guards" | tee "$W/guard.log"
    python "$W/guards/release28.py" selftest | tee "$W/schedule-check.log"
    python -m scripts.av2.custody prepare --root "$AV2_RUN28" > "$W/preflight.log"
    python -c 'from pathlib import Path; import sys,guard; guard.approve(*map(Path,sys.argv[1:]))' "$AV2_RUN28" "$E28"
    exit 0
fi

cmp "$W/integration" "$AV2_BUILD/revision"
for f in build-tests.log build-lab.log build.json; do cmp "$W/$f" "$AV2_BUILD/$f"; done
cmp "$W/build.log" "$AV2_BUILD/build-tests.log"
python "$here/guard.py" check "$W/guards" | cmp "$W/guard.log" -
runner="$W/guards/release28.py"
case "$1" in
  tests)
    mkdir "$W/tests-started"
    python "$runner" test | tee "$W/suite.log"
    python -m scripts.av2.custody reconcile --root "$AV2_RUN28"
    python -O -m scripts.av2.interventions --faith-continuations --root "$AV2_RUN28" > "$W/report.json"
    python -m scripts.av2.interventions --faith-continuations --root "$AV2_RUN28" | cmp "$W/report.json" -
    rg '^av2_faith_(continuation|legacy) ' "$AV2_RUN28/tests/av2_executor.log" > "$W/branches.txt"
    cmp "$W/branches.txt" results/action_v2/purchase-recovery-78428ba008d7/branches.txt
    ;;
  dispatch)
    mkdir "$W/dispatch-started"
    cmp "$W/branches.txt" results/action_v2/purchase-recovery-78428ba008d7/branches.txt
    python -m scripts.av2.interventions --faith-continuations --root "$AV2_RUN28" | cmp "$W/report.json" -
    python "$runner" init > "$W/init.log"
    mkdir "$W/horizon"
    AV2_FOUNDING_DIR="$W/horizon" python "$runner" dispatch | tee "$W/dispatch.log"
    python -m scripts.av2.custody reconcile --root "$AV2_RUN28"
    result=0
    python "$runner" verify > "$W/verify.log" 2>&1 || result=$?
    tail -7 "$W/verify.log"
    python -m scripts.av2.custody reconcile --root "$AV2_RUN28"
    if [[ $result != 0 ]]; then
        test "$result" = 1
        grep -Fx 'RuntimeError: HOLD pending diagnosis of the R/V differences in coordinator-audit.json' "$W/verify.log"
    fi
    test -s "$AV2_RUN28/coordinator-audit.json"
    test -s "$W/interventions.json"
    python -O -m scripts.av2.interventions --engineering --root "$AV2_RUN28" | cmp - "$W/interventions.json"
    python -c 'import guard,os; from pathlib import Path; from scripts.av2 import interventions as iv; iv.audited_cases(Path(os.environ["AV2_RUN28"])); guard.seal(Path(os.environ["W"]))'
    ;;
  direct)
    python -c 'import guard,os; from pathlib import Path; from scripts.av2 import interventions as iv; guard.confirm(Path(os.environ["W"])); iv.audited_cases(Path(os.environ["AV2_RUN28"]))'
    python -m scripts.av2.interventions --engineering --root "$AV2_RUN28" | cmp - "$W/interventions.json"
    python "$W/guards/direct.py" "$W/direct-01" av2_native_paths "$rev"
    ;;
  *) exit 2 ;;
esac
test -z "$(git status --porcelain --ignore-submodules=none -uall)"
date -u
