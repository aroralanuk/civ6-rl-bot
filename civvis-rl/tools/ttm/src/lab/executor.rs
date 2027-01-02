//! Teacher-only through-menu execution. A teacher owns one episode's AI
//! checkpoint. Env retains the board, all other controllers and every step.
use std::collections::BTreeMap;
use std::time::{Duration, Instant};

use civvis::action_space::{kind_index, kind_name};
use civvis::ai::{AdvancedAi, Ai};
use civvis::game::{Action, Game};
use civvis::Pos;
use civvis_domination::encoder::{production_label, DominationEncoder};
use civvis_domination::menu::domination_profile;
use civvis_domination::verdict::{DominationJudge, DominationState};
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::env::{Env, Status};
use civvis_env::plugin::{DecisionCtx, Encoder, EndCause, JudgeState, ObsRowMut, Profile};
use civvis_env::{hash, manifest, trace};
use serde::{Deserialize, Serialize};
use serde_json::json;

use super::memory::{confirm_camp, sighting, Bindings, Memory, Movement};
use super::native;
use super::observed::{self, Frame, Request, View, MAX_REQUESTS};
use super::protocol::*;
use super::runner::{Inputs, Plan, TraceSink};
use super::{Handler, Result};

mod continuation;
mod horizon;
#[doc(hidden)]
pub use continuation::RetryPrefix;
#[doc(hidden)]
pub use horizon::{founding_case, founding_panels};

pub const HANDLER: Handler = Handler::Ready(plans);
pub const MAX_MOVES: usize = 16;
pub const MAX_CAPTURES: u64 = 64;
const MAX_UNCHANGED: u64 = 2;

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
pub enum Mode {
    L,
    R,
    V,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
pub struct Settings {
    pub mode: Mode,
    pub extra: u8,
    pub fresh_per_turn: bool,
}

impl Settings {
    pub fn legacy() -> Self {
        Self {
            mode: Mode::L,
            extra: 0,
            fresh_per_turn: false,
        }
    }
    pub fn corrected(extra: u8) -> Self {
        Self {
            mode: Mode::R,
            extra,
            fresh_per_turn: false,
        }
    }
    pub fn observed(extra: u8) -> Self {
        Self {
            mode: Mode::V,
            extra,
            fresh_per_turn: false,
        }
    }
    pub fn fresh(self) -> Self {
        Self {
            fresh_per_turn: true,
            ..self
        }
    }
}

pub struct Offer {
    pub view: View,
    /// Exactly the exposed prefix. No full-menu rank is a valid substitute.
    pub menu: Vec<Action>,
    pub refused: Vec<Action>,
}

impl Offer {
    fn read(env: &Env, status: &Status) -> Option<Self> {
        if status.terminated || status.truncated {
            return None;
        }
        let ctx = env.decision()?;
        if status.seat != Some(ctx.seat) {
            return None;
        }
        // Use the same redaction for menu frames and immediate feedback.
        // No sibling can construct a View from an unchecked board clone.
        let view = View::observe(ctx.game, ctx.seat);
        let menu = env.candidates();
        Some(Self {
            view,
            menu: menu[..menu.len().min(ctx.cfg.k_max)].to_vec(),
            refused: ctx.turn.refused.clone(),
        })
    }
}

#[derive(Debug, Serialize)]
pub struct Selection {
    pub index: usize,
    pub prefix_len: usize,
    pub plan: u64,
    pub offset: usize,
    pub synthetic: bool,
    pub expansion: bool,
}

pub struct Feedback {
    /// Immediately after the selected attempt, before automatic actions, the
    /// next seat, the turn-cap finalizer, or a bootstrap observation.
    pub after: View,
    pub refused: bool,
    /// Consecutive mandatory resolutions Env made after this index.
    pub automatic_captures: u64,
}

/// Test and intervention seam. A step always names an exposed index. No
/// general-action execution interface is added to Env or a learner profile.
pub trait Table {
    fn offer(&self) -> Option<&Offer>;
    fn step(&mut self, selection: &Selection) -> Result<Feedback>;
    // Task 16 alone scores arrival on the post-advance board.
    fn legacy_arrived(&self, unit: u32, to: Pos) -> bool {
        self.offer()
            .is_some_and(|o| o.view.game().units.get(&unit).is_some_and(|u| u.pos == to))
    }
}

struct Live<'a, F> {
    env: &'a mut Env,
    status: &'a mut Status,
    pending: Option<Offer>,
    observe: F,
}

impl<F: FnMut(&Selection, &[trace::Event]) -> Result<()>> Table for Live<'_, F> {
    fn offer(&self) -> Option<&Offer> {
        self.pending.as_ref()
    }
    fn legacy_arrived(&self, unit: u32, to: Pos) -> bool {
        self.env
            .game()
            .units
            .get(&unit)
            .is_some_and(|u| u.pos == to)
    }
    fn step(&mut self, selection: &Selection) -> Result<Feedback> {
        let offer = self.offer().ok_or("step outside a decision")?;
        let seat = offer.view.seat;
        let index = selection.index;
        if offer.menu.get(index).is_none()
            || offer.menu.get(index) != self.env.candidates().get(index)
        {
            return Err("stale or masked teacher index".into());
        }
        *self.status = self.env.step(index)?;
        let events = self.env.drain_trace();
        let Some(trace::Event::Attempt(a)) = events.first() else {
            return Err("missing learner trace".into());
        };
        if !matches!(a.source, trace::Source::Learner { index: i, .. } if i == index)
            || a.seat != seat
            || a.error.is_some() != self.status.refused
        {
            return Err("learner attempt and feedback disagree".into());
        }
        let feedback = Feedback {
            after: View::observe(&a.after, seat),
            refused: self.status.refused,
            automatic_captures: automatic_captures(&events[1..], seat, a.before.turn)?,
        };
        (self.observe)(selection, &events)?;
        self.pending = Offer::read(self.env, self.status);
        Ok(feedback)
    }
}

#[derive(Debug, Serialize)]
pub struct Attempt {
    pub selection: Selection,
    pub action: Action,
    pub refused: bool,
}

#[derive(Debug, Serialize)]
pub struct Disposition {
    pub plan: u64,
    pub offset: usize,
    pub action: Action,
    pub status: &'static str,
}

#[derive(Debug, Default, Serialize)]
pub struct Report {
    pub turn: u32,
    pub plans: u64,
    pub ai_clones: u64,
    pub native_refreshes: u64,
    pub original_requests: u64,
    pub replan_requests: u64,
    pub unusable: u64,
    pub overflows: u64,
    pub rollbacks: u64,
    pub commits: u64,
    /// Otherwise complete R frames whose native fork, logged reconstruction
    /// and immediate observation could not be reconciled.
    pub native_mismatches: u64,
    pub bindings: u64,
    pub ambiguous: u64,
    pub cancelled: u64,
    pub prevented: u64,
    /// Replans that execute an exact request or an arrival, including an
    /// explicit EndTurn. Synthetic fallbacks do not count.
    pub recovered: u64,
    pub replan_decisions: u64,
    pub reversals: u64,
    pub forgotten_moves: u64,
    pub skipped_conditions: u64,
    pub expansions: u64,
    pub arrivals: u64,
    pub partial: u64,
    pub synthetic: u64,
    pub unchanged: u64,
    pub captures: u64,
    /// In order, using the actual offered operands after any ID mapping.
    pub attempts: Vec<Attempt>,
    pub movements: Vec<Movement>,
    /// Only the isolated opening fixture reads this side record.
    #[serde(skip)]
    pub continuation_audit: Option<serde_json::Value>,
    pub ledger: Vec<Disposition>,
    pub planning_ns: u64,
    pub replan_ns: u64,
    pub wall_ns: u64,
}

impl Report {
    fn record(&mut self, offset: usize, action: &Action, status: &'static str) {
        self.ledger.push(Disposition {
            plan: self.plans,
            offset,
            action: action.clone(),
            status,
        });
    }
}

pub struct Teacher {
    seat: usize,
    fog: bool,
    settings: Settings,
    checkpoint: AdvancedAi,
    pub memory: Memory,
    pub coverage: Coverage,
    watchdog: Duration,
    continuation: Option<(String, continuation::Arm)>,
}

fn ai(fog: bool) -> AdvancedAi {
    let mut ai = AdvancedAi::new();
    ai.set_fog_honest(fog);
    assert_eq!(ai.uses_player_observation(), fog);
    ai
}

impl Teacher {
    pub fn new(seat: usize, fog: bool, settings: Settings) -> Result<Self> {
        if seat > 1
            || settings.extra > 2
            || settings.mode == Mode::V && !fog
            || settings.mode == Mode::L && settings != Settings::legacy()
        {
            return Err("invalid seat, mode or outer planning budget".into());
        }
        Ok(Self {
            seat,
            fog,
            settings,
            checkpoint: ai(fog),
            memory: Memory::default(),
            coverage: Coverage::default(),
            watchdog: Duration::from_secs(60),
            continuation: None,
        })
    }

    pub fn with_fixture_p99(mut self, p99: Duration) -> Self {
        self.watchdog = (p99 * 10).max(Duration::from_secs(60));
        self
    }

    /// Call at a pending teacher decision. Drain reset diagnostics separately.
    /// The callback receives owned-trace borrows for one step, including all
    /// automatic orders and AI batches. It cannot modify Env or the choice.
    pub fn play_turn(
        &mut self,
        env: &mut Env,
        status: &mut Status,
        observe: impl FnMut(&Selection, &[trace::Event]) -> Result<()>,
    ) -> Result<Report> {
        self.play_turn_inner(env, status, None, observe)
    }

