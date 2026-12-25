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

`step_indices` maps a little-endian u32 into the training split, then takes
each little-endian u16 modulo the current Domination menu length. It drives
the single environment directly with refusal auditing on, so panics reach
libFuzzer before the batch can contain them.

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

Run these commands from `civvis-rl`.

```sh
cargo +nightly careful test --locked -p civvis-env -p civvis-domination
cargo +nightly miri test --locked -p civvis-env --lib layout
```

## Reproduce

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
