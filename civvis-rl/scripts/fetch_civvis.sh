#!/usr/bin/env bash
# Materialise the pinned CIVVIS source tree cheaply and reproducibly.
#
# The full CIVVIS repository is ~30 GB, so `git submodule update --init` is far
# too heavy. Instead: a treeless clone (commits only), a sparse checkout that
# drops docs/eval/ (~617 MB of eval data the build does not need), and a
# detached checkout of the commit in manifests/civvis_pin.txt. Total on disk
# (git dir + working tree) stays under 1 GB.
#
# Usage: civvis-rl/scripts/fetch_civvis.sh [DEST]
#   DEST defaults to <repo>/third_party/CIVVIS, i.e. it fills the submodule path
#   that a superproject clone made without --recurse-submodules leaves empty.
# A clean checkout at the pin is reused. A failed fetch leaves DEST untouched.
set -euo pipefail

die() { printf 'fetch_civvis: %s\n' "$*" >&2; exit 1; }

at_pin() {
  local dir=$1 top changes
  # Git can answer for the superproject from an uninitialised submodule.
  top="$(git -C "$dir" rev-parse --show-toplevel 2>/dev/null)" &&
    [[ $top -ef $dir && $(git -C "$dir" rev-parse --verify --quiet HEAD) == "$pin" ]] &&
    changes="$(git --no-optional-locks -C "$dir" status --porcelain=v1 --untracked-files=no)" &&
    [[ -z $changes ]]
}

(( $# <= 1 )) || die "usage: $0 [DEST]"

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"

pin_file="$root/manifests/civvis_pin.txt"
[[ -r $pin_file ]] || die "cannot read pin file $pin_file"
pin="$(tr -d '[:space:]' < "$pin_file")"
[[ $pin =~ ^[0-9a-f]{40}$ ]] || die "pin '$pin' in $pin_file is not a 40-char lowercase hex SHA"

url="$(git config -f "$root/.gitmodules" submodule.third_party/CIVVIS.url)" \
  || die "no submodule.third_party/CIVVIS.url in $root/.gitmodules"

dest="${1:-$root/third_party/CIVVIS}"

if at_pin "$dest"; then
  echo "fetch_civvis: $dest already at pin $pin"
  exit 0
fi
if [[ -d $dest && ! -L $dest ]]; then
  contents="$(ls -A -- "$dest")"
  [[ -z $contents ]] || die "$dest must be empty or a clean checkout at $pin"
  dest="$(cd -- "$dest" && pwd -P)"
elif [[ -e $dest || -L $dest ]]; then
  die "$dest exists and is not a regular directory"
fi

parent="$(dirname -- "$dest")"
name="$(basename -- "$dest")"
mkdir -p -- "$parent"
parent="$(cd -- "$parent" && pwd -P)"
dest="$parent/$name"
staging="$(mktemp -d "$parent/.civvis-fetch.XXXXXXXX")"
trap 'rm -rf -- "$staging"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
checkout="$staging/$name"

echo "fetch_civvis: fetching $url @ $pin into $dest"
git clone --filter=tree:0 --no-checkout -- "$url" "$checkout"
git -C "$checkout" sparse-checkout set --no-cone '/*' '!/docs/eval/'
git -C "$checkout" fetch --quiet --filter=tree:0 origin "$pin"
git -C "$checkout" -c advice.detachedHead=false checkout --detach "$pin"
at_pin "$checkout" || die "checkout did not produce clean CIVVIS source at $pin"

# Move by basename into the parent so Git's empty submodule directory can be
# replaced by a single rename. A concurrent fetch may have already done it.
if ! mv -- "$checkout" "$parent/"; then
  at_pin "$dest" || die "cannot install checkout at $dest"
fi
echo "fetch_civvis: $dest is at pin $pin"
du -sh "$dest"
