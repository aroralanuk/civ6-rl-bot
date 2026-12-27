# Task 28 · Why the matched teacher traces changed

**All 26 changes reproduced. Checkpoint retention remains unproven.** We
rechecked 36 three-turn engineering cases against the [frozen comparison](../engineering-84c162740bbd/README.md).
Ten cases agreed throughout. Of the other 26, nine changed a selected
action. All 337 release choices belonged to the offered menus.

| First difference and subsequent behavior | Cases |
|---|---:|
| R rejected the checkpoint, with identical actions | 9 |
| V changed verification at the end of the turn, with identical actions | 8 |
| R rejected the checkpoint, then changed the warrior's destination | 3 |
| R replanned after a sighting, then reordered Scout production and movement | 3 |
| V replanned after a sighting, then began Scout production one turn earlier | 3 |

Each row counts paired runs, including related planner settings. These
cases cover two engineering maps and both seats. The nine action changes
arise from two map/seat combinations. They provide no win-rate estimate.

On 100139 seat 1, the warrior ended T2 at (19, 10) in both runs. At the
same T3 decision, the older checkpoint chose (19, 11), and the release
chose (18, 10). The old fresh-planner control already took the release
route. This implicates the rollback. The precise private memory field
behind the ranking cannot be read back.

On 100123 seat 0, both traces moved unit 2 to (14, 5) on T2. The
release recorded a sighting and cancelled the remaining requests.
The new choices agree with the corresponding planners in the paired
controls. The recorded sighting category does not identify the object.

## What the archive can establish

The release rolled back all 63 native replanning frames (R) and all 63
observation-only frames (V). The legacy executor (L) supplied all 12
commits. The 19 earlier R commits each became a native mismatch. Each
had one planning refresh and an exact order ledger. A refresh can write
agent notes outside the successful log. The archived count alone cannot
distinguish that from other state changes.

No stale R/V submission was apparent in these traces. The panel had no
refusals or captures. A follow-up must verify a positive checkpoint and
reject changed gameplay or observation effects, keeping private state
outside learner inputs. Preserve the original strict comparison. In
particular, an equal successful log alone cannot establish safe retention.
The archived menus also do not test levied units under fog.

## Recheck without starting games

Run from `civvis-rl/` with the closed engineering archive and guard kit
installed. The [standalone checker](diagnose.py) reconstructs both panels,
checks both file projections, and reproduces the 52 historical and
release hashes, first events and changed row fields. The [case report](evidence.json)
contains paths relative to the archived `release28-01/` directory.
The checker stops if Python has disabled assertions.

```sh
set -eu
root="$(cd ../artifacts/action_v2 && pwd -P)"
out=results/action_v2/replanning-97ee2412ef1b
(cd "$out" && shasum -a 256 -c SHA256SUMS)
for key in 84c162740bbd46356c6a85e6ce62a7f5dee8e417cc3ce43d8eafd5a9d3baba4d 10bbd5e3783b4575ee53c8dc8cc0f2f9e1ecc6d861c1beefc3f35e503c6e3797; do
  (cd "$root/$key" && printf '%s  SHA256SUMS\n' "$key" | shasum -a 256 -c - && shasum -a 256 -c SHA256SUMS >/dev/null)
done
python -I -B "$out/diagnose.py" "$root" | cmp - "$out/evidence.json"
```
