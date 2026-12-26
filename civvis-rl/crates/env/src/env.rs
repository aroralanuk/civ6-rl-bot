//! One CIVVIS game played step by step: learner seats yield, every other seat
//! plays as in `run_game_observed` (`src/ai.rs:848-873`).

use civvis::game::{Action, Game};
use thiserror::Error;

use crate::config::{civvis_env_var, ConfigError, EnvConfig};
use crate::controller::Seat;
use crate::hash::finish_turn_cap;
use crate::plugin::{
    DecisionCtx, EndCause, JudgeState, MenuOutcome, ObsRowMut, Outcome, Profile, TurnState,
};
use crate::seed::SeedPolicy;
#[cfg(feature = "trace")]
use crate::trace::{Attempt, Event, Offer, Source};

#[path = "snapshot.rs"]
mod snapshot;
pub use snapshot::SnapshotError;

/// What a reset or step leaves pending.
#[derive(Clone, Debug, PartialEq)]
pub struct Status {
    /// The learner seat to act; `None` once the episode is over.
    pub seat: Option<usize>,
    /// The step's action was refused and changed nothing (C10).
    pub refused: bool,
    /// The game has a result, or a stall or the judge ended the episode (C3).
    pub terminated: bool,
    /// `EnvConfig::max_decisions` ended the episode; never with `terminated` (C3).
    pub truncated: bool,
    pub outcomes: Option<Vec<Outcome>>,
    /// Per player: `JudgeState::reward` unless the step was refused, plus the
    /// outcome's reward once the episode is over.
    pub rewards: Vec<f32>,
    // Preserve the final menu for observation features at a time limit.
    // It is never offered to the learner.
    pub(crate) bootstrap: Vec<Action>,
}

#[derive(Clone, Copy, Debug, Error, PartialEq, Eq)]
pub enum StepError {
    #[error("no learner decision is pending")]
    NotAwaitingDecision,
    #[error("candidate index {index} is out of range for {count} candidates")]
    IndexOutOfRange { index: usize, count: usize },
}

/// A single CIVVIS game behind the learner's step API.
pub struct Env {
    cfg: EnvConfig,
    profile: Profile,
    /// `None` until the first reset.
    episode: Option<Episode>,
    #[cfg(feature = "trace")]
    trace_enabled: bool,
}

// The batched pool moves envs between worker threads.
const _: () = {
    const fn assert_send<T: Send>() {}
    assert_send::<Env>();
};

impl Env {
    /// Panics on a forbidden CIVVIS setting. Use [Self::try_new] for fallible setup.
    pub fn new(cfg: EnvConfig, profile: Profile) -> Self {
        Self::try_new(cfg, profile).unwrap_or_else(|error| panic!("{error}"))
    }

    pub fn try_new(cfg: EnvConfig, profile: Profile) -> Result<Self, ConfigError> {
        if let Some(name) = civvis_env_var() {
            return Err(ConfigError::CivvisEnvVar(name));
        }
        Ok(Self::new_validated(cfg, profile))
    }

    pub(crate) fn new_validated(cfg: EnvConfig, profile: Profile) -> Self {
        Self {
            cfg,
            profile,
            episode: None,
            #[cfg(feature = "trace")]
            trace_enabled: false,
        }
    }

    /// Enable scalar audit records (off by default). Disabling, resetting
    /// or successfully restoring discards pending records. A fork inherits
    /// the setting and starts with its own empty buffer.
    #[cfg(feature = "trace")]
    pub fn set_trace(&mut self, enabled: bool) {
        if self.trace_enabled != enabled {
            self.trace_enabled = enabled;
            if let Some(episode) = &mut self.episode {
                episode.trace = enabled.then(Vec::new);
            }
        }
    }

    /// Take the records in execution order without changing collection.
    #[cfg(feature = "trace")]
    pub fn drain_trace(&mut self) -> Vec<Event> {
        self.episode
            .as_mut()
            .and_then(|episode| episode.trace.as_mut())
            .map(std::mem::take)
            .unwrap_or_default()
    }

    /// Starts a game on `seed` and plays it to the first learner decision.
    ///
    /// # Panics
    ///
    /// Panics on a locked seed or invalid config. See [Self::try_reset].
    pub fn reset(&mut self, seed: u64) -> Status {
        self.try_reset(seed)
            .unwrap_or_else(|error| panic!("{error}"))
    }

    pub fn try_reset(&mut self, seed: u64) -> Result<Status, ConfigError> {
        if !SeedPolicy::from_splits(0, false).permits(seed) {
            return Err(ConfigError::BlindSeed(seed));
        }
        self.start(seed, |_| {})
    }

