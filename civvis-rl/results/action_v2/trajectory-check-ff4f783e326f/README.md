# Task 29 · Checking paired economic and military trajectories

**All 3,780 values and 270 at-risk counts matched an independent calculation** across the 18 groups and five horizons in the [closed reference panel](../trajectories-2dd9fbeb83de/README.md). Reversing the row order gave the same results. The 1,800 paired rows reuse 200 case keys. Comparisons across arms share maps and game starts.

The independent calculation summed the exact input values for each role before computing averages and changes in the teacher's lead. The [current reducer](../../../scripts/av2/trajectories.py) takes the differences within each matched game, preserves exact power changes through averaging and rounds once for output. Two synthetic examples illustrate the effect.

- A native teacher trailing 0 to 1 and a matched teacher tied at 10¹⁶ gained one unit of relative power. Subtracting separately rounded changes had reported zero.
- Two games with opposite lead changes of ±2 × 10³⁰⁸ have a representable mean of zero. Rounding each lead change before averaging had caused the reducer to reject the panel. It still rejects an unrepresentable final mean.

Power on the original panel stayed between 0 and 2,020.19. The only [numerical differences](comparison.json) from the published arithmetic were five power deltas and ten changes in power lead, all at most 2.85 × 10⁻¹⁴. The original `av2.reference-trajectories/1` projection retains its published rounding. Its output remains byte-identical. No outcome, horizon, economic debit, registered gate or historical file changed.

The clock check also held on all 18,000 arm snapshots. A game ending on a measured turn contributes to both the at-risk and terminal counts. Future producers that finish inside a world-turn transition need a boundary witness if their snapshot flags disagree with the clock. Keep such rows out of aggregates until the timing is resolved.

## Recheck without launching games

Use the project Python environment in `civvis-rl/` with the local archives installed. The independent totals and test logs are preserved with the checker. The checker reads the frozen pair stream, compares both calculations, and verifies the archived projection. The commands require access only to closed public development evidence.

```bash
set -euo pipefail
export PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1
assets="${AV2_ARTIFACTS:-$PWD/../artifacts/action_v2}"
export ARCHIVE="$assets/6530ca21e623638bd36abc85be6cae883f3b6c2fb056d0829160b0c01ebdc5c1"
bundle="$assets/ff4f783e326fc48fc433f4fb42dff9363bf5043d47e8395821babfa0f619c3d0"
out=results/action_v2/trajectory-check-ff4f783e326f
(cd "$out" && shasum -a 256 -c SHA256SUMS)
(cd "$bundle" && printf '%s  SHA256SUMS\n' "${bundle##*/}" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
python "$bundle/power-check/verify-power.py" | cmp - "$out/comparison.json"
python -m scripts.av2.reference_effects --root "$ARCHIVE" --trajectories | cmp - results/action_v2/trajectories-2dd9fbeb83de/trajectories.json
python -m pytest -q -p no:cacheprovider tests/python/test_av2_{trajectories,reference_effects}.py
```
