# Tasks 27 and 29 · What changes with independent starts?

Rome played each seat for three turns under fog on engineering map 100123. The [paired fixture](../../../tools/ttm/tests/av2_replay_pairs.rs) starts a separate native game and a separate replay game for each comparison. In each build that is ten pairs, twenty physical starts and 140 events. All ten summaries matched. The board and order logs showed differences that the summaries missed.

| Replay treatment | Pairs | Terminal gameplay matches | Successful log matches |
|---|---:|---:|---:|
| Unrestricted against BasicAI | 2 | 2 | 2 |
| Unrestricted against RandomAI | 4 | 4 | 4 |
| Substitute steps for MoveTo against BasicAI | 2 | 2 | 0 |
| Omit production against BasicAI | 2 | 0 | 0 |

All 66 untreated requests succeeded across the six controls. For each seat the two RandomAI replicates began at the same board. The first differing log entry was in the opponent's first batch. All four final logs were distinct. The [per-case results](analysis.json) and checksums match between debug and release after excluding elapsed time. The BasicAI replays also reproduce the corresponding [single-start clone comparisons](../replay-variants-03dbd9c1450b/README.md).

## Same menu, different production plan

We joined all 12 [menu trials](../menu-trials-066767ff3836/README.md) to the three BasicAI controls for their seat. All 36 joins agree on the native trajectory. Under legacy execution both menus matched step-substituted replay at each of the six seat endings and at finalization, on gameplay and successful log hashes.

At seat 1 the two teachers allowed two extra plans took the same first five decisions. They reached [the same board and five offers](alignment.json) on turn 1. In their second plans R requested and queued a Scout in city 5. V proposed ending the turn without the Scout. Both selections succeeded. At seat 0 these teachers selected the same actions. This comparison isolates a planning difference on one opening. It cannot establish the effect on a game's outcome.

## Which action freed the purchase slot?

The [slot regression](../../../tools/ttm/tests/support/av2_slot_origins.rs) separates military occupancy from a civilian sharing the tile. A later Builder purchase used to overwrite the Warrior move that freed the slot. A change between two nonblocking queue heads could also erase the order that released the reservation. The attribution now tracks changes to each blocking condition. A second failure exposed a fixture that removed a unit from the roster but left it in the spatial index. The test now uses a real disband and checks the resulting vacancy.

## Recheck the evidence

Debug producer `97b0f49`, release `06a070f`, simulator `0e087d42e7e21ccba2bf941a528bf305fc9da50f`. The [eight ledgers](verification.json) account for 81 engineering starts, including both failed regressions, all repeated checks and the fresh 12-pair menu run. The Task 29 fast list now requires 58 starts, including 20 for independent pairs. Its final ten starts repeat seat 1 with the same treatment order as seat 0. No learner sample is emitted.

Run from `civvis-rl/` with the local archive or a restored copy. These commands start no game. The archive contains 170 files plus its manifest.

```bash
set -euo pipefail
export PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1
id=3bc1c7e344216c6926322842e8ac620147b6ee426ad71b09879fb548d4de2526
bundle="${AV2_ARTIFACTS:-$PWD/../artifacts/action_v2}/$id"
out=results/action_v2/replay-pairs-3bc1c7e34421
(cd "$out" && shasum -a 256 -c SHA256SUMS)
(cd "$bundle" && printf '%s  SHA256SUMS\n' "$id" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
python "$bundle/audit-pairs.py" | cmp - "$out/verification.json"
python "$bundle/mutate-pairs.py"
for file in analysis alignment; do
    cmp "$bundle/pairs-release-01/$file.json" "$out/$file.json"
done
```

**HOLD for promotion.** The controls exercise constructors, streams and early trajectories on one map. They provide no estimate of strategic equivalence or learning. Resolve the outstanding attribution reviews before running M on the development panel.
