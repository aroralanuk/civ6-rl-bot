#!/usr/bin/env bash
# Offline integration test for Tasks 25–27. Only use copies of closed data.
# Run with the project Python environment and a clean, pinned v2-lab binary.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
archives=${AV2_ARTIFACTS:-"$PWD/../artifacts/action_v2"}
lab=${1:-"${CARGO_TARGET_DIR:-$PWD/target}/debug/v2lab"}
test -x "$lab" || { echo "expected a built v2lab at $lab" >&2; exit 1; }
export PYTHONDONTWRITEBYTECODE=1
unset AV2_WORKERS
controls="$archives/34e139886c4f7ac6385ae4a269bc42e0f0ef9154c37c04bc27928899058521ef"
panel="$archives/6530ca21e623638bd36abc85be6cae883f3b6c2fb056d0829160b0c01ebdc5c1"
proof="$archives/457ab36d6c7362715bdc5cbf5b8ba08b358c967075db8a1c5afd5e15adb05bac"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/av2-binding.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
root="$tmp/attempt"
mkdir -p "$root/controls" "$root/reference"
cp "$panel"/{protocol.json,split.json,exclusions.json,ledger.jsonl} "$root/"
(cd "$root" && shasum -a 256 protocol.json > protocol.sha256)
cp "$controls"/controls/{pairs,witnesses}.jsonl "$root/controls/"
cp "$panel"/reference/{pairs.jsonl,first.jsonl,capabilities.json} "$root/reference/"
for spec in "$panel"/reference/*/run.json; do
    run=$(basename "$(dirname "$spec")")
    mkdir "$root/reference/$run"
    cp "$spec" "$root/reference/$run/"
done

# First require the actual unresolved list, then the reviewed receipt. Both
# hashes below belong to these frozen inputs, never to a future campaign.
status=0
python -m scripts.av2.causes --root "$root" --reference-check > "$tmp/unresolved" || status=$?
test "$status" = 2
cmp "$tmp/unresolved" results/action_v2/reference-6530ca21e623/unresolved.json
cp -R "$proof/boundary-01" "$root/visibility"
python -m scripts.av2.causes --root "$root" --bind > "$tmp/binding"
grep -Fxq 14a39962d8e9e5d472717b0f86acdba8d1ea0a38cf54344426028c698e92285f "$tmp/binding"
python -O -m scripts.av2.causes --root "$root" --schedule > "$tmp/starts"
test "$(wc -l < "$tmp/starts")" -eq 600
printf '%s  %s\n' 22f5e7fc17264c3133a97ee9d83d6d098398052a567ec8e58d44f0049e6824fb "$tmp/starts" | shasum -a 256 -c -

# The plan digest includes the local binary. It is intentionally build-specific.
check_plan() {
    "$lab" check-causes --root "$root" --workers 1
}
check_plan > "$tmp/run"
test "$(wc -l < "$tmp/run")" -eq 1
grep -Ex '^[a-f0-9]{64}$' "$tmp/run"
# Check the actual run.json bytes through the reporting reader before any
# reservation. In particular this binds the M vocabulary, design and binary.
AV2_WORKERS=2 "$lab" check-causes --root "$root" --workers 1 --format json > "$tmp/preview.json"
printf '%s  %s\n' "$(cat "$tmp/run")" "$tmp/preview.json" | shasum -a 256 -c -
python -O -m scripts.av2.causes --root "$root" --workers 1 --check-plan "$tmp/preview.json" "$lab" > "$tmp/checked"
cmp "$tmp/run" "$tmp/checked"
"$lab" check-causes --root "$root" --format json > "$tmp/parallel.json"
python -O -m scripts.av2.causes --root "$root" --check-plan "$tmp/parallel.json" "$lab" > "$tmp/parallel"
printf '%s  %s\n' "$(cat "$tmp/parallel")" "$tmp/parallel.json" | shasum -a 256 -c -
AV2_WORKERS=2 "$lab" check-causes --root "$root" --format json > "$tmp/half.json"
AV2_WORKERS=2 python -O -m scripts.av2.causes --root "$root" --check-plan "$tmp/half.json" "$lab" > "$tmp/half"
printf '%s  %s\n' "$(cat "$tmp/half")" "$tmp/half.json" | shasum -a 256 -c -
python - "$tmp/preview.json" "$tmp/parallel.json" "$tmp/half.json" <<'PY'
import json, sys
one, four, two = (json.load(open(path)) for path in sys.argv[1:])
if one["workers"] != 1 or dict(one, workers=4) != four or dict(one, workers=2) != two:
    raise SystemExit("parallel preview changed the registered experiment")
PY
test ! -e "$root/causes"
check_rejection() {
    local rc=0
    check_plan > "$tmp/out" 2> "$tmp/err" || rc=$?
    test "$rc" = 2
    test ! -s "$tmp/out"
    grep -F "$1" "$tmp/err"
}
# A forged report is still rejected if the sender updates the input receipt.
cp "$root/causes-inputs.json" "$tmp/bound"
python - "$root" <<'PY'
from pathlib import Path
import hashlib, json, sys

root = Path(sys.argv[1])
name = "visibility/report.json"
report = root / name
receipt = root / "causes-inputs.json"
proof = json.loads(report.read_bytes())
proof["results"][0]["orders"] = 1
report.write_text(json.dumps(proof))
bound = json.loads(receipt.read_bytes())
bound[name] = hashlib.sha256(report.read_bytes()).hexdigest()
receipt.write_text(json.dumps(bound))
PY
check_rejection 'missing or changed Task 26 visibility proof'
cp "$tmp/bound" "$root/causes-inputs.json"
cp "$proof/boundary-01/report.json" "$root/visibility/report.json"

# The reader must also check the batch at the point it is consumed, before
# reaching the whole-stream digest check at EOF.
python - "$root/reference/first.jsonl" <<'PY'
from pathlib import Path
import json, sys

path = Path(sys.argv[1])
lines = path.read_bytes().splitlines(keepends=True)
for i, line in enumerate(lines):
    event = json.loads(line)
    if event["status"] == "first_board_difference":
        event["order_offset"] += 1
        lines[i] = json.dumps(event).encode() + b"\n"
        path.write_bytes(b"".join(lines))
        break
else:
    raise SystemExit("missing boundary fixture")
PY
check_rejection 'unreviewed reference board difference'
test ! -e "$root/causes"
cmp "$root/ledger.jsonl" "$panel/ledger.jsonl"
echo 'Verified the frozen attribution inputs without writing a shard or changing the ledger.'