    fn play_turn_inner(
        &mut self,
        env: &mut Env,
        status: &mut Status,
        probe: Option<&mut RefreshProbe>,
        observe: impl FnMut(&Selection, &[trace::Event]) -> Result<()>,
    ) -> Result<Report> {
        let _watchdog = worker_watchdog(self.watchdog)?;
        let pending = Offer::read(env, status);
        env.set_trace(true);
        env.drain_trace();
        let mut table = Live {
            env,
            status,
            pending,
            observe,
        };
        match self.settings.mode {
            Mode::V => self.drive_observed(&mut table, probe, observed::plan),
            mode => self.drive(&mut table, None, |t, ai, view| {
                native_proposal(t.env.game(), view.seat, ai, mode)
            }),
        }
    }

    /// Same execution loop, with a strictly observed planner. This is also
    /// useful for testing hypotheses against scripted public transitions.
    pub fn observed_turn<T: Table>(
        &mut self,
        table: &mut T,
        planner: impl FnMut(&mut AdvancedAi, &View) -> Frame,
    ) -> Result<Report> {
        self.drive_observed(table, None, planner)
    }

    fn drive_observed<T: Table>(
        &mut self,
        table: &mut T,
        probe: Option<&mut RefreshProbe>,
        mut planner: impl FnMut(&mut AdvancedAi, &View) -> Frame,
    ) -> Result<Report> {
        if self.settings.mode != Mode::V {
            return Err("observed proposal requires V".into());
        }
        self.drive(table, probe, |_, ai, view| Proposal {
            frame: planner(ai, view),
            native: None,
            refreshes: 0,
        })
    }

    fn drive<T: Table>(
        &mut self,
        table: &mut T,
        probe: Option<&mut RefreshProbe>,
        mut propose: impl FnMut(&T, &mut AdvancedAi, &View) -> Proposal,
    ) -> Result<Report> {
        let start = Instant::now();
        let first = &table.offer().ok_or("no pending decision")?.view;
        let turn = first.game().turn;
        if !first.active(self.seat, turn) {
            return Err("not the teacher's seat-turn".into());
        }
        if self.settings.fresh_per_turn {
            self.checkpoint = ai(self.fog);
        }
        let continuation = match self.continuation.take() {
            Some((origin, arm)) if first.digest() == origin => Some(continuation::Trial::new(arm)),
            Some(_) => return Err("moved continuation origin".into()),
            None => None,
        };
        self.memory.refresh(first);
        self.coverage.turns += 1;
        let mut run = Turn {
            teacher: self,
            continuation,
            table,
            probe,
            granted: false,
            report: Report {
                turn,
                ..Default::default()
            },
            failed: vec![],
            consecutive_captures: 0,
            closed: false,
            start,
        };
        let mut unchanged = 0;
        while run.active()
            && run.report.plans <= u64::from(run.teacher.settings.extra) + u64::from(run.granted)
            && unchanged < MAX_UNCHANGED
        {
            run.check_time()?;
            let view = run.view().clone();
            let initial = view.digest();
            let planning = Instant::now();
            // The immutable checkpoint survives every rejected prefix. Only
            // a fully verified frame can replace it.
            let mut fork = run.teacher.checkpoint.clone();
            let mut proposal = propose(run.table, &mut fork, &view);
            run.check_time()?;
            if run.teacher.settings.mode != Mode::L && proposal.frame.requests.len() > MAX_REQUESTS
            {
                proposal.frame.requests.truncate(MAX_REQUESTS);
                proposal.frame.overflow = true;
            }
            run.report.plans += 1;
            run.report.ai_clones += 1;
            run.report.native_refreshes += proposal.refreshes;
            let elapsed = nanos(planning);
            run.report.planning_ns += elapsed;
            if run.report.plans > 1 {
                run.report.replan_ns += elapsed;
            }
            let decisions = run.teacher.coverage.decisions;
            if run.granted {
                let refreshed = json!({
                    "turn": turn, "decision": decisions, "plan": run.report.plans,
                    "view": initial, "menu": run.offer().menu,
                    "proposal": refresh_requests(&proposal.frame), "overflow": proposal.frame.overflow,
                });
                let probe = run.probe.as_mut().expect("engineering refresh");
                if probe.refreshed.replace(refreshed).is_some() {
                    return Err("second engineering refresh".into());
                }
            }
            let moved = run.report.movements.len();
            let count = proposal.frame.requests.len() as u64;
            if run.report.plans == 1 {
                run.report.original_requests += count;
            } else {
                run.report.replan_requests += count;
            }
            if run.teacher.settings.mode == Mode::L {
                run.legacy(&proposal.frame.requests)?;
                run.teacher.checkpoint = fork;
                run.report.commits += 1;
                break;
            }
            let (complete, commit) = run.frame(proposal, &view)?;
            if commit {
                run.teacher.checkpoint = fork;
                run.report.commits += 1;
            } else {
                run.report.rollbacks += 1;
                run.report.forgotten_moves += run.report.movements[moved..]
                    .iter()
                    .filter(|m| m.from != m.to)
                    .count() as u64;
            }
            let steps = run.teacher.coverage.decisions - decisions;
            if steps == 0 {
                run.report.unusable += 1;
            }
            if run.report.plans > 1 {
                run.report.replan_decisions += steps;
                run.report.recovered += u64::from(
                    steps > 0
                        && run.report.ledger.iter().any(|d| {
                            d.plan == run.report.plans && matches!(d.status, "exact" | "arrival")
                        }),
                );
            }
            if complete || !run.active() {
                break;
            }
            if initial == run.view().digest() {
                unchanged += 1;
                run.report.unchanged += 1;
            } else {
                unchanged = 0;
            }
        }
        if run.active() {
            run.fallback()?;
        }
        run.check_time()?;
        run.report.wall_ns = nanos(start);
        run.report.continuation_audit = run.continuation.and_then(continuation::Trial::audit);
        Ok(run.report)
    }
}

/// Run a single frozen proposal through L's actual menu selection loop.
/// The script replaces planning for this control only. It cannot alter the
/// menu, submit an arbitrary order or install a checkpoint in a live teacher.
pub fn legacy_control<T: Table>(table: &mut T, orders: &[Action]) -> Result<Report> {
    let Some((Action::EndTurn, prefix)) = orders.split_last() else {
        return Err("expected a complete legacy control turn".into());
    };
    if orders.len() > MAX_REQUESTS || prefix.contains(&Action::EndTurn) {
        return Err("expected a single bounded legacy control turn".into());
    }
    let seat = table.offer().ok_or("no control decision")?.view.seat;
    Teacher::new(seat, true, Settings::legacy())?.drive(table, None, |_, _, _| Proposal {
        frame: Frame::ordinary(orders.iter().cloned()),
        native: None,
        refreshes: 0,
    })
}

fn nanos(start: Instant) -> u64 {
    start.elapsed().as_nanos() as u64
}

struct Proposal {
    frame: Frame,
    native: Option<Box<NativeProjection>>,
    refreshes: u64,
}

// Only R has these boards. The replay advances after each real selection.
// The original fork also includes writes that never appear in the order log.
struct NativeProjection {
    replay: Game,
    planned: Game,
}

/// Audit a complete R proposal against the successful log and the observation
/// immediately after the last order, before automatic continuations. Include
/// the executor flag separately because a serialized save omits host state.
pub fn native_checkpoint_matches(planned: &Game, replay: &Game, actual: &View) -> Result<bool> {
    Ok(
        planned.exploration_replans_need_a_sighting == replay.exploration_replans_need_a_sighting
            && digest(planned)? == digest(replay)?
            && View::observe(replay, actual.seat).digest() == actual.digest(),
    )
}

fn native_proposal(board: &Game, seat: usize, ai: &mut AdvancedAi, mode: Mode) -> Proposal {
    let mut disposable = board.clone();
    let begin = disposable.log.len();
    let refreshes = |g: &Game| {
        g.players[seat]
            .counters
            .get("player:replans")
            .copied()
            .unwrap_or(0)
    };
    ai.take_turn(&mut disposable, seat);
    let orders = disposable
        .log
        .since(begin)
        .filter(|(pid, _)| *pid == seat)
        .map(|(_, a)| a.clone());
    let frame = if mode == Mode::L {
        Frame {
            requests: orders
                .map(|action| Request {
                    target: None,
                    action,
                })
                .collect(),
            overflow: false,
        }
    } else {
        Frame::ordinary(orders)
    };
    Proposal {
        frame,
        refreshes: refreshes(&disposable).saturating_sub(refreshes(board)) as u64,
        native: (mode == Mode::R).then(|| {
            Box::new(NativeProjection {
                replay: board.clone(),
                planned: disposable,
            })
        }),
    }
}

struct Turn<'a, T> {
    teacher: &'a mut Teacher,
    table: &'a mut T,
    continuation: Option<continuation::Trial>,
    probe: Option<&'a mut RefreshProbe>,
    granted: bool,
    report: Report,
    failed: Vec<(String, Action)>,
    consecutive_captures: u64,
    closed: bool,
    start: Instant,
}

fn capture(action: &Action) -> Option<(u8, u32)> {
    match *action {
        Action::KeepCity { city } => Some((0, city)),
        Action::LiberateCity { city } => Some((1, city)),
        Action::RazeCity { city } => Some((2, city)),
        _ => None,
    }
}

