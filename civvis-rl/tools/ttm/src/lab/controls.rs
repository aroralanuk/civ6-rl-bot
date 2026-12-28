//! Matched reference gate. The runner owns authorization, use records,
//! atomic map publication and stdout. N0 is an audit of N, not a third arm.
use std::collections::BTreeMap;

use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::{hash, manifest};
use serde_json::json;

use super::native::{self, Episode, Fingerprint, Turn};
use super::protocol::{
    CaseKey, Change, Design, Digests, Event, Origin, Outcome, Source, Study, Summary, EVENT,
};
use super::runner::{Inputs, Plan, TraceSink};
use super::{Handler, Result};

pub use super::native::{native, unrestricted};

pub const HANDLER: Handler = Handler::Ready(plans);

fn plans(input: &Inputs) -> Result<Vec<Plan>> {
    input.split.validate()?;
    if input.command != "controls" || !input.split.roles.dev.iter().copied().eq(10000..10050) {
        return Err("controls requires the complete reviewed dev panel".into());
    }
    let config = EnvConfig {
        seats: vec![SeatKind::Advanced, SeatKind::Basic, SeatKind::Basic],
        max_turns: 250,
        opponents_fog_honest: true,
        ..EnvConfig::micro_duel()
    };
    Ok(vec![Plan {
        seeds: input.split.roles.dev.clone(),
        design: Design {
            study: Study::C,
            config,
            modes: vec![true],
            arms: ["N".into(), "U".into()],
            variant: "controls".into(),
            executor: "U".into(),
            profile: "domination".into(),
            contract: manifest::CONTRACT.into(),
            encoder: "none".into(),
            vocabulary: vec![],
            settings: BTreeMap::from([
                ("starts".into(), json!(["N0","N","U","replay-N","replay-U"])),
                ("fog_memory".into(), json!(true)),
                ("war_ledger".into(), json!(false)),
                ("judge".into(), json!("DominationJudge, one observation per AI batch including fallback")),
                ("teacher".into(), json!("AdvancedAi::new, mode read back on N0, Task 16 probe, U and each U fork")),
                ("replay".into(), json!("all successful teacher orders on actual clone, keep fork")),
                ("growth".into(), json!("owned population")),
                ("spend".into(), json!("successful purchase debits in thousandths of gold plus faith, separate totals in counters")),
                ("snapshot".into(), json!("end of world turn, at risk if reached, terminal carried")),
                ("cpu_ns".into(), json!("unmeasured")),
            ]),
        },
        inputs_sha256: BTreeMap::new(),
        run,
    }])
}

pub fn same_summary(a: &Summary, b: &Summary) -> bool {
    a.winner == b.winner
        && a.turn == b.turn
        && a.verdict == b.verdict
        && a.score == b.score
        && a.cities == b.cities
        && a.power.map(f64::to_bits) == b.power.map(f64::to_bits)
}

fn digests(value: &Fingerprint) -> Digests {
    Digests {
        game: format!("fnv1a64:{:016x}", value.game),
        log: format!("fnv1a64:{:016x}", value.log),
        visible: value.visible.clone(),
    }
}

// For paired comparisons before/after are respectively the reference and
// the tested run at the same boundary. No learner menu or hidden AI attempt.
fn boundary(
    episode: &Episode,
    turn: Option<&Turn>,
    status: &str,
    a: &Fingerprint,
    b: &Fingerprint,
) -> Event {
    let mut event = record(&episode.key, &episode.detail.id, status, a, b);
    event.turn = turn.map_or(episode.summary.turn, |t| t.turn);
    event.seat = turn.map_or(episode.key.seat, |t| t.seat);
    event.end_cause = turn.is_none().then(|| episode.detail.end_cause.clone());
    event
}

