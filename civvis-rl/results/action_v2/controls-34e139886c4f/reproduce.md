# Reproduce the controls

## With the local archives

Use the clean `checked_release` revision and simulator in the manifest, the Python setup in the [execution checklist](../../../../tasks/todo.md), the original [Task 24 archive](../reproduce-2e0f66d00ae4/README.md) and a free diagnostic slot. Set `ARCHIVE` to the absolute local Task 25 archive directory. Run from `civvis-rl/`. These commands execute the two test binaries in order with a fresh engineering reservation, then reserve ten starts per development map. The coordinator verifies the observed constructor sequence for each map even when worker order differs.

```bash
set -eu
export ARCHIVE="${ARCHIVE:?Set ARCHIVE to the Task 25 archive}"
export PYTHONPATH=. RAYON_NUM_THREADS=1 CARGO_BUILD_JOBS=3
export RUN=$(mktemp -d)
export V=$(mktemp -d)
mkdir "$V/fog"
cp "$ARCHIVE"/coordinator/fog/{build.py,visibility.rs,probe.py,check_evidence.py} "$V/fog/"
cp "$ARCHIVE"/coordinator/audit_diagnosed.py "$V/"
export CHILD="$ARCHIVE/source-review"
export HAND="$CHILD/task25/handoff-01"
cp "$ARCHIVE"/coordinator/{guard25.py,compare_controls.py,audit25.py,resume.py,integration} "$V/"
test "$(git rev-parse HEAD)" = "$(cat "$V/integration")"
python -m scripts.av2.custody prepare --root "$RUN"
cargo test --locked --release -p civvis-ttm --features v2-lab \
  --test av2_controls --test av2_protocol --no-run > "$V/build-tests.log" 2>&1
python "$V/guard25.py" engineering
python "$V/audit25.py" fixtures
python "$V/guard25.py" dev
python -m scripts.av2.custody prepare --root "$V/fog/study"
python "$V/fog/build.py"
python "$V/fog/probe.py" visibility-01
python "$V/fog/check_evidence.py" visibility-01
python "$V/audit_diagnosed.py" diagnosed
python "$V/compare_controls.py" --pairs "$RUN/controls/pairs.jsonl"
python "$V/resume.py"
python -m scripts.av2.custody reconcile --root "$RUN"
```

The separate `audit25.py dev` check for full state equality is expected to fail. The diagnostic checks the original discrepancies against the new paired visibility evidence and retains the failure. The independent witness check requires the two changed keys, exact before and after hashes, common orders and zero unexplained drift after grouping. Each newly diagnosed game needs two additional starts. The clean resume runs after all complete shards pass verification.

The retained macOS coordinator uses `sysctl` and `pmset` for host metadata. It checks the reviewed split, committed source, fixed test counts, matching release features and exact Task 24 reference files. Stop on any mismatch. Preserve interrupted attempts and reconcile actual starts before reserving further work. A new run can change build and timing stamps. The game summaries and replay requirements stay fixed.

## Repeat without either archive

The commands below reproduce the development panel from the repository alone. Use the clean source revision in [run.json](run.json) and the Python setup in the execution checklist and a free diagnostic slot. They check the two recorded reconstruction failures and omit the comparison against the separate Task 24 archive and the additional four-start experiment. The Rust runner verifies N0, N, U and the full logs. This second check compares the successful batch summaries with the unchanged Task 16 file and accounts for the physical starts.

