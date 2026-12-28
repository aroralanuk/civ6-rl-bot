# Tasks 27 and 28 · Engineering handoff before the development replay

**Disposition — HOLD.** The release can run the controlled attribution diagnostic. These records cover engineering cases and the prospective schedule only. They contain no development answers, no timing comparison and no evidence from a trained policy. Keep confirmation closed.

## What changed

- In [attribution.rs](../../../tools/ttm/src/lab/attribution.rs), both boards now contribute evidence about payment, placement and current strategic commitments. Physical city and district defenses are recorded separately from hostile targets and peaceful blockers. War and movement checks cover both unit operands. A shared Fortify no longer replaces an earlier missed move as the cause of failed co-location. Competing producers can still make a cause unknown.
- The [strike reader](../../../scripts/av2/strike.py) checks physical and remote defenders, hostility, visibility, actor identity and the immutability of refusals. The eight longer engineering games supply real retained strike evidence. They predate the final Fortify change.
- The [teacher executor](../../../tools/ttm/src/lab/executor.rs) and [observed-state comparison](../../../tools/ttm/src/lab/memory.rs) check public city yields, trade routes and strategic income before retaining a plan. After a surviving strike, an approach move can invalidate the remaining reserve even if the finishing attack is still offered.

## Task 27 · Diagnostic scope

The seven release tests used four starts on the final integrated build. The short rehearsal retained nine matching witnesses and exercised no melee. Separately, [horizon.json](horizon.json) covers eight T250 cases on engineering maps 100123 and 100139, both seats and both teacher modes. Each case used a native game, a legacy-menu game and a single intervention. The 24 starts came from source `67344d2f80d3fdd346dafb55165168c54e2dc0a2`. Reader `970ca9f` reproduced the earlier `b2920fc` report byte for byte.

| Engineering count | Value |
|---|---:|
| Requested orders / covered / decisions | 105,002 / 31,228 / 31,275 |
| Retained events / strike witnesses | 12,370 / 162 |
| Melee requests / misses | 120 / 54 |
| Historical classification of those misses | 51 missing or unowned, 1 out of moves, 2 other |

A missing actor is a symptom. These two maps cannot establish the cause of a missing unit or confirm the historical 677/687 ratio on the development maps.

The final release uses `68e86142104732705b328d71abfa6fdf9ba2c795`, CIVVIS `0e087d42e7e21ccba2bf941a528bf305fc9da50f` and executable SHA-256 `654af7596c6202ce11738a31040d650cb0edea674abc454204ff8b2d741e5ec4`. The first preview stopped when the build-specific protocol digest changed. Substituting the old protocol commitment in memory reproduced the old binding. The 16 other inputs stayed fixed. Both readers then agreed on the fresh 17-file binding and the prospective run.

| Commitment | SHA-256 |
|---|---|
| Input binding | `b70c3d980ac9c694ffc9078f0274f23d8379de6091543ebe4dc00b2067983ec0` |
| Run | `078e38dd0d4b7e6f75cf9895aefc80d150e035016bff340d072428ddcb152092` |
| Projected constructor sequence | `22f5e7fc17264c3133a97ee9d83d6d098398052a567ec8e58d44f0049e6824fb` |

The prospective schedule uses one worker, 50 development maps, two teacher modes, both seats and `N → M → M-toggle` per case. Require 200 matched cases, 600 accounted physical starts, frozen M identity and per-case historical joins before interpreting live evidence. Preserve every unexplained difference and missing witness.

## Task 28 · Why the original forecast fails

[reserve.json](reserve.json) compares 36 three-turn histories against the preceding release. All 337 choices and all game summaries were unchanged. Four direct native paths of eight states each matched the 36 corresponding controls. There were 890 events, 108 teacher turn reports, 38 extra plans, 32 recoveries and 14 committed forks. The release used 22 test starts, 72 dispatch starts, four independent native starts and zero resume starts.

All eight predicted Scout-queue changes still occurred relative to the older forecast baseline. Only 26 of 28 negative controls were unchanged. The two unexpected reporting differences on `M-V-0-checkpoint`, map 100139, make the exact forecast **FAIL**. The independent reproduction found both in the strict economic comparison.

| Seat and turn | Previous → current | Effect |
|---|---|---|
| 0, T2 | `exact → city_changed` | EndTurn applied but lost exact-effect credit. |
| 1, T1 | `unit_changed → city_changed` | The economic check runs first. The warrior still had projected 50 versus observed 70 HP. |

At founding, after the intervening move and after EndTurn, both boards modeled 5 production. The public adjustment added 1 only to the observed city, giving 6. Mapped city records, routes and strategic readings agreed. The underlying reason for the adjustment remains unknown. Retain the conservative veto. Five of sixteen R/V comparisons still differ. The short openings cannot establish long-run value, exact private controller memory or learned deployment.

## Custody and offline verification

[accounting.json](accounting.json) covers 16 attempts including failed regressions. Of 227 physical starts, 224 reconciled. `closing-01` lacked the second seat's test-only pin and stopped after three starts. Those three remain permanently quarantined. Only the four fresh, reconciled `closing-02` starts support the diagnostic. No change to the simulator or historical datasets was required.

Run from the project root with Python 3.12. The compact check needs the tracked files alone. The second command also checks all 952 listed files against the immutable inventory, joins the raw summaries and checks the exact pre-dispatch input and constructor schedule. It requires the local content-addressed archive. Neither command builds Rust, runs a game or opens a roster.

```sh
d=civvis-rl/results/action_v2/attribution-a36ae33f3696
(cd "$d" && shasum -a 256 -c SHA256SUMS && python3 -O verify.py)
python3 -O "$d/verify.py" --archive artifacts/action_v2/a36ae33f3696ff8246857230fa50a422f03a22aba79b778dcf35d3397a441842
```