fn record(case: &CaseKey, arm: &str, status: &str, a: &Fingerprint, b: &Fingerprint) -> Event {
    let mut resources = vec![Change {
        field: "log_len".into(),
        before: json!(a.log_len),
        after: json!(b.log_len),
    }];
    for (name, before, after) in [
        ("agent_notes", &a.notes, &b.notes),
        ("fog_memory", &a.fog_memory, &b.fog_memory),
    ] {
        if before != after {
            resources.push(Change {
                field: name.into(),
                before: json!(before),
                after: json!(after),
            });
        }
    }
    if a.visible != b.visible || a.view_without_notes != b.view_without_notes {
        resources.push(Change {
            field: "view_without_agent_notes".into(),
            before: json!(a.view_without_notes),
            after: json!(b.view_without_notes),
        });
    }
    Event {
        schema: EVENT.into(),
        key: case.clone(),
        arm: arm.into(),
        sequence: 0,
        turn: 0,
        seat: case.seat,
        decision: 0,
        plan: None,
        frame: None,
        parent: None,
        order_offset: 0,
        source: Source::Boundary,
        origin: Origin::Observed,
        action: None,
        prefix_len: 0,
        index: None,
        full_rank: None,
        refused: None,
        error: None,
        before: digests(a),
        after: digests(b),
        units: vec![],
        queues: vec![],
        resources,
        captures: vec![],
        status: status.into(),
        end_cause: None,
    }
}

struct Witnesses<'a> {
    sink: &'a mut dyn TraceSink,
    next: [u64; 2],
}