// An Env step is atomic. Audit its forced resolutions at the first
// observable boundary, before accepting a successor offer.
fn automatic_captures(events: &[trace::Event], seat: usize, turn: u32) -> Result<u64> {
    let mut count = 0;
    for event in events {
        let trace::Event::Attempt(a) = event else {
            break;
        };
        let Some((_, id)) = capture(&a.action) else {
            break;
        };
        if a.seat != seat || a.before.turn != turn {
            break;
        }
        let pending = |g: &Game| {
            g.cities
                .get(&id)
                .is_some_and(|c| c.owner == seat && c.captured_from.is_some())
        };
        count += 1;
        if count > MAX_CAPTURES || a.error.is_some() || !pending(&a.before) || pending(&a.after) {
            return Err("invalid automatic capture chain".into());
        }
    }
    Ok(count)
}

fn closer(offer: &Offer, unit: u32, target: Pos) -> Option<usize> {
    let g = offer.view.game();
    let from = g.units.get(&unit)?.pos;
    offer
        .menu
        .iter()
        .enumerate()
        .filter_map(|(i, a)| match *a {
            Action::Move { unit: id, to } if id == unit => Some((g.wdist(to, target), i)),
            _ => None,
        })
        .min()
        .filter(|(d, _)| *d < g.wdist(from, target))
        .map(|(_, i)| i)
}

