//! Privileged, lab-only controls. Nothing here implements a learner profile.
//! Each arm constructs one new game. All intermediate boards are clones.
use std::collections::BTreeMap;
use std::time::Instant;

use civvis::action_space::kind_name;
use civvis::ai::{AdvancedAi, Ai, BasicAi, RandomAi};
use civvis::game::{Action, Game};
use civvis_domination::encoder::production_label;
use civvis_domination::menu::domination_profile;
use civvis_domination::verdict::{classify, DominationJudge, DominationState, EpisodeFacts};
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::env::Env;
use civvis_env::hash;
use civvis_env::plugin::{EndCause, JudgeState};
use civvis_env::seed::splitmix64;
use civvis_env::trace::{Event, Source};
use serde_json::json;

use super::protocol::{digest, Arm, CaseKey, Coverage, Design, Snapshot, Study, Summary, HORIZONS};
use super::Result;

type Controller = Box<dyn Ai + Send>;

/// The dispatcher authorizes every CaseKey against its campaign split.
/// Standalone calls have the same fixed C panel and just two CI fixtures.
pub(super) fn config(case: &CaseKey) -> Result<EnvConfig> {
    case.validate()?;
    match case.study {
        Study::C => (),
        Study::Engineering if matches!(case.seed, 100_123 | 100_139) => (),
        _ => return Err("unallocated control case".into()),
    }
    if std::env::vars_os().any(|(name, _)| name.as_encoded_bytes().starts_with(b"CIVVIS_")) {
        return Err("unset CIVVIS_ overrides before native controls".into());
    }
    Ok(teacher_config(case))
}

// Only called after validating seat, opponent, horizon, fog and C5 salt.
// Build N from the original world. Never inherit an experimental K or cap.
fn teacher_config(case: &CaseKey) -> EnvConfig {
    let mut cfg = EnvConfig {
        seats: vec![SeatKind::Advanced, case.opp, case.free_cities],
        max_turns: case.max_turns,
        opponent_seed_salt: case.opponent_seed_salt,
        opponents_fog_honest: case.fog_honest,
        ..EnvConfig::micro_duel()
    };
    cfg.seats.swap(0, case.seat);
    cfg
}

/// Resolve (N, treatment) for an exact screen1 comparison without authorizing
/// any map. The standalone control constructors remain restricted to C and CI.
pub fn screen_configs(case: &CaseKey, design: &Design) -> Result<(EnvConfig, EnvConfig)> {
    if case.study != Study::Screen1 || !case.fog_honest {
        return Err("comparison requires a fog-honest screen1 case".into());
    }
    super::contrasts::validate_treatment(design)?;
    let treatment = case.config(design)?;
    let native = teacher_config(case);
    let mut expected = native.clone();
    if design.profile != "U" {
        expected.seats[case.seat] = SeatKind::Learner;
        expected.k_max = treatment.k_max;
        expected.order_cap = treatment.order_cap;
    }
    if treatment != expected {
        return Err("comparison changed the native matchup or world".into());
    }
    Ok((native, treatment))
}

// Keep the guard at both construction sites, even for sibling lab callers.
fn validate_config(case: &CaseKey, cfg: &EnvConfig) -> Result<()> {
    let mut expected = config(case)?;
    if case.study == Study::Engineering {
        // CI sets these to one to detect accidental use of the learner menu.
        expected.k_max = cfg.k_max;
        expected.order_cap = cfg.order_cap;
    }
    if cfg != &expected {
        return Err("invalid control settings or learner seat".into());
    }
    Ok(())
}

// stderr is separate from the dispatcher's outcome stream. Mark the actual
// construction sites, not case entry (a failed arm need not reach replay).
pub(super) fn start(case: &CaseKey, arm: &str) {
    eprintln!(
        "av2_controls start {} {arm} seat={} fog={}",
        case.seed, case.seat, case.fog_honest
    );
}

