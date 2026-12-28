//! Execute the successful suffix of one freshly forked teacher turn.
//! This lab-only control intentionally retains the speculative tail after
//! omissions. The caller retains the teacher fork, runs finish_seat and
//! observes the whole batch once. No opponent or fallback is replayed here.

use civvis::ai::Ai;
use civvis::game::{Action, Game};
use civvis_env::plugin::TurnState;

use super::replay::{ReplayFilter, Selection};
use crate::lab::{
    native,
    protocol::digest,
    reference::{movement_between, Movement},
    Result,
};

#[derive(Debug, serde::Serialize)]
pub struct Attempt {
    pub action: Action,
    pub error: Option<String>,
}

#[derive(Debug, serde::Serialize)]
pub struct Request {
    pub requested: Action,
    /// Selection reason or the final stop reason for an expansion.
    /// Only a successful logged attempt establishes execution.
    pub reason: &'static str,
    pub attempts: Vec<Attempt>,
    pub movement: Option<Movement>,
}

#[derive(Debug)]
pub struct Batch {
    pub history: TurnState,
    pub requests: Vec<Request>,
    /// Absolute seats on the actual board just before a successful EndTurn.
    /// Kept separate from the order ledger, including for a native fallback.
    pub end_turn_alive: Option<[bool; 3]>,
}

fn alive(game: &Game) -> Option<[bool; 3]> {
    (game.players.len() == 3).then(|| [0, 1, 2].map(|seat| game.players[seat].alive))
}

impl Batch {
    /// Finish the replayed seat once on the same board. Only a fallback
    /// that actually ran supplies a new observation.
    pub fn finish_seat(&mut self, game: &mut Game) -> Result<bool> {
        let before = alive(game);
        let fallback = native::finish_seat(game, self.history.seat)?;
        if fallback {
            self.end_turn_alive = before;
        }
        Ok(fallback)
    }
}

/// A teacher fork and its *pre*-planning state. Only the fork can be
/// advanced. An empty ActionLog has no node to identify its origin, and
/// matching nonempty logs alone do not rule out unlogged board changes.
pub struct Proposal {
    prefix: usize,
    origin: String,
    plan: Game,
}

impl Proposal {
    pub fn fork(game: &Game) -> Result<Self> {
        Ok(Self {
            prefix: game.log.len(),
            // CIVVIS serializes the seed and board but not the action log.
            // Check log ancestry separately without rescanning the history.
            origin: digest(game)?,
            plan: game.clone(),
        })
    }

    pub fn board(&self) -> &Game {
        &self.plan
    }

    pub fn apply(&mut self, seat: usize, order: &Action) -> std::result::Result<(), String> {
        self.plan.apply(seat, order)
    }

    pub(super) fn take_turn(&mut self, planner: &mut dyn Ai, seat: usize) {
        planner.take_turn(&mut self.plan, seat);
    }
}

impl ReplayFilter {
    /// A protocol error invalidates the case. Never continue a failed batch.
    pub fn apply_batch(&self, game: &mut Game, fork: &Proposal, seat: usize) -> Result<Batch> {
        let start = game.log.len();
        let proposal = fork.board();
        if game.current != seat
            || game.is_finished()
            || game.turn > game.max_turns
            || start != fork.prefix
            || proposal.seed != game.seed
            || !std::sync::Arc::ptr_eq(&proposal.rules, &game.rules)
            || !proposal.log.continues(&game.log)
            || fork.origin != digest(game)?
        {
            return Err("replay requires a proposal from this active seat and prefix".into());
        }
        // Check the entire proposal first so a foreign order cannot result
        // in a partial replay or be silently dropped from the denominator.
        let mut ended = false;
        for (issuer, request) in proposal.log.since(start) {
            if *issuer != seat || ended {
                return Err("proposal crosses the teacher batch boundary".into());
            }
            ended = *request == Action::EndTurn;
        }
        let mut batch = Batch {
            history: TurnState {
                seat,
                turn: game.turn,
                ..Default::default()
            },
            requests: Vec::with_capacity(proposal.log.len() - start),
            end_turn_alive: None,
        };
        let strict = self.is_unrestricted();
        for (_, request) in proposal.log.since(start) {
            // Snapshot the actor on the actual board. A stale ID may be
            // absent and a successful MoveTo can stop short of its target.
            let origin = match *request {
                Action::MoveTo { unit, to } => {
                    Some((unit, to, game.units.get(&unit).map(|u| u.pos)))
                }
                _ => None,
            };
            let mut attempts = Vec::new();
            let mut selection = self.select(game, &batch.history, request);
            while let Some(action) = selection.action() {
                let result = submit(game, &mut batch, action, strict)?;
                attempts.push(Attempt {
                    action: action.clone(),
                    error: result.clone().err(),
                });
                let Selection::Step { next, .. } = selection else {
                    break;
                };
                selection = next.after(game, &batch.history, &result);
            }
            batch.requests.push(Request {
                requested: request.clone(),
                reason: selection.reason(),
                attempts,
                movement: origin.map(|(unit, target, from)| {
                    movement_between(game, from, game.units.get(&unit).map(|u| u.pos), target)
                }),
            });
        }
        if strict {
            native::check_replay(game, proposal, start)?;
        }
        Ok(batch)
    }
}

fn submit(
    game: &mut Game,
    batch: &mut Batch,
    action: &Action,
    strict: bool,
) -> Result<std::result::Result<(), String>> {
    let history = &mut batch.history;
    let seat = history.seat;
    if (game.current, game.turn) != (seat, history.turn) || game.is_finished() {
        return Err("attempt outside the replay seat-turn".into());
    }
    let index = game.log.len();
    history.orders = history
        .orders
        .checked_add(1)
        .ok_or("replay order counter overflow")?;
    // On untreated U a refusal stops the entire case. For interventions,
    // verify C10 before permitting the next request to see this board.
    let before = (!strict).then(|| game.clone());
    let end_turn_alive = if matches!(action, Action::EndTurn) {
        alive(game)
    } else {
        None
    };
    let result = game.apply(seat, action);
    if let Err(error) = &result {
        let Some(before) = before else {
            return Err(format!("untreated U refused {action:?}: {error}").into());
        };
        if game.log.len() != index || serde_json::to_vec(game)? != serde_json::to_vec(&before)? {
            return Err(format!("refusal changed replay state for {action:?}").into());
        }
        history.refused.push(action.clone());
    } else {
        if game.log.len() != index + 1
            || !game
                .log
                .last()
                .is_some_and(|(actor, logged)| *actor == seat && logged == action)
        {
            return Err("successful replay action missing from the log".into());
        }
        match action {
            Action::Produce { city, .. } => history.produced.push(*city),
            Action::EndTurn => batch.end_turn_alive = end_turn_alive,
            _ => {}
        }
    }
    Ok(result)
}