impl<T: Table> Turn<'_, T> {
    fn active(&self) -> bool {
        !self.closed
            && self
                .table
                .offer()
                .is_some_and(|o| o.view.active(self.teacher.seat, self.report.turn))
    }
    fn offer(&self) -> &Offer {
        self.table.offer().expect("active teacher turn")
    }
    fn view(&self) -> &View {
        &self.offer().view
    }
    fn check_time(&self) -> Result<()> {
        if self.start.elapsed() >= self.teacher.watchdog {
            return Err("teacher turn watchdog expired".into());
        }
        Ok(())
    }
    fn requested(&mut self, a: &Action) {
        let coverage = &mut self.teacher.coverage;
        *coverage.requested.entry(kind_name(a).into()).or_default() += 1;
        if let Action::Produce { item, .. } = a {
            *coverage
                .produce
                .entry(production_label(item).into())
                .or_default() += 1;
        }
    }
    fn covered(&mut self, a: &Action) {
        *self
            .teacher
            .coverage
            .covered
            .entry(kind_name(a).into())
            .or_default() += 1;
    }
    fn blocked(&self, action: &Action) -> bool {
        self.offer().refused.contains(action)
            || self
                .teacher
                .coverage
                .refusals
                .iter()
                .any(|(turn, a)| *turn == self.report.turn && a == action)
            || self
                .failed
                .iter()
                .any(|(digest, a)| a == action && *digest == self.view().digest())
    }
    fn submit(
        &mut self,
        index: usize,
        offset: usize,
        synthetic: bool,
        expansion: bool,
    ) -> Result<Feedback> {
        self.check_time()?;
        if !self.active() {
            return Err("teacher step outside seat-turn".into());
        }
        let before = self.view().clone();
        let action = self
            .offer()
            .menu
            .get(index)
            .ok_or("masked selection")?
            .clone();
        let capture = capture(&action);
        if capture.is_some() && self.consecutive_captures >= MAX_CAPTURES {
            return Err("capture chain limit".into());
        }
        let choice = Selection {
            index,
            offset,
            plan: self.report.plans,
            prefix_len: self.offer().menu.len(),
            synthetic,
            expansion,
        };
        let feedback = self.table.step(&choice)?;
        if let Some(trial) = &mut self.continuation {
            trial.observe(&before, &action, &feedback);
        }
        self.report.attempts.push(Attempt {
            selection: choice,
            action: action.clone(),
            refused: feedback.refused,
        });
        self.closed = !feedback.after.active(self.teacher.seat, self.report.turn);
        if feedback.refused && before.digest() != feedback.after.digest() {
            return Err("refusal changed the observed game".into());
        }
        let coverage = &mut self.teacher.coverage;
        coverage.decisions += 1;
        self.report.synthetic += u64::from(synthetic);
        self.report.expansions += u64::from(expansion);
        if feedback.refused {
            coverage.refusals.push((self.report.turn, action.clone()));
        } else if action != Action::EndTurn {
            self.teacher
                .memory
                .observe(&before, &feedback.after, &mut self.report.movements);
        }
        if let Some((_, id)) = capture {
            let pending = |v: &View| {
                v.game()
                    .cities
                    .get(&id)
                    .is_some_and(|c| c.owner == before.seat && c.captured_from.is_some())
            };
            if feedback.refused || !pending(&before) || pending(&feedback.after) {
                return Err("capture failed to progress".into());
            }
            self.consecutive_captures += 1;
            self.report.captures += 1;
            if synthetic {
                coverage.capture_fallbacks += 1;
            }
        } else {
            self.consecutive_captures = 0;
        }
        if feedback.automatic_captures > MAX_CAPTURES - self.consecutive_captures {
            return Err("capture chain limit".into());
        }
        self.consecutive_captures += feedback.automatic_captures;
        self.report.captures += feedback.automatic_captures;
        if synthetic {
            self.report.record(offset, &action, "synthetic");
        }
        Ok(feedback)
    }

    fn fallback(&mut self) -> Result<()> {
        while self.active() {
            let menu = &self.offer().menu;
            let i = menu
                .iter()
                .enumerate()
                .filter_map(|(i, a)| capture(a).map(|(p, _)| (p, i)))
                .min()
                .map(|(_, i)| i)
                .or_else(|| menu.iter().position(|a| *a == Action::EndTurn))
                .ok_or("no offered capture or end")?;
            if self.blocked(&menu[i]) {
                return Err("mandatory fallback previously refused".into());
            }
            let end = menu[i] == Action::EndTurn;
            let feedback = self.submit(i, self.report.ledger.len(), true, false)?;
            if feedback.refused || end && self.active() {
                return Err("fallback did not advance".into());
            }
        }
        Ok(())
    }

    // Frozen replay deliberately counts all logged tails, keeps the whole
    // fork, and measures MoveTo coverage after automatic advance. L has no
    // outer, inspection or expansion budget.
    fn legacy(&mut self, orders: &[Request]) -> Result<()> {
        let mut end = false;
        for (offset, r) in orders.iter().enumerate() {
            if r.action == Action::EndTurn {
                end = true;
                break;
            }
            self.requested(&r.action);
            let mut status = "unoffered";
            if !self.active() {
                status = "advanced";
            } else if let Some(i) = self.offer().menu.iter().position(|a| *a == r.action) {
                if self.submit(i, offset, false, false)?.refused {
                    status = "refused";
                } else {
                    self.covered(&r.action);
                    status = "applied";
                }
            } else if let Action::MoveTo { unit, to } = r.action {
                let mut moved = false;
                while self.active() {
                    let Some(i) = closer(self.offer(), unit, to) else {
                        break;
                    };
                    let f = self.submit(i, offset, false, true)?;
                    if f.refused {
                        status = "refused";
                        break;
                    }
                    moved = true;
                    status = "partial";
                    self.report.arrivals +=
                        u64::from(f.after.game().units.get(&unit).is_some_and(|u| u.pos == to));
                    if self.table.legacy_arrived(unit, to) {
                        self.covered(&r.action);
                        status = "arrival";
                        break;
                    }
                }
                self.teacher.coverage.move_to_progress += u64::from(moved);
            }
            self.report.record(offset, &r.action, status);
        }
        if self.active() && self.offer().menu.first() != Some(&Action::EndTurn) {
            if capture(&self.offer().menu[0]).is_none() {
                return Err("unexpected legacy fallback".into());
            }
            self.submit(0, orders.len(), true, false)?;
        }
        if end {
            self.requested(&Action::EndTurn);
            let status = if self.active() {
                let index = self
                    .offer()
                    .menu
                    .iter()
                    .position(|a| *a == Action::EndTurn)
                    .ok_or("missing legacy end")?;
                if self.submit(index, orders.len() - 1, false, false)?.refused {
                    return Err("legacy end refused".into());
                }
                self.covered(&Action::EndTurn);
                "applied"
            } else {
                "advanced"
            };
            self.report
                .record(orders.len() - 1, &Action::EndTurn, status);
        }
        Ok(())
    }

    // Both arms use the ordinary guard, including the verified foundations,
    // current K-limited offer and refusal masks. Only the engineering pair
    // inspects this guard at exhaustion. No opportunity can be banked.
    fn production_opened(&mut self, unassigned: &[u32], frame: &Frame, offset: usize) -> bool {
        let spare = self.report.plans <= u64::from(self.teacher.settings.extra);
        let decision = self.teacher.coverage.decisions;
        if !spare
            && !self.probe.as_ref().is_some_and(|p| {
                p.turn == self.report.turn
                    && p.decision == decision
                    && p.guard.is_none()
                    && self.report.plans == u64::from(self.teacher.settings.extra) + 1
            })
        {
            return false;
        }
        if !self.offer().menu.contains(&Action::EndTurn) || self.blocked(&Action::EndTurn) {
            return false;
        }
        let view = self.view();
        let Some(city) = self.offer().menu.iter().find_map(|a| {
            let Action::Produce { city, .. } = a else {
                return None;
            };
            let c = view.game().cities.get(city)?;
            (unassigned.contains(city)
                && c.owner == view.seat
                && c.queue.is_empty()
                && !self.blocked(a))
            .then_some(c)
        }) else {
            return false;
        };
        if spare {
            return true;
        }
        // Snapshot the pending request before either submitting or declining
        // it. The next frame, if any, is generated by observed::plan as usual.
        let guard = json!({
            "turn": self.report.turn, "decision": decision, "plan": self.report.plans,
            "offset": offset, "proposal": refresh_requests(frame), "overflow": frame.overflow,
            "ledger_prefix": self.report.ledger, "view": view.digest(), "menu": self.offer().menu,
            "city": city.id, "owner": city.owner, "queue": city.queue,
        });
        let probe = self.probe.as_mut().expect("exhausted engineering guard");
        probe.guard = Some(guard);
        self.granted = probe.treatment;
        self.granted
    }

    /// A frame may finish without being safe to commit, e.g. projected
    /// handles were rebound or conditional combat had a different outcome.
    fn frame(&mut self, proposal: Proposal, initial: &View) -> Result<(bool, bool)> {
        let Proposal {
            frame, mut native, ..
        } = proposal;
        if let Some(trial) = &mut self.continuation {
            trial.record_frame(initial, &frame);
        }
        self.report.overflows += u64::from(frame.overflow);
        let mut projection = initial.game().clone();
        let mut ids = Bindings::new(initial);
        let mut reserve_only = None;
        let mut resume: Option<(usize, continuation::Recheck)> = None;
        let mut broken = frame.requests.is_empty();
        let mut last_actual = None;
        let mut verified_close = false;
        // A single observed frame can plan a settlement before it has seen
        // the new city's offers. Remember only real, verified foundations.
        let mut unassigned = Vec::new();
        for (offset, r) in frame.requests.iter().enumerate() {
            self.requested(&r.action);
            // Survival authorizes a specific backup only while its support
            // still matches. An approach can change it before the next order.
            if broken
                || !self.active()
                || reserve_only.is_some()
                    && (reserve_only != r.target
                        || !ids.same_player(&projection, self.view())?
                        || !ids.same_owned_economy(&projection, self.view())?)
            {
                self.report.cancelled += 1;
                self.report.record(
                    offset,
                    &r.action,
                    if self.active() {
                        "cancelled"
                    } else {
                        "advanced"
                    },
                );
                broken = true;
                continue;
            }
            let before = self.view().clone();
            if let Some(id) = r.target {
                if !before.game().units.contains_key(&id) && !projection.units.contains_key(&id) {
                    self.report.skipped_conditions += 1;
                    self.report.record(offset, &r.action, "condition_false");
                    continue;
                }
                if !same_target(initial, &before, id)
                    || strike_target(&r.action).is_some_and(|p| before.game().units[&id].pos != p)
                {
                    self.report.record(offset, &r.action, "invalid_target");
                    broken = true;
                    continue;
                }
            }
            let action = match ids
                .check(&projection, &before)
                .and_then(|_| ids.resolve(&r.action, &before))
            {
                Ok(action) => action,
                Err(reason) => {
                    self.report.record(offset, &r.action, reason);
                    broken = true;
                    continue;
                }
            };
            if let Some((refused, recheck)) = resume {
                if r.target.is_some() || !recheck.permits(offset - refused, &action, self.offer()) {
                    self.report.cancelled += 1;
                    self.report.record(offset, &r.action, "cancelled");
                    broken = true;
                    continue;
                }
            }
            // Give V another ordinary plan before closing the turn if
            // production has just opened. Keep verified intervening orders.
            // Neither the planner nor this check can see past the offered K.
            if action == Action::EndTurn
                && !unassigned.is_empty()
                && self.production_opened(&unassigned, &frame, offset)
            {
                self.report.record(offset, &r.action, "production_opened");
                broken = true;
                continue;
            }
            let prior_menu = self
                .continuation
                .as_ref()
                .and_then(|t| t.refusal_menu(self.report.plans, offset, self.offer()));
            let result = self.execute(&action, offset, reserve_only.is_some(), resume.is_some())?;
            let mut reason = result.reason;
            if let Some(after) = result.after {
                // Verify against the plan only AFTER the real order. The two
                // projections use disjoint inputs. R follows its native log.
                let seat = self.teacher.seat;
                // The two observations around a strike can share drift
                // inherited from an earlier approach. Preserve the comparison
                // with the pre-strike plan before advancing the projection.
                let reserve_support = r.target.is_some()
                    && strike_target(&action).is_some()
                    && ids.same_player(&projection, &before)?
                    && ids.same_owned_economy(&projection, &before)?;
                let applied = if let Some(n) = &mut native {
                    let success = n.replay.apply(seat, &r.action).is_ok();
                    projection = View::observe(&n.replay, seat).game().clone();
                    success
                } else {
                    confirm_camp(&mut projection, &before, &action);
                    projection.apply(seat, &r.action).is_ok()
                };
                let verified = if !applied {
                    Err("projection_changed")
                } else if action == Action::EndTurn
                    && (self.active() || after.active(seat, self.report.turn))
                {
                    Err("end_failed")
                } else if after.seat != seat || !same_boundary(&projection, &after) {
                    Err("boundary_changed")
                } else if action == Action::EndTurn && !ids.same_player(&projection, &after)? {
                    Err("closing_player_changed")
                } else if action == Action::EndTurn
                    && !ids.same_owned_economy(&projection, &after)?
                {
                    Err("city_changed")
                } else {
                    ids.bind(&action, &projection, &before, &after)
                        .and_then(|bound| {
                            self.report.bindings += u64::from(bound);
                            ids.check(&projection, &after)
                        })
                };
                if let Some(trial) = &mut self.continuation {
                    trial.record_birth(
                        self.report.attempts.last().unwrap(),
                        &before,
                        &projection,
                        &after,
                        verified,
                    );
                }
                if let Err(failure) = verified {
                    reason = failure;
                    if failure.starts_with("ambiguous") {
                        self.report.ambiguous += 1;
                    }
                    // A survival roll can release only the explicitly
                    // conditional reserve against this same visible unit.
                    if let Some(target) = r.target.filter(|&id| {
                        reserve_support
                            && matches!(failure, "roster_changed" | "unit_changed")
                            && same_target(&before, &after, id)
                            && !projection.units.contains_key(&id)
                            && Bindings::districts_unchanged(&before, &after)
                            && unchanged_support(&before, &after, &action, id)
                    }) {
                        reserve_only = Some(target);
                        projection = after.game().clone();
                    } else {
                        broken = true;
                    }
                } else {
                    if result.reason == "exact" {
                        self.covered(&r.action);
                        if self.teacher.settings.mode == Mode::V {
                            match &action {
                                // bind() already verified exactly one new
                                // owned city at the Settler's location.
                                Action::FoundCity { .. } => unassigned.extend(
                                    after
                                        .game()
                                        .cities
                                        .values()
                                        .filter(|c| {
                                            c.owner == seat
                                                && !before.game().cities.contains_key(&c.id)
                                        })
                                        .map(|c| c.id),
                                ),
                                Action::Produce { city, .. } => unassigned.retain(|id| id != city),
                                _ => {}
                            }
                        }
                    }
                    if self.active() && ids.check(&projection, self.view()).is_err() {
                        reason = "automatic_change";
                        broken = true;
                    }
                    verified_close = action == Action::EndTurn;
                    last_actual = Some(after);
                }
            } else {
                broken = true;
            }
            // The refusal stays in coverage and in the mask. No speculative
            // apply of the failed deal. A released prefix can never commit.
            if matches!(reason, "refused" | "prevented")
                && r.target.is_none()
                && reserve_only.is_none()
                && self.active()
            {
                if let (Some(trial), Some(offer)) = (&mut self.continuation, self.table.offer()) {
                    let plan = self.report.plans;
                    let permission = if reason == "refused" {
                        trial.refused(&before, &action, offer, plan, offset, prior_menu)
                    } else {
                        trial.prevented(&action, offer, plan, offset)
                    };
                    if let Some(recheck) = permission {
                        resume = Some((offset, recheck));
                        broken = false;
                    }
                }
            }
            if (broken || reason == "refused") && reason != "prevented" {
                self.failed.push((before.digest(), action));
            }
            self.report.record(offset, &r.action, reason);
        }
        let complete = !broken && !frame.overflow && reserve_only.is_none() && resume.is_none();
        let mut commit = complete && !ids.remapped();
        if commit && !verified_close {
            // A short frame can complete before the synthetic EndTurn.
            // Check the final pending observation, including any automation,
            // or the immediate feedback if the turn has already advanced.
            let actual = if self.active() {
                Some(self.view())
            } else {
                last_actual.as_ref()
            };
            commit = match actual {
                Some(view) => {
                    ids.same_player(&projection, view)? && ids.same_owned_economy(&projection, view)?
                }
                None => false,
            };
        }
        if let Some(n) = native.filter(|_| commit) {
            commit = match last_actual {
                Some(after) => native_checkpoint_matches(&n.planned, &n.replay, &after)?,
                None => false,
            };
            self.report.native_mismatches += u64::from(!commit);
        }
        Ok((complete, commit))
    }

    fn execute(
        &mut self,
        action: &Action,
        offset: usize,
        reserve: bool,
        single_step: bool,
    ) -> Result<Execution> {
        if self.blocked(action) {
            self.report.prevented += 1;
            return Ok(Execution::stop("prevented"));
        }
        if self.teacher.memory.reverses(self.view(), action) {
            self.report.reversals += 1;
            return Ok(Execution::stop("reversal"));
        }
        let index = self.offer().menu.iter().position(|a| a == action);
        if let Some(index) = index {
            let before = self.view().clone();
            let feedback = self.submit(index, offset, false, false)?;
            if feedback.refused {
                return Ok(Execution::stop("refused"));
            }
            let after = feedback.after;
            if *action != Action::EndTurn && before.digest() == after.digest() {
                return Ok(Execution::stop("no_effect"));
            }
            if let Action::Move { unit, to } | Action::MoveTo { unit, to } = *action {
                if !after
                    .game()
                    .units
                    .get(&unit)
                    .is_some_and(|u| u.pos == to && u.owner == before.seat)
                {
                    self.report.partial += 1;
                    return Ok(Execution::stop("partial"));
                }
                if matches!(action, Action::MoveTo { .. }) {
                    self.report.arrivals += 1;
                }
            }
            if *action != Action::EndTurn && sighting(&before, &after) {
                return Ok(Execution::stop("sighting"));
            }
            return Ok(Execution {
                after: Some(after),
                reason: "exact",
            });
        }
        let Action::MoveTo { unit, to } = *action else {
            return Ok(Execution::stop(
                if self.offer().menu.iter().any(|a| capture(a).is_some()) {
                    "mandatory"
                } else {
                    "unoffered"
                },
            ));
        };
        let mut moved = false;
        let mut reason = "unoffered";
        for _ in 0..if single_step { 1 } else { MAX_MOVES } {
            if !self.active() {
                break;
            }
            let Some(index) = closer(self.offer(), unit, to) else {
                break;
            };
            let step = self.offer().menu[index].clone();
            if self.blocked(&step) {
                self.report.prevented += 1;
                reason = "prevented";
                break;
            }
            if self.teacher.memory.reverses(self.view(), &step) {
                self.report.reversals += 1;
                reason = "reversal";
                break;
            }
            let before = self.view().clone();
            let feedback = self.submit(index, offset, false, true)?;
            if feedback.refused {
                reason = "refused";
                break;
            }
            if !moved {
                self.teacher.coverage.move_to_progress += 1;
            }
            moved = true;
            let after = feedback.after;
            let arrived = after
                .game()
                .units
                .get(&unit)
                .is_some_and(|u| u.owner == before.seat && u.pos == to);
            self.report.arrivals += u64::from(arrived);
            if sighting(&before, &after) {
                reason = "sighting";
                break;
            }
            let mut expected = before.game().clone();
            let ids = Bindings::new(&before);
            let applied = expected.apply(before.seat, &step);
            let diverged = |view: &View| -> Result<bool> {
                Ok(ids.check(&expected, view).is_err()
                    || reserve
                        && (!ids.same_player(&expected, view)?
                            || !ids.same_owned_economy(&expected, view)?))
            };
            let changed =
                applied.is_err() || diverged(&after)? || self.active() && diverged(self.view())?;
            if single_step {
                // Only this refused-plan fixture reaches single_step. Record
                // public evidence after the ordinary guard has made its decision.
                let audit = continuation::projection_check(
                    self.report.attempts.last().unwrap(),
                    &before,
                    &expected,
                    applied.err(),
                    &after,
                    self.active().then(|| self.view()),
                );
                self.continuation.as_mut().unwrap().step = Some(audit);
            }
            if changed {
                reason = "step_changed";
                break;
            }
            // The destination alone does not verify the speculative route,
            // remaining movement, or sights along a substituted path.
            if arrived {
                return Ok(Execution::stop("arrival"));
            }
            reason = "partial";
        }
        self.report.partial += u64::from(moved);
        Ok(Execution::stop(reason))
    }
}

