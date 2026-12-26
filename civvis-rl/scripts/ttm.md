# Reproduce the teacher-through-menu comparison

Use a clean checkout with the pinned CIVVIS submodule and the Python and NumPy versions from this project. Run the commands below from `civvis-rl`. For a quick check, use the committed records without launching any games.

```sh
cargo test --locked -p civvis-ttm
python scripts/ttm_stats.py --selftest
python scripts/ttm_report.py results | cmp - results/ttm_coverage.md
python -m pytest -q tests/python/test_ttm.py
```

## Source and data

The original December 12 recordings (build `75e866f024f61b84`, archived in Git at `d50eca2`) predate the change to automatic policy orders in `b44471b`. Never mix those records with this rerun. Every new row records the runner's build-time repository commit, executable fingerprint, CIVVIS pin and contract. The report names the source commit separately from the commit adding its data. A local dirty build can be used for debugging, but the analysis rejects an unverified source revision. Rebuilding at a different commit or on another machine can change the fingerprint.

To check the runner against the recorded revision in a checkout with that history, run

```sh
source_commit=$(python -c 'import json; print(json.loads(open("results/ttm_random.jsonl").readline())["repo_commit"])')
git diff --exit-code "$source_commit" -- Cargo.toml Cargo.lock crates tools/ttm ../manifests ../third_party/CIVVIS
```

## Replay the registered studies

These are historical diagnostics. Only use the development and calibration ranges shown here. Each command runs both teacher modes and both seat orders. A uses six RandomAI salts per order. The calibration is retained because the full-map development result was inconclusive. Keep the same temporary output directory and binary to resume interrupted runs with complete per-map shards.

```sh
(
set -eu
test "$(git -C ../third_party/CIVVIS rev-parse HEAD)" = "$(cat ../manifests/civvis_pin.txt)"
test -z "$(git status --porcelain --ignore-submodules=none)"
cargo build --release --locked -p civvis-ttm
out=$(mktemp -d)
echo "Writing results to $out"
run_study() {
    target/release/civvis-ttm --both-orders --workers 12 --shards "$out/shards" "$@"
}
run_study --opp basic --max-turns 250 --seeds 10000..10050 > "$out/ttm_basic_t250.jsonl"
run_study --opp basic --max-turns 100 --seeds 10000..10050 > "$out/ttm_basic_t100.jsonl"
run_study --opp random --max-turns 100 --seeds 10000..10050 --replicates 6 > "$out/ttm_random.jsonl"
run_study --opp basic --max-turns 250 --seeds 300000..300200 > "$out/ttm_basic_t250_cal200.jsonl"
python scripts/ttm_report.py "$out" > "$out/ttm_coverage.md"
)
```

## Interpret the gate

The default analysis prints results without requiring equivalence. Adding `--require-pass` returns 0 only if both modes pass, 1 for FAIL or INCONCLUSIVE and 2 for invalid inputs. Use `--diagnostics-only` for BasicAI at 100 turns. For the new run, replace `results` with the printed temporary directory. Run each command separately if the shell exits on nonzero status.

```sh
python scripts/ttm_stats.py --diagnostics-only results/ttm_basic_t100.jsonl
python scripts/ttm_stats.py --require-pass results/ttm_random.jsonl
python scripts/ttm_stats.py --require-pass results/ttm_basic_t250.jsonl
python scripts/ttm_stats.py --require-pass results/ttm_basic_t250_cal200.jsonl
```

The warning replaces all menu win indicators with zeros and recomputes the same map bootstrap, keeping every native outcome fixed. This is the largest possible loss on these maps. If the upper bound still exceeds −10 percentage points, the gate cannot declare FAIL for lost wins. A warning leaves the pre-registered verdict and exit status unchanged. Inspect the military-capital counts separately before drawing conclusions about strategic competence.
