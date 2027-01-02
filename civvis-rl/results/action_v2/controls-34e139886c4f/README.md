# Task 25 · Native and unrestricted replay

**Teacher summary fidelity passed on 100/100 development cases. Plain full-log state equality failed on two cases.** Confirmation remains on HOLD. This diagnostic asks whether the teacher keeps its strength when the wrapper executes every successful order. The learner has no access to the reference board or unrestricted order stream.

## Matched test

The [run specification](run.json) identifies the clean build, pin, configuration, split, workers and execution order. Each of the 50 approved development maps contributed both teacher seats against BasicAI, including BasicAI Free Cities, at 250 turns with fog-aware AdvancedAI. Each case used five fresh starts.

1. **N0** drove the pinned AI loop independently, including native fallback and finalization.
2. **N** ran all AI seats inside Env with tracing. We checked it against N0 at AI boundaries and at termination, including successful logs, batch boundaries, snapshots and the military capital transfer record.
3. **U** kept the teacher fork from each actual turn and applied every successful logged order directly. Opponents played normally. The lab applied no menu, expansion, truncation or substitution.
4. **Replay N** and **replay U** independently applied the two complete logs, including every seat. These checks compare gameplay, the successful log, fog memory and the player view. Victory classification requires the original observed batches.

## Observations

N0, N and U matched on all 100 cases. Against both the original Task 16 rows on BASE and the [Task 24 reproduction](../reproduce-2e0f66d00ae4/README.md), every winner, turn, verdict, score, city count and military power value matched at full precision. The teacher won 18 games, 14 by military capital capture, and drew 82. U executed 830,914 successful teacher orders, including logged ends, with zero skips and zero refusals. The complete all-seat logs included 1,452,936 entries per arm.

The N and U comparisons detected different AI notes. Removing only these notes from disposable copies of the differing player views made their digests match. No state was copied back to a running game. Gameplay, successful logs and fog memory agreed at the compared N and U boundaries. Retain the actual opponent controllers in Task 26 and use U’s per-turn teacher transcript for E0.

### Why plain reconstruction failed

All 200 complete logs replayed without an application error. The additional check for equality of the reconstructed terminal state failed in two cases in both arms. The [visibility investigation](visibility.json) records both failures. It used a separate four-start ledger, with one new all-AI Env game and one complete log replay per affected case. The implementation of [BasicAI](../../../../third_party/CIVVIS/src/ai.rs) calls [with_deferred_visibility](../../../../third_party/CIVVIS/src/game/visibility.rs) around its turn. [hash::replay](../../../crates/env/src/hash.rs) applies actions individually.

For each failing case we ran two clones from the same initial state. Each received the same successful orders. Only the treatment grouped BasicAI’s orders within each traced AI turn. We repeated the differing batch from the same immediate pre-state. Both comparisons reproduced the effect. The grouped run matched gameplay and fog memory at all 870 observed boundaries and the teacher view after removing AI notes on all 416 teacher turn entries across those two games.

| Map and teacher seat | First affected BasicAI batch, zero-based log slice | Observed effect of individual application |
|---|---|---|
| 10009, seat 0 | Turn 24, `[285, 292)` | At the next teacher turn, player 0’s tourism pressure against player 1 was 1.137765 instead of 0. It differed at 453 gameplay boundaries and 226 teacher entries. The final summary was still a draw at turn 251. |
| 10033, seat 0 | Turn 144, `[6675, 6703)` | Player 1’s remembered cities differed across 47 boundaries. The teacher view and gameplay hash agreed. The teacher captured the capital and won on turn 166. |

The attribution is to the batch boundary. These tests do not isolate an individual order within either batch. They do not establish full trajectory identity on other maps. Keep the original failure in the results. A plain replay cannot stand in for an exact player observation reconstruction.

The actual N0 and U planners report their observation mode, as do U forks. Env keeps N’s controller private, so the lab records the Task 16 probe separately and cross-checks N against N0. Internal AI attempts that never reached the log remain unknown. Gameplay hashes exclude fog memory and AI notes. The audit checks those channels separately.

The [audit](audit.json) counts the stored witnesses. The first occurrence of each drift type is kept per case, so those counts are distinct from the total affected boundaries in the counters. The [manifest](manifest.json) records aggregate diagnostic resource use. Per-arm CPU time was unavailable. The run provides no throughput estimate for training.

## Recheck

From the repository root, verify the compact report. With the local development archive present, verify its contents as well.

```bash
report=civvis-rl/results/action_v2/controls-34e139886c4f
(cd "$report" && shasum -a 256 -c inventory.sha256)
raw=$(python - "$report/manifest.json" <<'PY'
import hashlib, json, pathlib, sys
manifest = json.loads(pathlib.Path(sys.argv[1]).read_bytes())
raw = pathlib.Path(manifest["local_directory"])
if hashlib.sha256((raw / "SHA256SUMS").read_bytes()).hexdigest() != manifest["local_inventory_sha256"]:
    raise SystemExit("local inventory mismatch")
print(raw)
PY
)
(cd "$raw" && shasum -a 256 -c SHA256SUMS)
(cd civvis-rl && PYTHONPATH=. python "../$raw/coordinator/compare_controls.py" --pairs "../$raw/controls/pairs.jsonl")
```

The local archive includes the ordered pairs and witnesses, individual map shards, constructor records, custody evidence, release checks, independent comparator and test handoff. Keep it read-only. It excludes executables, build caches and generated legacy masks. The earlier release and source review subdirectories have different ledgers and precede the custody correction.

## Next checks

[Reproduction instructions](reproduce.md) cover the panel, custody records and targeted diagnostic. A clean resume emitted the same 100 pairs without constructing a game or changing any of the 280 campaign files.