impl Witnesses<'_> {
    fn emit(&mut self, mut event: Event) -> Result<()> {
        let index = match event.arm.as_str() {
            "N" => 0,
            "U" => 1,
            _ => return Err("unknown control arm".into()),
        };
        event.sequence = self.next[index];
        self.sink.event(&event)?;
        self.next[index] += 1;
        Ok(())
    }

    fn ai(&mut self, episode: &Episode) -> Result<()> {
        if let Some(t) = episode.teacher_turns().next() {
            let mut event = boundary(episode, Some(t), "ai_turn", &t.before, &t.after_ai);
            event.source = Source::AiLog;
            self.emit(event)?;
        }
        if let Some(t) = episode.turns.iter().find(|t| t.fallback) {
            let mut event = boundary(episode, Some(t), "ai_fallback", &t.after_ai, &t.after);
            event.source = Source::Fallback;
            event.action = Some(civvis::game::Action::EndTurn);
            event.refused = Some(false);
            self.emit(event)?;
        }
        Ok(())
    }

    // Save the first occurrence of each *kind* of drift. Agent notes often
    // differ earlier than gameplay. Don't let that mask a later board change.
    fn drift<'a>(
        &mut self,
        ep: &Episode,
        label: &str,
        pairs: impl Iterator<Item = (&'a Turn, &'static str, &'a Fingerprint, &'a Fingerprint)>,
    ) -> Result<u64> {
        let mut seen = [false; 6];
        let mut count = 0;
        for (turn, phase, a, b) in pairs {
            let changed = [
                a.game != b.game,
                a.log != b.log || a.log_len != b.log_len,
                a.visible != b.visible,
                a.notes != b.notes,
                a.fog_memory != b.fog_memory,
                a.view_without_notes != b.view_without_notes,
            ];
            if a != b {
                count += 1;
                if changed
                    .iter()
                    .zip(&seen)
                    .any(|(&diff, &reported)| diff && !reported)
                {
                    self.emit(boundary(ep, Some(turn), &format!("{label}{phase}"), a, b))?;
                    for (prior, change) in seen.iter_mut().zip(changed) {
                        *prior |= change;
                    }
                }
            }
        }
        Ok(count)
    }

    fn compare(&mut self, expected: &Episode, actual: &mut Episode) -> Result<()> {
        let first = expected.detail.id == "N0";
        let label = if first { "N0_vs_N" } else { "N_vs_U" };
        let a = &expected.detail;
        let b = &actual.detail;
        let drift = self.drift(
            actual,
            label,
            expected
                .turns
                .iter()
                .zip(&actual.turns)
                .enumerate()
                .flat_map(|(i, (left, right))| {
                    // Successive turns share the previous batch's end state.
                    [
                        (i == 0).then_some((right, "_initial", &left.before, &right.before)),
                        Some((right, "", &left.after_ai, &right.after_ai)),
                        (left.fallback || right.fallback).then_some((
                            right,
                            "_fallback",
                            &left.after,
                            &right.after,
                        )),
                    ]
                    .into_iter()
                    .flatten()
                }),
        )?;
        let same_log = expected.log == actual.log;
        let same_batches = expected.turns.len() == actual.turns.len()
            && expected.turns.iter().zip(&actual.turns).all(|(l, r)| {
                (
                    l.turn,
                    l.seat,
                    l.before.log_len,
                    l.after_ai.log_len,
                    l.fallback,
                ) == (
                    r.turn,
                    r.seat,
                    r.before.log_len,
                    r.after_ai.log_len,
                    r.fallback,
                )
            });
        // N0 and N are two executions of the same controllers. Even drift
        // erased at the next boundary invalidates this independent control.
        // For U, keep the diagnostic comparison of AI-only state separate.
        let same_terminal = expected.terminal == actual.terminal;
        let equal = (!first || (drift == 0 && same_terminal))
            && same_summary(&expected.summary, &actual.summary)
            && a.victory_type == b.victory_type
            && a.end_cause == b.end_cause
            && a.military_provenance == b.military_provenance
            && a.alive == b.alive
            && a.turns == b.turns
            && a.growth == b.growth
            && a.spend == b.spend
            && serde_json::to_vec(&a.snapshots)? == serde_json::to_vec(&b.snapshots)?
            && same_log
            && same_batches;
        // Always bind both source endpoints to the reconstruction witnesses,
        // including runs for which the two terminal fingerprints agree.
        let mut event = boundary(
            actual,
            None,
            if first && equal { "N0=N" } else { label },
            &expected.terminal,
            &actual.terminal,
        );
        event.resources.push(Change {
            field: "summary".into(),
            before: json!(expected.summary),
            after: json!(actual.summary),
        });
        if a.military_provenance != b.military_provenance {
            event.captures.push(Change {
                field: "military_provenance".into(),
                before: json!(a.military_provenance),
                after: json!(b.military_provenance),
            });
        }
        if !equal {
            let index = expected
                .log
                .iter()
                .zip(&actual.log)
                .position(|(x, y)| x != y)
                .unwrap_or(expected.log.len().min(actual.log.len()));
            if !same_log {
                event.resources.push(Change {
                    field: "first_different_log_entry".into(),
                    before: json!(expected.log.get(index)),
                    after: json!(actual.log.get(index)),
                });
            }
            event.error = Some(format!(
                "{label} disagreement; common log prefix {index}; same batches {same_batches}; drift boundaries {drift}; same terminal {same_terminal}"
            ));
        }
        self.emit(event)?;
        if !equal {
            return Err(format!(
                "{label} mismatch for {:?}: {:?} vs {:?}, same log {same_log}, \
                 same batches {same_batches}, drift boundaries {drift}, same terminal {same_terminal}",
                actual.key, expected.summary, actual.summary
            )
            .into());
        }
        let counters = &mut actual.detail.counters;
        counters.insert(format!("{label}_drift_boundaries"), drift);
        if first {
            counters.insert("n0_equal".into(), 1);
            counters.insert(
                "n0_teacher_uses_player_observation".into(),
                a.counters["teacher_uses_player_observation"],
            );
        }
        Ok(())
    }

    /// Independent diagnostic for the complete log including every seat.
    /// hash::replay sees no judge batches, so never infer a verdict from
    /// terminal ownership. Compare the observed board and log separately.
    fn full_log(&mut self, ep: &mut Episode, cfg: &EnvConfig) -> Result<()> {
        let key = &ep.key;
        let options = cfg.game_options(key.seed);
        native::start(key, &format!("replay-{}", ep.detail.id));
        let game = match hash::replay(options, &ep.log, true) {
            Ok(game) => game,
            Err((index, error)) => {
                // hash::replay exposes an index, not the rejected board.
                // Report the original observed batch containing that index.
                if let Some(t) = ep
                    .turns
                    .iter()
                    .find(|t| (t.before.log_len..t.after.log_len).contains(&index))
                {
                    let mut event = boundary(
                        ep,
                        Some(t),
                        "full_log_refused_in_batch",
                        &t.before,
                        &t.after,
                    );
                    event.source = Source::AiLog;
                    event.order_offset = (index - t.before.log_len) as u32;
                    event.action = Some(ep.log[index].1.clone());
                    event.error = Some(format!("hash::replay index {index}: {error}"));
                    self.emit(event)?;
                }
                return Err(format!(
                    "{} full log refused at {key:?} index {index} {:?}: {error}",
                    ep.detail.id, ep.log[index]
                )
                .into());
            }
        };
        let replay = Fingerprint::of(&game, key.seat);
        let players = [key.seat, 1 - key.seat];
        let same = game.log.iter().eq(&ep.log)
            && game.winner == ep.summary.winner
            && game.turn == ep.summary.turn
            && game.is_finished()
            && game.victory_type.as_ref() == Some(&ep.detail.victory_type)
            && players.map(|p| game.score(p)) == ep.summary.score
            && players.map(|p| game.player_city_ids(p).len() as u32) == ep.summary.cities
            && players.map(|p| game.military_power(p).to_bits())
                == ep.summary.power.map(f64::to_bits)
            && players.map(|p| game.players[p].alive) == ep.detail.alive;
        let mut event = boundary(ep, None, "full_log_replay", &ep.terminal, &replay);
        event.origin = Origin::Reconstructed;
        if !same {
            event.error = Some("full replay changed terminal board or log".into());
        }
        self.emit(event)?;
        if !same {
            return Err(format!("{} full replay disagreement at {key:?}", ep.detail.id).into());
        }
        let counters = &mut ep.detail.counters;
        counters.insert("full_log_replayed".into(), 1);
        counters.insert(
            "full_log_game_drift".into(),
            u64::from(ep.terminal.game != replay.game),
        );
        counters.insert(
            "full_log_view_drift".into(),
            u64::from(ep.terminal.visible != replay.visible),
        );
        counters.insert(
            "full_log_view_without_notes_drift".into(),
            u64::from(ep.terminal.view_without_notes != replay.view_without_notes),
        );
        Ok(())
    }
}

