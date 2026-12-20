//! Seat controllers: who plays each player index (C2).

use civvis::ai::{AdvancedAi, Ai, BasicAi, RandomAi};

use crate::config::{EnvConfig, SeatKind};
use crate::seed::splitmix64;

pub(crate) enum Seat {
    /// The env yields this seat's decisions to the caller.
    Learner,
    /// Plays whole turns inside the env. `Send` lets an env change threads.
    Ai(Box<dyn Ai + Send>),
}

impl Seat {
    pub(crate) fn new(kind: SeatKind, cfg: &EnvConfig, seed: u64, seat: usize) -> Self {
        let mut ai: Box<dyn Ai + Send> = match kind {
            SeatKind::Learner => return Self::Learner,
            SeatKind::Advanced => Box::new(AdvancedAi::new()),
            SeatKind::Basic => Box::new(BasicAi::new()),
            SeatKind::Random => Box::new(RandomAi::new(splitmix64(
                seed ^ cfg.opponent_seed_salt ^ seat as u64,
            ))),
        };
        // Agents with a single way of planning ignore this (`src/ai.rs:728-734`).
        ai.set_fog_honest(cfg.opponents_fog_honest);
        Self::Ai(ai)
    }

    pub(crate) fn fork(&self, cfg: &EnvConfig, seed: u64, seat: usize) -> Self {
        match self {
            Self::Learner => Self::Learner,
            Self::Ai(ai) => match ai.fork() {
                Some(copy) => Self::Ai(copy),
                None => {
                    // Only Random lacks a fork. Never silently discard a planner.
                    assert_eq!(cfg.seats[seat], SeatKind::Random);
                    Self::new(SeatKind::Random, cfg, seed, seat)
                }
            },
        }
    }
}
