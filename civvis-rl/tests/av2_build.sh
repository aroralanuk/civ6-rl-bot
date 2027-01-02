#!/usr/bin/env bash
# Exercise the coordinator with real Git and Cargo, without building CIVVIS or starting games.
set -euo pipefail
scripts="$(cd "$(dirname "$0")/../scripts" && pwd -P)"
project="$scripts/../../t3.json"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/av2-build.XXXXXXXX")"
trap 'rm -rf -- "$scratch"' EXIT
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_ALLOW_PROTOCOL=file
export GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.invalid
export GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.invalid
export CARGO_BUILD_JOBS=1 CARGO_NET_OFFLINE=true
unset AV2_WORKERS
cd "$scratch"
git init -q --initial-branch=main sim
mkdir -p sim/src
printf '[package]\nname="civvis"\nversion="0.1.0"\nedition="2021"\n' >sim/Cargo.toml
echo 'pub fn check() {}' >sim/src/lib.rs
git -C sim add .
git -C sim commit -qm simulator
git init -q --initial-branch=main repo
cd repo
git submodule add -q ../sim third_party/CIVVIS
mkdir -p manifests civvis-rl/{scripts,tools/ttm/{tests,examples,src/bin}}
git -C third_party/CIVVIS rev-parse HEAD >manifests/civvis_pin.txt
cp "$scripts"/fetch_civvis.sh civvis-rl/scripts/
cp "$scripts"/av2.sh "$scripts"/av2_build.py civvis-rl/scripts/
echo 'target/' >.gitignore
cd civvis-rl
printf '[workspace]\nmembers=["tools/ttm"]\nresolver="2"\n' >Cargo.toml
cat >tools/ttm/Cargo.toml <<'EOF'
[package]
name="civvis-ttm"
version="0.1.0"
edition="2021"
[features]
v2-lab=[]
[dependencies]
civvis={path="../../../third_party/CIVVIS"}
EOF
for name in protocol causes executor native_paths faith_attack screen_controls refresh menu_trials replay_pairs; do
    echo '#[test] fn check() { civvis::check() }' >"tools/ttm/tests/av2_$name.rs"
done
echo 'fn main() { println!("lab") }' >tools/ttm/src/bin/v2lab.rs
echo 'fn main() { println!("probe") }' >tools/ttm/examples/av2_causes_probe.rs
cargo generate-lockfile --offline
cd ..
git add .
git commit -qm base
rev="$(git rev-parse HEAD)"
run_build() { bash "$scripts/av2.sh" "$@"; }
reject() {
    if run_build "$@" >"$scratch/reject.log" 2>&1; then
        echo "unexpected success: $*" >&2
        exit 1
    fi
}

# T3 starts zsh on macOS. A sourced helper must also work from another directory.
for shell in bash zsh; do
    if command -v "$shell" >/dev/null; then
        "$shell" -c 'source "$1"; cd civvis-rl; av2_build --help >/dev/null' test "$scripts/av2.sh"
        "$shell" -c 'source "$1"; test "$AV2_WORKERS:$RAYON_NUM_THREADS" = 4:1' test "$scripts/av2.sh"
        AV2_WORKERS=2 "$shell" -c 'source "$1"; test "$AV2_WORKERS:$RAYON_NUM_THREADS" = 2:1' test "$scripts/av2.sh"
        if AV2_WORKERS=5 "$shell" -c 'source "$1"' test "$scripts/av2.sh" 2>/dev/null; then
            echo "$shell accepted an invalid worker count" >&2
            exit 1
        fi
    fi
done
one="$scratch/first release"
run_build build "$rev" "$one"
test "$(cat "$one/revision")" = "$rev"
cmp "$one/revision" "$one/integration"
test "$("$one/bin/v2lab")" = lab
test "$("$one/bin/av2_causes_probe")" = probe
test "$(grep -c 'Executable tests/' "$one/build-tests.log")" = 4
cmp "$one/build-tests.log" "$one/build-lab.log"
run_build verify "$rev" "$one"
mv "$one/revision" "$one/was-revision"
reject verify "$rev" "$one"
mv "$one/was-revision" "$one/revision"
printf '%040d\n' 0 >"$one/integration"
reject verify "$rev" "$one"
cp "$one/revision" "$one/integration"
reject build HEAD "$scratch/floating"
reject build "$rev" "$one"
reject build "$rev" "$scratch/narrow" --test av2_causes
reject build "$rev" "$scratch/invalid" --slot ..
reject build "$rev" "$scratch/invalid-profile" --debug --with-interventions
reject build "$rev" "$scratch/narrow-extra" --with-interventions --test av2_protocol
extended="$scratch/extended"
run_build build "$rev" "$extended" --with-interventions
test "$(grep -c 'Executable tests/' "$extended/build-tests.log")" = 9
run_build verify "$rev" "$extended"
python3 - "$extended/build.json" <<'PYTHON'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
meta = json.loads(path.read_text())
assert len(meta["tests"]) == 9
assert set(meta["tests"][4:]) == {"av2_faith_attack", "av2_screen_controls", "av2_refresh", "av2_menu_trials", "av2_replay_pairs"}
meta["tests"].pop()
path.write_text(json.dumps(meta))
PYTHON
reject verify "$rev" "$extended"
run_build verify "$rev" "$one"

