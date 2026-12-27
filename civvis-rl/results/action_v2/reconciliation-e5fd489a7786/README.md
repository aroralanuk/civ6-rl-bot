# Matched BasicAI controls on the 50 development maps

The 200 Task 24 BasicAI pairs match the archived Task 16 summaries and complete coverage records. The 100 fog games also match Task 25's unrestricted replay for all summaries, gameplay and successful-log hashes, and requested and applied order counts. Both replay controls applied **830,914 orders** without substitutions, skips or refusals. These checks use the endpoints before Task 25's separate all-seat log reconstruction. Its two diagnosed discrepancies remain separate.

The Task 24 menu requested 1,418 melee attacks and covered 731. Of 687 misses, **677** lacked an actor owned by the teacher, four had no moves and six had another cause. The 677 occurred in 46 games on 36 maps. The historical classifier checks ended turns, past-K offers and refusal handling before crediting an ownership miss. These counts do not distinguish a never-created unit from a lost unit or identify a causal intervention. The records preserve each map and seat, M and U terminal hashes and the missed-attack breakdown for an independent Task 27 comparison.

## Production on unrestricted replay

Each cell uses the same 100 fog assignments. The first switch checks exact membership in the view's production items, including non-site items. The second enforces the same-front and one-change queue restrictions. Skipped proposals keep their suffix. No substitution occurs in these four arms.

| Exact membership | Queue restrictions | Board wins | Military wins |
|---|---|---:|---:|
| Off | Off | 18 | 14 |
| Off | On | 15 | 11 |
| On | Off | 10 | 10 |
| On | On | 10 | 10 |

The difference in queue effects between the two membership settings was +3 percentage points for both endpoints. The paired 95% whole-map bootstrap intervals span −1 to +7 points. The interaction remains uncertain. The data show results on the development games only. These historical controls provide no confirmation clearance, explanation of birth provenance, or learner promotion.

## Reproduction

Run from `civvis-rl/` with the project environment and the original immutable Task 24 and 25 archives available. The command reads the reviewed manifests, checks the source and evidence digests and compares the full report. It starts no games.

```bash
set -eo pipefail
python -m scripts.av2.interventions --reconcile ../artifacts/action_v2 |
  cmp - results/action_v2/reconciliation-e5fd489a7786/reconciliation.json
```

SHA-256 of the JSON, including its trailing newline, is `e5fd489a7786e5d7a6b5061a247cb06567a3488c9a6a6cd9b14ffe09680a0747`.
