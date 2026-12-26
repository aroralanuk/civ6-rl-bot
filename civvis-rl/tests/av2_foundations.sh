#!/usr/bin/env bash
# Use the project Python environment with hypothesis==6.178.0 for Task 15 replay.
# Exercise the production file formats across processes without creating a game.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
root=$(mktemp -d "${TMPDIR:-/tmp}/av2-foundations.XXXXXXXX")
trap 'rm -rf -- "$root"' EXIT
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$PWD/target}"

lab() {
    "$CARGO_TARGET_DIR/debug/v2lab" "$1" --root "$root" --workers 1
}

python -m scripts.av2.custody prepare --root "$root"
python - "$root" <<'PY'
from pathlib import Path
import sys

from scripts.av2.custody import Ledger

root = Path(sys.argv[1])
ledger = Ledger(root)
if not all(ledger.roster.document["roles"].values()):
    raise SystemExit((root / "exposure.md").read_text())
ledger.reconcile()
PY
cargo build --locked -p civvis-ttm --features v2-lab --bin v2lab
lab init
lab check-split > "$root/roundtrip.json"
lab check-custody > "$root/commitment"
python -m scripts.av2.gates historical --root "$root"
python scripts/ttm_report.py results | cmp - results/ttm_coverage.md
for artifact in split.json ledger.jsonl exposure.md protocol.json historical.json; do
    test -f "$root/$artifact" || { echo "missing $artifact" >&2; exit 1; }
done

# Challenge the Rust reader with independently corrupted copies of the real split.
mv "$root/split.json" "$root/original.json"
python - "$root" <<'PY'
from hashlib import sha256
import json
from pathlib import Path
import sys

from scripts.av2 import gates

root = Path(sys.argv[1])
raw = (root / "original.json").read_bytes()
split = json.loads(raw)
if json.loads((root / "roundtrip.json").read_bytes()) != split:
    raise SystemExit("Rust changed the split")
if (root / "commitment").read_text().strip() != sha256(raw).hexdigest():
    raise SystemExit("Rust and Python disagree on the ledger commitment")
fixtures = root / "fixtures"
run = json.loads((fixtures / "run.json").read_bytes())
if run["split_sha256"] != sha256((fixtures / "split.json").read_bytes()).hexdigest():
    raise SystemExit("The synthetic run must use the same split hash convention")
rosters = {"P-A": [760001], "P-C": [760001]}
keys = [json.loads(line) for line in (fixtures / "pilot.jsonl").read_text().splitlines()]
if {gates._validate_case(key, rosters)[0] for key in keys} != set(rosters):
    raise SystemExit("Rust pilot keys did not round trip through the stats reader")
for key, bad in (("schema", "av2.fixture/1"), ("policy_sha256", "invalid")):
    (root / f"{key}.json").write_text(json.dumps({**split, key: bad}))
def write_split(path):
    path.write_text(json.dumps(split, sort_keys=True, separators=(",", ":")) + "\n")

roles = split["roles"]
# Still disjoint and within the train ranges, but no longer coordinator-approved.
roles["screen1"], roles["screen2"] = roles["screen2"], roles["screen1"]
write_split(root / "reassigned.json")
roles["screen1"], roles["screen2"] = roles["screen2"], roles["screen1"]
roles["engineering"] = sorted([*roles["engineering"], roles["calibration"][0]])
write_split(root / "overlap.json")
PY
reject() {
    status=0
    lab "$1" > "$root/rejection.log" 2>&1 || status=$?
    if [[ $status != 2 ]] || ! grep -q '^v2lab: ' "$root/rejection.log"; then
        cat "$root/rejection.log" >&2
        echo "expected validation error for $2, got status $status" >&2
        exit 1
    fi
}
for fault in schema policy_sha256 overlap; do
    cp "$root/$fault.json" "$root/split.json"
    reject check-split "$fault"
done
cp "$root/reassigned.json" "$root/split.json"
lab check-split > /dev/null
reject check-custody reassignment
mv "$root/original.json" "$root/split.json"
mv "$root/exclusions.json" "$root/original.json"
echo '{}' > "$root/exclusions.json"
reject check-custody exclusions
mv "$root/original.json" "$root/exclusions.json"
mv "$root/ledger.jsonl" "$root/original.jsonl"
echo '{}' > "$root/ledger.jsonl"
reject check-custody ledger
mv "$root/original.jsonl" "$root/ledger.jsonl"
lab check-custody
echo 'AV2 foundations OK'