pub(super) fn controllers(case: &CaseKey, cfg: &EnvConfig) -> Result<Vec<Controller>> {
    cfg.seats
        .iter()
        .enumerate()
        .map(|(seat, kind)| {
            let mut ai: Controller = match kind {
                SeatKind::Advanced => Box::new(AdvancedAi::new()),
                SeatKind::Basic => Box::new(BasicAi::new()),
                SeatKind::Random => Box::new(RandomAi::new(splitmix64(
                    case.seed ^ cfg.opponent_seed_salt ^ seat as u64,
                ))),
                SeatKind::Learner => return Err("learner in native control".into()),
            };
            ai.set_fog_honest(cfg.opponents_fog_honest);
            // Basic and Random intentionally ignore set_fog_honest.
            if ai.uses_player_observation() != (seat == case.seat && case.fog_honest) {
                return Err(format!("controller fog mismatch at {case:?}, seat {seat}").into());
            }
            Ok(ai)
        })
        .collect()
}

/// C14 omits notes and fog memory. Hash these separately, and compare
/// the teacher's player view even when the controller is omniscient.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Fingerprint {
    pub game: u64,
    pub log: u64,
    pub log_len: usize,
    /// Digest of the serialized diagnostic view. This includes the allocator
    /// and may include AI notes. Compare learner tensors separately.
    pub visible: String,
    pub view_without_notes: String,
    pub notes: String,
    pub fog_memory: String,
}

impl Fingerprint {
    pub fn of(game: &Game, teacher: usize) -> Self {
        Self::read(game, teacher, hash::log_hash(game))
    }

    fn read(game: &Game, teacher: usize, log: u64) -> Self {
        Self::with_view(game, log, game.player_decision_view(teacher))
    }

    /// The reference probe already operates on a disposable player view.
    /// Projecting it again would lose public facts about redacted rivals.
    pub(super) fn of_projected(view: &Game) -> Self {
        Self::with_view(view, hash::log_hash(view), view.clone())
    }

    fn with_view(game: &Game, log: u64, mut view: Game) -> Self {
        let notes: Vec<_> = game.players.iter().map(|p| p.counters.notes()).collect();
        let fog: Vec<_> = game
            .players
            .iter()
            .map(|p| {
                (
                    &p.remembered_cities,
                    &p.remembered_tiles,
                    &p.turn_units,
                    &p.turn_visible,
                )
            })
            .collect();
        let visible = digest(&view).expect("serializable view");
        // Only this disposable view is edited. A serialized player view can
        // contain the observer's own AI notes even though C14 excludes them.
        let mut changed = false;
        for p in view.players.iter_mut() {
            for key in p.counters.notes().keys().cloned().collect::<Vec<_>>() {
                p.counters.remove(&key);
                changed = true;
            }
        }
        let view_without_notes = if changed {
            digest(&view).expect("serializable view")
        } else {
            visible.clone()
        };
        Self {
            game: hash::gameplay_hash(game),
            log,
            log_len: game.log.len(),
            visible,
            view_without_notes,
            notes: digest(&notes).expect("serializable notes"),
            fog_memory: digest(&fog).expect("serializable fog"),
        }
    }

    // hash::log_hash is a chained FNV-1a over (previous LE, entry JSON).
    // Extend it over the delta only. Recheck the full chain at termination.
    pub(super) fn next(&self, game: &Game, teacher: usize) -> Self {
        let log = game.log.since(self.log_len).fold(self.log, |prev, entry| {
            let bytes = serde_json::to_vec(entry).expect("serializable log");
            prev.to_le_bytes()
                .into_iter()
                .chain(bytes)
                .fold(0xcbf2_9ce4_8422_2325, |hash, b| {
                    (hash ^ u64::from(b)).wrapping_mul(0x0100_0000_01b3)
                })
        });
        Self::read(game, teacher, log)
    }
}

#[derive(Debug)]
pub struct Order {
    pub action: Action,
    pub before: Fingerprint,
    pub after: Fingerprint,
    /// Actual movement, not a surrogate step or an inferred arrival.
    pub move_to_advanced: bool,
}

/// Failure at the real replay boundary. An invalid actor or leftover
/// suffix is an unattempted error, never a private AI refusal.
#[derive(Debug)]
pub struct ReplayFailure {
    pub turn: u32,
    pub seat: usize,
    pub offset: usize,
    pub action: Action,
    pub attempted: bool,
    pub error: String,
    pub before: Fingerprint,
    pub after: Fingerprint,
}

impl std::fmt::Display for ReplayFailure {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "U replay failure {self:?}")
    }
}

impl std::error::Error for ReplayFailure {}