```bash
set -eu
export RUN=$(mktemp -d)
cargo build --locked --release -p civvis-ttm --features v2-lab --bin v2lab
python -m scripts.av2.custody prepare --root "$RUN"
target/release/v2lab init --root "$RUN" --workers 4
target/release/v2lab check-custody --root "$RUN" --workers 4
python - <<'PY'
from collections import defaultdict
import hashlib, json, os, pathlib, re, subprocess
from scripts.av2 import baseline, custody, gates
if not __debug__:
    raise RuntimeError("enable Python assertions")
r = pathlib.Path(os.environ["RUN"])
ledger = baseline.campaign(r)
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def rows(p):
    return list(gates.read_jsonl(p))
build = json.loads((r / "protocol.json").read_bytes())["initializer"]
exe = pathlib.Path("target/release/v2lab")
assert build["clean"] and build["submodule_clean"] and build["profile"] == "release"
assert build["repo_commit"] == "fcad0038df6847c8e28be5daed9e92ff0966734a" and build["binary_sha256"] == digest(exe)
assert digest(r / "split.json") == "b27ea41f81635dc7efaed82a86c68cacec6029724af9918773729c7bd318aa75" and not (r / "controls").exists()
hist = pathlib.Path("results/ttm_basic_t250.jsonl")
assert digest(hist) == "a969d5d509ed6fb4ad84b79bf9e08ab84f9eec1afe78839dc0ce2589bb5805ea"
keys = [(s, i) for s in ledger.roster.document["roles"]["dev"] for i in (0, 1)]
def key(row):
    return row["seed"], row["seat"]
reference = {key(row): row["native"] for row in rows(hist) if row["fog_honest"]}
assert sorted(reference) == keys
stages = [(i, x) for i in (0, 1) for x in ("N0", "N", "U", "replay-N", "replay-U")]
plans = {s: stages for s, _ in keys}
for seed in plans:
    ledger.reserve(f"task25/dev/{seed}", [custody.Use("dev", seed) for _ in stages])
with (r / "stdout.jsonl").open("xb") as out, (r / "stderr.log").open("xb") as err:
    rc = subprocess.run([exe, "controls", "--root", r, "--workers", "4"], stdout=out, stderr=err).returncode
seen = defaultdict(list)
errors = []
for line in (r / "stderr.log").read_text().splitlines():
    match = re.fullmatch(r"av2_controls start (\d+) ([\w-]+) seat=(\d) fog=true", line)
    if match:
        seed, stage, seat = match.groups()
        seen[int(seed)].append((int(seat), stage))
    else:
        errors.append(line)
for seed, actual in seen.items():
    if actual == plans.get(seed):
        ledger.actual(f"task25/dev/{seed}", [custody.Use("dev", seed) for _ in actual])
assert rc == 0 and seen == plans and not errors
ledger.reconcile()
pairs = rows(r / "stdout.jsonl")
assert [key(row["key"]) for row in pairs] == keys
assert sum(row["coverage"]["decisions"] for row in pairs) == 830914
def exact(value):
    return json.dumps(value, sort_keys=True, allow_nan=False)
diagnostics = set()
for row in pairs:
    assert exact(row["native"]) == exact(row["ttm"]) == exact(reference[key(row["key"])])
    assert row["native_detail"]["counters"]["n0_equal"] == 1
    u = row["ttm_detail"]["counters"]
    assert u["replay_refusals"] == u["replay_skips"] == 0
    for side in ("native_detail", "ttm_detail"):
        c = row[side]["counters"]
        assert c["full_log_replayed"] == 1
        if c["full_log_game_drift"] or c["full_log_view_without_notes_drift"]:
            diagnostics.add((key(row["key"]), side))
assert diagnostics == {((10009, 0), side) for side in ("native_detail", "ttm_detail")}
[run] = (r / "controls").glob("*/run.json")
assert digest(run) == run.parent.name
witnesses = []
for seed in plans:
    witnesses.extend(rows(run.parent / str(seed) / "events.jsonl"))
replays = [e for e in witnesses if e["status"] == "full_log_replay"]
assert len(replays) == 200 and all(e["error"] is None for e in replays)
fog = {(key(e["key"]), e["arm"]) for e in replays
       if any(d["field"] == "fog_memory" for d in e["resources"])}
assert fog == {((10033, 0), arm) for arm in ("N", "U")}
print("100 summaries matched. The two full-log state failures reproduced.")
PY
```
