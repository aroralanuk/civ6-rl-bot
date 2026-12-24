#!/usr/bin/env bash
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
python=$(python -c 'import sys; print(sys.executable)')
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT

run() {
    RAYON_NUM_THREADS=$1 "$python" "$here/rollout_hashes.py" \
        --seeds 400000..400050 --out "$tmp/$2" --check-refusals
}

run 1 a &
a=$!
run 8 b &
b=$!
(cd / && run 5 c) &
c=$!
status=0
for pid in "$a" "$b" "$c"; do
    wait "$pid" || status=$?
done
if (( status )); then exit "$status"; fi

[[ $(wc -l < "$tmp/a") -eq 50 ]]
cmp "$tmp/a" "$tmp/b"
cmp "$tmp/a" "$tmp/c"
echo 'DETERMINISM OK 50 episodes (threads 1/8/5, 3 processes)'
