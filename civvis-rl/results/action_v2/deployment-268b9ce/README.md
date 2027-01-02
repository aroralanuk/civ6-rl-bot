# Can a planned move use a Warrior that was just purchased?

**Yes, on all six eligible opening histories, if the script used the actual unit ID.** Adding the purchase alone paid for a Warrior six times and moved it zero times. Binding the planned move to the observed newborn reached the original hill six times without another plan. One fresh plan after the failed lookup also reached the hill six times. When binding succeeded, the script never called the extra planner.

[Pre-run protocol](protocol.md) · [Recorded decisions](receipts.txt) · [Measured results](report.json) · [Offline verification](verify.py)

## What happened at the decision

The three digits indicate whether the offer, binding and retry were enabled, in that order. Each row has six eligible histories. A call means the extra planner actually ran. A submission means an indexed order actually reached the simulator.

| Setting | Purchased | Binding attempts | Extra calls | Hill arrivals | Submissions |
|---|---:|---:|---:|---:|---:|
| 000 | 0 | 0 | 0 | 0 | 0 |
| 001 | 0 | 0 | 6 | 0 | 0 |
| 010 | 0 | 0 | 0 | 0 | 0 |
| 011 | 0 | 0 | 6 | 0 | 0 |
| 100 | 6 | 0 | 0 | 0 | 6 |
| 101 | 6 | 0 | 6 | 6 | 12 |
| 110 | 6 | 6 | 0 | 6 | 12 |
| 111 | 6 | 6 | 0 | 6 | 12 |
| **Total** | **24** | **12** | **18** | **18** | **42** |

The forecast held. Each buy spent exactly 80 gold with unchanged faith. Twelve extra calls proposed EndTurn without a newborn. Six proposed the actual move. All 18 arrivals matched the earlier game and action-log endpoints. These are repeated assignments on fixed decisions. Dividing arrivals by 48 would give the share of the chosen settings that led to a move, with no estimate of success on other maps.

| Map and seat | Public projected ID | Actual ID | Original hill | Buy index, blocked / open | Move index, blocked / open |
|---|---:|---:|---|---|---|
| 100123, 0 | 1048576 | 11 | (16, 6) | 18 / 19 | 10 / 11 |
| 100123, 1 | 1048576 | 10 | (4, 9) | 19 / 22 | 5 / 8 |
| 100139, 0 | 1048576 | 12 | (3, 9) | 12 / 18 | 2 / 8 |
| 100139, 1 | — | — | Terrain excluded | — | — |

The fourth opening lacked the required flat exits. Its two branches account for 16 of the 64 assignments. Both remain in the report with a terrain reason and no outcome. Every other opening supplied two eligible histories, one per setup.

## What each comparison holds fixed

The [earlier one-offer experiment](../opening-8304a91cc8b6/README.md) established that purchasing and moving a Warrior was possible. Here a script commits to a Warrior and a particular hill **before** it buys. Its projected unit has a temporary ID. The live game assigns the real ID on purchase. The test stops at that hill move or a proposed EndTurn.

Each opening uses the recorded city, price, first safe hill, guard move and original menu indices. On the initially blocked branch a Builder also makes its recorded remote move. Both branches reach a clear city centre. Comparisons start at that decision, separately within each branch. The blocked and open histories need not agree with each other.

Three switches determine the eight continuations.

1. **Offer** appends the single legal purchase. The Rust fixture verifies that resetting the appended slot to its original padding reproduces the original digest of all seven V1 inputs. The earlier offers keep their indices.
2. **Binding** maps the projected actor to a verified new Warrior in observed feedback. With binding disabled the script looks for the literal projected move in the current menu. A failed lookup submits nothing.
3. **Retry** permits one fresh proposal when the script cannot match the original request. The fresh plan uses the observed roster and menu. Without a birth it proposes EndTurn. That proposal still costs one plan. The test does not execute EndTurn.

The observation file retains per-history opportunities separately from assigned switches. Only a paid purchase gives binding an opportunity. The corresponding retry-disabled continuation establishes whether a retry was available. A successful retry still counts as a call. The seven difference vectors in the report use the all-off corner and preserve missing terrain observations as null.