# Advancing the author branch cannot change a running guard's source.
echo 'next' >version
git add version
git commit -qm next
next="$(git rev-parse HEAD)"
reject verify "$next" "$one"
export EXPECTED="$rev" WRAPPER="$scripts/av2.sh" SECOND="$scratch/busy" ORIGIN="$PWD"
run_build run "$rev" "$one" bash -ec '
    test "$(git rev-parse HEAD)" = "$EXPECTED"
    test -f tools/ttm/Cargo.toml && test ! -e ../version
    test "$AV2_WORKERS:$RAYON_NUM_THREADS:$PYTHONDONTWRITEBYTECODE" = 4:1:1
    test "$("$CARGO_TARGET_DIR/release/v2lab")" = lab
    # Task 28 reads the integration file, Task 27 reads revision.
    cmp "$AV2_BUILD/integration" "$AV2_BUILD/revision"
    cd "$ORIGIN"
    ! bash "$WRAPPER" build "$EXPECTED" "$SECOND" 2>"$AV2_BUILD/busy"
    grep -q busy "$AV2_BUILD/busy"
'
test ! -e "$SECOND"
AV2_WORKERS=1 run_build run "$rev" "$one" bash -ec 'test "$AV2_WORKERS" = 1'
run_build build "$next" "$scratch/two"
reject verify "$rev" "$one"
grep '"name":"civvis"' "$scratch/two/cargo.jsonl" | grep -q '"fresh":true'
run_build build "$next" "$scratch/debug" --debug --test av2_causes
test "$(grep -c 'Executable tests/' "$scratch/debug/build-tests.log")" = 1
grep -q 'Finished `test` profile' "$scratch/debug/build-tests.log"
run_build verify "$next" "$scratch/two"
run_build run "$next" "$scratch/two" pwd >"$scratch/location"
location="$(cat "$scratch/location")"
touch "$location/foreign-edit"
reject build "$rev" "$scratch/dirty"
test -f "$location/foreign-edit"
rm "$location/foreign-edit"
printf 'changed' >>"$scratch/two/bin/v2lab"
reject verify "$next" "$scratch/two"
reject run "$next" "$scratch/two" touch "$scratch/unexpected"
test ! -e "$scratch/unexpected"

# The manual T3 action freezes HEAD once and reuses its verified bundle.
action="$(python3 - "$project" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    [build] = [s for s in json.load(f)["scripts"] if s["icon"] == "build"]
assert not build["runOnWorktreeCreate"]
print(build["command"])
PY
)"
first="$(bash -c "$action" | tail -1)"
test -s "$first/build.json"
test "$(bash -c "$action" | tail -1)" = "$first"
test "$(cat "$first/revision")" = "$next"
git worktree add -q --detach "$scratch/worker" "$next"
(cd "$scratch/worker" && source civvis-rl/scripts/av2.sh && test "$AV2_WORKERS" = 4)
test "$(cd "$scratch/worker" && bash -c "$action" | tail -1)" = "$first"
# A different candidate can use a second slot without displacing the first.
(cd "$scratch/worker" && run_build build "$rev" "$scratch/parallel" --slot review)
run_build verify "$rev" "$scratch/parallel"
run_build verify "$next" "$first"

# A linked worktree must execute its candidate's own helpers and pin without
# depending on the primary checkout's scripts, pin, or .gitmodules.
echo 'pub fn check() { let _ = 2; }' >"$scratch/sim/src/lib.rs"
git -C "$scratch/sim" commit -qam sim2
sim2="$(git -C "$scratch/sim" rev-parse HEAD)"
(
    cd "$scratch/worker"
    git update-index --cacheinfo "160000,$sim2,third_party/CIVVIS"
    printf '%s\n' "$sim2" >manifests/civvis_pin.txt
    printf '\nprintf "candidate-helper-executed\\n" >&2\n' >>civvis-rl/scripts/av2.sh
    git add manifests/civvis_pin.txt civvis-rl/scripts/av2.sh
    git commit -qm worker-candidate
)
worker_rev="$(git -C "$scratch/worker" rev-parse HEAD)"
# Break the primary checkout's helper scripts while leaving primary at the old pin.
for helper in av2.sh av2_build.py fetch_civvis.sh; do
    printf '#!/usr/bin/env bash\necho "primary helper must not run" >&2\nexit 99\n' \
        >"civvis-rl/scripts/$helper"
done
worker_out="$(cd "$scratch/worker" && bash -c "$action" 2>"$scratch/worker.err" | tail -1)"
grep -q "candidate-helper-executed" "$scratch/worker.err"
test "$(cat "$worker_out/revision")" = "$worker_rev"
test -d "$scratch/repo/.git/civvis-cache/$sim2.git"
python3 - "$worker_out/build.json" "$sim2" "$worker_rev" <<'PY'
import json, sys
meta = json.loads(open(sys.argv[1]).read())
assert meta["pin"] == sys.argv[2] and meta["revision"] == sys.argv[3]
PY
git checkout -- civvis-rl/scripts/av2.sh civvis-rl/scripts/av2_build.py civvis-rl/scripts/fetch_civvis.sh

printf 'changed' >>"$first/bin/av2_causes_probe"
if bash -c "$action" >"$scratch/tamper.log" 2>&1; then
    echo "manual build silently accepted a modified candidate" >&2
    exit 1
fi
echo "AV2 build checks passed"
