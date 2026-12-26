//! C15. An in-process fork copies the entire episode. A save carries only
//! serializable state and must rebuild controllers, judge and decision view.

use std::panic::{catch_unwind, AssertUnwindSafe};

use civvis::game::Game;
use serde::{Deserialize, Serialize};
use thiserror::Error;

use super::{expect_reset, panic_message, Env, Episode};
use crate::config::{ConfigError, EnvConfig, SeatKind};
use crate::manifest::{CIVVIS_COMMIT, CONTRACT};
use crate::plugin::{MenuOutcome, ObsSpec, TurnState};
use crate::seed::SeedPolicy;

#[derive(Debug, Error)]
pub enum SnapshotError {
    #[error("invalid snapshot encoding: {0}")]
    Encoding(#[from] std::str::Utf8Error),
    #[error("invalid snapshot: {0}")]
    Decode(#[from] serde_json::Error),
    #[error("snapshot {0} does not match this environment")]
    Incompatible(&'static str),
    #[error("invalid snapshot state: {0}")]
    InvalidState(&'static str),
    #[error("panic during snapshot restore: {0}")]
    Panicked(String),
    #[error(transparent)]
    Config(#[from] ConfigError),
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Snapshot<G> {
    contract: String,
    civvis_commit: String,
    config: EnvConfig,
    obs: ObsSpec,
    game: G,
    turn: TurnState,
    decisions: u32,
    // A judge or decision limit can end an otherwise playable game.
    pending: bool,
}

impl Env {
    /// Copy the exact continuation, including judge and planner history.
    /// RandomAi has no fork, so Random seats restart their C5 streams.
    /// Panics on a forbidden CIVVIS setting. See [Self::try_fork].
    pub fn fork(&self) -> Self {
        self.try_fork().unwrap_or_else(|error| panic!("{error}"))
    }

    /// Check the process settings again before constructing a new env (C14).
    pub fn try_fork(&self) -> Result<Self, ConfigError> {
        let mut branch = Self::try_new(self.cfg.clone(), self.profile.clone())?;
        branch.episode = self.episode.as_ref().map(|src| Episode {
            seed: src.seed,
            game: src.game.clone(),
            seats: src
                .seats
                .iter()
                .enumerate()
                .map(|(i, seat)| seat.fork(&self.cfg, src.seed, i))
                .collect(),
            judge: src.judge.box_clone(),
            turn: src.turn.clone(),
            cands: src.cands.clone(),
            view: src.view.clone(),
            decisions: src.decisions,
            observed: src.observed,
            #[cfg(feature = "trace")]
            trace: None,
        });
        #[cfg(feature = "trace")]
        branch.set_trace(self.trace_enabled);
        Ok(branch)
    }

    /// Save a reset environment. CIVVIS omits the action log and may change
    /// the war ledger on load. Use [Self::fork] for an exact continuation.
    pub fn snapshot(&self) -> Vec<u8> {
        let src = expect_reset(self.episode.as_ref());
        serde_json::to_vec(&Snapshot {
            contract: CONTRACT.into(),
            civvis_commit: CIVVIS_COMMIT.into(),
            config: self.cfg.clone(),
            obs: self.profile.encoder.spec(&self.cfg),
            game: &src.game,
            turn: src.turn.clone(),
            decisions: src.decisions,
            pending: !src.cands.is_empty(),
        })
        .expect("serializable CIVVIS snapshot")
    }

    /// Restore trusted bytes from [Self::snapshot] under the same profile.
    /// AI and judge state restart from the saved board, so capture provenance
    /// can be lost. Plugin settings beyond the observation spec are the
    /// caller's responsibility. A failed restore leaves the env unchanged.
    pub fn restore(&mut self, bytes: &[u8]) -> Result<(), SnapshotError> {
        self.restore_with_policy(
            std::str::from_utf8(bytes)?,
            SeedPolicy::from_splits(0, false),
        )
    }

    pub(crate) fn restore_with_policy(
        &mut self,
        json: &str,
        policy: SeedPolicy,
    ) -> Result<(), SnapshotError> {
        // Native save migration and plugins can panic on malformed input.
        // Do all fallible work on a detached episode before publishing it.
        let episode = catch_unwind(AssertUnwindSafe(|| self.decode(json, policy)))
            .map_err(|p| SnapshotError::Panicked(panic_message(p)))??;
        self.episode = Some(episode);
        Ok(())
    }

    fn decode(&self, json: &str, policy: SeedPolicy) -> Result<Episode, SnapshotError> {
        let save: Snapshot<Game> = serde_json::from_str(json)?;
        save.validate(self, policy)?;
        // Episode::new also reapplies C14 after CIVVIS reset both flags to true.
        let mut episode = Episode::new(&self.cfg, &self.profile, save.game.seed, save.game);
        #[cfg(feature = "trace")]
        {
            episode.trace = self.trace_enabled.then(Vec::new);
        }
        episode.turn = save.turn;
        episode.decisions = save.decisions;
        if save.pending {
            episode.restore_decision(self)?;
        }
        Ok(episode)
    }
}

impl Snapshot<Game> {
    fn validate(&self, env: &Env, policy: SeedPolicy) -> Result<(), SnapshotError> {
        use SnapshotError::{Incompatible, InvalidState};
        let cfg = &env.cfg;
        let game = &self.game;
        if self.contract != CONTRACT {
            return Err(Incompatible("contract"));
        }
        if self.civvis_commit != CIVVIS_COMMIT {
            return Err(Incompatible("CIVVIS pin"));
        }
        if self.config != *cfg {
            return Err(Incompatible("config"));
        }
        if self.obs != env.profile.encoder.spec(cfg) {
            return Err(Incompatible("observation spec"));
        }
        if !policy.permits(game.seed) {
            return Err(ConfigError::BlindSeed(game.seed).into());
        }
        if game.players.len() != cfg.seats.len()
            || game
                .players
                .iter()
                .enumerate()
                .any(|(i, p)| p.id != i || (p.is_free_city && cfg.seats[i] == SeatKind::Learner))
        {
            return Err(InvalidState("roster does not match seats"));
        }
        if game.current >= game.players.len() || self.turn.seat >= game.players.len() {
            return Err(InvalidState("seat outside roster"));
        }
        if (game.map.width, game.map.height) != (cfg.width, cfg.height) {
            return Err(InvalidState("map dimensions do not match config"));
        }
        if game.max_turns != cfg.max_turns {
            return Err(InvalidState("turn cap does not match config"));
        }
        if self.decisions == u32::MAX || self.turn.orders > self.decisions {
            return Err(InvalidState("inconsistent decision count"));
        }
        Ok(())
    }
}

impl Episode {
    fn restore_decision(&mut self, env: &Env) -> Result<(), SnapshotError> {
        use SnapshotError::InvalidState;
        let seat = self.game.current;
        if (self.turn.seat, self.turn.turn) != (seat, self.game.turn) {
            return Err(InvalidState("pending seat-turn does not match game"));
        }
        if env.cfg.seats[seat] != SeatKind::Learner || !self.game.players[seat].alive {
            return Err(InvalidState("decision requires a living learner"));
        }
        if self.game.is_finished() || self.game.turn > self.game.max_turns {
            return Err(InvalidState("decision after game over"));
        }
        if env.cfg.max_decisions != 0 && self.decisions >= env.cfg.max_decisions {
            return Err(InvalidState("decision past limit"));
        }
        // Rebuild just the decision. Running advance here could apply orders
        // or consume another turn as a side effect of loading a save.
        self.ensure_view(&env.profile);
        if self.refresh_menu(&env.cfg, &env.profile) != MenuOutcome::Ready
            || self.cands.is_empty()
            || (env.profile.menu.auto_single() && self.cands.len() == 1)
        {
            return Err(InvalidState("no learner menu at pending decision"));
        }
        Ok(())
    }
}

#[test]
fn c14_fork_rechecks_process_settings() {
    const FLAG: &str = "CIVVIS_ENVELOPE_AUDIT";
    if std::env::var_os(FLAG).is_some() {
        // Model a source that predates the setting. This private constructor
        // lets the child avoid mutating a threaded test process's environment.
        let source = Env::new_validated(EnvConfig::micro_duel(), crate::raw::raw_profile());
        assert!(matches!(source.try_fork(), Err(ConfigError::CivvisEnvVar(name)) if name == FLAG));
        assert!(catch_unwind(AssertUnwindSafe(|| source.fork())).is_err());
        return;
    }
    assert!(std::process::Command::new(std::env::current_exe().unwrap())
        .args([
            "--exact",
            "env::snapshot::c14_fork_rechecks_process_settings"
        ])
        .env(FLAG, "1")
        .status()
        .unwrap()
        .success());
}
