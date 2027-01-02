#!/usr/bin/env bash
# Exercise the bootstrap script against a small local Git remote.
set -euo pipefail
# The AV2 shell disables lazy fetches. This fixture explicitly tests them,
# including a cold checkout, against a file-only remote.
unset GIT_NO_LAZY_FETCH
export GIT_ALLOW_PROTOCOL=file

workspace="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT

upstream="$scratch/upstream"
remote="$scratch/remote.git"
wrapper="$scratch/wrapper"
dest="$wrapper/third_party/CIVVIS"

git init --quiet --initial-branch=main "$upstream"
git -C "$upstream" config user.name Test
git -C "$upstream" config user.email test@example.invalid
mkdir -p "$upstream/docs"/{eval,gene_screens/fires,performance} "$wrapper"/{civvis-rl/scripts,manifests} "$dest"
touch "$upstream/Cargo.toml"
printf 'large evaluation fixture\n' > "$upstream/docs/eval/excluded"
touch "$upstream/docs/gene_screens"/{batch.json,fires/trace.jsonl,fires/batch.tar.gz,notes.md}
touch "$upstream/docs/performance"/{run.json,events.jsonl.gz,notes.md} "$upstream/docs/civ6_ladder.json"
git -C "$upstream" add .
git -C "$upstream" commit --quiet -m upstream
git clone --quiet --bare "$upstream" "$remote"
git -C "$remote" config uploadpack.allowFilter true
git -C "$upstream" commit --quiet --allow-empty -m pin
pin="$(git -C "$upstream" rev-parse HEAD)"

cp "$workspace/scripts/fetch_civvis.sh" "$wrapper/civvis-rl/scripts/"
git init --quiet --initial-branch=main "$wrapper"
git config -f "$wrapper/.gitmodules" submodule.third_party/CIVVIS.path third_party/CIVVIS
git config -f "$wrapper/.gitmodules" submodule.third_party/CIVVIS.url "file://$remote"
printf '%s\n' "$pin" > "$wrapper/manifests/civvis_pin.txt"
git -C "$wrapper" add .gitmodules manifests civvis-rl
git -C "$wrapper" update-index --add --cacheinfo "160000,$pin,third_party/CIVVIS"
git -C "$wrapper" -c user.name=Test -c user.email=test@example.invalid commit --quiet -m wrapper
fetch="$wrapper/civvis-rl/scripts/fetch_civvis.sh"

if bash "$fetch" "$dest"; then
  echo "fetch unexpectedly succeeded before the pin was available" >&2
  exit 1
fi
if [[ ! -d $dest || -n $(ls -A "$dest") ]]; then
  echo "failed fetch changed the empty destination" >&2
  exit 1
fi

git -C "$upstream" push --quiet "$remote" HEAD:main
# Parallel tasks starting from an empty cache should share the first download.
bash "$fetch" "$dest" > "$scratch/first.log" &
first=$!
peer_status=0
bash "$fetch" "$scratch/peer" > "$scratch/peer.log" || peer_status=$?
wait "$first"
[[ $peer_status == 0 ]]
[[ $(grep -h '^fetch_civvis: fetching ' "$scratch/"*.log | wc -l) -eq 1 ]]
[[ $(git -C "$scratch/peer" rev-parse HEAD) == "$pin" ]]
[[ $(git -C "$dest" rev-parse HEAD) == "$pin" ]]
[[ -f $dest/Cargo.toml && ! -e $dest/docs/eval ]]
[[ -f $dest/docs/gene_screens/batch.json && -f $dest/docs/performance/events.jsonl.gz ]]
bash "$fetch" "$dest"

printf '# local edit\n' > "$dest/Cargo.toml"
if bash "$fetch" "$dest"; then
  echo "fetch accepted a tracked edit at the pin" >&2
  exit 1
fi
[[ $(cat "$dest/Cargo.toml") == '# local edit' ]]

git clone --quiet --no-checkout "file://$remote" "$scratch/no-checkout"
if bash "$fetch" "$scratch/no-checkout"; then
  echo "fetch accepted a pinned repository with an empty working tree" >&2
  exit 1
fi

# A separate task must work offline and see only the committed, sparse source.
task="$scratch/task worktree"
git -C "$wrapper" worktree add --quiet --detach "$task" HEAD
mv "$remote" "$scratch/offline.git"
touch "$dest/local-only"
module="$task/third_party/CIVVIS"
CIVVIS_SKIP_REPORTS=1 bash "$task/civvis-rl/scripts/fetch_civvis.sh"
[[ $(git -C "$module" rev-parse HEAD) == "$pin" ]]
[[ $(git -C "$module" remote get-url origin) == "file://$remote" ]]
[[ -f $module/Cargo.toml && ! -s $module/Cargo.toml ]]
[[ ! -e $module/docs/eval && ! -e $module/local-only ]]
[[ -f $module/docs/gene_screens/notes.md && -f $module/docs/performance/notes.md ]]
[[ -f $module/docs/civ6_ladder.json ]]
[[ ! -e $module/docs/gene_screens/batch.json && ! -e $module/docs/gene_screens/fires/trace.jsonl ]]
[[ ! -e $module/docs/gene_screens/fires/batch.tar.gz ]]
[[ ! -e $module/docs/performance/run.json && ! -e $module/docs/performance/events.jsonl.gz ]]
[[ -z $(git -C "$task" status --porcelain --ignore-submodules=none) ]]
printf '# task edit\n' > "$module/Cargo.toml"
[[ $(cat "$dest/Cargo.toml") == '# local edit' ]]

# A cached pin cannot satisfy a different revision while upstream is offline.
git -C "$upstream" rev-parse HEAD^ > "$task/manifests/civvis_pin.txt"
if bash "$task/civvis-rl/scripts/fetch_civvis.sh" "$scratch/other-pin"; then
  echo "fetch reused a different pin" >&2
  exit 1
fi
[[ ! -e $scratch/other-pin ]]

# Older installations have a primary checkout but no dedicated object cache.
mv "$wrapper/.git/civvis-cache" "$scratch/old-cache"
bash "$fetch" "$scratch/from-main"
[[ -f $scratch/from-main/Cargo.toml && ! -s $scratch/from-main/Cargo.toml ]]
[[ ! -e $scratch/from-main/local-only && ! -e $scratch/from-main/docs/eval ]]

# Neither local clone should depend on the original cache or staging path.
mv "$scratch/offline.git" "$remote"
[[ $(git -C "$module" show HEAD:docs/eval/excluded) == 'large evaluation fixture' ]]
