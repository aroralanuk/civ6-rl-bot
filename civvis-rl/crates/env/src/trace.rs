//! Owned audit records for scalar environments. These contain authoritative
//! state and must never enter a learner observation. Enable collection with
//! [`Env::set_trace`](crate::env::Env::set_trace) before reset and drain after
//! each reset or step. Derive hashes and deltas from the snapshots off-loop.
//! Replay of an AI log can reconstruct a prefix, never private attempts.

use civvis::game::{Action, Game};

use crate::plugin::{EndCause, TurnState};

/// Which part of the wrapper issued a directly observed Game::apply.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Source {
    /// Index in the scalar menu, before any action or automatic advance.
    /// A separate caller-imposed prefix limit is not known to Env.
    Learner { index: usize, menu_len: usize },
    /// One of the seat-entry orders returned by MenuSource::auto_actions.
    Automatic,
    /// The only candidate, including a forced EndTurn or mandatory capture.
    AutoSingle,
    /// Env ended the AI seat after take_turn returned with that seat current.
    AiFallback,
    /// Env ended an eliminated learner's turn without asking for a decision.
    DeadSeat,
}

/// One observed application, including refusals. The snapshots immediately
/// bracket the call, before the judge or any following order can run.
pub struct Attempt {
    pub source: Source,
    /// The actual argument to apply, even for an out-of-turn automatic order.
    pub seat: usize,
    /// Number of learner decisions submitted before this attempt.
    pub decision: u32,
    /// Pre-attempt TurnState::orders for a learner order. No offset is
    /// inferred for AI or eliminated-seat fallback ends.
    pub order_offset: Option<u32>,
    pub action: Action,
    /// The native refusal message, or None on success.
    pub error: Option<String>,
    pub before: Box<Game>,
    pub after: Box<Game>,
}

/// The exact inputs at a decision or time-limit bootstrap. A bootstrap
/// remains unavailable to step. The view is absent for view-free profiles.
pub struct Offer {
    pub turn: TurnState,
    pub menu: Vec<Action>,
    pub view: Option<Box<Game>>,
}

/// In execution order, including events produced inside reset. Snapshots
/// retain the native log, which is not part of a serialized game.
pub enum Event {
    Attempt(Attempt),
    /// Brackets only Ai::take_turn. The actor and turn are before.current
    /// and before.turn. Read successes with after.log.since(before.log.len()).
    /// Even an empty log delta says nothing about private attempts.
    AiTurn {
        decision: u32,
        before: Box<Game>,
        after: Box<Game>,
    },
    /// One exit per completed reset or step, after any turn-cap finalizer.
    /// A missing cause means a pending decision. Continuing as a cause means
    /// the judge ended the episode during its in-play check.
    Advance {
        decision: u32,
        cause: Option<EndCause>,
        game: Box<Game>,
        offer: Option<Offer>,
    },
}
