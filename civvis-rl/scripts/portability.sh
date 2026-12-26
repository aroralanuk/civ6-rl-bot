#!/usr/bin/env bash
# Usage: bash civvis-rl/scripts/portability.sh macos|linux
# Linux needs Docker. CIVRL_LINUX_CACHE selects the persistent build/cache
# directory. CIVRL_LINUX_RUST can supply an existing x86_64 Linux RUSTUP_HOME.
set -euo pipefail

die() { echo "portability: $*" >&2; exit 1; }
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)
rl="$root/civvis-rl"
cd "$rl"
unset PYTHONPATH PYTHONHOME VIRTUAL_ENV PYTEST_ADDOPTS
export RUSTUP_TOOLCHAIN=1.97.1

build_wheels() {
    local out=$1
    shift
    [[ $(rustc --version) == "rustc $RUSTUP_TOOLCHAIN "* ]] || die "expected rustc $RUSTUP_TOOLCHAIN"
    # Both builds have the same wheel filename.
    "$@" --release --locked -m crates/py/Cargo.toml --out "$out/release"
    "$@" --release --locked -m crates/py/Cargo.toml --features test-profiles --out "$out/test"
}

verify_wheel() (
    local variant=$1 wheel=$2 marker=test_profiles
    [[ $# == 2 && -f $wheel ]] || die "expected one $variant wheel"
    tmp=$(mktemp -d /tmp/civvis-rl.XXXXXXXX)
    trap 'rm -rf -- "$tmp"' EXIT
    cd "$tmp"
    export PYTHONDONTWRITEBYTECODE=1 MYPY_CACHE_DIR="$tmp/mypy" HYPOTHESIS_STORAGE_DIRECTORY="$tmp/hypothesis"
    export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
    uv venv --no-project --python 3.12 "$tmp/venv"
    export VIRTUAL_ENV="$tmp/venv" PATH="$tmp/venv/bin:$PATH"
    uv pip install --python "$VIRTUAL_ENV/bin/python" -r "$rl/python/requirements-dev.txt" "$wheel"
    if [[ $variant == release ]]; then
        marker='not test_profiles'
        python - <<'PY'
import pytest
from civvis_rl import VecEnv

with pytest.raises(ValueError, match="unknown profile"):
    VecEnv(None, 1, profile="test_panic")
PY
    fi
    python -m pytest -p no:cacheprovider -m "$marker" "$rl/tests/python"
    if [[ $variant == release ]]; then
        bash "$rl/scripts/determinism.sh"
    fi
)

verify_wheels() {
    verify_wheel release "$1"/release/*.whl
    verify_wheel test "$1"/test/*.whl
}

run_linux() {
    local cache=$1 out=$2
    # maturin 1.16.0, matching python/requirements-dev.txt.
    local builder=ghcr.io/pyo3/maturin@sha256:50bf2ff99eeff7b09332bad9baf4a5e925e2502304ae2f88f48ce8c06fd9957c
    local -a run=(docker run --rm --platform linux/amd64 --entrypoint /bin/bash
        -v "$rl:/src/civvis-rl:ro" -v "$root/manifests:/src/manifests:ro"
        -v "$root/third_party/CIVVIS:/src/third_party/CIVVIS:ro"
        -v "$cache:/work" -w /src/civvis-rl)
    local -a rust=(-e RUSTUP_HOME=/work/rustup)
    if [[ -n ${CIVRL_LINUX_RUST:-} ]]; then
        rust=(-v "$CIVRL_LINUX_RUST:/toolchains:ro" -e RUSTUP_HOME=/toolchains)
    fi
    "${run[@]}" "${rust[@]}" -v "$out:/wheels" -e CARGO_BUILD_JOBS=1 \
        -e CARGO_HOME=/work/cargo -e CARGO_TARGET_DIR=/work/target \
        "$builder" scripts/portability.sh --manylinux-build
    docker build --platform linux/amd64 -t civvis-rl-manylinux-test \
        -f docker/Dockerfile.manylinux-test docker
    "${run[@]}" -v "$out:/wheels:ro" civvis-rl-manylinux-test scripts/portability.sh --manylinux-test
}

[[ $# == 1 ]] || die "usage: $0 macos|linux"
case $1 in
    # Internal entry points in the two Linux containers.
    --manylinux-build)
        if [[ $RUSTUP_HOME == /work/rustup ]] && ! rustup run "$RUSTUP_TOOLCHAIN" rustc -V; then
            rustup toolchain install "$RUSTUP_TOOLCHAIN" --profile minimal --no-self-update
        fi
        build_wheels /wheels maturin build --manylinux 2_28 --interpreter /opt/python/cp312-cp312/bin/python
        exit 0 ;;
    --manylinux-test)
        verify_wheels /wheels
        exit 0 ;;
    macos)
        [[ $(uname -sm) == "Darwin arm64" ]] || die "macos requires an arm64 Mac"
        cache=${CARGO_TARGET_DIR:-$rl/target} ;;
    linux)
        cache=${CIVRL_LINUX_CACHE:-$rl/target/linux-amd64} ;;
    *) die "usage: $0 macos|linux" ;;
esac

mkdir -p "$cache/wheels"
cache=$(cd "$cache" && pwd -P)
out=$(mktemp -d "$cache/wheels/$1.XXXXXXXX")
if [[ $1 == macos ]]; then
    python=$(uv python find --no-project --system 3.12)
    build_wheels "$out" uvx --python "$python" maturin@1.16.0 build --interpreter "$python"
    verify_wheels "$out"
else
    run_linux "$cache" "$out"
fi
echo "PORTABILITY OK $1" "$out"/release/*.whl "$out"/test/*.whl