/// Audit only. Keep absolute CIVVIS seats (major 0, major 1, Free Cities)
/// even when the teacher is seat 1. A batch can eliminate or revive a major.
#[derive(Debug, serde::Serialize)]
pub(super) struct SeatClock {
    pub(super) turn: u32,
    pub(super) seat: usize,
    pub(super) alive: [bool; 3],
    pub(super) finished: bool,
}

impl SeatClock {
    // Capture on the public rehearsal world too. Serialization is selected by
    // the comparison design, so earlier studies on the same map stay intact.
    pub(super) fn supported(key: &CaseKey) -> bool {
        key.study == Study::Screen1
            || (key.study == Study::Engineering
                && key.seed == 100_123
                && key.fog_honest
                && key.max_turns == 3
                && matches!(
                    (key.opp, key.replicate),
                    (SeatKind::Basic, 0) | (SeatKind::Random, 0 | 1)
                )
                && key.validate().is_ok())
    }

    pub(super) fn capture(key: &CaseKey, before: &Game, after: &Game) -> Option<[Self; 2]> {
        Self::supported(key).then(|| {
            [before, after].map(|game| Self {
                turn: game.turn,
                seat: game.current,
                alive: [0, 1, 2].map(|seat| game.players[seat].alive),
                finished: game.is_finished(),
            })
        })
    }
}

/// Log slices are [before.log_len, after_ai.log_len). A fallback, if any,
/// is outside that slice and inside the judge's single batch. No claim
/// about private attempts is possible, including on an empty slice.
#[derive(Debug)]
pub struct Turn {
    pub seat: usize,
    pub turn: u32,
    pub before: Fingerprint,
    pub after_ai: Fingerprint,
    pub after: Fingerprint,
    /// Bracket the whole batch, including fallback, before any turn-cap finalizer.
    pub(super) seat_clock: Option<[SeatClock; 2]>,
    pub fallback: bool,
    /// Only for U teacher turns. Index by TurnState::orders. The length is
    /// the end sentinel, even for a terminal action without an EndTurn.
    pub orders: Vec<Order>,
    pub proposal: Option<Fingerprint>,
}

pub struct Episode {
    pub key: CaseKey,
    pub summary: Summary,
    pub detail: Arm,
    pub coverage: Coverage,
    pub log: Vec<(usize, Action)>,
    pub turns: Vec<Turn>,
    pub terminal: Fingerprint,
}

impl Episode {
    pub fn teacher_turns(&self) -> impl Iterator<Item = &Turn> {
        self.turns.iter().filter(|t| t.seat == self.key.seat)
    }
}

/// Check the actual successful suffix, including actors, operands and ends.
pub fn check_replay(actual: &Game, proposal: &Game, start: usize) -> Result<()> {
    if start > actual.log.len()
        || start > proposal.log.len()
        || !actual.log.since(start).eq(proposal.log.since(start))
    {
        return Err(format!("omitted or changed replay order after log prefix {start}").into());
    }
    Ok(())
}

/// Apply exactly the new successes of a teacher fork on an actual clone.
/// No legality probe, menu, truncation, automatic order or actor repair.
pub fn replay_turn(game: &mut Game, proposal: &Game, teacher: usize) -> Result<Vec<Order>> {
    let before = Fingerprint::of(game, teacher);
    replay_from(game, proposal, teacher, &before)
}

fn replay_from(
    game: &mut Game,
    proposal: &Game,
    teacher: usize,
    before: &Fingerprint,
) -> Result<Vec<Order>> {
    if game.current != teacher || !proposal.log.continues(&game.log) {
        return Err("proposal does not extend this teacher's actual prefix".into());
    }
    let turn = game.turn;
    let mut orders = Vec::new();
    let mut prior = before.clone();
    for (offset, (actor, action)) in proposal.log.since(before.log_len).enumerate() {
        let movement = match *action {
            Action::MoveTo { unit, to } => game
                .units
                .get(&unit)
                .map(|u| (unit, to, game.wdist(u.pos, to))),
            _ => None,
        };
        let attempted = *actor == teacher
            && game.current == teacher
            && game.turn == turn
            && !game.is_finished();
        let applied = if attempted {
            game.apply(*actor, action)
        } else {
            Err("wrong actor or order outside its teacher turn".to_string())
        };
        let after = prior.next(game, teacher);
        if let Err(error) = applied {
            return Err(ReplayFailure {
                turn,
                seat: *actor,
                offset,
                action: action.clone(),
                attempted,
                error,
                before: prior,
                after,
            }
            .into());
        }
        orders.push(Order {
            action: action.clone(),
            before: prior,
            after: after.clone(),
            move_to_advanced: movement.is_some_and(|(unit, to, distance)| {
                game.units
                    .get(&unit)
                    .is_some_and(|u| game.wdist(u.pos, to) < distance)
            }),
        });
        prior = after;
    }
    check_replay(game, proposal, before.log_len)?;
    Ok(orders)
}

