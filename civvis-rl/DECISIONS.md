# civvis-rl decision log

Each entry gives the decision, the evidence behind it and how to reverse it. "Phase 0" and "P0-N" refer to the measurements in the Step 1 implementation plan (`docs/superpowers/plans/2026-12-07-civvis-rl-thin-wrapper.md`), taken on CIVVIS `0e087d42` on an Apple M4 Pro. Linux is unmeasured unless an entry says otherwise.

## D1. CIVVIS pin `0e087d42`, consumed read-only and unpatched (2026-12-07)

- **Decision:** link CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f` (2026-12-06, #6794; crate version 0.6.0, `git describe` v0.6.0-5387-g0e087d42e) with feature `closed-experiments`, and never patch it. CIVVIS's own contributor workflow (`tools/civvis_collab.py`, its `AGENTS.md`/`CLAUDE.md`) is not followed.
- **Evidence:** the user's pin amendment to the Step 1 brief.
- **Guard:** `crates/env/tests/pin.rs::civvis_is_pinned` checks the checked-out HEAD of `third_party/CIVVIS` and `manifests/civvis_pin.txt`.

## D2. CIVVIS is a git submodule, populated cheaply by `fetch_civvis.sh` (2026-12-10)

- **Decision:** the repository tracks CIVVIS as a submodule at `third_party/CIVVIS` (bootstrap commit `b481ef1`), and its gitlink is the pin. The plan assumed a gitignored clone, so `third_party/` is **not** in `.gitignore`. A full submodule clone costs about 31 GB (measured on the submodule git dir). `scripts/fetch_civvis.sh` instead fills the submodule path with a treeless clone and a sparse checkout that skips `docs/eval/` (617 MB), then checks out the pin.
- **Consequence:** CIVVIS's own `civvis_orders` bin tests read `docs/eval/2026-11-05-same-turn-wall-handoff.native.json` with `include_str!` (`src/bin/civvis_orders/same_turn_wall_handoff_tests.rs:138`), so `cargo test` or `--all-targets` *of CIVVIS itself* does not compile on the sparse tree. The wrapper only links CIVVIS as a library, and `cargo check --lib` passes on the sparse tree. CIVVIS's own test suite is not part of this workflow.
- **Reverse:** to go back to an untracked clone, remove the submodule, add `third_party/` to `.gitignore` and keep using `fetch_civvis.sh`.

## D3. Lockfile seeded from CIVVIS's (2026-12-10)

- **Decision:** `civvis-rl/Cargo.lock` started as a copy of `third_party/CIVVIS/Cargo.lock`. Packages shared with CIVVIS keep its versions (libm 0.2.16, serde 1.0.229, serde_json 1.0.151, memchr 2.8.3, mimalloc 0.1.52, libmimalloc-sys 0.1.49, …).
- **Evidence:** a fresh resolution on 2026-12-10 already drifted (`cc` 1.13.0 against CIVVIS's 1.4.5), so an unseeded lock would build a different CIVVIS from the one Phase 0 measured.
- **Guard:** `pin.rs::shared_lock_versions_match_civvis`.

## D4. Toolchain 1.97.1

- **Decision:** `civvis-rl/rust-toolchain.toml` pins `1.97.1`, the compiler Phase 0 used.
- **Caveat:** rustup looks for toolchain files from the *current directory* upwards. The plan's commands run from the repository root with `--manifest-path`, so they use the caller's default toolchain, which is 1.97.1 on the measurement machine. Run from inside `civvis-rl/` to get the pin enforced.

## D5. Blind seeds re-drawn to `20100..=20199` (2026-12-07)

- **Decision:** `manifests/splits.json` is `train 100000..=999999`, `dev 10000..=10049`, `blind 20100..=20199` (locked).
- **Evidence:** before the plan was written, one Phase-0 scaling run used seeds `20000..=20036`, inside the handoff's original blind range `20000..=20099`. It measured random-policy throughput only. No policy, checkpoint or hyper-parameter was chosen with those seeds, and its output was not kept.
- **Reverse:** if the original range is preferred with this disclosure on file, change the blind pair in `splits.json` and the blind-range tests (Task 1 `splits_are_valid_and_disjoint`, Task 10).
- **Guard:** `pin.rs::splits_are_valid_and_disjoint`; Task 10 refuses blind seeds at runtime.

## D6. Keep mimalloc as the global allocator (2026-12-07)

- **Decision:** CIVVIS's `#[global_allocator] static GLOBAL: MiMalloc` (`src/lib.rs:38-40`) serves every Rust allocation in the extension. The handoff's Step 0.4 allocator patch is not applied.
- **Evidence:** P0-8. On macOS, 300 Rust-owned arrays adopted by NumPy and torch, GIL-released games during torch matmuls, `PYTHONMALLOC=debug -X dev`, and fork/spawn/forkserver children all pass.
- **Open:** Linux x86_64 manylinux is UNVERIFIED (mimalloc uses initial-exec TLS unless `local_dynamic_tls` is on). Task 19 settles it. Patching is a go/no-go fallback, not a default.

## D7. `K_max = 512`, order cap 64 (2026-12-07)

- **Evidence:** P0-5. The largest menu observed was 468 and the most seat-0 decisions in one turn was 54. Truncation is counted per row (C7).

## D8. In-process threads ≤ performance cores; scale out with processes (2026-12-07)

- **Evidence:** P0-3. Threads peak at 8 workers (21,724 decisions/s) and fall at 12 (14,810), because `civvis::name::Name::new` takes a global interner `RwLock` on every call (37.2% of samples at 12 workers). Separate processes keep scaling (29,789 decisions/s at 12).

## D9. The domain menu is built from the fog-honest view (2026-12-07)

- **Evidence:** P0-9. `legal_actions` on the real game and on `player_decision_view` differ in 39.6% of decisions against AdvancedAi, so a real-game menu leaks hidden state. Candidate features computed on the view raised 0 panics in 16,701 decisions.
- **Consequence:** the env absorbs the resulting refusals (C10).

## Go/no-go: PyO3 path vs Unix-socket fallback

Task 19 fills in the measured values. The criteria and the fallback design are in the plan's "Go/no-go" section.

| # | Criterion | Status |
|---|---|---|
| G1 | Allocator suite passes on macOS arm64 and Linux x86_64 manylinux in fresh venvs with torch 2.15.0 | macOS: PASS on the experiment extension (P0-8). Linux: pending (Task 19) |
| G2 | "Thin": FFI overhead ≤ 5% vs Rust, total wrapper overhead ≤ 10% vs raw CIVVIS, fixed overhead ≤ 50 µs | pending (Task 18) |
| G3 | Containment: injected panic → `EnvPanic`, process and other envs survive; 600 s fuzz campaigns find no uncontained abort beyond a documented stack overflow | pending (Tasks 10, 12, 15) |
| G4 | Determinism through Python and golden traces pass on both platforms | pending (Tasks 5, 13) |
