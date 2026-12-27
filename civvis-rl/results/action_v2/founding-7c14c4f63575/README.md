# Tasks 27–29 · Why did the observed teacher start a Scout one turn late?

**The observed planner needed a second look at the new city.** On
engineering map 100123, seat 1, all five choices were already available
at decision 5 on turn 1. The [previous run](../replay-pairs-3bc1c7e34421/README.md)
showed the observed teacher (V) ending the turn while the teacher with
a native planning fork (R) queued a Scout. Both used the same uncapped
player-view menu (F) with two extra plans available.

## Replay from the same state

We [copied the actual board](../../../tools/ttm/tests/support/av2_founding.rs)
at three successive boundaries and asked for proposals. Each row begins
at a matched state and successful log. The native control ran on its own
clone. The ordinary frame and V planned from observed inputs.

| After | Ordinary frame and V | Native full turn |
|---|---|---|
| Third choice, before settlement | Found city, move Warrior, end turn | Found city, move Warrior, queue Scout, end turn |
| Founding | Queue Scout, move Warrior, end turn | Same |
| Warrior move | Queue Scout, end turn | Same |

The [executor](../../../tools/ttm/src/lab/executor.rs) now keeps verified
intervening orders. Before submitting EndTurn, V may spend an unused
planning call when this proposal founded a city, the queue is empty
and both EndTurn and an eligible production order are still offered.
The original end is recorded as `production_opened`. It consumes no
decision. The refreshed planner controls the next action. No item or
site is forced. The [receipt reader](../../../scripts/av2/turn_receipts.py)
checks the new city's identity, empty queue, budget, absence of an
attempt and the next offer, including fallback.

## What changed

One of twelve three-turn histories changed. The new V plan queued the
Scout at index 2 on turn 1 in city 5. The previous run queued it on
turn 2. First-turn planner calls rose from two to three. Both versions
used ten decisions in this seat. All twelve terminal summaries stayed
the same. The revised V and R controls agreed on all 13 choices in
seat 0 and all 10 in seat 1, including both terminal game and log hashes.

Thirty-six joins to the [independent paired controls](../replay-pairs-3bc1c7e34421/README.md)
reproduced the native histories. Differences from legacy execution remain.

* Seat 0 diverges on decision 3. After a successful one-step substitution
  for MoveTo, V replans and sends the Warrior to (15, 5). Legacy chooses
  (16, 6) from the same eight offers. Final teacher power was 14 versus
  20. This comparison does not isolate the effect of that destination.
* Seat 1 now diverges on decision 9 on turn 3. Both see twelve offers.
  V blocks an immediate reversal to (3, 10), prevents the retry and
  ends the turn. Legacy makes the move.

The experiment supports the refresh mechanism on this opening.
[Eight outcomes were predicted](../founding-1ede8900778d/README.md) for
a separate test on the capped M menu. Strategic and learning claims
remain on HOLD. The next movement test should vary endpoint availability
and replanning budget independently.

## Verification

Debug fixes at `5758d37`, release at `792ca56`, Python reader at
`bb42e41`. All 86 engineering starts across eight reservations
reconciled, including both failing regressions. Debug and release
matched on the twelve histories after excluding timers and run IDs.
The eighteen faith branches and the previous gold opening records
reproduced byte for byte. The Task 27 [reader tests](../../../tests/python/test_av2_causes.py)
also use a retained three-turn M trace to check the native common
prefix against the actual attempt, fallback or AI batch.

Run in `civvis-rl/`. The tracked fixtures support the first command
without local archives. Rebuilding the [verification report](verification.json)
requires the 161-file bundle, the prior paired archive `3bc1c7e34421…`
and executor archive `84c162740bbd…`. These checks start no games.

```bash
set -euo pipefail
export PYTHONPATH=. PYTHONDONTWRITEBYTECODE=1
python -m pytest -q -p no:cacheprovider tests/python/test_av2_{menu_trials,turn_receipts,causes}.py
export AV2_ARTIFACTS="${AV2_ARTIFACTS:-$PWD/../artifacts/action_v2}"
id=7c14c4f63575b640c59affcc1df888cbdff0a7f54f8a6fb4d2759aeae957a91e
bundle="$AV2_ARTIFACTS/$id"
out=results/action_v2/founding-7c14c4f63575
(cd "$out" && shasum -a 256 -c SHA256SUMS)
(cd "$bundle" && printf '%s  SHA256SUMS\n' "$id" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
python "$bundle/founding-audit.py" | cmp - "$out/verification.json"
python "$bundle"/founding.*/predict.py | cmp - results/action_v2/founding-1ede8900778d/predictions.json
```