struct Execution {
    after: Option<View>,
    reason: &'static str,
}

impl Execution {
    fn stop(reason: &'static str) -> Self {
        Self {
            after: None,
            reason,
        }
    }
}

fn same_boundary(expected: &Game, after: &View) -> bool {
    let actual = after.game();
    expected.current == actual.current
        && expected.turn == actual.turn
        && expected.is_finished() == actual.is_finished()
        && expected.winner == actual.winner
        && expected.victory_type == actual.victory_type
        && expected.players[after.seat].alive == actual.players[after.seat].alive
}

fn strike_target(action: &Action) -> Option<Pos> {
    match *action {
        Action::Attack { target, .. }
        | Action::Ranged { target, .. }
        | Action::CityStrike { target, .. } => Some(target),
        _ => None,
    }
}

// A changed combat roll may affect the two participants. Compare the rest
// of the observed board, even when the first mismatch hid a second one.
fn unchanged_support(before: &View, after: &View, action: &Action, target: u32) -> bool {
    // The pin's conditional volleys consist of unit attacks. A lost
    // attack token alone cannot establish that the defender took a hit.
    let (unit, pos) = match *action {
        Action::Attack { unit, target } | Action::Ranged { unit, target } => (unit, target),
        _ => return false,
    };
    if !before.sees(pos) || !after.sees(pos) || before.game().map.tiles != after.game().map.tiles {
        return false;
    }
    let Some(roll) = survivor_roll(before, after, action, unit, target) else {
        return false;
    };
    // Verify both participants, combat credit, weariness, and unrelated
    // support on a disposable board. Never copy the actual wounds into it.
    let mut support = before.game().clone();
    support.rng = roll;
    let ids = Bindings::new(before);
    support.apply(before.seat, action).is_ok()
        && same_boundary(&support, after)
        && ids.check(&support, after).is_ok()
        && matches!(ids.same_owned_economy(&support, after), Ok(true))
}

// The pin resets every View's RNG from public turn and seat. Look for a
// witness to both HP losses in that disposable stream only. Bound the
// scalar rolls and replay at most one order, with no AI plan. A valid but
// unwitnessed roll must still invalidate the suffix.
fn survivor_roll(
    before: &View,
    after: &View,
    action: &Action,
    unit: u32,
    target: u32,
) -> Option<civvis::rng::Rng> {
    use civvis::game::damage;

    let g = before.game();
    let (attack, defense) = match *action {
        Action::Attack { .. } => g.melee_exchange_strengths(unit, target),
        Action::Ranged { target: pos, .. } => g.ranged_strike_strengths(unit, target, pos),
        _ => return None,
    }?;
    let dealt = g.units.get(&target)?.hp - after.game().units.get(&target)?.hp;
    let taken = g.units.get(&unit)?.hp - after.game().units.get(&unit)?.hp;
    if dealt <= 0 || taken < 0 {
        return None;
    }
    let mut stream = g.rng.clone();
    for _ in 0..1_024 {
        let mut roll = stream.clone();
        let hit = damage(attack, defense, &mut roll);
        let counter = if matches!(action, Action::Attack { .. }) {
            damage(defense, attack, &mut roll)
        } else {
            0
        };
        if (hit, counter) == (dealt, taken) {
            return Some(stream);
        }
        stream.next_u64();
    }
    None
}

fn same_target(initial: &View, now: &View, id: u32) -> bool {
    let (Some(a), Some(b)) = (initial.game().units.get(&id), now.game().units.get(&id)) else {
        return false;
    };
    (a.owner, a.kind, a.pos) == (b.owner, b.kind, b.pos)
        && b.hp > 0
        && b.owner != now.seat
        && now.game().is_at_war(now.seat, b.owner)
}

const SEEDS: [u64; 2] = [100_123, 100_139];
const HORIZON: u32 = 3;

fn settings() -> impl Iterator<Item = Settings> {
    std::iter::once(Settings::legacy())
        .chain((0..=2).map(Settings::corrected))
        .chain([Settings::corrected(2).fresh()])
        .chain((0..=2).map(Settings::observed))
        .chain([Settings::observed(2).fresh()])
}

fn design(s: Settings) -> Design {
    let mode = format!("{:?}", s.mode);
    let profile = domination_profile(Default::default(), Default::default());
    let config = EnvConfig {
        seats: vec![SeatKind::Learner, SeatKind::Basic, SeatKind::Basic],
        max_turns: HORIZON,
        opponents_fog_honest: true,
        ..EnvConfig::micro_duel()
    };
    Design {
        study: Study::Engineering,
        config,
        modes: vec![true],
        arms: ["N".into(), mode.clone()],
        variant: format!(
            "M-{mode}-{}-{}",
            s.extra,
            if s.fresh_per_turn {
                "fresh"
            } else if s.mode == Mode::L {
                "legacy"
            } else {
                "checkpoint"
            }
        ),
        executor: mode.clone(),
        profile: "domination".into(),
        contract: manifest::CONTRACT.into(),
        encoder: "DominationEncoder".into(),
        vocabulary: profile.encoder.cand_vocab().to_vec(),
        settings: BTreeMap::from([
            ("executor_diagnostics".into(), json!(3)),
            ("teacher".into(), json!(s)),
            ("starts".into(), json!(["N", mode])),
            (
                "limits_r_v".into(),
                json!({"requests":MAX_REQUESTS,"moves":MAX_MOVES,
                "unchanged":MAX_UNCHANGED,"captures":MAX_CAPTURES,"watchdog_seconds":60}),
            ),
            ("growth".into(), json!("owned population")),
            (
                "spend".into(),
                json!("purchase debits in thousandths of gold plus faith"),
            ),
            (
                "cpu_ns".into(),
                json!("unmeasured per arm, measure worker CPU externally"),
            ),
        ]),
    }
}

fn plans(input: &Inputs) -> Result<Vec<Plan>> {
    input.split.validate()?;
    if input.command != "executor"
        || !SEEDS
            .iter()
            .all(|id| input.split.roles.engineering.binary_search(id).is_ok())
    {
        return Err("executor requires both allocated engineering fixtures".into());
    }
    Ok(settings()
        .map(|s| Plan {
            seeds: SEEDS.to_vec(),
            design: design(s),
            inputs_sha256: BTreeMap::new(),
            run,
        })
        .collect())
}

