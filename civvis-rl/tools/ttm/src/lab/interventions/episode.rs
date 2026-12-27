//! Fog-honest replay on guarded engineering starts. The paired fixture
//! constructs two games. The clone-only path consumes a supplied start.
//! Neither route authorizes study maps or exports learner samples.
use std::time::Instant;

use civvis::game::Game;
use civvis_env::hash;
use civvis_env::plugin::EndCause;

use super::replay::ReplayFilter;
use super::teacher::{Played, ReplayTeacher};
use crate::lab::native::{self, Fingerprint, Observer, Turn};
use crate::lab::protocol::{
    Arm, CaseKey, Change, Coverage, Design, Outcome, Source, Study, Summary,
};
use crate::lab::runner::TraceSink;
use crate::lab::Result;

/// A treatment is never a native::Episode. A native order transcript
/// cannot represent a deleted order, refusal, substitution or expansion.
pub struct Trial {
    pub summary: Summary,
    pub detail: Arm,
    pub coverage: Coverage,
    pub before_finalization: Fingerprint,
    pub terminal: Fingerprint,
}

/// The caller retains the independently identified starting board and
/// receives a complete teacher batch before the next seat acts. Reject a
/// mismatched board before creating planners or emitting any observations.
pub fn on_fixture(
    key: &CaseKey,
    initial: &Game,
    origin: &Fingerprint,
    filter: ReplayFilter,
    mut observe: impl FnMut(&Fingerprint, &Played, &Fingerprint) -> Result<()>,
) -> Result<Trial> {
    play(key, initial, origin, filter, |turn, played| {
        if let Some(played) = played {
            observe(&turn.before, played, &turn.after)?;
        }
        Ok(())
    })
}

fn play(
    key: &CaseKey,
    initial: &Game,
    origin: &Fingerprint,
    filter: ReplayFilter,
    mut observe: impl FnMut(&Turn, Option<&Played>) -> Result<()>,
) -> Result<Trial> {
    if key.study != Study::Engineering || !key.fog_honest {
        return Err("replay fixture requires an engineering fog case".into());
    }
    let cfg = native::config(key)?;
    let teacher_seat = key.seat;
    let started = Instant::now();
    if initial.seed != key.seed
        || initial.max_turns != key.max_turns
        || initial.players.len() != cfg.seats.len()
        || initial.map.width != cfg.width
        || initial.map.height != cfg.height
        || initial.speed != cfg.speed
        || (initial.turn, initial.current) != (1, 0)
        || initial.is_finished()
        || Fingerprint::of(initial, teacher_seat) != *origin
    {
        return Err("unexpected replay fixture or initial fingerprint".into());
    }
    let strict = filter.is_unrestricted();
    let mut teacher = ReplayTeacher::new(teacher_seat, filter)?;
    let mut opponents = native::controllers(key, &cfg)?;
    let mut game = initial.clone();
    let mut audit = Observer::new(key, &game);
    let mut successes = 0;
    let mut requests = 0;
    let mut batches = 0;
    while game.winner.is_none() && game.turn <= game.max_turns {
        let before = game.clone();
        let seat = before.current;
        let pre = audit.entering(&before, true)?;
        let (after_ai, after, fallback, played) = if seat == teacher_seat {
            let played = teacher.play_from(&mut game, &pre)?;
            let expected = played
                .proposal
                .log_len
                .checked_sub(pre.log_len)
                .ok_or("proposal lost its starting prefix")?;
            let applied = played
                .after_ai
                .log_len
                .checked_sub(pre.log_len)
                .ok_or("replay lost its starting prefix")?;
            let executed = played
                .batch
                .requests
                .iter()
                .flat_map(|r| &r.attempts)
                .filter(|a| a.error.is_none())
                .map(|a| (seat, &a.action));
            if expected != played.batch.requests.len()
                || game.log.len() != played.after_ai.log_len + usize::from(played.fallback)
                || !executed.eq(game
                    .log
                    .since(pre.log_len)
                    .take(applied)
                    .map(|(issuer, action)| (*issuer, action)))
            {
                return Err("attempts disagree with the proposal or successful log".into());
            }
            requests += expected as u64;
            successes += applied as u64;
            let post = played.after_ai.next(&game, teacher_seat);
            (played.after_ai.clone(), post, played.fallback, Some(played))
        } else {
            opponents[seat].take_turn(&mut game, seat);
            let after_ai = pre.next(&game, teacher_seat);
            let fallback = native::finish_seat(&mut game, seat)?;
            let after = after_ai.next(&game, teacher_seat);
            (after_ai, after, fallback, None)
        };
        batches += 1;
        if !game.is_finished() && (game.turn, game.current) <= (before.turn, seat) {
            return Err("replay batch made no seat-turn progress".into());
        }
        let turn = Turn {
            seat,
            turn: before.turn,
            before: pre,
            after_ai,
            after,
            fallback,
            orders: vec![],
            proposal: played.as_ref().map(|p| p.proposal.clone()),
        };
        observe(&turn, played.as_ref())?;
        audit.observe(&before, &game, turn)?;
    }
    let before_finalization = Fingerprint::of(&game, teacher_seat);
    let cause = if game.is_finished() {
        EndCause::Finished
    } else {
        hash::finish_turn_cap(&mut game, true);
        EndCause::TurnCap
    };
    let counts = teacher.totals.counters;
    let cov = teacher.totals.coverage;
    let count = |key: &str| counts.get(key).copied().unwrap_or_default();
    if requests != cov.requested.values().sum::<u64>()
        || count("replay_requested") != requests
        || count("replay_applied") != successes
        || count("replay_refusals") != cov.refusals.len() as u64
        || cov.decisions + count("replay_skips") + count("expanded_requests")
            != requests + count("expanded_steps")
        || successes + cov.refusals.len() as u64 != cov.decisions
        || (strict
            && (successes != requests || !cov.refusals.is_empty() || cov.covered != cov.requested))
    {
        return Err("replay totals disagree with logged teacher batches".into());
    }
    let result = audit.finish_recorded(&game, cause, "U", started, Some((cov, counts)))?;
    if result.detail.counters["ai_turns"] != batches
        || result.detail.counters["judge_batches"] != batches
    {
        return Err("replay batch count changed at finalization".into());
    }
    Ok(Trial {
        summary: result.summary,
        detail: result.detail,
        coverage: result.coverage,
        before_finalization,
        terminal: result.terminal,
    })
}

