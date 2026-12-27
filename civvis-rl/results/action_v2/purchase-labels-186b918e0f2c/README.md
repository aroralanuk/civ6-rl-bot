# Can the scorer distinguish a Warrior buy from a Scout buy?

**Task 29, public engineering observations only.** Simply appending both orders to the stock domination menu loses the unit identity. The two purchases cost different amounts, create different units and encode identically. Retain the purchase family in the prototype comparison, with explicit item identity and visible costs. This result leaves the menu architecture open.

## Matched decision

The [one-offer comparison](../opening-8304a91cc8b6/README.md) played a scripted opening from reset with one additional public Warrior buy. That script could identify the order by its typed operands. The stock V1 menu excludes both unit buys. This [post-play test](../../../tools/ttm/tests/support/av2_purchase_alias.rs) takes the same pending stock decision after the guard has left the city. In the blocked branch the remote Builder has also moved. Both branches now offer a purchase in the player view.

1. Copy the full V1 prefix, then append public, unrefused gold buys for a plain Warrior and a plain Scout at the same city. Everything fits within K512. Hold the board fixed and exchange only the final two orders.
2. Run the existing domination encoder with the player's view in both context slots. Supply the same kind and mask conventions as the vector writer. Compare every byte, including padding, of the seven C6 tensors. Repeat with the original purchase order and swap the matching two existing production candidates as a positive control.
3. Separately execute each buy on its own authoritative clone after encoding. Require a single new unit of the expected type and owner at the center, with the exact quoted debit. These actions never enter the Env or the script.
4. Hold the pending view and stock offers fixed and inject just the Warrior refusal into a disposable turn record. The added offer must disappear and the entire stock prefix must remain.

| Map | Seat | Purchase turn | Buy positions after blocked setup | Buy positions after open setup |
|---|---:|---:|---:|---:|
| 100123 | 0 | 17 | 18, 19 | 19, 20 |
| 100123 | 1 | 15 | 19, 20 | 22, 23 |
| 100139 | 0 | 17 | 12, 13 | 18, 19 |
| 100139 | 1 | — | No flat exit | No flat exit |

The [six rows](verification.json) each show the Warrior at 80 gold and the Scout at 60. All six purchase swaps left the tensors unchanged. All six production swaps changed them. The six rows share three openings on two maps. Preserve the fourth map-seat case, which had four hills and zero flat exits.

## Policy interpretation

The [existing scorer](../../../python/civvis_rl/probe_ppo.py) shares the world context and scoring weights across candidates. It has no slot embedding. Identical item IDs, kind or features, and gathered tiles therefore give the same logit mathematically for any parameters. A policy that relies on fixed positions could memorize a sort order. If the order of the pair is balanced and hidden, a policy receiving only these unchanged tensors can select the desired member at most half the time on average, even if it always selects within the pair.

The [offline regression](../../../tests/python/test_purchase_tensors.py) feeds the recorded observation tensors to ProbePolicy, keeping metadata outside the batch. It covers feature and kind-only inputs with tile gathering both enabled and disabled. A fixed-weight control reads one payload embedding coordinate. Replacing just the two zero IDs with existing production IDs 132 and 109 separates the scores. Reversing the IDs reverses the preference. The weights and IDs in this control are chosen by hand. No label, gradient update, game result or demonstration is used to fit a network.

## Implication for V2

Keep one candidate per executable tuple until an experiment warrants more structure. For this pair the public item token already exists. The eventual purchase representation must also preserve the city, currency, formation, legal quote and any other operand that distinguishes effects. Require distinguishable rows under permutation and private-state invariance before admitting labels. This experiment supplies no evidence about learning the enabling move, credit assignment, generalization, match strength, or performance. The controller, historical contracts, checkpoint vocabulary and simulator are unchanged. P0 and promotion remain on hold.

## Reproduction and limits

The release run at `99e362af6593a79965d136a439b8669c6725b3e3` matched all eight original opening records byte-for-byte. The focused debug runs before and after the additional refusal, terrain and capture checks produced the same six tensor hashes. These three attempts used 8, 12 and 8 physical engineering starts in order. All 28 reconciled. The eight archived gameplay records cover two menu treatments on four map-seat keys, including the same rejected terrain under both treatments. Live screen, development replay, confirmation, blind and training maps were excluded.

Use the project Python environment with the normal package wheel, NumPy, PyTorch and pytest. Run from `civvis-rl`. The tests use the [checked-in observation fixture](../../../tests/fixtures/av2_buy_rows.jsonl.gz). The Rust producer writes a tightly packed little-endian record of 389,536 bytes per case in the field order specified by the Python test. Each observation is checked against its original digest and both new permutations are rehashed. The stored metadata identifies controls and never supplies model input.

```bash
OMP_NUM_THREADS=1 python -m pytest -q -p no:cacheprovider tests/python/test_purchase_tensors.py
```

For a new capture, follow the guarded Task 29 engineering schedule. Use `AV2_BUY_ROW_BYTES=1` for the diagnostic test executable on the narrow test only. Use one test thread and retain the output along with the observed reservations. The two maps in ascending order each require seats 0 and 1, each with stock followed by the one-offer control. Running the entire opening target adds all four F starts **before** those eight. Keep all starts, including rejected witnesses. The optional switch emits observation bytes into the closed test log only. Preserve historical fixtures and compare a new run separately.

The following offline verification also needs the immutable local bundle. Verify its digest before executing the readers. The wheel itself can be rebuilt from `92c7564`. Its binary, wheel and probe source commitments are recorded separately. No timing claims follow from these runs.

```bash
set -euo pipefail
export PYTHONPATH="${PYTHONPATH:-}:$PWD"
id=186b918e0f2c1965dca667a4eadf90992c51a392ff1220d1a7303290ac3ee985
bundle="${AV2_ARTIFACTS:-$PWD/../artifacts/action_v2}/$id"
out=results/action_v2/purchase-labels-186b918e0f2c
(cd "$bundle" && printf '%s  SHA256SUMS\n' "$id" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
(cd "$out" && shasum -a 256 -c SHA256SUMS)
python "$bundle"/buy-swap.*/audit.py | cmp - "$out/verification.json"
python "$bundle"/buy-swap.*/extract.py | cmp - <(gzip -dc tests/fixtures/av2_buy_rows.jsonl.gz)
```