    /// VecEnv has already validated the entire batch against its seed policy.
    pub(crate) fn reset_validated(&mut self, seed: u64) -> Status {
        self.start(seed, |_| {})
            .unwrap_or_else(|error| panic!("{error}"))
    }

    /// Prepare a fixture before the judge, decision view and menu see the game.
    /// Mutating a pending decision instead would leave all three stale.
    #[cfg(feature = "testing")]
    pub fn reset_with(&mut self, seed: u64, setup: impl FnOnce(&mut Game)) -> Status {
        assert!(
            SeedPolicy::from_splits(0, false).permits(seed),
            "blind fixture seed"
        );
        self.start(seed, setup).expect("invalid fixture config")
    }

    fn start(&mut self, seed: u64, setup: impl FnOnce(&mut Game)) -> Result<Status, ConfigError> {
        let mut game = self.cfg.build(seed)?;
        setup(&mut game);
        let episode = self
            .episode
            .insert(Episode::new(&self.cfg, &self.profile, seed, game));
        #[cfg(feature = "trace")]
        {
            episode.trace = self.trace_enabled.then(Vec::new);
        }
        let stop = episode.advance(&self.cfg, &self.profile);
        Ok(episode.status(false, stop))
    }

    /// Applies candidate `index` for the pending learner seat, then plays on to
    /// the next learner decision or the end of the episode.
    pub fn step(&mut self, index: usize) -> Result<Status, StepError> {
        let Self {
            cfg,
            profile,
            episode,
            ..
        } = self;
        expect_reset(episode.as_mut()).step(index, cfg, profile)
    }

    /// The pending decision's menu; empty when no decision is pending.
    pub fn candidates(&self) -> &[Action] {
        &expect_reset(self.episode.as_ref()).cands
    }

    /// Borrow the context that produced the pending menu. A single-game
    /// caller can encode it without rebuilding the view or guessing which
    /// orders were refused. There is no decision before reset or after done.
    pub fn decision(&self) -> Option<DecisionCtx<'_>> {
        let episode = self.episode.as_ref()?;
        (!episode.cands.is_empty()).then(|| episode.ctx(&self.cfg))
    }

    pub fn game(&self) -> &Game {
        &expect_reset(self.episode.as_ref()).game
    }

    pub fn seed(&self) -> u64 {
        expect_reset(self.episode.as_ref()).seed
    }

    /// Reuse the view that produced this menu, including on partial resets.
    pub(crate) fn encode(&self, candidates: &[Action], row: ObsRowMut<'_>) {
        let episode = expect_reset(self.episode.as_ref());
        self.profile
            .encoder
            .encode(&episode.ctx(&self.cfg), candidates, row);
    }
}

fn expect_reset<T>(episode: Option<T>) -> T {
    episode.expect("Env::reset must run before the env is used")
}

pub(crate) fn panic_message(payload: Box<dyn std::any::Any + Send>) -> String {
    if let Some(s) = payload.downcast_ref::<&str>() {
        (*s).to_owned()
    } else if let Ok(s) = payload.downcast::<String>() {
        *s
    } else {
        "non-string panic payload".into()
    }
}

/// Everything one reset creates; the next reset replaces it whole.
struct Episode {
    seed: u64,
    game: Game,
    seats: Vec<Seat>,
    judge: Box<dyn JudgeState>,
    turn: TurnState,
    /// Non-empty exactly while `turn.seat` has a decision pending.
    cands: Vec<Action>,
    view: Option<Game>,
    /// Learner steps this episode, refused ones included.
    decisions: u32,
    /// The log length the judge has observed.
    observed: usize,
    #[cfg(feature = "trace")]
    trace: Option<Vec<Event>>,
}

/// Where `advance` stopped.
enum Stop {
    Decision,
    End {
        cause: EndCause,
        outcomes: Option<Vec<Outcome>>,
    },
}

impl Episode {
    fn new(cfg: &EnvConfig, profile: &Profile, seed: u64, mut game: Game) -> Self {
        // C14: fog memory always on, war ledger always off.
        game.set_fog_memory(true);
        game.set_war_ledger(false);
        let seats = cfg
            .seats
            .iter()
            .enumerate()
            .map(|(seat, &kind)| Seat::new(kind, cfg, seed, seat))
            .collect();
        let judge = profile.judge.start(&game, cfg);
        let mut episode = Self {
            seed,
            game,
            seats,
            judge,
            // Turn 0 precedes CIVVIS's first turn, so the first learner
            // seat-turn starts fresh.
            turn: TurnState::default(),
            cands: Vec::new(),
            view: None,
            decisions: 0,
            observed: 0,
            #[cfg(feature = "trace")]
            trace: None,
        };
        episode.observe();
        episode
    }

