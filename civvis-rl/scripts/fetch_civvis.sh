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
# Safe to re-run: exits 0 if DEST is already a checkout at the pin. It never
# deletes, moves or overwrites anything. Settings come only from arguments.
set -euo pipefail

die() { printf 'fetch_civvis: %s\n' "$*" >&2; exit 1; }

(( $# <= 1 )) || die "usage: $0 [DEST]"

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"

pin_file="$root/manifests/civvis_pin.txt"
[[ -r $pin_file ]] || die "cannot read pin file $pin_file"
pin="$(tr -d '[:space:]' < "$pin_file")"
[[ $pin =~ ^[0-9a-f]{40}$ ]] || die "pin '$pin' in $pin_file is not a 40-char lowercase hex SHA"

url="$(git config -f "$root/.gitmodules" submodule.third_party/CIVVIS.url)" \
  || die "no submodule.third_party/CIVVIS.url in $root/.gitmodules"

dest="${1:-$root/third_party/CIVVIS}"

if [[ -d $dest ]]; then
  # Inside an uninitialised submodule dir, git answers for the superproject, so
  # only treat DEST as a checkout if its own toplevel is DEST (physical paths).
  top="$(git -C "$dest" rev-parse --show-toplevel 2>/dev/null || true)"
  if [[ -n $top && "$(cd "$top" && pwd -P)" == "$(cd "$dest" && pwd -P)" ]]; then
    head="$(git -C "$dest" rev-parse --verify --quiet 'HEAD^{commit}' || true)"
    if [[ $head == "$pin" ]]; then
      echo "fetch_civvis: $dest already at pin $pin"
      exit 0
    fi
    die "$dest is a git checkout at ${head:-<no commit>}, not pin $pin; leaving it untouched"
  fi
  [[ -z "$(ls -A "$dest")" ]] \
    || die "$dest exists and is not empty; leaving it untouched (move it aside, then re-run)"
elif [[ -e $dest ]]; then
  die "$dest exists and is not a directory; leaving it untouched"
fi

echo "fetch_civvis: fetching $url @ $pin into $dest"
git clone --filter=tree:0 --no-checkout "$url" "$dest"
git -C "$dest" sparse-checkout set --no-cone '/*' '!/docs/eval/'
# Fetch the pin explicitly so it works even if no branch still contains it.
git -C "$dest" fetch --quiet --filter=tree:0 origin "$pin"
git -C "$dest" -c advice.detachedHead=false checkout --detach "$pin"

head="$(git -C "$dest" rev-parse HEAD)"
[[ $head == "$pin" ]] || die "HEAD is $head after checkout, expected pin $pin"
echo "fetch_civvis: $dest is at pin $pin"
du -sh "$dest"