/// Native run_game_observed fallback, including a seat eliminated on entry.
/// A rejected end would leave the loop stuck. Fail with its native error.
pub fn finish_seat(game: &mut Game, seat: usize) -> Result<bool> {
    if game.winner.is_none() && game.current == seat {
        game.apply(seat, &Action::EndTurn)
            .map_err(|err| format!("AI fallback refused at seat {seat}: {err}"))?;
        Ok(true)
    } else {
        Ok(false)
    }
}

pub fn summary(game: &Game, teacher: usize, facts: &EpisodeFacts) -> Summary {
    let players = [teacher, 1 - teacher];
    Summary {
        winner: game.winner,
        turn: game.turn,
        verdict: classify(teacher, facts) as u32,
        score: players.map(|p| game.score(p)),
        cities: players.map(|p| game.player_city_ids(p).len() as u32),
        power: players.map(|p| game.military_power(p)),
    }
}

/// The wire field is a string. Preserve the founding seats and every
/// transfer in judge order, including non-military and mixed acquisitions.
pub fn provenance(facts: &EpisodeFacts) -> String {
    let changes: Vec<_> = facts
        .capital_changes
        .iter()
        .map(|c| {
            json!({
                "city": c.city, "from": c.from, "to": c.to, "military": c.military
            })
        })
        .collect();
    json!({"original_capital_id":facts.original_capital_id, "capital_changes":changes}).to_string()
}

#[derive(Default)]
pub(super) struct Economy {
    snapshots: Vec<Snapshot>,
    gold: [u64; 2],
    faith: [u64; 2],
}

impl Economy {
    /// The observer feeds one ordered successful batch. A turn boundary
    /// includes incoming upkeep and all debits realized in that batch.
    pub(super) fn observe(
        &mut self,
        before: &Game,
        after: &Game,
        seat: usize,
        batch: &[(usize, Action)],
    ) -> Result<()> {
        self.debits(before, batch)?;
        if after.turn > before.turn
            && !after.is_finished()
            && after.turn <= after.max_turns
            && HORIZONS.contains(&before.turn)
        {
            let live = snapshot(after, seat, self, before.turn, false);
            self.snapshots.push(live);
        }
        Ok(())
    }

    /// The caller supplies the board after the terminal finalizer.
    pub(super) fn finish(
        &self,
        game: &Game,
        seat: usize,
    ) -> (Snapshot, [Snapshot; HORIZONS.len()]) {
        let end = snapshot(game, seat, self, game.turn, true);
        let panel = self.horizons(&end, game.max_turns);
        (end, panel)
    }

    fn horizons(&self, end: &Snapshot, limit: u32) -> [Snapshot; HORIZONS.len()] {
        HORIZONS.map(|horizon| {
            self.snapshots
                .iter()
                .find(|s| s.horizon == horizon)
                .cloned()
                .unwrap_or_else(|| Snapshot {
                    horizon,
                    at_risk: horizon <= end.horizon.min(limit),
                    ..end.clone()
                })
        })
    }

    // AI internals are opaque. Reconstruct only successful prefixes up to
    // the last purchase on a disposable board. Measure actual debits, not
    // BuyPlot's quoted cost or net end-turn income. Store thousandths.
    fn debits(&mut self, before: &Game, batch: &[(usize, Action)]) -> Result<()> {
        let purchase = |action: &Action| {
            matches!(
                action,
                Action::Buy { .. }
                    | Action::BuyBuilding { .. }
                    | Action::BuyDistrict { .. }
                    | Action::BuyPlot { .. }
            )
        };
        let Some(last) = batch.iter().rposition(|(_, action)| purchase(action)) else {
            return Ok(());
        };
        let mut game = before.clone();
        for (seat, action) in &batch[..=last] {
            let p = &game.players[*seat];
            let (gold, faith) = (p.gold, p.faith);
            game.apply(*seat, action)
                .map_err(|e| format!("purchase prefix {action:?}: {e}"))?;
            if *seat < 2 && purchase(action) {
                let p = &game.players[*seat];
                self.gold[*seat] += ((gold - p.gold).max(0.) * 1000.).round() as u64;
                self.faith[*seat] += ((faith - p.faith).max(0.) * 1000.).round() as u64;
            }
        }
        Ok(())
    }
}