// Only dedicated v2lab workers may be killed on a blocked simulator call.
// Direct library calls report a cooperative deadline error at every boundary.
fn worker_watchdog(limit: Duration) -> Result<Option<std::sync::mpsc::Sender<()>>> {
    if !std::env::args_os().any(|arg| arg == "--worker") {
        return Ok(None);
    }
    let (cancel, rx) = std::sync::mpsc::channel();
    std::thread::Builder::new()
        .name("teacher-watchdog".into())
        .spawn(move || {
            if matches!(
                rx.recv_timeout(limit),
                Err(std::sync::mpsc::RecvTimeoutError::Timeout)
            ) {
                eprintln!("v2lab: teacher turn watchdog expired, invalidating worker");
                std::process::exit(2);
            }
        })?;
    Ok(Some(cancel))
}

/// Resolve the same scalar executor in engineering fixtures and registered
/// F/M comparisons. Pure configuration only. No game or allocation authority.
pub fn menu_configuration(key: &CaseKey, d: &Design) -> Result<(EnvConfig, Profile, Settings)> {
    match key.study {
        Study::Engineering => {
            let cfg = key.config(d)?;
            let settings: Settings = serde_json::from_value(
                d.settings.get("teacher").ok_or("missing teacher")?.clone(),
            )?;
            if !SEEDS.contains(&key.seed)
                || !key.fog_honest
                || !self::settings().any(|s| s == settings)
                || digest(d)? != digest(&design(settings))?
            {
                return Err("invalid executor fixture".into());
            }
            Ok((
                cfg,
                domination_profile(Default::default(), Default::default()),
                settings,
            ))
        }
        Study::Screen1 if matches!(d.profile.as_str(), "F" | "M") => {
            let (_, cfg) = native::screen_configs(key, d)?;
            let control: super::interventions::menu::MenuControl =
                serde_json::from_value(d.settings["treatment"].clone())?;
            if cfg != control.config(key)? {
                return Err("comparison configuration drift".into());
            }
            Ok((cfg, control.profile(), control.settings()))
        }
        _ => Err("not an executor menu".into()),
    }
}

fn run(key: &CaseKey, d: &Design, sink: &mut dyn TraceSink) -> Result<Outcome> {
    if key.study != Study::Engineering {
        return Err("executor is engineering only".into());
    }
    pair_menu(key, d, sink, menu_configuration(key, d)?)
}

/// Replay the pinned comparison menus through the same scalar driver on
/// a public three-turn fixture. Never dispatch a Screen1 case here. The
/// treatment is a template only and the evidence keeps the engineering key.
pub fn menu_fixture(key: &CaseKey, d: &Design, sink: &mut dyn TraceSink) -> Result<Outcome> {
    if !matches!(d.profile.as_str(), "F" | "M") {
        return Err("outside the menu comparison fixture".into());
    }
    super::interventions::paired::engineering_fixture(key, d, sink)
}

/// Emit the same native boundaries for comparisons with replay and with menus.
/// A rehearsed design uses its own audit format and the episode's real key.
pub(super) fn emit_native(
    template: Study,
    n: &native::Episode,
    sink: &mut dyn TraceSink,
) -> Result<()> {
    let key = &n.key;
    if key.study == Study::Screen1 && template != Study::Screen1 {
        return Err("missing native comparison template".into());
    }
    for (sequence, t) in n.turns.iter().enumerate() {
        let mut event = boundary(
            key,
            "N",
            sequence as u64,
            t.turn,
            digests(&t.before),
            digests(&t.after),
        );
        event.seat = t.seat;
        event.source = Source::AiLog;
        event.status = "ai_batch".into();
        if template == Study::Screen1 {
            append_seat_clock(&mut event, t.seat_clock.as_ref())?;
        }
        sink.event(&event)?;
    }
    // The turn-limit finalizer can change the game without another log entry.
    let last = n.turns.last().ok_or("missing final native batch")?;
    let mut end = boundary(
        key,
        "N",
        n.turns.len() as u64,
        n.summary.turn,
        digests(&last.after),
        digests(&n.terminal),
    );
    end.status = "terminal".into();
    end.end_cause = Some(n.detail.end_cause.clone());
    sink.event(&end)?;
    Ok(())
}

fn pair_menu(
    key: &CaseKey,
    d: &Design,
    sink: &mut dyn TraceSink,
    config: (EnvConfig, Profile, Settings),
) -> Result<Outcome> {
    let n = native::native(key)?;
    emit_native(d.study, &n, sink)?;
    let initial = &n.turns.first().ok_or("missing native start")?.before;
    let (ttm, ttm_detail, coverage) = play_menu(key, d, sink, config, initial, |_| Ok(()))?;
    Ok(Outcome {
        native: n.summary,
        native_detail: n.detail,
        ttm,
        ttm_detail,
        coverage,
    })
}

pub(super) fn menu_member(
    start: super::interventions::paired::MenuStart<'_>,
    initial: &native::Fingerprint,
    sink: &mut dyn TraceSink,
) -> Result<(Summary, Arm, Coverage)> {
    let (key, d, cfg, control) = start.into_parts();
    play_menu(
        key,
        d,
        sink,
        (cfg, control.profile(), control.settings()),
        initial,
        |sink| sink.screen_start(key, &d.executor),
    )
}

fn play_menu(
    key: &CaseKey,
    d: &Design,
    sink: &mut dyn TraceSink,
    (cfg, profile, settings): (EnvConfig, Profile, Settings),
    initial: &native::Fingerprint,
    before_reset: impl FnOnce(&mut dyn TraceSink) -> Result<()>,
) -> Result<(Summary, Arm, Coverage)> {
    let mut env = Env::try_new(cfg.clone(), profile)?;
    let mut teacher = Teacher::new(key.seat, key.fog_honest, settings)?;
    env.set_trace(true);
    let start = Instant::now();
    before_reset(sink)?;
    native::start(key, &d.executor);
    let mut status = env.try_reset(key.seed)?;
    let reset = env.drain_trace();
    let origin = reset_origin(&reset)?;
    check_initial_position(initial, origin, key.seat)?;
    let mut audit = Audit::new(key, d, sink, origin, &cfg);
    audit.founding = horizon::Founding::requested(key, d);
    audit.observe(None, &reset)?;
    drop(reset);
    while status.seat == Some(key.seat) && !status.terminated && !status.truncated {
        let report = teacher.play_turn(&mut env, &mut status, |choice, events| {
            audit.observe(Some(choice), events)
        })?;
        audit.report(&report, env.game())?;
    }
    if !status.terminated || status.truncated || status.seat.is_some() {
        return Err("invalid executor terminal boundary".into());
    }
    let (ttm, ttm_detail) = audit.finish(env.game(), &status, start)?;
    Ok((ttm, ttm_detail, teacher.coverage))
}

fn reset_origin(reset: &[trace::Event]) -> Result<&Game> {
    Ok(match reset.first().ok_or("missing reset trace")? {
        trace::Event::AiTurn { before, .. } => before,
        trace::Event::Attempt(a) => &a.before,
        trace::Event::Advance { game, .. } => game,
    })
}

/// (map, seat, original extra plans, turn, global zero-based decision).
pub type RefreshSplit = (u64, usize, u8, u32, u64);

/// Public M/V checkpoint witnesses in reservation order.
pub const REFRESH_SPLITS: [RefreshSplit; 5] = [
    (100_123, 0, 0, 2, 6),
    (100_123, 1, 0, 3, 8),
    (100_123, 1, 1, 1, 5),
    (100_139, 0, 0, 2, 6),
    (100_139, 1, 0, 1, 4),
];

struct RefreshProbe {
    turn: u32,
    decision: u64,
    treatment: bool,
    guard: Option<serde_json::Value>,
    refreshed: Option<serde_json::Value>,
}

fn refresh_requests(frame: &Frame) -> Vec<serde_json::Value> {
    frame
        .requests
        .iter()
        .map(|r| json!({"action": r.action, "target": r.target}))
        .collect()
}

// Independently identify the newly founded capital on the real trace.
// The planner never receives this board, its log, or the diagnostic hashes.
fn refresh_effect(a: &trace::Attempt) -> serde_json::Value {
    let cities = a.before.player_city_ids(a.seat);
    // Keep an unexpected position in the output for the prefix check.
    let city = match cities.as_slice() {
        &[id] => Some(id),
        _ => None,
    };
    let state = |g: &Game| {
        let c = city.and_then(|id| g.cities.get(&id));
        json!({
            "turn": g.turn, "current": g.current,
            "owner": c.map(|c| c.owner), "queue": c.map(|c| &c.queue),
        })
    };
    let log: Vec<_> = a.after.log.since(a.before.log.len()).collect();
    json!({
        "city": city, "owned": cities, "before": state(&a.before), "after": state(&a.after), "log": log,
    })
}

