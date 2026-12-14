//! The seams a profile plugs into an env: the learner's menu, its
//! observation, and how an episode is scored.

use std::sync::Arc;

use civvis::game::{Action, Game};

use crate::config::EnvConfig;

/// What the learner seat has done on the current seat-turn. The env starts a
/// fresh one whenever `(g.current, g.turn)` changes.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct TurnState {
    pub seat: usize,
    pub turn: u32,
    /// Learner steps this seat-turn, refused ones included.
    pub orders: u32,
    /// Actions `Game::apply` refused this seat-turn (C10).
    pub refused: Vec<Action>,
    /// The city of every `Action::Produce` applied this seat-turn.
    pub produced: Vec<u32>,
}

/// What a plugin reads at a learner seat.
pub struct DecisionCtx<'a> {
    pub game: &'a Game,
    /// `game.player_decision_view(seat)`, present when the profile wants it.
    pub view: Option<&'a Game>,
    pub seat: usize,
    pub turn: &'a TurnState,
    pub cfg: &'a EnvConfig,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum MenuOutcome {
    Ready,
    /// The seat hit the order cap under a stalling cap policy; the env ends
    /// the episode with [`EndCause::Stall`].
    Stall,
}

pub trait MenuSource: Send + Sync {
    fn wants_view(&self) -> bool {
        false
    }

    /// Apply a one-candidate menu without asking the learner. The env panics
    /// if CIVVIS refuses that candidate, since offering it again would never end.
    fn auto_single(&self) -> bool {
        false
    }

    /// Applied once per seat-turn, before its first decision.
    fn auto_actions(&self, _ctx: &DecisionCtx<'_>) -> Vec<Action> {
        Vec::new()
    }

    /// Fills the empty `out` in canonical order, EndTurn first when legal. A
    /// `Ready` menu must not be empty: the env panics rather than offer it.
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome;
}

/// The per-env observation shape an encoder writes (C6).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct ObsSpec {
    pub planes: usize,
    pub height: usize,
    pub width: usize,
    pub global: usize,
    pub feat_dim: usize,
    pub cand_vocab_size: usize,
}

/// One env's rows of the observation buffers (C6).
pub struct ObsRowMut<'a> {
    pub spatial: &'a mut [f32],
    pub global: &'a mut [f32],
    pub cand_feats: &'a mut [f32],
    pub cand_id: &'a mut [i32],
    pub cand_tiles: &'a mut [i32],
}

pub trait Encoder: Send + Sync {
    fn wants_view(&self) -> bool {
        false
    }

    fn spec(&self, cfg: &EnvConfig) -> ObsSpec;

    fn cand_vocab(&self) -> &[String] {
        &[]
    }

    fn encode(&self, ctx: &DecisionCtx<'_>, cands: &[Action], row: ObsRowMut<'_>);
}

/// Why the env asks the judge for outcomes.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum EndCause {
    /// `g.is_finished()` (`src/game/victory.rs:775-777`).
    Finished,
    /// `g.turn > g.max_turns`, after the native draw finalisation (C3).
    TurnCap,
    /// The menu stalled at this seat.
    Stall(usize),
    /// `EnvConfig::max_decisions` was reached; the episode is truncated.
    DecisionLimit,
    /// Asked before every seat-turn and decision while the game runs.
    Continuing,
}

/// One player's result.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Outcome {
    /// The `verdict` column (C6); -1 when the profile has no verdicts.
    pub code: i8,
    pub reward: f32,
}

pub trait Judge: Send + Sync {
    fn start(&self, g: &Game, cfg: &EnvConfig) -> Box<dyn JudgeState>;
}

pub trait JudgeState: Send {
    /// Called once at reset, then after each learner step, AI seat-turn and
    /// individual automatic action. Each call sees the game at that point and
    /// only the log entries appended since the previous call. An empty
    /// `auto_actions` list triggers no observation.
    fn observe(&mut self, g: &Game, applied: &[(usize, Action)]);

    /// `seat`'s reward for a step that was not refused.
    fn reward(&mut self, _g: &Game, _seat: usize) -> f32 {
        0.0
    }

    /// `Some` holds one outcome per player. Under [`EndCause::Continuing`] it
    /// ends the episode; every other cause ends it whatever this returns.
    fn end(&mut self, g: &Game, cause: EndCause) -> Option<Vec<Outcome>>;

    /// Copies the judge's history so a forked env keeps it (C15).
    fn box_clone(&self) -> Box<dyn JudgeState>;
}

/// The plugins one env runs with.
#[derive(Clone)]
pub struct Profile {
    pub menu: Arc<dyn MenuSource>,
    pub encoder: Arc<dyn Encoder>,
    pub judge: Arc<dyn Judge>,
}

impl Profile {
    pub(crate) fn wants_view(&self) -> bool {
        self.menu.wants_view() || self.encoder.wants_view()
    }
}
