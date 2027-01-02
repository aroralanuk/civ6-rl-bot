# Task 29 · An earned-gold purchase on the two engineering maps

**One additional offer sufficed for the script in all six eligible branches.** V1 omitted the gold Warrior purchase. Appending it when visible preserved the earlier candidate indices and let the script deploy the newborn. One of the four map and seat combinations had no qualifying flat exit. These are repeated fixtures on two maps, with no estimate of generalization or wins.

| Map | Rome seat | Prefix decisions | Turn | Blocked / open V1 choices before Buy | New unit | Hill reached |
|---|---:|---:|---:|---:|---:|---|
| 100123 | 0 | 20 | 17 | 18 / 19 | 11 | (16, 6) |
| 100123 | 1 | 18 | 15 | 19 / 22 | 10 | (4, 9) |
| 100139 | 0 | 20 | 17 | 12 / 18 | 12 | (3, 9) |
| 100139 | 1 | 10 | 7 | Ineligible | — | Four hill exits, no flat exit |

The [opening](../../../tools/ttm/tests/av2_opening.rs) plays fog-aware Rome against BasicAI with Basic Free Cities, T250, K512 and a 64-order cap. It founds in place, trains a Builder and moves it beyond the first ring. It accumulates 80 gold through play. The game supplies the map, economy, terrain and actors.

1. Fork the same pending decision. In one position move the remote Builder, leaving the center occupied. In the other move the guard onto an empty flat. The two positions spend one order each and have matching production, research and civic offers. Both have a visible hill and a competing flat move for deployment.
2. With the guard still present, the Buy is absent. Applying the same command to an isolated copy fails without changing its fingerprints. Clear the center in the blocked branch. Swapping the two setup moves gives the same menu, gold and quote.
3. Buy a plain Warrior and check the actual 80-gold debit and unique new owned actor. Move that actor from the center to the hill. The same deployment on the pre-purchase copy fails. No guessed allocator value supplies a choice.

The [paired test](../../../tools/ttm/tests/support/av2_narrow.rs) starts two scalar environments per key. Both use the V1 menu with its usual automatic actions and singleton behavior. One appends the single visible, affordable gold Warrior offer. Both use a lab profile without learner encoding. The script chooses the treatment prefix. The test replays those same typed decisions through both environments and compares every pre-buy game, successful log, fog memory, view, turn state and candidate prefix. A clone from the V1 boundary accepts the missing action and matches the actual post-buy fingerprints. This isolates an offer gap on this path. It leaves open how a policy would behave with a different opening or a different menu.

## Reproduction and limits

- With both menus unchanged at `488c693`, the negative test stopped at the missing purchase on turn 17. All eight starts were accounted for. The first attempt to list tests stopped before reservation because its parser omitted the module prefix.
- Debug `969fe23` and release `f43ccb3` match exactly on the paired evidence. The F player-view panel also matches the first debug run. Across menus every deployed pair agrees on typed choices, quote, debit, actor, destination and log hash after removing candidate indices. See [the eight records](cases.txt) and [attempt receipts](checks.json).
- Debug `aaace86` adds Task 27 checks. Omitting the guard move leaves only a center dependency. Omitting the purchase leaves only a birth dependency. Replaying the same purchase on both sides leaves no divergent edge. These are local dependencies. Keep the 600-start attribution study on HOLD for its other producer reviews.
- **Learning remains unmeasured.** The added offer is last, the remote Builder differs between branches, and only one military purchase was tested. Do not feed this fixture or its traces to a policy. Check shortcuts on the frozen Task 35A menu and separate eligible maps before any P0 claim. Retain the distinct staged [faith experiment](../purchase-release-8b4a27602478/README.md).

The release fixture takes 12 engineering starts in serial test order. The four F cases precede eight alternating M and restored starts. The full Task 29 fast list now takes 37 starts. Across the seven executed attempts, all 48 starts reconciled, including the expected failure. The archive also includes the zero-start preflight stop. No screen, development study, training, confirmation or blind games ran for this check.

From `civvis-rl/` the following checks read closed records only. The content-addressed bundle resides outside Git in the local engineering archive. Restore it by digest if working on another host. Rebuilding the fixture requires the guarded engineering schedule with the pinned simulator, lab feature and `av2_opening` test target.

```bash
set -euo pipefail
export AV2_ARTIFACTS="$PWD/../artifacts/action_v2"
bundle="$AV2_ARTIFACTS/8304a91cc8b62563df4b03d62f4f3c28e29f44e7570bc7a668e49d2718b6eef3"
here="results/action_v2/opening-8304a91cc8b6"
(cd "$bundle" && printf '%s  SHA256SUMS\n' '8304a91cc8b62563df4b03d62f4f3c28e29f44e7570bc7a668e49d2718b6eef3' | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
(cd "$here" && shasum -a 256 -c SHA256SUMS)
python "$bundle/opening-check.py" | cmp - "$here/checks.json"
python "$bundle/opening-mutations.py"
rg '^av2_(opening|narrow) case ' "$bundle/opening-release-02/av2_opening/stdout.log" | cmp - "$here/cases.txt"
```