/// One scalar V start for the reserved production-refresh test. No native
/// start, registry entry, caller-supplied policy, or general budget override.
pub fn refresh_fixture(
    split: RefreshSplit,
    treatment: bool,
    sink: &mut dyn TraceSink,
) -> Result<serde_json::Value> {
    use std::io::{self, Write};

    if !REFRESH_SPLITS.contains(&split) {
        return Err("outside the five engineering refresh splits".into());
    }
    let (seed, seat, budget, turn, decision) = split;
    let key = CaseKey {
        study: Study::Engineering,
        seed,
        seat,
        fog_honest: true,
        replicate: 0,
        opponent_seed_salt: 0,
        opp: SeatKind::Basic,
        free_cities: SeatKind::Basic,
        max_turns: HORIZON,
    };
    let d = design(Settings::observed(budget));
    let (cfg, profile, settings) = menu_configuration(&key, &d)?;
    let mut env = Env::try_new(cfg.clone(), profile)?;
    let mut teacher = Teacher::new(seat, key.fog_honest, settings)?;
    let mut probe = RefreshProbe {
        turn,
        decision,
        treatment,
        guard: None,
        refreshed: None,
    };
    env.set_trace(true);
    let start = Instant::now();
    let arm = if treatment { "refresh" } else { "original" };
    {
        let mut out = io::stderr().lock();
        writeln!(
            out,
            "av2_refresh start {seed} {arm} seat={seat} budget={budget} turn={turn} decision={decision}"
        )?;
        out.flush()?;
    }
    let mut status = env.try_reset(seed)?;
    let reset = env.drain_trace();
    let origin = reset_origin(&reset)?;
    let initial = fingerprint(origin, seat);
    let mut audit = Audit::new(&key, &d, sink, origin, &cfg);
    audit.observe(None, &reset)?;
    drop(reset);
    let mut effect = None;
    while status.seat == Some(seat) && !status.terminated && !status.truncated {
        let report = teacher.play_turn_inner(
            &mut env,
            &mut status,
            Some(&mut probe),
            |choice, events| {
                if let Some(trace::Event::Attempt(a)) = events.first() {
                    if u64::from(a.decision) == decision {
                        effect = Some(refresh_effect(a));
                    }
                }
                audit.observe(Some(choice), events)
            },
        )?;
        audit.report(&report, env.game())?;
    }
    if !status.terminated || status.truncated || status.seat.is_some() {
        return Err("invalid refresh terminal boundary".into());
    }
    let (ttm, detail) = audit.finish(env.game(), &status, start)?;
    Ok(json!({
        "key": key, "variant": d.variant, "arm": arm, "settings": settings,
        "initial": initial, "guard": probe.guard, "refreshed": probe.refreshed,
        "effect": effect, "coverage": teacher.coverage,
        "final": fingerprint(env.game(), seat), "ttm": ttm, "end_cause": detail.end_cause,
    }))
}

// Engineering diagnostics. This side of the boundary can read the trace,
// but nothing it computes is passed to a planner.
fn cause_label(cause: EndCause) -> Result<&'static str> {
    match cause {
        EndCause::Finished => Ok("finished"),
        EndCause::TurnCap => Ok("turn_cap"),
        _ => Err("unexpected engineering end".into()),
    }
}

pub(super) fn digests(f: &native::Fingerprint) -> Digests {
    Digests {
        game: format!("fnv1a64:{:016x}", f.game),
        log: format!("fnv1a64:{:016x}", f.log),
        visible: f.visible.clone(),
    }
}

fn fingerprint(g: &Game, seat: usize) -> Digests {
    Digests {
        game: format!("fnv1a64:{:016x}", hash::gameplay_hash(g)),
        log: format!("fnv1a64:{:016x}", hash::log_hash(g)),
        visible: digest(&g.player_decision_view(seat)).expect("serializable player view"),
    }
}

pub(super) fn boundary(
    key: &CaseKey,
    arm: &str,
    sequence: u64,
    turn: u32,
    before: Digests,
    after: Digests,
) -> Event {
    Event {
        schema: EVENT.into(),
        key: key.clone(),
        arm: arm.into(),
        sequence,
        turn,
        seat: key.seat,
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
        before,
        after,
        units: vec![],
        queues: vec![],
        resources: vec![],
        captures: vec![],
        status: "boundary".into(),
        end_cause: None,
    }
}

/// Called last on playing events only. Even a refused attempt has two endpoints.
pub(super) fn append_seat_clock(
    event: &mut Event,
    clock: Option<&[native::SeatClock; 2]>,
) -> Result<()> {
    if !native::SeatClock::supported(&event.key)
        || event
            .resources
            .iter()
            .any(|change| change.field == "seat_clock")
    {
        return Err("unsupported or repeated comparison clock".into());
    }
    let [before, after] = clock.ok_or("missing comparison seat clock")?;
    event.resources.push(Change {
        field: "seat_clock".into(),
        before: json!(before),
        after: json!(after),
    });
    Ok(())
}

fn changes(event: &mut Event, a: &Game, b: &Game) {
    let delta = |field: String, before: serde_json::Value, after: serde_json::Value| Change {
        field,
        before,
        after,
    };
    for id in a
        .units
        .keys()
        .chain(b.units.keys().filter(|id| !a.units.contains_key(id)))
    {
        let u = a.units.get(id);
        let v = b.units.get(id);
        if u != v {
            event.units.push(delta(id.to_string(), json!(u), json!(v)));
        }
    }
    for id in a
        .cities
        .keys()
        .chain(b.cities.keys().filter(|id| !a.cities.contains_key(id)))
    {
        let city = |g: &Game| g.cities.get(id).map(|c| (c.owner, c.captured_from));
        let queue = |g: &Game| g.cities.get(id).map(|c| c.queue.clone());
        if city(a) != city(b) {
            event
                .captures
                .push(delta(id.to_string(), json!(city(a)), json!(city(b))));
        }
        if queue(a) != queue(b) {
            event
                .queues
                .push(delta(id.to_string(), json!(queue(a)), json!(queue(b))));
        }
    }
    for seat in 0..2 {
        let money = |g: &Game| (g.players[seat].gold, g.players[seat].faith);
        if money(a) != money(b) {
            event.resources.push(delta(
                format!("gold_faith_{seat}"),
                json!(money(a)),
                json!(money(b)),
            ));
        }
    }
}

/// Diagnostic only. Check the actual M encoder on the recorded public
/// prefix. The shared global and spatial tensors are identical across all
/// rows of this decision. Do not let an alias influence a teacher choice.
/// Offline M diagnostics only. There is no batch row to pad here. In the
/// unsliced control k_max can be a sentinel, never an allocation length.
pub fn menu_aliases(cfg: &EnvConfig, offer: &trace::Offer) -> Result<Vec<bool>> {
    let game = offer.view.as_deref().ok_or("missing M player view")?;
    let ctx = DecisionCtx {
        game,
        view: Some(game),
        turn: &offer.turn,
        seat: offer.turn.seat,
        cfg,
    };
    let menu = &offer.menu[..offer.menu.len().min(cfg.k_max)];
    let spec = DominationEncoder.spec(cfg);
    let mut ids = vec![0; menu.len()];
    let mut tiles = vec![0; 4 * menu.len()];
    let mut features = vec![0.; spec.feat_dim * menu.len()];
    DominationEncoder.encode(
        &ctx,
        menu,
        ObsRowMut {
            spatial: &mut vec![0.; spec.height * spec.width * spec.planes],
            global: &mut vec![0.; spec.global],
            cand_id: &mut ids,
            cand_tiles: &mut tiles,
            cand_feats: &mut features,
        },
    );
    let mut seen = BTreeMap::new();
    let mut aliases = vec![false; menu.len()];
    for (i, a) in menu.iter().enumerate() {
        let values: Vec<_> = features[i * spec.feat_dim..(i + 1) * spec.feat_dim]
            .iter()
            .map(|x| x.to_bits())
            .collect();
        let label = (kind_index(a), ids[i], &tiles[4 * i..4 * i + 4], values);
        if let Some(previous) = seen.insert(label, i) {
            aliases[previous] = true;
            aliases[i] = true;
        }
    }
    Ok(aliases)
}

/// Check the actual reset trace before autopilot, an AI batch, or the first
/// learner order. Only diagnostic code can see the reference fingerprint.
pub fn check_initial_position(
    expected: &native::Fingerprint,
    game: &Game,
    seat: usize,
) -> Result<()> {
    if &native::Fingerprint::of(game, seat) != expected {
        return Err("executor and native control started from different positions".into());
    }
    Ok(())
}

/// F intentionally has no learner encoder. Never count such an index as
/// an unambiguous label, or pass a full action to the legacy feature writer.
pub fn offered_labels(
    profile: &str,
    encoder: &str,
    cfg: &EnvConfig,
    offer: &trace::Offer,
) -> Result<Option<Vec<bool>>> {
    if offer.view.is_none() || offer.menu.is_empty() || cfg.k_max == 0 {
        return Err("missing executor view or candidates".into());
    }
    match (profile, encoder) {
        ("domination" | "M", "DominationEncoder") => menu_aliases(cfg, offer).map(Some),
        ("F", "none") => Ok(None),
        _ => Err("unsupported executor profile and encoder".into()),
    }
}

// Singleton automation changes who submits the forced end. A mandatory
// capture choice can consume another learner order before that end.
fn capped_end(source: trace::Source, action: &Action, offset: Option<u32>, limit: u32) -> bool {
    matches!(
        source,
        trace::Source::AutoSingle
            | trace::Source::Learner {
                index: 0,
                menu_len: 1
            }
    ) && *action == Action::EndTurn
        && offset.is_some_and(|orders| orders >= limit)
}

#[cfg(test)]
#[test]
fn order_cap_counts_the_same_for_explicit_and_automatic_singletons() {
    use trace::Source::{AutoSingle, Automatic, DeadSeat, Learner};
    let singleton = Learner {
        index: 0,
        menu_len: 1,
    };
    for source in [AutoSingle, singleton] {
        assert!(capped_end(source, &Action::EndTurn, Some(64), 64));
        assert!(capped_end(source, &Action::EndTurn, Some(65), 64));
        assert!(!capped_end(
            source,
            &Action::KeepCity { city: 1 },
            Some(64),
            64
        ));
        assert!(!capped_end(source, &Action::EndTurn, Some(63), 64));
        assert!(!capped_end(source, &Action::EndTurn, Some(64), 128));
    }
    for source in [
        Automatic,
        DeadSeat,
        Learner {
            index: 0,
            menu_len: 2,
        },
    ] {
        assert!(!capped_end(source, &Action::EndTurn, Some(64), 64));
    }
}

