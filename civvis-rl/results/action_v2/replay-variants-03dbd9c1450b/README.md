# Tasks 27 and 29 · Which restrictions changed these orders?

The 20 replay variants used the same starting position on engineering map 100123. Rome played both seats against BasicAI under fog for three turns. In each build one physical start supplied 40 cloned trials. Every proposal matched unrestricted replay through the entire turn of its first intervention, including the orders after the change. The two unrestricted trials also matched direct CIVVIS gameplay and successful logs at all eight boundaries, including finalization. Raw views can differ because of AI notes.

Only two of the 19 treatments changed a request in either seat. Neither changed the short final summary.

| Treatment | First change, seat 0 | First change, seat 1 | Observed effect |
|---|---|---|---|
| Replace MoveTo with steps | Turn 1, order 3 | Turn 1, order 3 | A single Move reached the same tile in each case. Only the successful log digest differed at termination. |
| Remove production | Turn 2, order 3 | Turn 1, order 6 | Both seats requested a Scout first and a Builder next. Seat 1 requested another Scout on turn 3. Two and three requests respectively went unexecuted. Each final log had one fewer successful order. Both board fingerprints differed. |

Orders in this table start at one. The [machine comparison](comparison.json) uses zero-based offsets within a proposal. A missing order can create additional later requests. Count those separately from the original cause. The other 17 treatments per seat had identical timing-independent records to U. These short histories say little about the value of purchases, policies, trade or late-game actions.

## Formation partners

The [Task 27 regression](../../../tools/ttm/tests/support/av2_partners.rs) buys a battering ram on a projected copy of an engineering board. In the retained example warrior 2 tries to link with ram 6. The actual board lacks the ram. The [Python reader](../../../scripts/av2/causes.py) resolved its projected birth to the purchase at step 4. Absence, conflicting reuse of the same ID and an unknown projected prefix have different dispositions. A shared birth alone supplies no evidence of divergence. Reversing the link also exposed an unnecessary movement prerequisite. Both failures were reproduced before the repairs.

## Reproduce the checks

Rust replay producer `abb3c57`, partner producer `dc540a7`, offline reader `cfb038a`. [The receipts](verification.json) account for 20 starts across five partner attempts, including the two expected failures, and two replay starts. The 120 replay batches per build agree in every field apart from elapsed time. All starts used the engineering allocation. The fast list for Task 29 now requires 38 starts, including the final shared fixture on 100123.

The compressed debug record is committed. From `civvis-rl/` these commands need no game or external evidence.

```bash
set -euo pipefail
out="results/action_v2/replay-variants-03dbd9c1450b"
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python -m pytest -q tests/python/test_av2_{replay_variants,causes,fast}.py
python -O -m scripts.av2.replay_variants --log <(gzip -dc tests/fixtures/av2_replay_variants.txt.gz) | cmp - "$out/comparison.json"
```

For the independent release outputs, use the local engineering archive or restore the same bundle by digest. The following commands verify all 145 files, reconcile the seven ledgers, compare debug and release, and check the missing partner.

```bash
set -euo pipefail
id=03dbd9c1450bbf7d6ee665f76f6e88d6541ab0d3ed72bd022144bdb4ef711ef9
bundle="${AV2_ARTIFACTS:-$PWD/../artifacts/action_v2}/$id"
(cd "$bundle" && printf '%s  SHA256SUMS\n' "$id" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
PYTHONPATH=. python "$bundle/audit-variants.py" | cmp - results/action_v2/replay-variants-03dbd9c1450b/verification.json
```

**HOLD for strategic conclusions.** This check uses a single map and replay of successful teacher requests. It estimates neither win rates nor learner performance. The economic and strike dependencies still require independent checks before the 600-start M replay. The screened variants and P0 training remain gated.
