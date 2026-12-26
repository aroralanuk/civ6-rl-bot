# Tasks 20–23 · Development evidence

**Confirmation remains on HOLD.** The [public exposure audit](exposure.md) explains why the historical fuzz corpus cannot establish that all maps were unseen. This record covers the development checks at `5b92a1b` and the trace build at `ad8fc2d`. It does not clear any confirmation run.

- The [protocol](protocol.json) records the release initializer and its exact features. The command registry includes experiments still awaiting implementation at this revision.
- The [historical analysis](historical.json) reproduces all eight Task 16 cells. The legacy menu fails capability. The registered equivalence label for D full alone cannot establish readiness.
- The [trace comparison](trace-parity.json) covers the fixed engineering fixtures. Log paths are relative to the local archive. The original file digest is recorded in the [manifest](manifest.json).

## Verify and reproduce

The archive key is the SHA-256 of the release protocol. From the repository root, verify the tracked records first. The remaining checks use the optional local archive under the ignored `artifacts/` directory.

```bash
report=civvis-rl/results/action_v2/foundation-7f80a5c6b7d4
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

To regenerate, use the [execution checklist](../../../../tasks/todo.md) for each source revision. Start a new root and ledger. Match the pinned simulator and Hypothesis versions, regenerate the historical cells, and compare the ordered trace lines and exposed features. Keep run-specific logs and binary identities separate. The original proof used a temporary test signer only.
