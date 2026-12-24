//! The unwind boundary includes reset, simulation and encoding. A panic can
//! leave any of these half-finished, so only a new game clears the poison.

use std::panic::{catch_unwind, AssertUnwindSafe};

use super::report::{DumpContext, History, PanicReport};
use crate::config::ConfigError;
use crate::env::{Env, SnapshotError, Status};
use crate::layout::RowMut;
use crate::plugin::ObsRowMut;
use crate::seed::SeedPolicy;
use civvis::action_space::kind_index;

#[derive(Clone, Copy)]
pub(super) enum Operation {
    Reset {
        seed: u64,
        auto: bool,
    },
    Act(usize),
    /// Partial reset: write the existing decision without replaying its reward.
    Refresh,
}

pub(super) struct Slot {
    pub env: Env,
    pub poisoned: bool,
    // C5 belongs to the destination slot, independent of the game occupying it.
    pub next_episode: u64,
    history: History,
}

impl Slot {
    pub fn new(env: Env) -> Self {
        Self {
            env,
            next_episode: 0,
            poisoned: false,
            history: History::default(),
        }
    }

    pub fn fork(&self, dumping: bool, next_episode: u64) -> Result<Self, ConfigError> {
        Ok(Self {
            env: self.env.try_fork()?,
            next_episode: next_episode.max(1),
            history: self.history.fork(dumping),
            poisoned: false,
        })
    }

    pub fn restore(
        &mut self,
        bytes: &[u8],
        policy: SeedPolicy,
        keep_origin: bool,
    ) -> Result<(), SnapshotError> {
        let json = std::str::from_utf8(bytes)?;
        self.env.restore_with_policy(json, policy)?;
        self.next_episode = self.next_episode.max(1);
        self.history.restart(keep_origin.then_some(json));
        Ok(())
    }

    pub fn run(
        &mut self,
        id: usize,
        op: Operation,
        mut row: RowMut<'_>,
        dump: Option<&DumpContext<'_>>,
    ) -> Option<PanicReport> {
        if self.poisoned && matches!(op, Operation::Refresh) {
            row.zero();
            return None;
        }
        let seed = match op {
            Operation::Reset { seed, .. } => seed,
            _ => self.env.seed(),
        };
        let result = catch_unwind(AssertUnwindSafe(|| {
            let status = match op {
                Operation::Reset { seed, .. } => {
                    // Even a failed reset consumes its seed. Recovery should advance.
                    self.next_episode += 1;
                    self.history.restart(None);
                    Some(self.env.reset_validated(seed))
                }
                Operation::Act(index) => {
                    self.history
                        .record(&self.env.candidates()[index], dump.is_some());
                    Some(
                        self.env
                            .step(index)
                            .expect("batch validated pending action"),
                    )
                }
                Operation::Refresh => None,
            };
            row.write(&self.env, self.next_episode - 1, op, status.as_ref());
        }));
        self.poisoned = result.is_err();
        let payload = result.err()?;
        row.zero();
        Some(PanicReport::new(
            id,
            seed,
            self.next_episode - 1,
            &self.history,
            dump,
            payload,
        ))
    }
}

impl RowMut<'_> {
    fn write(&mut self, env: &Env, episode: u64, op: Operation, status: Option<&Status>) {
        let game = env.game();
        let all = env.candidates();
        let count = all.len().min(self.cand_mask.len());
        let candidates = &all[..count];
        *self.episode = episode;
        *self.turn = game.turn as i32;
        *self.cand_count = count as i32;
        *self.overflow = i32::try_from(all.len() - count).expect("candidate overflow exceeds i32");
        *self.autoreset = matches!(op, Operation::Reset { auto: true, .. });
        *self.terminated = status.is_some_and(|s| s.terminated);
        *self.truncated = status.is_some_and(|s| s.truncated);
        *self.refused = status.is_some_and(|s| s.refused);
        if let (Operation::Act(_), Some(status)) = (op, status) {
            self.reward.copy_from_slice(&status.rewards);
        } else {
            self.reward.fill(0.);
        }
        match status.and_then(|s| s.outcomes.as_deref()) {
            Some(outcomes) => {
                assert_eq!(
                    outcomes.len(),
                    self.verdict.len(),
                    "judge must score every seat"
                );
                for (code, outcome) in self.verdict.iter_mut().zip(outcomes) {
                    *code = outcome.code;
                }
            }
            None => self.verdict.fill(-1),
        }
        self.cand_mask[..count].fill(true);
        self.cand_mask[count..].fill(false);
        self.cand_kind[count..].fill(-1);
        for (kind, action) in self.cand_kind.iter_mut().zip(candidates) {
            *kind = kind_index(action) as i16;
        }
        *self.seat = if count == 0 { -1 } else { game.current as i8 };
        if let Some(status) = status.filter(|s| s.truncated) {
            // Encode menu-derived state just as at a live decision, then mask
            // the action payloads. The learner can only bootstrap a value.
            let menu = &status.bootstrap;
            env.encode(
                &menu[..menu.len().min(self.cand_mask.len())],
                self.obs.reborrow(),
            );
            self.obs.clear_candidates(-1);
        } else if count == 0 {
            self.obs.clear(-1);
        } else {
            env.encode(candidates, self.obs.reborrow());
        }
    }

    fn zero(&mut self) {
        self.obs.clear(0);
        self.cand_kind.fill(0);
        self.cand_mask.fill(false);
        *self.cand_count = 0;
        *self.overflow = 0;
        *self.turn = 0;
        *self.seat = -1;
        self.reward.fill(0.);
        self.verdict.fill(0);
        *self.terminated = false;
        *self.truncated = false;
        *self.refused = false;
        *self.autoreset = false;
        *self.episode = 0;
    }
}

impl ObsRowMut<'_> {
    // Retain the original borrow to scrub partially written output on panic.
    fn reborrow(&mut self) -> ObsRowMut<'_> {
        ObsRowMut {
            spatial: self.spatial,
            global: self.global,
            cand_feats: self.cand_feats,
            cand_id: self.cand_id,
            cand_tiles: self.cand_tiles,
        }
    }

    fn clear(&mut self, padding: i32) {
        self.spatial.fill(0.);
        self.global.fill(0.);
        self.clear_candidates(padding);
    }

    fn clear_candidates(&mut self, padding: i32) {
        self.cand_feats.fill(0.);
        self.cand_id.fill(padding);
        self.cand_tiles.fill(padding);
    }
}
