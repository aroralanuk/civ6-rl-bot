# Task 24 · BasicAI T250 diagnostic

**Reproduction passed. Confirmation remains on HOLD.** The [paired report](deltas.md) is the original output. The [manifest](manifest.json) records the source, settings, compiler, linked libraries, hashes, checks and timings. The directory name combines the original attempt name with the first 12 digits of the run digest.

The independent check joined the 200 legacy pairs by map, seat and mode. Only revision and build identifiers differed from the historical file. All eleven fog conditions matched the recorded CSV, and all 100 unrestricted summaries matched native at full precision. Of 687 missed melee orders, 677 referenced an absent or uncontrolled unit. The menu retained a single military victory. None of the 14 native military victories survived as a military victory in that same case.

The development sweep predates the revised public custody format. Its 14 reservations fully account for 1,401 starts. All eleven public role assignments equal the new allocation. The old split and ledger are historical evidence only. Prepare a fresh root before running any new games.

## Verify the evidence

Run from the repository root. The first check uses the tracked files. The remaining checks use the local development archive under the ignored `artifacts/` directory. That archive includes the unabridged build record, raw rows, driver sources, order trace, start ledger and independent audit. It excludes binaries, the optional exploratory ZIP and the old exclusion mask.

```bash
report=civvis-rl/results/action_v2/reproduce-2e0f66d00ae4
(cd "$report" && shasum -a 256 -c inventory.sha256)
raw=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["local_directory"])' "$report/manifest.json")
python - "$report/manifest.json" "$raw/SHA256SUMS" <<'PY'
import hashlib, json, pathlib, sys
manifest = json.loads(pathlib.Path(sys.argv[1]).read_bytes())
if hashlib.sha256(pathlib.Path(sys.argv[2]).read_bytes()).hexdigest() != manifest["local_inventory_sha256"]:
    raise SystemExit("local inventory mismatch")
PY
(cd "$raw" && shasum -a 256 -c SHA256SUMS)
```

For a fresh reproduction, follow [Task 24 in the execution checklist](../../../../tasks/todo.md) with a separate clean BASE checkout. Use the original archive comparison digests for `games.csv`, `counts.txt` and `turn-137.txt`. The full build, split and per-case run stamps change with each new build and location. Keep the original records intact.
