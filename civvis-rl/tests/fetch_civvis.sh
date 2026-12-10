#!/usr/bin/env bash
# Exercise the bootstrap script against a small local Git remote.
set -euo pipefail

workspace="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT

upstream="$scratch/upstream"
remote="$scratch/remote.git"
wrapper="$scratch/wrapper"
dest="$scratch/checkouts/CIVVIS"

git init --quiet --initial-branch=main "$upstream"
git -C "$upstream" config user.name Test
git -C "$upstream" config user.email test@example.invalid
mkdir -p "$upstream/docs/eval" "$wrapper"/{civvis-rl/scripts,manifests} "$dest"
touch "$upstream/Cargo.toml" "$upstream/docs/eval/excluded"
git -C "$upstream" add .
git -C "$upstream" commit --quiet -m upstream
git clone --quiet --bare "$upstream" "$remote"
git -C "$remote" config uploadpack.allowFilter true
git -C "$upstream" commit --quiet --allow-empty -m pin
pin="$(git -C "$upstream" rev-parse HEAD)"

cp "$workspace/scripts/fetch_civvis.sh" "$wrapper/civvis-rl/scripts/"
git config -f "$wrapper/.gitmodules" submodule.third_party/CIVVIS.url "file://$remote"
printf '%s\n' "$pin" > "$wrapper/manifests/civvis_pin.txt"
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
bash "$fetch" "$dest"
[[ $(git -C "$dest" rev-parse HEAD) == "$pin" ]]
[[ -f $dest/Cargo.toml && ! -e $dest/docs/eval ]]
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