fn snapshot(game: &Game, seat: usize, spend: &Economy, horizon: u32, terminal: bool) -> Snapshot {
    let players = [seat, 1 - seat];
    Snapshot {
        horizon,
        at_risk: horizon <= game.turn.min(game.max_turns),
        terminal,
        alive: players.map(|p| game.players[p].alive),
        score: players.map(|p| game.score(p)),
        cities: players.map(|p| game.player_city_ids(p).len() as u32),
        power: players.map(|p| game.military_power(p)),
        growth: players.map(|p| {
            game.cities
                .values()
                .filter(|c| c.owner == p)
                .map(|c| i64::from(c.pop))
                .sum()
        }),
        spend: players.map(|p| spend.gold[p] + spend.faith[p]),
    }
}

pub(super) struct Observer<'a> {
    case: &'a CaseKey,
    judge: DominationState,
    judged_batches: u64,
    turns: Vec<Turn>,
    economy: Economy,
    coverage: Coverage,
}

impl<'a> Observer<'a> {
    pub(super) fn new(case: &'a CaseKey, game: &Game) -> Self {
        let mut judge = DominationJudge::default().start_episode(game);
        judge.observe(game, &game.log.iter().cloned().collect::<Vec<_>>());
        Self {
            case,
            judge,
            judged_batches: 0,
            turns: vec![],
            economy: Economy::default(),
            coverage: Coverage::default(),
        }
    }

    pub(super) fn entering(&mut self, before: &Game, traced: bool) -> Result<Fingerprint> {
        if self.judge.end(before, EndCause::Continuing).is_some() {
            return Err("unexpected early DominationJudge outcome".into());
        }
        let teacher = self.case.seat;
        match self.turns.last() {
            None => Ok(Fingerprint::of(before, teacher)),
            Some(previous) if previous.after.log_len == before.log.len() => {
                // N0 and U still own the same board. N comes from a separate
                // trace snapshot. Verify continuity even for non-log writes.
                if traced && previous.after.next(before, teacher) != previous.after {
                    return Err(format!(
                        "Env changed between AI batches at {:?} turn {} seat {}",
                        self.case, before.turn, before.current
                    )
                    .into());
                }
                Ok(previous.after.clone())
            }
            _ => Err("discontinuous AI trace".into()),
        }
    }

    pub(super) fn observe(&mut self, before: &Game, after: &Game, turn: Turn) -> Result<()> {
        if !after.log.continues(&before.log) || turn.after.log_len != after.log.len() {
            return Err("non-continuing AI log".into());
        }
        let batch: Vec<_> = after.log.since(before.log.len()).cloned().collect();
        self.judge.observe(after, &batch);
        self.judged_batches += 1;
        self.economy
            .observe(before, after, self.case.seat, &batch)?;
        if turn.proposal.is_some() {
            self.coverage.turns += 1;
            for order in &turn.orders {
                let kind = kind_name(&order.action);
                *self.coverage.requested.entry(kind.into()).or_default() += 1;
                *self.coverage.covered.entry(kind.into()).or_default() += 1;
                self.coverage.decisions += 1;
                match &order.action {
                    Action::Produce { item, .. } => {
                        *self
                            .coverage
                            .produce
                            .entry(production_label(item).into())
                            .or_default() += 1
                    }
                    Action::MoveTo { .. } => {
                        self.coverage.move_to_progress += u64::from(order.move_to_advanced)
                    }
                    _ => (),
                }
            }
        }
        self.turns.push(turn);
        Ok(())
    }

    fn finish(self, game: &Game, cause: EndCause, id: &str, started: Instant) -> Result<Episode> {
        self.finish_recorded(game, cause, id, started, None)
    }