    fn step(
        &mut self,
        index: usize,
        cfg: &EnvConfig,
        profile: &Profile,
    ) -> Result<Status, StepError> {
        let count = self.cands.len();
        if count == 0 {
            return Err(StepError::NotAwaitingDecision);
        }
        let action = self
            .cands
            .get(index)
            .cloned()
            .ok_or(StepError::IndexOutOfRange { index, count })?;
        self.turn.orders += 1;
        self.decisions += 1;
        let applied = self.play(
            action,
            #[cfg(feature = "trace")]
            Source::Learner {
                index,
                menu_len: count,
            },
        );
        self.observe();
        let stop = self.advance(cfg, profile);
        Ok(self.status(!applied, stop))
    }

    /// The `run_game_observed` loop (`src/ai.rs:859-871`), stopping at the next
    /// learner decision or at the end of the episode.
    fn advance(&mut self, cfg: &EnvConfig, profile: &Profile) -> Stop {
        let cause = loop {
            if self.game.is_finished() {
                break EndCause::Finished;
            }
            if self.game.turn > self.game.max_turns {
                finish_turn_cap(&mut self.game, true);
                break EndCause::TurnCap;
            }
            if let Some(outcomes) = self.judge.end(&self.game, EndCause::Continuing) {
                return Stop::End {
                    cause: EndCause::Continuing,
                    outcomes: Some(outcomes),
                };
            }
            let seat = self.game.current;
            match &mut self.seats[seat] {
                Seat::Ai(ai) => {
                    #[cfg(feature = "trace")]
                    let before = self
                        .trace
                        .as_mut()
                        .map(|events| (events, Box::new(self.game.clone())));
                    ai.take_turn(&mut self.game, seat);
                    #[cfg(feature = "trace")]
                    if let Some((events, before)) = before {
                        events.push(Event::AiTurn {
                            decision: self.decisions,
                            before,
                            after: Box::new(self.game.clone()),
                        });
                    }
                    if self.game.winner.is_none() && self.game.current == seat {
                        let _ = self.apply(
                            seat,
                            &Action::EndTurn,
                            #[cfg(feature = "trace")]
                            Source::AiFallback,
                        );
                    }
                }
                // Eliminated at its own turn start (e.g. a loyalty flip), with no
                // city or unit left (`src/game/victory.rs:669-685`): end the turn
                // as the native loop does, so the episode ends on this step.
                Seat::Learner if !self.game.players[seat].alive => {
                    let _ = self.apply(
                        seat,
                        &Action::EndTurn,
                        #[cfg(feature = "trace")]
                        Source::DeadSeat,
                    );
                }
                Seat::Learner if (self.turn.seat, self.turn.turn) != (seat, self.game.turn) => {
                    self.turn = TurnState {
                        seat,
                        turn: self.game.turn,
                        ..TurnState::default()
                    };
                    self.ensure_view(profile);
                    let actions = profile.menu.auto_actions(&self.ctx(cfg));
                    for action in actions {
                        self.play(
                            action,
                            #[cfg(feature = "trace")]
                            Source::Automatic,
                        );
                        self.observe();
                    }
                    // Skip the shared observation, including when there were no actions.
                    continue;
                }
                Seat::Learner => {
                    self.ensure_view(profile);
                    if self.refresh_menu(cfg, profile) == MenuOutcome::Stall {
                        break EndCause::Stall(seat);
                    }
                    // Never offer an empty menu (Review Focus 1); the batched
                    // pool contains the panic.
                    assert!(
                        !self.cands.is_empty(),
                        "empty menu for seat {seat} on turn {} of seed {}",
                        self.game.turn,
                        self.seed
                    );
                    if !profile.menu.auto_single() || self.cands.len() != 1 {
                        // Only truncate at a real decision. A forced order may
                        // finish the game, and a stall carries a terminal reward.
                        if cfg.max_decisions != 0 && self.decisions >= cfg.max_decisions {
                            break EndCause::DecisionLimit;
                        }
                        return Stop::Decision;
                    }
                    // A refused lone candidate would be re-offered forever: a hang
                    // the batched pool cannot contain, where a panic it can (C11).
                    let only = self.cands.remove(0);
                    if !self.play(
                        only.clone(),
                        #[cfg(feature = "trace")]
                        Source::AutoSingle,
                    ) {
                        panic!(
                            "auto-single {only:?} refused for seat {seat} on turn {} of seed {}",
                            self.game.turn, self.seed
                        );
                    }
                }
            }
            self.observe();
        };
        let outcomes = self.judge.end(&self.game, cause);
        Stop::End { cause, outcomes }
    }

