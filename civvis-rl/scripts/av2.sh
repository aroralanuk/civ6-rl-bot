#!/usr/bin/env bash
# Source this from the repo for local checks, or execute it for a frozen build.
# Do not set shell options, change directories or allocate a campaign on source.
if [[ -n ${ZSH_VERSION:-} ]]; then
    av2_script="${(%):-%x}"
else
    av2_script="${BASH_SOURCE[0]}"
fi
av2_tools="$(cd "$(dirname "$av2_script")" && pwd -P)" || { return 1 2>/dev/null || exit 1; }
export REPO
REPO="$(git rev-parse --show-toplevel)" || { return 1 2>/dev/null || exit 1; }
export AV2_ARTIFACTS="${AV2_ARTIFACTS:-$REPO/artifacts/action_v2}"
export S=civvis-rl/scripts/av2 L=civvis-rl/tools/ttm/src/lab
case "${AV2_WORKERS-4}" in
    [1234]) export AV2_WORKERS="${AV2_WORKERS-4}" ;;
    *) echo 'AV2_WORKERS must be 1, 2, 3 or 4' >&2; return 1 2>/dev/null || exit 1 ;;
esac
export RAYON_NUM_THREADS=1 RUST_MIN_STACK=33554432
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1 GIT_NO_LAZY_FETCH=1 CARGO_NET_OFFLINE=true
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-2}"
if [[ -x $REPO/civvis-rl/.venv/bin/python && $PATH != "$REPO/civvis-rl/.venv/bin:"* ]]; then
    export PATH="$REPO/civvis-rl/.venv/bin:$PATH"
fi
av2_build() { python3 "$av2_tools/av2_build.py" "$@"; }
if [[ $av2_script == "$0" && ${ZSH_EVAL_CONTEXT:-} != *:file ]]; then
    set -euo pipefail
    av2_build "$@"
fi