    // Filtered trials have two different order streams. Their request and
    // attempt counts come from the replay driver. The judge, actual log,
    // terminal fingerprint and economic horizons are identical to N/U.
    pub(super) fn finish_recorded(
        mut self,
        game: &Game,
        cause: EndCause,
        id: &str,
        started: Instant,
        trial: Option<(Coverage, BTreeMap<String, u64>)>,
    ) -> Result<Episode> {
        if !game.is_finished() || !matches!(cause, EndCause::TurnCap | EndCause::Finished) {
            return Err("control missing native terminal result".into());
        }
        self.judge.end(game, cause).ok_or("missing verdict")?;
        let facts = self
            .judge
            .terminal_facts()
            .ok_or("missing capital evidence")?;
        let seat = self.case.seat;
        let summary = summary(game, seat, facts);
        let terminal = Fingerprint::of(game, seat);
        if self
            .turns
            .last()
            .is_none_or(|t| t.after.log != terminal.log || t.after.log_len != terminal.log_len)
        {
            return Err("AI log differs from terminal chain".into());
        }
        let (end, snapshots) = self.economy.finish(game, seat);
        let mut counters = BTreeMap::from([
            ("ai_turns".into(), self.turns.len() as u64),
            ("judge_batches".into(), self.judged_batches),
            (
                "ai_fallbacks".into(),
                self.turns.iter().filter(|t| t.fallback).count() as u64,
            ),
            ("successful_orders".into(), game.log.len() as u64),
            ("teacher_gold_milli".into(), self.economy.gold[seat]),
            ("teacher_faith_milli".into(), self.economy.faith[seat]),
            ("opponent_gold_milli".into(), self.economy.gold[1 - seat]),
            ("opponent_faith_milli".into(), self.economy.faith[1 - seat]),
        ]);
        if let Some((coverage, tally)) = trial {
            if id != "U"
                || self.coverage.turns != coverage.turns
                || tally.keys().any(|k| counters.contains_key(k))
            {
                return Err(
                    "trial disagrees with observed batches or overwrites native counts".into(),
                );
            }
            self.coverage = coverage;
            counters.extend(tally);
        } else if id == "U" {
            let requested: u64 = self
                .turns
                .iter()
                .filter_map(|t| {
                    t.proposal
                        .as_ref()
                        .map(|plan| (plan.log_len - t.before.log_len) as u64)
                })
                .sum();
            if requested != self.coverage.decisions || !self.coverage.refusals.is_empty() {
                return Err("incomplete teacher replay".into());
            }
            counters.insert("replay_requested".into(), requested);
            counters.insert("replay_applied".into(), self.coverage.decisions);
            counters.insert("replay_skips".into(), requested - self.coverage.decisions);
            counters.insert(
                "replay_refusals".into(),
                self.coverage.refusals.len() as u64,
            );
        }
        let detail = Arm {
            id: id.into(),
            victory_type: game.victory_type.clone().ok_or("missing victory type")?,
            end_cause: if cause == EndCause::TurnCap {
                "turn_cap"
            } else {
                "finished"
            }
            .into(),
            military_provenance: provenance(facts),
            alive: end.alive,
            turns: game.turn.min(game.max_turns),
            growth: end.growth,
            spend: end.spend,
            branching: vec![],
            overflows: 0,
            caps: 0,
            replans: 0,
            cpu_ns: 0,
            wall_ns: started.elapsed().as_nanos() as u64,
            counters,
            snapshots,
        };
        Ok(Episode {
            key: self.case.clone(),
            summary,
            detail,
            coverage: self.coverage,
            turns: self.turns,
            log: game.log.iter().cloned().collect(),
            terminal,
        })
    }
}

/// N0 runs the native loop independently of Env.
pub fn independent(case: &CaseKey) -> Result<Episode> {
    simulate(case, &config(case)?, false)
}

/// U retains the complete speculative AI fork, but the only writes to
/// the actual game are successful logged actions and the native fallback.
pub fn unrestricted(case: &CaseKey) -> Result<Episode> {
    simulate(case, &config(case)?, true)
}