fn run(case: &CaseKey, design: &Design, sink: &mut dyn TraceSink) -> Result<Outcome> {
    let cfg = case.config(design)?;
    if design.arms != ["N", "U"]
        || design.executor != "U"
        || !design.modes.contains(&case.fog_honest)
        || (case.study == Study::C && design.modes != [true])
    {
        return Err("invalid control settings or learner seat".into());
    }
    let mut witnesses = Witnesses { sink, next: [0; 2] };
    let n0 = native::simulate(case, &cfg, false)?;
    let mut n = native::env_episode(case, cfg.clone())?;
    witnesses.ai(&n)?;
    witnesses.compare(&n0, &mut n)?;
    drop(n0);
    let mut u = match native::simulate(case, &cfg, true) {
        Ok(episode) => episode,
        Err(error) => {
            if let Some(failure) = error.downcast_ref::<native::ReplayFailure>() {
                let mut event =
                    record(case, "U", "replay_failure", &failure.before, &failure.after);
                event.turn = failure.turn;
                event.seat = failure.seat;
                event.source = Source::Proposal;
                event.order_offset = failure.offset as u32;
                event.action = Some(failure.action.clone());
                event.refused = failure.attempted.then_some(true);
                event.error = Some(failure.error.clone());
                witnesses.emit(event)?;
            }
            return Err(format!("{case:?}: {error}").into());
        }
    };
    witnesses.ai(&u)?;
    let drift = witnesses.drift(
        &u,
        "proposal_vs_U",
        u.teacher_turns()
            .filter_map(|t| t.proposal.as_ref().map(|plan| (t, "", plan, &t.after_ai))),
    )?;
    u.detail
        .counters
        .insert("proposal_drift_boundaries".into(), drift);
    witnesses.compare(&n, &mut u)?;
    witnesses.full_log(&mut n, &cfg)?;
    witnesses.full_log(&mut u, &cfg)?;
    Ok(Outcome {
        native: n.summary,
        ttm: u.summary,
        coverage: u.coverage,
        native_detail: n.detail,
        ttm_detail: u.detail,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    // Two matched records without constructing a game. A changed intermediate
    // fingerprint can be gone by the time the final outcome is evaluated.
    fn episode(arm: &str) -> Episode {
        let fixture = Outcome::example();
        let mut detail = fixture.native_detail;
        detail.id = arm.into();
        detail
            .counters
            .insert("teacher_uses_player_observation".into(), 1);
        let fp = Fingerprint {
            game: 1,
            log: 2,
            log_len: 0,
            visible: "view".into(),
            view_without_notes: "clean".into(),
            notes: "notes".into(),
            fog_memory: "memory".into(),
        };
        Episode {
            key: CaseKey {
                study: Study::Engineering,
                seed: 100123,
                seat: 0,
                fog_honest: true,
                replicate: 0,
                opponent_seed_salt: 0,
                opp: SeatKind::Basic,
                free_cities: SeatKind::Basic,
                max_turns: 3,
            },
            summary: fixture.native,
            detail,
            coverage: fixture.coverage,
            log: vec![],
            turns: vec![Turn {
                seat: 0,
                turn: 1,
                before: fp.clone(),
                after_ai: fp.clone(),
                after: fp.clone(),
                seat_clock: None,
                fallback: false,
                orders: vec![],
                proposal: None,
            }],
            terminal: fp,
        }
    }

    #[test]
    fn screen1_native_clock_keeps_absolute_seats_and_stops_before_finalization() {
        use crate::lab::{executor, native::SeatClock, protocol::DecisionSample};

        #[derive(Default)]
        struct Trace(Vec<serde_json::Value>);
        impl TraceSink for Trace {
            fn event(&mut self, event: &Event) -> Result<()> {
                self.0.push(json!(event));
                Ok(())
            }
            fn sample(&mut self, _: &DecisionSample) -> Result<()> {
                panic!("unexpected learner sample")
            }
        }

        let mut n = episode("N");
        n.key.seat = 1;
        n.key.study = Study::Screen1;
        // A major can liberate a fallen rival. Free Cities may take a
        // turn while an eliminated major is skipped on wrap.
        for (seat, before, after, next) in [
            (2, [false, true, true], [false, true, true], 1),
            (1, [false, true, false], [true, true, false], 0),
        ] {
            let batch = &mut n.turns[0];
            batch.turn = 3;
            batch.seat = seat;
            batch.fallback = true;
            batch.seat_clock = Some([
                SeatClock {
                    turn: 3,
                    seat,
                    alive: before,
                    finished: false,
                },
                SeatClock {
                    turn: 4,
                    seat: next,
                    alive: after,
                    finished: false,
                },
            ]);
            let mut trace = Trace::default();
            executor::emit_native(n.key.study, &n, &mut trace).unwrap();
            assert_eq!(trace.0.len(), 2);
            assert_eq!(trace.0[0]["status"], "ai_batch");
            assert_eq!(
                trace.0[0]["resources"],
                json!([{
                    "field": "seat_clock",
                    "before": {"turn": 3, "seat": seat, "alive": before, "finished": false},
                    "after": {"turn": 4, "seat": next, "alive": after, "finished": false}
                }])
            );
            assert_eq!(trace.0[1]["status"], "terminal");
            assert_eq!(trace.0[1]["resources"], json!([]));
        }

        n.key.study = Study::Engineering;
        let mut trace = Trace::default();
        executor::emit_native(n.key.study, &n, &mut trace).unwrap();
        assert!(trace.0.iter().all(|e| e["resources"] == json!([])));
        let mut rehearsal = Trace::default();
        executor::emit_native(Study::Screen1, &n, &mut rehearsal).unwrap();
        assert_eq!(rehearsal.0[0]["key"], json!(n.key));
        assert_eq!(rehearsal.0[0]["resources"][0]["field"], "seat_clock");
    }

    #[test]
    fn engineering_comparison_cannot_silently_drop_a_clock() {
        use crate::lab::{executor, native::SeatClock};

        let mut event = Event::example(episode("N").key);
        event.status = "ai_batch".into();
        let state = |seat| SeatClock {
            turn: 1,
            seat,
            alive: [true, true, false],
            finished: false,
        };
        assert!(executor::append_seat_clock(&mut event, None).is_err());
        executor::append_seat_clock(&mut event, Some(&[state(0), state(1)])).unwrap();
        assert_eq!(event.key.study, Study::Engineering);
        assert_eq!(event.resources.last().unwrap().field, "seat_clock");
        assert!(executor::append_seat_clock(&mut event, Some(&[state(0), state(1)])).is_err());
        event.resources.clear();
        event.key.seed = 100_139;
        assert!(executor::append_seat_clock(&mut event, Some(&[state(0), state(1)])).is_err());
    }

    #[test]
    fn screen1_refusal_keeps_a_clock_after_existing_resources() {
        use crate::lab::{executor, native::SeatClock};

        let mut key = episode("N").key;
        key.study = Study::Screen1;
        let mut event = Event::example(key);
        event.source = Source::LearnerAttempt;
        event.status = "refused".into();
        event.refused = Some(true);
        event.resources.push(Change {
            field: "offered_prefix".into(),
            before: json!([]),
            after: json!(null),
        });
        let state = || SeatClock {
            turn: 1,
            seat: 0,
            alive: [true, true, false],
            finished: false,
        };
        assert!(executor::append_seat_clock(&mut event, None).is_err());
        executor::append_seat_clock(&mut event, Some(&[state(), state()])).unwrap();
        assert_eq!(event.resources.len(), 2);
        assert_eq!(event.resources[0].field, "offered_prefix");
        let clock = &event.resources[1];
        assert_eq!(clock.field, "seat_clock");
        assert_eq!(clock.before, clock.after);
        assert_eq!(clock.after["alive"], json!([true, true, false]));
    }

    #[test]
    fn identical_and_note_only_replays_both_emit_a_terminal_witness() {
        let mut sink = std::io::sink();
        let mut witnesses = Witnesses {
            sink: &mut sink,
            next: [0; 2],
        };
        let mut u = episode("U");
        witnesses.compare(&episode("N"), &mut u).unwrap();
        assert_eq!(witnesses.next, [0, 1]);
        u.terminal.notes = "different".into();
        witnesses.compare(&episode("N"), &mut u).unwrap();
        assert_eq!(witnesses.next, [0, 2]);
    }

    fn rejects_false_match(mut actual: Episode) {
        let mut sink = std::io::sink();
        let mut witnesses = Witnesses {
            sink: &mut sink,
            next: [0; 2],
        };
        let result = witnesses.compare(&episode("N0"), &mut actual);
        assert!(result.is_err());
        assert!(!actual.detail.counters.contains_key("n0_equal"));
    }

    #[test]
    fn transient_native_drift_blocks_certification() {
        let mut n = episode("N");
        n.turns[0].after_ai.fog_memory = "changed".into();
        n.turns[0].after = n.turns[0].after_ai.clone();
        rejects_false_match(n);
    }

    #[test]
    fn terminal_native_drift_blocks_certification() {
        let mut n = episode("N");
        n.terminal.notes = "changed".into();
        rejects_false_match(n);
    }
}