struct Audit<'a> {
    founding: Option<horizon::Founding>,
    cfg: &'a EnvConfig,
    design: &'a Design,
    aliases: Option<Vec<bool>>,
    // Kept only on this engineering trace. Never reconstruct the menu from
    // the post-step board or from the planner's requested orders.
    offered: Vec<Action>,
    key: &'a CaseKey,
    arm: &'a str,
    sink: &'a mut dyn TraceSink,
    judge: DominationState,
    cause: Option<EndCause>,
    seq: u64,
    decisions: u64,
    counters: BTreeMap<String, u64>,
    histogram: BTreeMap<u32, u64>,
    economy: native::Economy,
    caps: u64,
    overflows: u64,
    replans: u64,
}

impl<'a> Audit<'a> {
    fn new(
        key: &'a CaseKey,
        design: &'a Design,
        sink: &'a mut dyn TraceSink,
        g: &Game,
        cfg: &'a EnvConfig,
    ) -> Self {
        let mut judge = DominationJudge::default().start_episode(g);
        judge.observe(g, &g.log.iter().cloned().collect::<Vec<_>>());
        Self {
            key,
            founding: None,
            arm: &design.executor,
            design,
            sink,
            cfg,
            aliases: None,
            offered: vec![],
            judge,
            cause: None,
            seq: 0,
            decisions: 0,
            counters: BTreeMap::new(),
            histogram: BTreeMap::new(),
            economy: native::Economy::default(),
            caps: 0,
            overflows: 0,
            replans: 0,
        }
    }

    fn emit(&mut self, event: Event) -> Result<()> {
        self.sink.event(&event)?;
        self.seq += 1;
        Ok(())
    }

    fn observe(&mut self, choice: Option<&Selection>, events: &[trace::Event]) -> Result<()> {
        let mut events = events.iter().peekable();
        while let Some(event) = events.next() {
            let (a, b, decision, attempt) = match event {
                trace::Event::Advance {
                    cause,
                    game,
                    decision,
                    offer,
                } => {
                    self.cause = *cause;
                    if let Some(offer) = offer {
                        if !self.offered.is_empty() || u64::from(*decision) != self.decisions {
                            return Err("unconsumed or misordered executor offer".into());
                        }
                        self.aliases = offered_labels(
                            &self.design.profile,
                            &self.design.encoder,
                            self.cfg,
                            offer,
                        )?;
                        self.offered = offer.menu[..self.cfg.k_max.min(offer.menu.len())].to_vec();
                        if let Some(labels) = &self.aliases {
                            *self.counters.entry("ambiguous_menus".into()).or_default() +=
                                u64::from(labels.contains(&true));
                        }
                    }
                    if let Some(cause) = cause {
                        let mut end = boundary(
                            self.key,
                            self.arm,
                            self.seq,
                            game.turn,
                            fingerprint(game, self.key.seat),
                            fingerprint(game, self.key.seat),
                        );
                        end.decision = u64::from(*decision);
                        end.status = "terminal".into();
                        end.end_cause = Some(cause_label(*cause)?.into());
                        self.emit(end)?;
                    }
                    continue;
                }
                trace::Event::AiTurn {
                    before,
                    after,
                    decision,
                } => {
                    // Observe the AI and its fallback together, as Env does.
                    let end = match events.peek() {
                        Some(trace::Event::Attempt(t)) if t.source == trace::Source::AiFallback => {
                            let end = &t.after;
                            events.next();
                            end
                        }
                        _ => after,
                    };
                    (before, end, *decision, None)
                }
                trace::Event::Attempt(t) => (&t.before, &t.after, t.decision, Some(t)),
            };
            let batch: Vec<_> = b.log.since(a.log.len()).cloned().collect();
            self.judge.observe(b, &batch);
            self.economy.observe(a, b, self.key.seat, &batch)?;
            let mut record = boundary(
                self.key,
                self.arm,
                self.seq,
                a.turn,
                fingerprint(a, self.key.seat),
                fingerprint(b, self.key.seat),
            );
            record.seat = a.current;
            record.decision = u64::from(decision);
            changes(&mut record, a, b);
            if let Some(t) = attempt {
                record.action = Some(t.action.clone());
                record.order_offset = t.order_offset.unwrap_or_default();
                record.refused = Some(t.error.is_some());
                record.error = t.error.clone();
                record.status = if t.error.is_some() {
                    "refused"
                } else {
                    "applied"
                }
                .into();
                self.caps += u64::from(capped_end(
                    t.source,
                    &t.action,
                    t.order_offset,
                    self.cfg.order_cap,
                ));
                if let trace::Source::Learner { index, menu_len } = t.source {
                    let s = choice.ok_or("missing choice diagnostics")?;
                    if u64::from(decision) != self.decisions
                        || self.offered.len() != s.prefix_len
                        || self.offered.len() != menu_len.min(self.cfg.k_max)
                        || self.offered.get(index) != Some(&t.action)
                        || index != s.index
                    {
                        return Err("diagnostic prefix differs from exposed offer".into());
                    }
                    record.resources.push(Change {
                        field: "offered_prefix".into(),
                        before: serde_json::to_value(std::mem::take(&mut self.offered))?,
                        after: serde_json::Value::Null,
                    });
                    if let Some(labels) = self.aliases.take() {
                        let ambiguous = *labels.get(index).ok_or("missing selected label")?;
                        *self.counters.entry("labels_checked".into()).or_default() += 1;
                        *self.counters.entry("ambiguous_labels".into()).or_default() +=
                            u64::from(ambiguous);
                        if ambiguous {
                            record.resources.push(Change {
                                field: "ambiguous_label".into(),
                                before: json!(null),
                                after: json!(true),
                            });
                        }
                    } else {
                        *self.counters.entry("unencoded_choices".into()).or_default() += 1;
                    }
                    record.source = if s.synthetic {
                        Source::Fallback
                    } else {
                        Source::LearnerAttempt
                    };
                    record.plan = Some(s.plan);
                    record.frame = Some(s.plan - 1);
                    record.parent = Some(s.offset as u64);
                    record.prefix_len = s.prefix_len;
                    record.index = Some(index);
                    record.full_rank = Some(index);
                    if s.expansion {
                        record.status = format!("expansion_{}", record.status);
                    }
                    *self.histogram.entry(s.prefix_len as u32).or_default() += 1;
                    self.overflows += u64::from(menu_len > s.prefix_len);
                    self.decisions += 1;
                } else {
                    record.source = Source::Automatic;
                }
            } else {
                record.source = Source::AiLog;
                record.status = "ai_batch".into();
            }
            if self.design.study == Study::Screen1 {
                let clock = native::SeatClock::capture(self.key, a, b);
                append_seat_clock(&mut record, clock.as_ref())?;
            }
            if let Some(founder) = &mut self.founding {
                founder.observe(&record, a, b)?;
            }
            self.emit(record)?;
        }
        Ok(())
    }

    fn report(&mut self, r: &Report, g: &Game) -> Result<()> {
        if let Some(founder) = &mut self.founding {
            founder.report(r);
        }
        self.replans += r.plans - 1;
        *self
            .counters
            .entry(format!("turns_with_{}_plans", r.plans))
            .or_default() += 1;
        let data = serde_json::to_value(r)?;
        for (name, value) in data.as_object().ok_or("missing report fields")? {
            if name != "turn" {
                if let Some(n) = value.as_u64() {
                    *self.counters.entry(name.clone()).or_default() += n;
                }
            }
        }
        let stamp = fingerprint(g, self.key.seat);
        let mut event = boundary(
            self.key,
            self.arm,
            self.seq,
            r.turn,
            Digests {
                game: stamp.game.clone(),
                log: stamp.log.clone(),
                visible: stamp.visible.clone(),
            },
            stamp,
        );
        event.status = "teacher_turn".into();
        event.plan = Some(r.plans);
        event.decision = self.decisions;
        event.resources.push(Change {
            field: "executor".into(),
            before: json!(null),
            after: data,
        });
        self.emit(event)
    }

    fn finish(mut self, g: &Game, status: &Status, start: Instant) -> Result<(Summary, Arm)> {
        if !self.offered.is_empty() {
            return Err("executor terminated with an unconsumed offer".into());
        }
        let cause = self.cause.ok_or("missing terminal trace")?;
        self.judge.end(g, cause).ok_or("missing verdict")?;
        let facts = self
            .judge
            .terminal_facts()
            .ok_or("missing capital evidence")?;
        let seat = self.key.seat;
        let summary = native::summary(g, seat, facts);
        if summary.verdict
            != u32::try_from(status.outcomes.as_ref().ok_or("missing Env verdict")?[seat].code)?
        {
            return Err("terminal trace differs from Env".into());
        }
        let (end, snapshots) = self.economy.finish(g, seat);
        let end_cause = cause_label(cause)?;
        let arm = Arm {
            id: self.arm.into(),
            end_cause: end_cause.into(),
            victory_type: g.victory_type.clone().ok_or("missing victory type")?,
            military_provenance: native::provenance(facts),
            alive: end.alive,
            turns: g.turn.min(self.key.max_turns),
            growth: end.growth,
            spend: end.spend,
            branching: self.histogram.into_iter().collect(),
            overflows: self.overflows,
            caps: self.caps,
            replans: self.replans,
            cpu_ns: 0,
            wall_ns: nanos(start),
            counters: self.counters,
            snapshots,
        };
        if let Some(founder) = self.founding {
            founder.write(self.key)?;
        }
        Ok((summary, arm))
    }
}
