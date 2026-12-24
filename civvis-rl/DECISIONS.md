# civvis-rl decision log

Each entry gives the decision, the evidence behind it and how to reverse it. "Phase 0" and "P0-N" refer to the measurements in the Step 1 implementation plan (`docs/superpowers/plans/2026-12-07-civvis-rl-thin-wrapper.md`), taken on CIVVIS `0e087d42` on an Apple M4 Pro. Linux is unmeasured unless an entry says otherwise.

## D1. CIVVIS pin `0e087d42`, consumed read-only and unpatched (2026-12-07)

- **Decision:** link CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f` (2026-12-06, #6794; crate version 0.6.0, `git describe` v0.6.0-5387-g0e087d42e) with feature `closed-experiments`, and never patch it. CIVVIS's own contributor workflow (`tools/civvis_collab.py`, its `AGENTS.md`/`CLAUDE.md`) is not followed.
- **Evidence:** the user's pin amendment to the Step 1 brief.
- **Guard:** `crates/env/tests/pin.rs::civvis_is_pinned` checks the CIVVIS gitlink, the checked-out HEAD and tracked files, and `manifests/civvis_pin.txt`.

## D2. CIVVIS is a git submodule, populated cheaply by `fetch_civvis.sh` (2026-12-10)

- **Decision:** the repository tracks the CIVVIS gitlink at `third_party/CIVVIS` (bootstrap commit `b481ef1`). `.gitignore` excludes untracked files under `third_party/`. A full submodule clone costs about 31 GB (measured on the submodule git dir). `scripts/fetch_civvis.sh` stages a treeless clone at the pin, skips `docs/eval/` in the sparse checkout (617 MB), and publishes the checkout after it succeeds.
- **Consequence:** CIVVIS's own `civvis_orders` bin tests read `docs/eval/2026-11-05-same-turn-wall-handoff.native.json` with `include_str!` (`src/bin/civvis_orders/same_turn_wall_handoff_tests.rs:138`), so `cargo test` or `--all-targets` *of CIVVIS itself* does not compile on the sparse tree. The wrapper only links CIVVIS as a library, and `cargo check --lib` passes on the sparse tree. CIVVIS's own test suite is not part of this workflow.

## D3. Lockfile seeded from CIVVIS's (2026-12-10)

- **Decision:** `civvis-rl/Cargo.lock` started as a copy of `third_party/CIVVIS/Cargo.lock`. Packages shared with CIVVIS keep its versions (libm 0.2.16, serde 1.0.229, serde_json 1.0.151, memchr 2.8.3, mimalloc 0.1.52, libmimalloc-sys 0.1.49, …).
- **Evidence:** a fresh resolution on 2026-12-10 already drifted (`cc` 1.13.0 against CIVVIS's 1.4.5), so an unseeded lock would build a different CIVVIS from the one Phase 0 measured.
- **Guard:** `pin.rs::shared_lock_versions_match_civvis` compares both locked Cargo dependency trees rooted at CIVVIS, including build dependencies. Proptest pulls in a second major version of `syn` through `zerocopy-derive`. The CIVVIS tree must still use the original version.

## D4. Toolchain 1.97.1

- **Decision:** `civvis-rl/rust-toolchain.toml` pins `1.97.1`, the compiler Phase 0 used.
- **Usage:** run Cargo from inside `civvis-rl/` so rustup selects 1.97.1. From the repository root, use `cargo +1.97.1 test --manifest-path civvis-rl/Cargo.toml --locked`.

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

## D10. A dead learner seat does not yield (2026-12-12)

- **Decision:** when the current seat is a learner that CIVVIS has eliminated (`players[seat].alive == false`), `Env::advance()` applies `EndTurn` for it and plays on. The learner is never offered that decision. With one learner, the episode therefore ends on the step that eliminated it. In self-play the other learner keeps playing, and the dead seat's outcome arrives when the episode ends.
- **Evidence:** a loyalty flip at the start of a seat's own turn can take its last city, so CIVVIS marks it dead (`src/game/victory.rs:669`) while it is still `current`. `legal_actions` does not check `alive` and still lists 12 to 58 actions. With a passive learner (found the capital, then only `EndTurn`) against AdvancedAi at `max_turns = 100`, this happened on 5 of seeds `100100..=100199`: 100113, 100139, 100152, 100163 and 100188. CIVVIS's own loop also ends the turn of a seat that is still current (`src/ai.rs:866-868`).
- **Guard:** `crates/env/tests/env_loop.rs::eliminated_learner_ends_episode`. The independent passive golden trace covers seed 100139.
- **Contract:** `civvis-rl/2` records this rule in C2 and clarifies the terminal reward and raw capture-menu exceptions to C10.
- **Reverse:** remove the dead-seat arm in `Env::advance()`, the matching rule in the `env_loop.rs` oracle, and the Task 5 trace.

## D11. An eliminated major scores a loss, even in a drawn game (2026-12-12)

- **Decision:** a major that is dead when the episode ends gets the loss reward, whether or not the game has a winner. A major still alive at a turn-cap draw gets the draw reward.
- **Evidence:** eliminating a seat does not end the game by itself under domination-only rules. On seeds 100139 and 100188 (setup as in D10) the learner dies on turns 84 and 83, and the game runs on to a turn-cap draw. Scoring those games as draws would reward dying the same as surviving.
- **Guard:** `WinLossJudge` in `crates/env/src/raw.rs`, checked by `eliminated_learner_ends_episode`. `DominationJudge` applies the same rule at the turn cap, on truncation and when a peer stalls.
- **Reverse:** score by `winner` alone in both judges.

## D12. Only military conquests earn a win (2026-12-12)

- **Decision:** `VerdictRewards` pays +1 for a military win, −1 for a loss or a policy stall, and −0.15 for surviving a turn-cap draw. An unfounded major receives −1 in an unfounded victory, everyone else receives 0. A peaceful winner and a surviving peer of a stalling seat also receive 0.
- **Evidence:** CIVVIS can declare a winner without a military capture. Awarding +1 for a loyalty transfer, a rival that never founded or a stalled peer would train the wrong objective.
- **Guard:** `crates/domination/tests/verdict.rs` checks the verdicts and rewards. Pass a different `VerdictRewards` to adjust the training objective.

## D13. Training rollouts and recovery (2026-12-12)

- The first reset has episode id 0. Later resets, including explicit seeds and recovery from a failed reset, use the next id for that slot. A reset with selected ids pairs seeds in caller order. The first reset must cover every slot. Fork and restore replace a board while preserving the destination slot’s reset counter. Restoring into a fresh slot starts at id 0.
- Apply the decision limit at the next real choice. If the last order also hits the order cap, resolve the stall penalty or forced end turn first. A terminal result takes priority. For a truncation, bootstrap from the final learner view. Menu-dependent state such as attack availability is encoded before the candidate payloads are cleared. Both endings reset on the following call. Explicit resets and automatic resets pay zero in batch output.
- For a rollout, allocate two batches with `new_out_buffers(env.spec)`. Keep one with the policy while stepping into the other. Once a buffer is handed back to the environment its old observations can be overwritten. Store any longer-lived tensors separately. Calls on one environment share a lock. Give each process its own environment.
- NumPy permits any nonzero byte for true. Rust accepts only 1. The binding checks layouts and overlap, then normalizes the five flag columns through byte views before borrowing typed slices. If validation later rejects another buffer, a true flag may already have its raw byte normalized. Its logical value is unchanged.
- In contract v2, C4 keeps the reset and end flags independent. A probe can reject an opening position before the first decision. Such a position has a verdict and no legal index. An automatic reset still ignores the supplied index, so skip that row when recording transitions. All-AI evaluation stays available through the single-game API.
- Set `dump_dir` to retain attempted learner actions. A Python dump records the profile and resolved config, seed, optional restore snapshot and fork offsets. Recreate the same profile and replay the recorded actions, repeating each fork at its offset. Custom Rust plugins must be supplied by the caller. Without it, history is bounded at 32 attempts. A batch error identifies failed slots and preserves the healthy rows. Consume those rows before resetting the failed slots.
- To regenerate the independent fixtures from `civvis-rl/`, use `cargo run --locked --release -p civvis-golden -- --seeds 100001,100002 --opponents advanced,basic,random --passive 100139:advanced --out tests/golden`. The random policy uses a 6% EndTurn draw and otherwise samples an unrefused order when possible.

## D14. Menu defaults for measurement (2026-12-12)

- Resolve action indices in the current profile. The Domination and probe menus use the typed C7 ordering. The raw oracle preserves CIVVIS order with EndTurn moved to the front when available. The single-game Rust `Env` exposes the full menu. The batched `VecEnv` presents the first `k_max` entries and reports the overflow.
- Use `ForceEndTurn` for the probe runs. With about 150 uniformly sampled candidates, a learner misses EndTurn for 64 decisions roughly 65% of the time. The configurable stall policy charges that learner −1 when the cap is reached.
- Leave the production allowlist unset while measuring teacher choices. The Ancient/Classical preset is available for later training. Mandatory capture choices take priority over the order cap.

## D15. Interpreting the learner's observation (2026-12-12)

The board must match the requested dimensions. On the pinned simulator, selecting `duel_pangaea` with the 28×18 defaults produces 35×16 storage. Construction rejects the mismatch before exposing an invalid tensor layout.

- A pending menu and its features read the same decision view. The environment releases that view before applying an order. Single-game tools can use `Env::decision()` to borrow the view and the turn counters together.
- Plane 30 divides remaining movement by the unit type's ruleset allowance and clamps the result to [0, 1]. A unit with promotion or embarkation bonuses can still show 1 after spending part of its allowance. The dynamic denominator is private in CIVVIS (`src/game/movement.rs:498–630`). Revisit this if CIVVIS exposes it.
- Candidate IDs are one-based. ID 0 means an action has no named payload and −1 marks padding. Use the manifest vocabulary from the run that produced the checkpoint. War targets follow the seven stock rival slots, with reserved IDs for additional opponents so targets stay distinct on larger maps.
- Production duration is an estimate. It accounts for work invested at the matching placement and divides the remaining cost by modified city production, floored at one per turn.

## D16. What the fog test covers (2026-12-12)

The two [mutation suites](crates/domination/tests/fog_leak.rs) each held every actor input and candidate list constant for 1,000 decisions on training seeds 300000–300102. No mutation panics were skipped. The sample covers the first 35 turns. On alternating maps the sampler delayed settlement to keep enough Settlers through first contact. Treat this as targeted coverage of hidden changes, not an estimate of their frequency.

| Contact | Stock tensor changed on eligible mutations | Direct hidden-state reads changed | Real menus lost FoundCity |
|---|---:|---:|---:|
| Unmet | 600/600 | 800/800 | 200/200 |
| Met, outside sight | 200/200 | 800/800 | 200/200 |

The stock control checks fogged improvements in both suites and unseen city population and technology changes before contact. A moved city can raise the sight line or affect loyalty and public yields. Those changes make a pair ineligible before the encoder sees it.

## D17. Branching a rollout and saving a board (2026-12-12)

Use an in-process fork to compare alternative actions with Advanced or Basic opponents. Both matched for 200 further decisions. A three-major game on training seed 100215 also kept the capital transfer history through a subsequent military win. RandomAi has no fork operation, so a fork with a Random seat restarts that opponent's seeded stream.

Use [snapshots](results/snapshot_exactness.md) to inspect a position. All 50 immediate gameplay hashes matched, but only 2 of 50 continuations matched over the next eight decisions or until done. Both successes came before the opponent had taken a turn. CIVVIS omits the log, and the wrapper recreates the judge and AI from the board. For durable replay retain the run manifest, seed, profile settings and attempted learner actions, including refusals. With a dump directory configured, a panic file also carries the original snapshot after a restore and the number of attempted actions before each fork. For each entry in `fork_offsets`, fork after that many actions and continue on the new branch. This reproduces RandomAi restarts.

## Go/no-go: PyO3 path vs Unix-socket fallback

Task 19 fills in the measured values. The criteria and the fallback design are in the plan's "Go/no-go" section.

| # | Criterion | Status |
|---|---|---|
| G1 | Allocator suite passes on macOS arm64 and Linux x86_64 manylinux in fresh venvs with torch 2.15.0 | macOS: PASS on the experiment extension (P0-8). Linux: pending (Task 19) |
| G2 | "Thin": FFI overhead ≤ 5% vs Rust, total wrapper overhead ≤ 10% vs raw CIVVIS, fixed overhead ≤ 50 µs | pending (Task 18) |
| G3 | Containment: injected panic → `EnvPanic`, process and other envs survive; 600 s fuzz campaigns find no uncontained abort beyond a documented stack overflow | pending (Tasks 10, 12, 15) |
| G4 | Determinism through Python and golden traces pass on both platforms | pending (Tasks 5, 13) |