pub(super) fn simulate(case: &CaseKey, cfg: &EnvConfig, replay: bool) -> Result<Episode> {
    validate_config(case, cfg)?;
    let started = Instant::now();
    let id = if replay { "U" } else { "N0" };
    let mut ais = controllers(case, cfg)?;
    start(case, id);
    let mut game = cfg.build(case.seed)?;
    // As in Episode::new, C14 keeps memory on even in full-board mode.
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    let mut audit = Observer::new(case, &game);
    // Pinned ai.rs::run_game_observed. Check the judge once per AI batch,
    // including the native fallback, never once per successful request.
    while game.winner.is_none() && game.turn <= game.max_turns {
        let before = game.clone();
        let pre = audit.entering(&before, false)?;
        let seat = game.current;
        let ai = &mut ais[seat];
        let (orders, proposal) = if replay && seat == case.seat {
            let mut fork = ai.fork().ok_or("AdvancedAi failed to fork")?;
            if fork.uses_player_observation() != case.fog_honest {
                return Err("fork changed teacher observation mode".into());
            }
            let mut plan = game.clone();
            fork.take_turn(&mut plan, seat);
            let orders = replay_from(&mut game, &plan, seat, &pre)?;
            *ai = fork;
            (orders, Some(pre.next(&plan, seat)))
        } else {
            ai.take_turn(&mut game, seat);
            (Vec::new(), None)
        };
        let after_ai = orders
            .last()
            .map_or_else(|| pre.next(&game, case.seat), |o| o.after.clone());
        let fallback = finish_seat(&mut game, seat)?;
        let after = if fallback {
            after_ai.next(&game, case.seat)
        } else {
            after_ai.clone()
        };
        audit.observe(
            &before,
            &game,
            Turn {
                seat,
                turn: before.turn,
                before: pre,
                after_ai,
                after,
                seat_clock: SeatClock::capture(case, &before, &game),
                fallback,
                orders,
                proposal,
            },
        )?;
    }
    let cause = if game.is_finished() {
        EndCause::Finished
    } else {
        hash::finish_turn_cap(&mut game, true);
        EndCause::TurnCap
    };
    let mut episode = audit.finish(&game, cause, id, started)?;
    episode.detail.counters.insert(
        "teacher_uses_player_observation".into(),
        u64::from(ais[case.seat].uses_player_observation()),
    );
    Ok(episode)
}

/// N is exactly the all-AI Task 16 reset. The Env's private AI instances
/// have no public readback. Compare their actual trace against N0, whose
/// controllers are read back directly. No AI private attempt is inferred.
pub fn native(case: &CaseKey) -> Result<Episode> {
    env_episode(case, config(case)?)
}

pub(super) fn env_episode(case: &CaseKey, cfg: EnvConfig) -> Result<Episode> {
    gated_env_episode(case, cfg, |_| Ok(()))
}

pub(super) fn gated_env_episode(
    case: &CaseKey,
    cfg: EnvConfig,
    gate: impl FnOnce(&CaseKey) -> Result<()>,
) -> Result<Episode> {
    validate_config(case, &cfg)?;
    traced_episode(case, cfg, |key| {
        gate(key)?;
        start(key, "N");
        Ok(())
    })
}

// Only the independent control producer can supply this single-use gate.
// In particular, a valid Screen1 CaseKey alone cannot opt into a reset.
pub(super) fn control_episode(
    case: &CaseKey,
    start: super::interventions::controls::Start<'_>,
) -> Result<Episode> {
    let cfg = match case.study {
        Study::Screen1 if case.fog_honest => {
            case.validate()?;
            teacher_config(case)
        }
        Study::Engineering => config(case)?,
        _ => return Err("invalid standalone control study or mode".into()),
    };
    traced_episode(case, cfg, |key| start.mark(key))
}

