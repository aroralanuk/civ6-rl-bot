#!/usr/bin/env bash
# Materialise the pinned CIVVIS source tree cheaply and reproducibly.
#
# A full submodule clone downloads tens of GiB of history. Reuse Git objects
# across worktrees, but give each task its own index and sparse working files.
# On a cold start fetch commit history without trees, then just the sparse pin.
#
# Usage: civvis-rl/scripts/fetch_civvis.sh [DEST]
#   DEST defaults to <repo>/third_party/CIVVIS, i.e. it fills the submodule path
#   that a superproject clone made without --recurse-submodules leaves empty.
#   CIVVIS_SKIP_REPORTS=1 omits archived simulator measurements in new T3 tasks.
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

# Local clones hardlink Git objects where possible but don't inherit partial
# clone settings. Resolve any missing objects from upstream, even after the
# source worktree has been removed.
clone_local() {
  local source=$1 target=$2
  shift 2
  git clone --quiet --no-checkout "$@" -- "$source" "$target"
  local git_target=(git -C "$target")
  if [[ " $* " == *" --bare "* ]]; then
    git_target=(git --git-dir="$target")
  fi
  "${git_target[@]}" remote set-url origin "$url"
  "${git_target[@]}" config remote.origin.promisor true
  "${git_target[@]}" config remote.origin.partialclonefilter tree:0
}

(( $# <= 1 )) || die "usage: $0 [DEST]"

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"

pin_file="$root/manifests/civvis_pin.txt"
[[ -r $pin_file ]] || die "cannot read pin file $pin_file"
pin="$(tr -d '[:space:]' < "$pin_file")"
[[ $pin =~ ^[0-9a-f]{40}$ ]] || die "pin '$pin' in $pin_file is not a 40-char lowercase hex SHA"

url="$(git config -f "$root/.gitmodules" submodule.third_party/CIVVIS.url)" \
  || die "no submodule.third_party/CIVVIS.url in $root/.gitmodules"

common="${CIVVIS_COMMON_DIR:-$(git -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)}"
if [[ $url == ./* || $url == ../* ]]; then
  origin_base="$(git -C "$root" config --get remote.origin.url 2>/dev/null || true)"
  if [[ -n $origin_base && -d $origin_base/$url ]]; then
    url="$(cd -- "$origin_base" && cd -- "$(dirname -- "$url")" && pwd -P)/$(basename -- "$url")"
  elif [[ -n $common && -d $common/../$url ]]; then
    url="$(cd -- "$common/.." && cd -- "$(dirname -- "$url")" && pwd -P)/$(basename -- "$url")"
  fi
fi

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

cache="$common/civvis-cache/$pin.git"
main="$common/../third_party/CIVVIS"
seed=""
if [[ -n $common && -d $cache ]]; then
  seed="$cache"
elif [[ -n ${CIVVIS_SEED_DIR:-} && -e $CIVVIS_SEED_DIR/.git && $(git -C "$CIVVIS_SEED_DIR" rev-parse --verify --quiet HEAD 2>/dev/null || true) == "$pin" ]]; then
  seed="$CIVVIS_SEED_DIR"
elif [[ -n $common && -e $main/.git && $(git -C "$main" rev-parse --verify --quiet HEAD 2>/dev/null || true) == "$pin" ]]; then
  # Existing installations already have the objects. Ignore all working files.
  seed="$main"
elif [[ -n $common ]]; then
  if [[ ! -d $cache ]]; then
    # Serialize only cold starts. The shell holds the lock until it exits.
    mkdir -p -- "$common/civvis-cache"
    exec 9>"$cache.lock"
    if command -v flock >/dev/null; then
      flock 9
    else
      # macOS ships without the flock utility.
      python3 -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_EX)'
    fi
  fi
  [[ ! -d $cache ]] || seed="$cache"
fi

if [[ -n $seed ]]; then
  echo "fetch_civvis: reusing $pin from $seed"
  clone_local "$seed" "$checkout"
else
  echo "fetch_civvis: fetching $url @ $pin into $dest"
  git init --quiet "$checkout"
  git -C "$checkout" remote add origin "$url"
  git -C "$checkout" fetch --quiet --no-tags --filter=tree:0 origin "$pin"
fi
patterns=('/*' '!/docs/eval/')
if [[ ${CIVVIS_SKIP_REPORTS:-0} == 1 ]]; then
  # Keep the Markdown notes and all build inputs. Only the simulator's own
  # historical analysis tools need these reports.
  for dir in gene_screens performance; do
    patterns+=("!/docs/$dir/**/*.json" "!/docs/$dir/**/*.jsonl" "!/docs/$dir/**/*.gz")
  done
fi
git -C "$checkout" sparse-checkout set --no-cone "${patterns[@]}"
git -C "$checkout" -c advice.detachedHead=false checkout --detach "$pin"
at_pin "$checkout" || die "checkout did not produce clean CIVVIS source at $pin"

# A linked worktree can be the first to fetch the pin. Keep its objects even
# after the task is removed. Publish only a complete clone, as for DEST below.
if [[ -n $common && -z $seed && ! -e $cache ]]; then
  clone_local "$checkout" "$staging/cache.git" --bare
  mv -- "$staging/cache.git" "$cache"
fi

# Move by basename into the parent so Git's empty submodule directory can be
# replaced by a single rename. A concurrent fetch may have already done it.
if ! mv -- "$checkout" "$parent/"; then
  at_pin "$dest" || die "cannot install checkout at $dest"
fi
echo "fetch_civvis: $dest is at pin $pin"
du -sh "$dest"
