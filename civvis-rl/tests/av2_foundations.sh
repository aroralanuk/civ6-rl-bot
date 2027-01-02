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

from scripts.av2 import baseline
from scripts.av2.custody import Ledger

root = Path(sys.argv[1])
ledger = Ledger(root)
if not all(ledger.roster.document["roles"].values()):
    raise SystemExit((root / "exposure.md").read_text())
ledger.reconcile()
if baseline.campaign(root).roster.split_hash != ledger.roster.split_hash:
    raise SystemExit("Task 24 must bind the reviewed campaign before creating games")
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
python - "$root" "$CARGO_TARGET_DIR/debug/v2lab" <<'PY'
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from scripts.av2 import custody

root, binary = map(Path, sys.argv[1:])
original = (root / "split.json").read_bytes()
audit = (root / "exclusions.json").read_bytes()
split = json.loads(original)

def install(name, doc, evidence):
    # Rewrite both commitments. A valid hash alone never authorizes a role.
    path = root / name
    path.mkdir()
    data = custody._encode({**doc, "exclusions_sha256": sha256(evidence).hexdigest()}) + b"\n"
    (path / "split.json").write_bytes(data)
    (path / "exclusions.json").write_bytes(evidence)
    (path / "ledger.jsonl").write_bytes(custody._header(sha256(data).hexdigest()))
    return path

def compare(path, allow):
    try:
        custody.Roster.load(path)
    except ValueError:
        accepted = False
    else:
        accepted = True
    result = subprocess.run([binary, "check-custody", "--root", path], capture_output=True)
    if accepted != allow or result.returncode != (0 if allow else 2):
        raise SystemExit(f"{path.name} expected {allow}, Python {accepted}, Rust {result}")

unknown = custody._encode({"source": "unknown", "denied": split["roles"]["pilot"][:1]}) + b"\n"
compare(install("unknown", split, unknown), False)
compare(install("reassigned", json.loads((root / "reassigned.json").read_bytes()), audit), False)
exclusions = json.loads(audit)
exclusions["denied"] = sorted([*exclusions["denied"], split["roles"]["pilot"][0]])
compare(install("denied", split, custody._encode(exclusions) + b"\n"), False)
controls = {**split, "roles": custody.allocate(set(), verified=False)}
path = install("controls", controls, unknown)
compare(path, True)
ledger = custody.Ledger(path)
uses = [custody.Use("dev", 10000)]
ledger.reserve("pair ★", uses)
compare(path, True)
ledger.actual("pair ★", uses)
compare(path, True)
file = path / "ledger.jsonl"
saved = file.read_bytes()
file.write_bytes(saved[:-1] + b" \n")
compare(path, False)
for key in ("unexpected", "", "   ", None):
    file.write_bytes(saved)
    try:
        ledger.actual(key, uses)
    except ValueError:
        pass
    else:
        raise AssertionError("accepted an unplanned actual report")
    compare(path, False)
compare(install("raw-replay", controls, b'{"source":"unknown","denied":[],"replay":null}\n'), False)

for name, seed, actual, tail in [
    ("foreign", 100123, 100123, b""),
    ("mismatch", 10000, 10001, b""),
    ("partial", 10000, 10000, b"{"),
    ("spent", 10000, 10000, b'{"event":"spent"}\n'),
]:
    path = install(name, controls, unknown)
    file = path / "ledger.jsonl"
    line = file.read_bytes()
    with file.open("ab") as stream:
        for event, number in [("plan", seed), ("actual", actual)]:
            row = dict(role="dev", seed=number, row=None, episode=None, kind="game")
            line = custody._encode(dict(event=event, id="pair", uses=[row],
                                        previous=sha256(line).hexdigest())) + b"\n"
            stream.write(line)
        stream.write(tail)
    compare(path, False)
PY
echo 'AV2 foundations OK'
