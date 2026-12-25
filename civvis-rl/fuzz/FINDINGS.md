# CIVVIS fuzz runs

The 2026-12-12 runs used CIVVIS `0e087d42`, contract `civvis-rl/2`,
cargo-fuzz 0.13.2 and rustc 1.99.0-nightly (`9f36de775`) on macOS arm64.
Each run had its own corpus and a 600-second budget. Coverage instrumentation,
debug assertions and overflow checks were on. ASan was off because CIVVIS
uses mimalloc. The resulting missing sanitizer callback warnings are expected.

| Target | libFuzzer seed | Executions | Seconds | Crash artifacts |
| --- | ---: | ---: | ---: | ---: |
| `step_indices` | 2556035815 | 2,312 | 601 | 0 |
| `apply_action_json` | 2564380839 | 7,764,394 | 601 | 0 |

Both targets exited successfully. Neither found a panic requiring a
containment regression test.

**Seed exposure.** The December 12 `step_indices` campaign mapped its first
four bytes across the full training split (100000–999999). It may have used
maps in the reserved confirmation pool (800000–899999). The run did not
record every map ID. The retained corpus and libFuzzer seed cannot establish
which maps were untouched. Treat this exposure as unresolved when assessing
confirmation data.

Separately, a generator-only replay of Task 15 at `9015e26` yielded 13
distinct reserved IDs. The two Rust strategies (proptest 1.11.0) produced
seven. The Python state machine (Hypothesis 6.178.0, simulated three-step
episodes) produced four explicit and two implicit IDs. Exclude these IDs
from confirmation. This inventory does not bound the historical fuzz run.

`apply_action_json` counts every byte string, including parse failures. Each
parsed action runs on its own clone of turn 5 of training game 100001, played
by Basic AI. All seven starting inputs parsed. EndTurn and Fortify succeeded
and the other five actions returned errors. A separate replay of the 1,723
files retained on disk yielded 1,658 parse failures, six successful actions
and 59 refusals.

## Additional checks

The full nightly cargo-careful suite for `civvis-env` and `civvis-domination`
passed. Ten targeted checks passed again after the final changes to slot
seeding, panic replay, cutoff observations and generated board dimensions.

Miri initially stopped at the external mimalloc function `mi_malloc_aligned`.
The Miri unit-test build now isolates the actual buffer layout module from
the simulator and its C allocator. Both tests passed, covering disjoint
mutable rows and raw rows with zero-width payloads. This check does not
exercise CIVVIS, PyO3 or the allocator.

These historical commands ran from `civvis-rl`. Before repeating the full
suite, check the seed schedules of older tests, including implicit resets.

```sh
cargo +nightly careful test --locked -p civvis-env -p civvis-domination
cargo +nightly miri test --locked -p civvis-env --lib layout
```

## Run the current targets

`step_indices` now maps a little-endian u32 to `750000 + value % 10000`,
within the fixture allocation (750000–759999). It takes each subsequent
little-endian u16 modulo the current Domination menu length and steps the
single environment with refusal auditing enabled. Replaying a historical
input can now select a different map.

`apply_action_json` still clones the fixed turn-five game on seed 100001.
It now checks that a refused action preserves the C10 gameplay hash and
the action-log length. The historical counts above predate these checks.

Run from `civvis-rl/fuzz` with a fresh corpus. The mutator seeds above can
be passed as `-seed=N` after `--`. A timed run's execution count varies.

```sh
python - <<'PY'
from pathlib import Path
import json
import struct

actions = Path("corpus/apply_action_json")
steps = Path("corpus/step_indices")
for folder in (actions, steps):
    folder.mkdir(parents=True, exist_ok=True)
for action in [
    dict(type="end_turn"),
    dict(type="found_city", unit=1),
    dict(type="fortify", unit=2),
    dict(type="move", unit=2, to=[1, 4]),
    dict(type="propose_deal", player=1, give_gold=1),
    dict(type="demand_gold", player=1, gold=1),
    dict(type="research", tech="mining"),
]:
    (actions / action["type"]).write_text(json.dumps(action, separators=(",", ":")))
for name, indices in [("start", [0]), ("turns", [1] + [0]*16), ("orders", range(64))]:
    (steps / name).write_bytes(struct.pack("<I" + "H"*len(indices), 1, *indices))
PY
cargo +nightly fuzz run step_indices --sanitizer none --codegen-units 16 -- -max_total_time=600 -print_final_stats=1
cargo +nightly fuzz run apply_action_json --sanitizer none --codegen-units 16 -- -max_total_time=600 -print_final_stats=1
```