    /// The wrapper's own apply calls, including fallback ends that do not
    /// belong in the learner's turn state.
    fn apply(
        &mut self,
        seat: usize,
        action: &Action,
        #[cfg(feature = "trace")] source: Source,
    ) -> Result<(), String> {
        #[cfg(feature = "trace")]
        let before = self
            .trace
            .as_mut()
            .map(|events| (events, Box::new(self.game.clone())));
        let result = self.game.apply(seat, action);
        #[cfg(feature = "trace")]
        if let Some((events, before)) = before {
            // step has already charged the incoming learner decision.
            let charged = u32::from(matches!(source, Source::Learner { .. }));
            events.push(Event::Attempt(Attempt {
                source,
                seat,
                decision: self.decisions - charged,
                order_offset: match source {
                    Source::AiFallback | Source::DeadSeat => None,
                    _ => Some(self.turn.orders - charged),
                },
                action: action.clone(),
                error: result.as_ref().err().cloned(),
                before,
                after: Box::new(self.game.clone()),
            }));
        }
        result
    }

    /// Applies `action` for the learner seat and records it on the seat-turn.
    fn play(&mut self, action: Action, #[cfg(feature = "trace")] source: Source) -> bool {
        // Release the decision board before CIVVIS mutates shared game data.
        // This also invalidates it for any turn change or automatic order.
        self.view = None;
        #[cfg(feature = "audit")]
        let before = crate::hash::gameplay_hash(&self.game);
        match self.apply(
            self.turn.seat,
            &action,
            #[cfg(feature = "trace")]
            source,
        ) {
            Ok(()) => {
                if let Action::Produce { city, .. } = action {
                    self.turn.produced.push(city);
                }
                true
            }
            Err(_) => {
                #[cfg(feature = "audit")]
                assert_eq!(
                    before,
                    crate::hash::gameplay_hash(&self.game),
                    "C10: refused {action:?} changed the game"
                );
                self.turn.refused.push(action);
                false
            }
        }
    }

    /// Feeds the judge the log entries appended since its last observation.
    fn observe(&mut self) {
        let applied: Vec<_> = self.game.log.since(self.observed).cloned().collect();
        self.observed = self.game.log.len();
        self.judge.observe(&self.game, &applied);
    }

    fn ensure_view(&mut self, profile: &Profile) {
        if self.view.is_none() && profile.wants_view() {
            self.view = Some(self.game.player_decision_view(self.turn.seat));
        }
    }

    fn refresh_menu(&mut self, cfg: &EnvConfig, profile: &Profile) -> MenuOutcome {
        let mut cands = std::mem::take(&mut self.cands);
        cands.clear();
        let outcome = profile.menu.candidates(&self.ctx(cfg), &mut cands);
        self.cands = cands;
        outcome
    }

    fn ctx<'a>(&'a self, cfg: &'a EnvConfig) -> DecisionCtx<'a> {
        DecisionCtx {
            game: &self.game,
            view: self.view.as_ref(),
            seat: self.turn.seat,
            turn: &self.turn,
            cfg,
        }
    }

    /// The one place a [`Status`] is built.
    fn status(&mut self, refused: bool, stop: Stop) -> Status {
        // Every advance exit reaches here before reward or menu cleanup.
        #[cfg(feature = "trace")]
        if let Some(events) = &mut self.trace {
            let cause = match &stop {
                Stop::Decision => None,
                Stop::End { cause, .. } => Some(*cause),
            };
            events.push(Event::Advance {
                decision: self.decisions,
                cause,
                game: Box::new(self.game.clone()),
                offer: matches!(cause, None | Some(EndCause::DecisionLimit)).then(|| Offer {
                    turn: self.turn.clone(),
                    menu: self.cands.clone(),
                    view: self.view.as_ref().map(|view| Box::new(view.clone())),
                }),
            });
        }
        let mut rewards: Vec<f32> = (0..self.game.players.len())
            .map(|seat| {
                if refused {
                    0.0
                } else {
                    self.judge.reward(&self.game, seat)
                }
            })
            .collect();
        let (seat, terminated, truncated, outcomes) = match stop {
            Stop::Decision => (Some(self.turn.seat), false, false, None),
            Stop::End { cause, outcomes } => {
                let truncated = cause == EndCause::DecisionLimit;
                (None, !truncated, truncated, outcomes)
            }
        };
        for (reward, outcome) in rewards.iter_mut().zip(outcomes.iter().flatten()) {
            *reward += outcome.reward;
        }
        if terminated {
            self.cands.clear();
        }
        Status {
            bootstrap: if truncated {
                std::mem::take(&mut self.cands)
            } else {
                Vec::new()
            },
            seat,
            refused,
            terminated,
            truncated,
            outcomes,
            rewards,
        }
    }
}