**Decision for the next prototype.** Try verified birth binding first when the offer exists and the downstream target is still valid. Keep a bounded retry for an unmatched action. In this script, enabling both mechanisms left arrivals unchanged and saved one planner call per eligible history compared with retry alone. Neither mechanism made an absent purchase selectable. Test item identification separately because [two buys can share a V1 encoding](../purchase-labels-186b918e0f2c/README.md).

The literal lookup is a control for a projected handle. Legacy L can use a native allocator, so these rows cannot measure its failure rate. The goal and the purchase were scripted. A teacher choosing its own objective, a learned policy, strategic outcomes and support on fresh maps all remain untested. Screening, confirmation and promotion remain **HOLD**.

## What earlier evidence can support

The [historical fog comparison](../causes-078e38dd0d4b/README.md) has 1,418 melee requests, 731 covered and 687 missed. Of 677 requests for absent actors, 618 trace to projected faith purchases, 55 to gold purchases and four to movement. A separate projected Cuirassier shared an ID with a live Builder. That brings purchase-linked misses to 674. Only 460 of those have standalone purchase probes. The other 214 carry embedded descriptions. The per-key historical melee comparison covers fog only.

The legacy menu retained [zero of 14 native military wins](../effects-a13d728/README.md#which-victories-survived). Its one military win came on a different case. Eight lost wins had no missed melee orders. Strategic explanations must also account for those eight. The public cross-check preserves the original review and clearance status.

In the [36 short planner histories](../screen-receipts-394fdab/README.md), 32 of 38 extra plans recovered an order somewhere in the plan. Eleven recoveries lacked a zero-budget control with matching memory. Another seven had already diverged. The remaining 14 shared the recorded history and menu with both controls immediately before the extra plan’s first choice. Eight chose a different action from both controls and six matched legacy alone. The eight changes cover two openings under four settings each. The [failed forecast for two closing reports](../attribution-a36ae33f3696/README.md) remains a failure.

## Verification and scope

- The locally signed release at `6873b73` passed **2,803 tests** across 45 targets, comprising 2,736 Python and 67 Rust tests. The selection covered Tasks 20–26 and 29. Tasks 27 and 28 remain pending. The 188 observed starts matched the schedule and ledger in order, 159 on 100123 and 29 on 100139. Forks inside the 12 existing opening starts added no resets. CIVVIS stayed at `0e087d42`.
- All 12 menu and 10 replay histories reproduced the [preceding release](../clock-21af7d12f832/README.md) after timing exclusions. The six independently recorded native controls were reused from that release. The comparison covered 479 events, 393 clocks and 30 replay selections. The eight earlier opening rows and six purchase-label rows matched byte for byte.
- The signed suite took 1,669.64 seconds including compilation. This exceeds the five-minute warm target. The measurement does not qualify as a warm benchmark.
- The complete offline Python run passed 3,309 tests at the signed revision. Six new regression cases exposed gaps when moves failed or a retry contradicted the menu. The revised reader at `8a46684` passed 3,316 tests across 39 modules. It rechecked the same signed output. No second signed run was performed. Even if every move fails, the purchase must still connect to the archived move in the independent control. This check grants no movement credit to failed trials.
- The [offline checks](checks.py) rejected 62 inconsistent copies of the observations and retained all six simulated planner failures with their payments and retry charges. The historical executor check reproduced the 36-case report and rejected 108 incomplete turn reports. These checks used no fresh games.

## Reproduction

From the repository root, the first check below uses just the tracked records. The last command also requires the local archives to verify the signature, ordered starts, ledger, source commitments, original signed transcript and prior controls. The 62-file local archive has manifest SHA-256 `49fe2313795c88b11664f45fe13d8e2555a9e500e8e9dfc802308f76112cbe8c`.

~~~sh
export AV2_WORKERS=1
source civvis-rl/scripts/av2.sh
folder=civvis-rl/results/action_v2/deployment-268b9ce
(cd "$folder" && shasum -a 256 -c inventory.sha256)
python "$folder/verify.py" > /dev/null
python "$folder/verify.py" "$AV2_ARTIFACTS" | cmp - "$folder/report.json"
~~~
