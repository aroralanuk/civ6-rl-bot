//! Fog-aware, teacher-only driver for one U arm of one game. The outer
//! coordinator owns map authorization, rivals, judge and finalization.
//! Never use a proposal, a native log or these diagnostics as learner input.

use std::collections::BTreeMap;
use std::time::{Duration, Instant};

use civvis::action_space::kind_name;
use civvis::ai::{AdvancedAi, Ai};
use civvis::game::{Action, Game};
use civvis_domination::encoder::production_label;

use super::batch::{Batch, Proposal};
use super::replay::ReplayFilter;
use crate::lab::native::Fingerprint;
use crate::lab::protocol::Coverage;
use crate::lab::Result;

pub struct Played {
    pub batch: Batch,
    pub planning: Duration,
    pub proposal: Fingerprint,
    pub after_ai: Fingerprint,
    pub fallback: bool,
}

impl Played {
    /// Includes a successful native fallback. A win without EndTurn has
    /// no closing observation, nor do games outside the three-seat layout.
    pub(super) fn end_turn_alive(&self) -> Option<[bool; 3]> {
        self.batch.end_turn_alive
    }

    /// Record the entire proposal and subsequent attempts on the actual
    /// board. Keep a possible EndTurn fallback outside the proposal and
    /// exclude elapsed time from deterministic evidence.
    pub fn receipt(&self, before: &Fingerprint, after: &Fingerprint) -> serde_json::Value {
        use crate::lab::reference::state;
        serde_json::json!({
            "before": state(before),
            "proposal": state(&self.proposal),
            "after_ai": state(&self.after_ai),
            "after": state(after),
            "fallback": self.fallback,
            "history": self.batch.history,
            "requests": self.batch.requests,
        })
    }
}

#[derive(Default)]
pub struct Totals {
    pub coverage: Coverage,
    pub counters: BTreeMap<String, u64>,
}

fn increment(map: &mut BTreeMap<String, u64>, key: &str, value: u64) {
    *map.entry(key.into()).or_default() += value;
}

impl Totals {
    /// Requests, attempts and successful log entries have different
    /// denominators. Keep counts of each. A substituted site spends one
    /// order but cannot credit exact coverage of the requested placement.
    pub fn record(&mut self, batch: &Batch) {
        let cov = &mut self.coverage;
        let counts = &mut self.counters;
        cov.turns += 1;
        let attempts = u64::from(batch.history.orders);
        let refusals = batch.history.refused.len() as u64;
        cov.decisions += attempts;
        cov.refusals.extend(
            batch
                .history
                .refused
                .iter()
                .map(|a| (batch.history.turn, a.clone())),
        );
        increment(counts, "replay_requested", batch.requests.len() as u64);
        increment(counts, "replay_applied", attempts - refusals);
        increment(counts, "replay_refusals", refusals);
        let mut skipped = 0;
        for r in &batch.requests {
            let kind = kind_name(&r.requested);
            increment(&mut cov.requested, kind, 1);
            if let Action::Produce { item, .. } = &r.requested {
                increment(&mut cov.produce, production_label(item), 1);
            }
            let Some(first) = r.attempts.first() else {
                skipped += 1;
                increment(counts, &format!("skip.{}", r.reason), 1);
                continue;
            };
            let exact = first.action == r.requested;
            let mut covered = exact && first.error.is_none();
            if let Some(movement) = &r.movement {
                cov.move_to_progress += u64::from(movement.advanced);
                // Untreated U counts an applied MoveTo just as Task 25
                // does. Report a successful short path independently.
                if exact {
                    if covered && !movement.arrived {
                        increment(counts, "direct_short", 1);
                    }
                } else {
                    covered = movement.arrived && r.reason == "arrived";
                    increment(counts, "expanded_requests", 1);
                    increment(counts, "expanded_steps", r.attempts.len() as u64);
                    increment(counts, "expanded_arrivals", u64::from(covered));
                    increment(counts, &format!("expansion.{}", r.reason), 1);
                }
            } else if !exact {
                increment(counts, "substitutions", 1);
                increment(
                    counts,
                    "applied_substitutions",
                    u64::from(first.error.is_none()),
                );
            }
            if covered {
                increment(&mut cov.covered, kind, 1);
            }
        }
        increment(counts, "replay_skips", skipped);
    }
}

pub struct ReplayTeacher {
    seat: usize,
    planner: Box<dyn Ai + Send>,
    filter: ReplayFilter,
    last_turn: Option<u32>,
    pub totals: Totals,
}

impl ReplayTeacher {
    pub fn new(seat: usize, filter: ReplayFilter) -> Result<Self> {
        if seat > 1 {
            return Err("only a competitive seat can run a replay treatment".into());
        }
        let mut planner = AdvancedAi::new();
        planner.set_fog_honest(true);
        if !planner.uses_player_observation() {
            return Err("U planner requires a player observation".into());
        }
        let mut totals = Totals::default();
        increment(&mut totals.counters, "teacher_uses_player_observation", 1);
        Ok(Self {
            seat,
            planner: Box::new(planner),
            filter,
            last_turn: None,
            totals,
        })
    }

    /// Call once when this teacher is active, then observe the complete
    /// successful batch, including the optional native fallback, once.
    /// A failed call invalidates the case. Never retry a partial batch.
    pub fn play(&mut self, game: &mut Game) -> Result<Played> {
        self.play_from(game, &Fingerprint::of(game, self.seat))
    }

    // Only use the observer's verified prefix. Hashing the entire
    // successful log twice per turn would make long trials quadratic.
    pub(super) fn play_from(&mut self, game: &mut Game, pre: &Fingerprint) -> Result<Played> {
        let seat = self.seat;
        if game.current != seat
            || game.is_finished()
            || game.turn > game.max_turns
            || pre.log_len != game.log.len()
            || self.last_turn.is_some_and(|t| game.turn <= t)
        {
            return Err("repeated or inactive teacher turn".into());
        }
        self.last_turn = Some(game.turn);
        let started = Instant::now();
        let mut fork = self.planner.fork().ok_or("AdvancedAi failed to fork")?;
        if !fork.uses_player_observation() {
            return Err("U fork changed the observation mode".into());
        }
        let mut plan = Proposal::fork(game)?;
        plan.take_turn(fork.as_mut(), seat);
        let planning = started.elapsed();
        let proposal = pre.next(plan.board(), seat);
        let mut batch = self.filter.apply_batch(game, &plan, seat)?;
        // U intentionally keeps speculative planner memory even if its
        // orders were filtered. R and V remain separate executor treatments.
        self.planner = fork;
        let after_ai = pre.next(game, seat);
        let fallback = batch.finish_seat(game)?;
        self.totals.record(&batch);
        Ok(Played {
            batch,
            planning,
            proposal,
            after_ai,
            fallback,
        })
    }
}