/// Pair N with an independent U constructor using the same controller
/// configuration. Only the diagnostic records flow from N to the auditor.
/// Neither the teacher nor the opponents receive N's board or actions.
pub fn paired_fixture(key: &CaseKey, design: &Design, sink: &mut dyn TraceSink) -> Result<Outcome> {
    use crate::lab::executor::{boundary, digests, emit_native};
    use civvis_env::config::SeatKind::{Basic, Random};
    // These are comparison templates, not permission to run a screen.
    if key.study != Study::Engineering
        || key.seed != 100_123
        || !key.fog_honest
        || key.max_turns != 3
        || design.profile != "U"
        || !matches!(
            (key.opp, key.replicate, design.variant.as_str()),
            (Basic, 0, "U" | "U-without-Q" | "U-no-endpoints") | (Random, 0 | 1, "U")
        )
    {
        return Err("outside the replay comparison fixture".into());
    }
    let cfg = native::config(key)?;
    crate::lab::contrasts::validate_treatment(design)?;
    let mut template = design.config.clone();
    template.seats.swap(0, key.seat);
    template.max_turns = key.max_turns;
    template.opponent_seed_salt = key.opponent_seed_salt;
    if cfg != template {
        return Err("wrong replay matchup or world".into());
    }
    let filter = serde_json::from_value(design.settings["treatment"].clone())?;
    let n = native::native(key)?;
    emit_native(key, &n, sink)?;
    let origin = &n.turns.first().ok_or("missing native opening")?.before;
    native::start(key, "U");
    let mut game = cfg.build(key.seed)?;
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    let mut sequence = 0;
    let trial = play(key, &game, origin, filter, |turn, played| {
        let mut event = boundary(
            key,
            "U",
            sequence,
            turn.turn,
            digests(&turn.before),
            digests(&turn.after),
        );
        event.seat = turn.seat;
        if let Some(played) = played {
            event.source = Source::Proposal;
            event.status = "replay_batch".into();
            event.resources.push(Change {
                field: "replay".into(),
                before: serde_json::Value::Null,
                after: played.receipt(&turn.before, &turn.after),
            });
        } else {
            event.source = Source::AiLog;
            event.status = "ai_batch".into();
        }
        sink.event(&event)?;
        sequence += 1;
        Ok(())
    })?;
    let mut end = boundary(
        key,
        "U",
        sequence,
        trial.summary.turn,
        digests(&trial.before_finalization),
        digests(&trial.terminal),
    );
    end.status = "terminal".into();
    end.end_cause = Some(trial.detail.end_cause.clone());
    sink.event(&end)?;
    let outcome = Outcome {
        native: n.summary,
        native_detail: n.detail,
        ttm: trial.summary,
        ttm_detail: trial.detail,
        coverage: trial.coverage,
    };
    outcome.validate(key, design)?;
    Ok(outcome)
}