fn traced_episode(
    case: &CaseKey,
    cfg: EnvConfig,
    before_reset: impl FnOnce(&CaseKey) -> Result<()>,
) -> Result<Episode> {
    let started = Instant::now();
    // Mirror Task 16's explicit teacher check even when called standalone.
    // This probe cannot inspect Env's private controller. Label it separately.
    let mut probe = AdvancedAi::new();
    probe.set_fog_honest(cfg.opponents_fog_honest);
    let observed = probe.uses_player_observation();
    if observed != case.fog_honest {
        return Err("Task 16 teacher probe returned the wrong observation mode".into());
    }
    let profile = domination_profile(Default::default(), Default::default());
    let mut env = Env::try_new(cfg, profile)?;
    env.set_trace(true);
    before_reset(case)?;
    let status = env.try_reset(case.seed)?;
    let mut events = env.drain_trace().into_iter().peekable();
    if !status.terminated || status.truncated || status.seat.is_some() || status.refused {
        return Err("all-AI Env did not terminate natively".into());
    }
    let Some(Event::AiTurn { before, .. }) = events.peek() else {
        return Err("missing initial AI trace".into());
    };
    // Replay the judge inputs from owned snapshots for capital provenance.
    // The actual Env verdict remains the source of the N summary.
    let mut audit = Observer::new(case, before);
    while let Some(event) = events.next() {
        match event {
            Event::AiTurn {
                decision: 0,
                before,
                after: ai,
            } => {
                let pre = audit.entering(&before, true)?;
                let seat = before.current;
                let after_ai = pre.next(&ai, case.seat);
                let fallback = ai.winner.is_none() && ai.current == seat;
                let (game, after) = if fallback {
                    let Some(Event::Attempt(end)) = events.next() else {
                        return Err("missing AI fallback".into());
                    };
                    if end.source != Source::AiFallback
                        || end.action != Action::EndTurn
                        || end.seat != seat
                        || end.error.is_some()
                        || end.decision != 0
                        || end.order_offset.is_some()
                        || !end.before.log.continues(&ai.log)
                        || end.before.log.len() != ai.log.len()
                        || after_ai.next(&end.before, case.seat) != after_ai
                    {
                        return Err(format!(
                            "unexpected AI fallback at {case:?} turn {}",
                            before.turn
                        )
                        .into());
                    }
                    let post = after_ai.next(&end.after, case.seat);
                    (end.after, post)
                } else {
                    (ai, after_ai.clone())
                };
                audit.observe(
                    &before,
                    &game,
                    Turn {
                        seat,
                        turn: before.turn,
                        before: pre,
                        after_ai,
                        after,
                        seat_clock: SeatClock::capture(case, &before, &game),
                        fallback,
                        orders: vec![],
                        proposal: None,
                    },
                )?;
                // No Game escapes this iteration.
            }
            Event::Advance {
                decision: 0,
                game,
                cause: Some(cause),
                offer: None,
            } if events.len() == 0 => {
                let mut episode = audit.finish(&game, cause, "N", started)?;
                let code = status.outcomes.ok_or("missing Env verdict")?[case.seat].code;
                if episode.summary.verdict != u32::try_from(code)?
                    || episode.terminal != Fingerprint::of(env.game(), case.seat)
                {
                    return Err("Env verdict or terminal state differs from trace".into());
                }
                episode.summary.verdict = code as u32;
                episode.detail.counters.insert(
                    "teacher_probe_uses_player_observation".into(),
                    u64::from(observed),
                );
                return Ok(episode);
            }
            _ => return Err("unexpected all-AI trace boundary".into()),
        }
    }
    Err("missing AI terminal trace".into())
}

#[cfg(test)]
mod economy_tests {
    use super::*;
    use crate::lab::protocol::Outcome;

    #[test]
    fn live_snapshot_is_not_replaced_by_later_capture_or_spending() {
        let mut live = Outcome::example().native_detail.snapshots[0].clone();
        live.at_risk = true;
        live.terminal = false;
        live.spend = [120_000, 0];
        let mut end = live.clone();
        end.horizon = 50;
        end.terminal = true;
        end.cities = [2, 0];
        end.alive = [true, false];
        end.spend = [200_000, 0];
        let history = Economy {
            snapshots: vec![live.clone()],
            ..Default::default()
        };
        let panel = history.horizons(&end, 250);
        assert_eq!(json!(panel[0]), json!(live));
        for point in &panel[1..] {
            assert_eq!(point.at_risk, point.horizon == 50);
            assert_eq!(
                json!(point),
                json!(Snapshot {
                    horizon: point.horizon,
                    at_risk: point.horizon == 50,
                    ..end.clone()
                })
            );
        }
        // Turn-cap finalization happens at max_turns+1. Keep the final
        // at-risk observation, and carry the terminal facts beyond it.
        end.horizon = 101;
        let capped = history.horizons(&end, 100);
        assert!(capped[2].terminal && capped[2].at_risk);
        assert!(capped[3].terminal && !capped[3].at_risk);
        end.horizon = 4;
        assert!(Economy::default()
            .horizons(&end, 3)
            .iter()
            .all(|s| s.terminal && !s.at_risk));
    }
}
