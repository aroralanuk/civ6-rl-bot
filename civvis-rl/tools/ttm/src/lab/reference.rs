//! Scalar reference ladder. The only way to execute a request on the real
//! board is Env::step on an offered index. All probes operate on clones.
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;
use std::time::Instant;

use civvis::action_space::kind_name;
use civvis::ai::{AdvancedAi, Ai};
use civvis::game::{Action, City, Game};
use civvis::Pos;
use civvis_domination::encoder::production_label;
use civvis_domination::verdict::{DominationJudge, DominationState};
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::env::{Env, Status};
use civvis_env::manifest;
use civvis_env::plugin::{
    DecisionCtx, EndCause, JudgeState, MenuOutcome, MenuSource, Profile, TurnState,
};
use civvis_env::trace::{self, Attempt};
use serde::Serialize;
use serde_json::{json, Value};

use super::controls::same_summary;
use super::native::{self, Episode, Fingerprint};
use super::protocol::{
    digest, Arm, CaseKey, Change, Coverage, Design, Digests, Event, Origin, Outcome, Snapshot,
    Source, Study, EVENT, HORIZONS,
};
use super::runner::{Inputs, Plan, TraceSink};
use super::supplements::Offers;
use super::{Handler, Result};

pub const HANDLER: Handler = Handler::Ready(plans);

#[derive(Clone, Copy)]
struct Variant {
    id: &'static str,
    offers: Option<Offers>,
    expand: bool,
}

fn variants() -> impl Iterator<Item = Variant> {
    use Offers::*;
    std::iter::once(Variant {
        id: "E0",
        offers: None,
        expand: false,
    })
    .chain(
        [
            (E, "E-exact", "E-expanded"),
            (EPlus, "E+-exact", "E+-expanded"),
            (F, "F-exact", "F-expanded"),
            (FPlus, "F+-exact", "F+-expanded"),
        ]
        .into_iter()
        .flat_map(|(source, exact, expanded)| {
            [(exact, false), (expanded, true)].map(|(id, expand)| Variant {
                id,
                offers: Some(source),
                expand,
            })
        }),
    )
}

fn config(horizon: u32) -> EnvConfig {
    EnvConfig {
        seats: vec![SeatKind::Learner, SeatKind::Basic, SeatKind::Basic],
        max_turns: horizon,
        order_cap: u32::MAX,
        max_decisions: 0,
        ..EnvConfig::micro_duel()
    }
}

impl Variant {
    fn design(self, study: Study, horizon: u32) -> Design {
        let baseline = if self.offers.is_none() { "U" } else { "N" };
        let menu = match self.offers {
            None => "U teacher transcript with explicit end sentinel",
            Some(Offers::E | Offers::EPlus) => "raw authoritative",
            Some(Offers::F | Offers::FPlus) => "raw player decision view",
        };
        let extras = matches!(self.offers, Some(Offers::EPlus | Offers::FPlus));
        Design {
            study,
            config: config(horizon),
            modes: vec![false, true],
            arms: [baseline.into(), self.id.into()],
            variant: self.id.into(),
            executor: match (self.offers, self.expand) {
                (None, _) => "scripted",
                (_, false) => "L-exact",
                (_, true) => "L-expanded",
            }
            .into(),
            profile: "scalar-reference".into(),
            contract: manifest::CONTRACT.into(),
            encoder: "none".into(),
            vocabulary: vec![],
            settings: BTreeMap::from([
                ("starts".into(), json!([baseline, self.id])),
                ("menu".into(), json!(menu)),
                (
                    "supplements".into(),
                    json!(if extras {
                        "reachable MoveTo, district and wonder Produce sites"
                    } else {
                        "none"
                    }),
                ),
                ("movement_expansion".into(), json!(self.expand)),
                (
                    "teacher".into(),
                    json!("AdvancedAi, mode checked, retain complete speculative fork"),
                ),
                ("auto_actions".into(), json!(false)),
                ("auto_single".into(), json!(false)),
                ("slice_k".into(), json!(false)),
                ("fog_memory".into(), json!(true)),
                ("war_ledger".into(), json!(false)),
                // V2 fingerprints an already projected probe directly and
                // records the offset of the first different AI log entry.
                ("reference_diagnostics".into(), json!(2)),
                (
                    "judge".into(),
                    json!("DominationJudge, per scalar attempt, per AI batch including fallback"),
                ),
                ("growth".into(), json!("owned population")),
                (
                    "spend".into(),
                    json!("gold and faith purchase debits in thousandths"),
                ),
                (
                    "snapshot".into(),
                    json!("end of world turn, at risk if reached, terminal carried"),
                ),
                ("cpu_ns".into(), json!("unmeasured")),
            ]),
        }
    }
}

fn plans(input: &Inputs) -> Result<Vec<Plan>> {
    input.split.validate()?;
    if input.command != "reference" || !input.split.roles.dev.iter().copied().eq(10000..10050) {
        return Err("reference requires the complete reviewed dev panel".into());
    }
    Ok(variants()
        .map(|v| Plan {
            seeds: input.split.roles.dev.clone(),
            design: v.design(Study::C, 250),
            inputs_sha256: BTreeMap::new(),
            run,
        })
        .collect())
}

fn authorize(key: &CaseKey) -> Result<()> {
    key.validate()?;
    if key.opp != SeatKind::Basic
        || !(key.study == Study::C
            || key.study == Study::Engineering && matches!(key.seed, 100_123 | 100_139))
    {
        return Err("unallocated reference case".into());
    }
    Ok(())
}

fn run(key: &CaseKey, design: &Design, sink: &mut dyn TraceSink) -> Result<Outcome> {
    authorize(key)?;
    let v = variants()
        .find(|v| v.id == design.variant)
        .ok_or("unknown reference variant")?;
    if digest(design)? != digest(&v.design(key.study, key.max_turns))? {
        return Err("changed reference design".into());
    }
    evaluate(key, v.id, sink)
}

/// Re-run a single authorized variant for attribution. Like the CLI, makes
/// exactly two fresh starts on success. The caller owns custody reservations.
pub fn evaluate(key: &CaseKey, variant: &str, sink: &mut dyn TraceSink) -> Result<Outcome> {
    authorize(key)?;
    let v = variants()
        .find(|v| v.id == variant)
        .ok_or("unknown reference variant")?;
    if let Some(source) = v.offers {
        let baseline = native::native(key)?;
        let mut replay = Replay::start(&baseline, v, source.profile(), sink)?;
        let mut teacher: Box<dyn Ai + Send> = Box::new(AdvancedAi::new());
        teacher.set_fog_honest(key.fog_honest);
        if teacher.uses_player_observation() != key.fog_honest {
            return Err("reference teacher mode mismatch".into());
        }
        while replay.env.decision().is_some() {
            let mut fork = teacher.fork().ok_or("AdvancedAi failed to fork")?;
            if fork.uses_player_observation() != key.fog_honest {
                return Err("reference fork changed teacher mode".into());
            }
            replay.teacher_turn(fork.as_mut(), source)?;
            teacher = fork;
        }
        replay.finish()
    } else {
        scripted(&native::unrestricted(key)?, sink)
    }
}

// Each turn ends with an explicit sentinel. End(false) is deliberately
// unplayable. End(true) authorizes only U's observed post-AI fallback.
enum Entry {
    Order(Action),
    End(bool),
}
struct Script(BTreeMap<(usize, u32, u32), Entry>);

impl MenuSource for Script {
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        match self.0.get(&(ctx.seat, ctx.turn.turn, ctx.turn.orders)) {
            Some(Entry::Order(action)) => out.push(action.clone()),
            Some(Entry::End(true)) => out.push(Action::EndTurn),
            Some(Entry::End(false)) | None => return MenuOutcome::Stall,
        }
        MenuOutcome::Ready
    }
}

/// Validate U provenance before constructing E0. The terminal log alone
/// cannot tell a proposed EndTurn from the same order supplied as fallback.
pub fn check_transcript(u: &Episode) -> Result<()> {
    authorize(&u.key)?;
    if u.detail.id != "U" {
        return Err("E0 requires a U transcript".into());
    }
    let mut requested = 0u64;
    for turn in u.teacher_turns() {
        let proposal = turn.proposal.as_ref().ok_or("missing U proposal")?;
        // Native AI notes need not survive replay. Only the successful log
        // slice, excluding fallback, is shared by the proposal and U.
        if proposal.log_len.checked_sub(turn.before.log_len) != Some(turn.orders.len())
            || proposal.log_len != turn.after_ai.log_len
            || proposal.log != turn.after_ai.log
        {
            return Err(format!("U proposal mismatch at turn {}", turn.turn).into());
        }
        requested += turn.orders.len() as u64;
    }
    for (field, expected) in [
        ("replay_requested", requested),
        ("replay_applied", requested),
        ("replay_skips", 0),
        ("replay_refusals", 0),
        (
            "ai_fallbacks",
            u.turns.iter().filter(|t| t.fallback).count() as u64,
        ),
    ] {
        if u.detail.counters.get(field) != Some(&expected) {
            return Err(format!("U {field} mismatch").into());
        }
    }
    if u.coverage.decisions != requested
        || u.coverage.requested.values().sum::<u64>() != requested
        || u.coverage.requested != u.coverage.covered
        || !u.coverage.refusals.is_empty()
    {
        return Err("U coverage mismatch".into());
    }
    Ok(())
}

/// Replay a precomputed U through one fresh scalar reset. Opponents are the
/// normal Env controllers, preserving BasicAi's visibility update batches.
pub fn scripted(u: &Episode, sink: &mut dyn TraceSink) -> Result<Outcome> {
    check_transcript(u)?;
    let mut entries = BTreeMap::new();
    for turn in u.teacher_turns() {
        for (offset, entry) in turn
            .orders
            .iter()
            .map(|o| Entry::Order(o.action.clone()))
            .chain(std::iter::once(Entry::End(turn.fallback)))
            .enumerate()
        {
            if entries
                .insert((turn.seat, turn.turn, u32::try_from(offset)?), entry)
                .is_some()
            {
                return Err("duplicate U teacher turn".into());
            }
        }
    }
    let mut profile = Offers::E.profile();
    profile.menu = Arc::new(Script(entries));
    let mut replay = Replay::start(u, variants().next().unwrap(), profile, sink)?;
    while replay.env.decision().is_some() {
        replay.step(0, Role::Request)?;
    }
    replay.finish()
}

pub fn exact_index(menu: &[Action], action: &Action) -> Option<usize> {
    menu.iter().position(|a| a == action)
}

/// L's strictly decreasing wrapped distance. The offered index breaks ties.
pub fn closer_move(board: &Game, menu: &[Action], unit: u32, to: Pos) -> Option<usize> {
    let distance = board.wdist(board.units.get(&unit)?.pos, to);
    menu.iter()
        .enumerate()
        .filter_map(|(i, a)| match *a {
            Action::Move { unit: id, to: next } if id == unit => Some((board.wdist(next, to), i)),
            _ => None,
        })
        .min()
        .filter(|(d, _)| *d < distance)
        .map(|(_, i)| i)
}

#[derive(Debug, Serialize)]
pub struct Movement {
    pub from: Option<Pos>,
    pub to: Option<Pos>,
    pub moved: bool,
    pub advanced: bool,
    pub arrived: bool,
}

pub fn movement(before: &Game, after: &Game, unit: u32, target: Pos) -> Movement {
    let from = before.units.get(&unit).map(|u| u.pos);
    let to = after.units.get(&unit).map(|u| u.pos);
    movement_between(before, from, to, target)
}

pub(super) fn movement_between(
    board: &Game,
    from: Option<Pos>,
    to: Option<Pos>,
    target: Pos,
) -> Movement {
    Movement {
        from,
        to,
        moved: from.zip(to).is_some_and(|(a, b)| a != b),
        advanced: from
            .zip(to)
            .is_some_and(|(a, b)| board.wdist(b, target) < board.wdist(a, target)),
        arrived: to == Some(target),
    }
}

/// Wire representation for offline lab comparisons. Excludes no fingerprint channel.
pub fn state(fp: &Fingerprint) -> Value {
    json!({"game":format!("fnv1a64:{:016x}",fp.game),"log":format!("fnv1a64:{:016x}",fp.log),
        "log_len":fp.log_len,"visible":fp.visible,"without_notes":fp.view_without_notes,
        "notes":fp.notes,"fog_memory":fp.fog_memory})
}

fn serialize_state<S: serde::Serializer>(
    fp: &Fingerprint,
    s: S,
) -> std::result::Result<S::Ok, S::Error> {
    state(fp).serialize(s)
}

#[derive(Debug, Serialize)]
pub struct Probe {
    /// Unsliced, before any C10 masking.
    pub raw_rank: Option<usize>,
    pub plus_rank: Option<usize>,
    pub error: Option<String>,
    pub movement: Option<Movement>,
    #[serde(serialize_with = "serialize_state")]
    pub before: Fingerprint,
    #[serde(serialize_with = "serialize_state")]
    pub after: Fingerprint,
}

#[derive(Debug, Serialize)]
pub struct Inspection {
    pub real: Probe,
    pub view: Probe,
}

/// Offline four-way check for attribution. The same exact typed parameters
/// are enumerated and applied on independent boards. No menu consumes this.
pub fn inspect(game: &Game, seat: usize, action: &Action) -> Result<Inspection> {
    Ok(inspect_effect(game, seat, action)?.0)
}

fn inspect_effect(game: &Game, seat: usize, action: &Action) -> Result<(Inspection, Game)> {
    if seat >= game.players.len() {
        return Err("invalid offline probe seat".into());
    }
    fn probe(
        board: &Game,
        seat: usize,
        action: &Action,
        fingerprint: impl Fn(&Game) -> Fingerprint,
    ) -> (Probe, Game) {
        let ctx = DecisionCtx {
            game: board,
            view: None,
            seat,
            turn: &TurnState::default(),
            cfg: &config(board.max_turns),
        };
        let rank = |source: Offers| {
            let mut list = vec![];
            source.profile().menu.candidates(&ctx, &mut list);
            exact_index(&list, action)
        };
        let mut after = board.clone();
        let error = after.apply(seat, action).err();
        let movement = match *action {
            Action::MoveTo { unit, to } => Some(movement(board, &after, unit, to)),
            _ => None,
        };
        (
            Probe {
                raw_rank: rank(Offers::E),
                plus_rank: rank(Offers::EPlus),
                error,
                movement,
                before: fingerprint(board),
                after: fingerprint(&after),
            },
            after,
        )
    }
    let (real, after) = probe(game, seat, action, |g| Fingerprint::of(g, seat));
    let (view, _) = probe(
        &game.player_decision_view(seat),
        seat,
        action,
        Fingerprint::of_projected,
    );
    Ok((Inspection { real, view }, after))
}

// Extend C14 over just the newly appended entries. Fingerprint::of has a
// private incremental reader, so use its public reader on a log-free copy.
// Logs are runtime-only and absent from both game JSON and player views.
// A full, independent terminal read verifies the chain.
#[derive(Default)]
struct Chain {
    len: usize,
    hash: u64,
}

impl Chain {
    fn extend(&mut self, game: &Game) -> Result<()> {
        if game.log.len() < self.len {
            return Err("reference log shortened".into());
        }
        for entry in game.log.since(self.len) {
            self.hash = self
                .hash
                .to_le_bytes()
                .into_iter()
                .chain(serde_json::to_vec(entry)?)
                .fold(0xcbf2_9ce4_8422_2325, |h, b| {
                    (h ^ u64::from(b)).wrapping_mul(0x0100_0000_01b3)
                });
        }
        self.len = game.log.len();
        Ok(())
    }

    fn read(&self, game: &Game, seat: usize) -> Fingerprint {
        let mut board = game.clone();
        board.log = Default::default();
        Fingerprint {
            log: self.hash,
            log_len: self.len,
            ..Fingerprint::of(&board, seat)
        }
    }
}

fn digests(f: &Fingerprint) -> Digests {
    Digests {
        game: format!("fnv1a64:{:016x}", f.game),
        log: format!("fnv1a64:{:016x}", f.log),
        visible: f.visible.clone(),
    }
}

fn change(field: &str, before: Value, after: Value) -> Change {
    Change {
        field: field.into(),
        before,
        after,
    }
}

// Only retained witnesses pay the cost of projecting entity changes.
// Keep creations and deletions distinct from zero-valued fields.
fn deltas(event: &mut Event, before: &Game, after: &Game) {
    for id in before
        .units
        .keys()
        .chain(after.units.keys())
        .collect::<BTreeSet<_>>()
    {
        let (a, b) = (before.units.get(id), after.units.get(id));
        if a != b {
            event
                .units
                .push(change(&id.to_string(), json!(a), json!(b)));
        }
    }
    let queue = |c: &City| {
        json!({"items":c.queue,"production":c.production,
        "progress":c.production_progress,"commitments":c.strategic_resource_commitments})
    };
    let capture = |c: &City| (c.owner, c.captured_from);
    for id in before
        .cities
        .values()
        .chain(after.cities.values())
        .map(|c| c.id)
        .collect::<BTreeSet<_>>()
    {
        let (a, b) = (before.cities.get(&id), after.cities.get(&id));
        let (x, y) = (a.map(queue), b.map(queue));
        if x != y {
            event
                .queues
                .push(change(&id.to_string(), json!(x), json!(y)));
        }
        if a.map(capture) != b.map(capture) {
            event.captures.push(change(
                &id.to_string(),
                json!(a.map(capture)),
                json!(b.map(capture)),
            ));
        }
    }
    for (a, b) in before.players.iter().zip(after.players.iter()) {
        if (a.gold, a.faith) != (b.gold, b.faith) {
            event.resources.push(change(
                &format!("gold_faith.{}", a.id),
                json!([a.gold, a.faith]),
                json!([b.gold, b.faith]),
            ));
        }
    }
}

fn observed(event: &mut Event, attempt: &Attempt) {
    event.action = Some(attempt.action.clone());
    event.refused = Some(attempt.error.is_some());
    event.error = attempt.error.clone();
    event.source = match attempt.source {
        trace::Source::Learner { index, menu_len } => {
            event.index = Some(index);
            event.full_rank = Some(index);
            event.prefix_len = menu_len;
            Source::LearnerAttempt
        }
        trace::Source::AiFallback => Source::Fallback,
        _ => Source::Automatic,
    };
    deltas(event, &attempt.before, &attempt.after);
}

#[derive(Default)]
struct Accounting {
    gold: [u64; 2],
    faith: [u64; 2],
    snapshots: Vec<Snapshot>,
    judge: Option<DominationState>,
}

impl Accounting {
    // Reproduce the actual Env judge cadence, including AI fallback in the
    // same observation. As in N, only reconstruct AI prefixes for debits.
    fn observe(&mut self, before: &Game, after: &Game, teacher: usize) -> Result<()> {
        let judge = self.judge.get_or_insert_with(|| {
            let mut judge = DominationJudge::default().start_episode(before);
            judge.observe(before, &before.log.iter().cloned().collect::<Vec<_>>());
            judge
        });
        let batch: Vec<_> = after.log.since(before.log.len()).cloned().collect();
        judge.observe(after, &batch);
        let purchase = |a: &Action| {
            matches!(
                a,
                Action::Buy { .. }
                    | Action::BuyBuilding { .. }
                    | Action::BuyDistrict { .. }
                    | Action::BuyPlot { .. }
            )
        };
        if let Some(last) = batch.iter().rposition(|(_, a)| purchase(a)) {
            let mut copy = before.clone();
            for (seat, action) in &batch[..=last] {
                let p = &copy.players[*seat];
                let (gold, faith) = (p.gold, p.faith);
                copy.apply(*seat, action)
                    .map_err(|e| format!("reference debit prefix {action:?}: {e}"))?;
                if *seat < 2 && purchase(action) {
                    let p = &copy.players[*seat];
                    self.gold[*seat] += ((gold - p.gold).max(0.) * 1000.).round() as u64;
                    self.faith[*seat] += ((faith - p.faith).max(0.) * 1000.).round() as u64;
                }
            }
        }
        if before.turn < after.turn
            && !after.is_finished()
            && after.turn <= after.max_turns
            && HORIZONS.contains(&before.turn)
        {
            self.snapshots
                .push(self.snapshot(after, teacher, before.turn, false));
        }
        Ok(())
    }

    fn snapshot(&self, game: &Game, seat: usize, horizon: u32, terminal: bool) -> Snapshot {
        let players = [seat, 1 - seat];
        Snapshot {
            horizon,
            terminal,
            at_risk: horizon <= game.turn.min(game.max_turns),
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
            spend: players.map(|p| self.gold[p] + self.faith[p]),
        }
    }
}

#[derive(Clone, Copy)]
enum Role {
    Request,
    Expansion(Pos),
    MandatoryCapture,
    SyntheticEnd,
}

struct Replay<'a> {
    baseline: &'a Episode,
    variant: Variant,
    env: Env,
    sink: &'a mut dyn TraceSink,
    sequence: u64,
    coverage: Coverage,
    counters: BTreeMap<String, u64>,
    branching: BTreeMap<u32, u64>,
    accounting: Accounting,
    chain: Chain,
    // Actual successful log prefix shared with the paired native control.
    aligned: usize,
    batch: usize,
    offset: usize,
    plan_offset: u32,
    role: Role,
    end: Option<(EndCause, u32)>,
    started: Instant,
}

impl<'a> Replay<'a> {
    fn start(
        baseline: &'a Episode,
        variant: Variant,
        profile: Profile,
        sink: &'a mut dyn TraceSink,
    ) -> Result<Self> {
        let started = Instant::now();
        let key = &baseline.key;
        let cfg = key.config(&variant.design(key.study, key.max_turns))?;
        let mut env = Env::try_new(cfg, profile)?;
        env.set_trace(true);
        native::start(key, variant.id);
        let status = env.try_reset(key.seed)?;
        let mut replay = Self {
            baseline,
            variant,
            env,
            sink,
            sequence: 0,
            coverage: Coverage::default(),
            counters: BTreeMap::new(),
            branching: BTreeMap::new(),
            accounting: Accounting::default(),
            chain: Chain::default(),
            aligned: 0,
            batch: 0,
            offset: 0,
            plan_offset: 0,
            role: Role::Request,
            end: None,
            started,
        };
        replay.drain(status, None)?;
        Ok(replay)
    }

    fn scripted(&self) -> bool {
        self.variant.offers.is_none()
    }

    fn count(&mut self, field: &str) -> u64 {
        let n = self.counters.entry(field.into()).or_default();
        *n += 1;
        *n
    }

    fn event(&self, turn: u32, status: &str, a: &Fingerprint, b: &Fingerprint) -> Event {
        let key = &self.baseline.key;
        Event {
            schema: EVENT.into(),
            key: key.clone(),
            arm: self.variant.id.into(),
            sequence: self.sequence,
            turn,
            seat: key.seat,
            decision: self.coverage.decisions,
            plan: None,
            frame: None,
            parent: None,
            order_offset: self.offset as u32,
            source: Source::Boundary,
            origin: Origin::Observed,
            action: None,
            prefix_len: 0,
            index: None,
            full_rank: None,
            refused: None,
            error: None,
            before: digests(a),
            after: digests(b),
            units: vec![],
            queues: vec![],
            captures: vec![],
            resources: vec![change("state", state(a), state(b))],
            status: status.into(),
            end_cause: None,
        }
    }

    fn emit(&mut self, mut event: Event) -> Result<()> {
        event.sequence = self.sequence;
        self.sink.event(&event)?;
        self.sequence += 1;
        Ok(())
    }

    fn fail<T>(
        &mut self,
        game: &Game,
        reason: &str,
        expected: Option<&Fingerprint>,
        action: Option<&Action>,
    ) -> Result<T> {
        let actual = Fingerprint::of(game, self.baseline.key.seat);
        let mut event = self.event(game.turn, "mismatch", expected.unwrap_or(&actual), &actual);
        event.action = action.cloned();
        event.error = Some(reason.into());
        self.emit(event)?;
        Err(format!(
            "{} {:?} turn {} offset {}: {reason}",
            self.variant.id, self.baseline.key, game.turn, self.offset
        )
        .into())
    }

    // Verify the pre-state at the decision itself, before step can execute.
    // A missing or prematurely exhausted script causes Stall, never an end.
    fn pending(&mut self, game: &Game, offer: &trace::Offer) -> Result<()> {
        let key = &self.baseline.key;
        if game.current != key.seat
            || offer.turn.seat != key.seat
            || offer.turn.turn != game.turn
            || offer.turn.orders as usize != self.offset
            || offer.view.is_some() != self.variant.offers.is_some_and(Offers::from_view)
            || offer.menu != self.env.candidates()
        {
            return self.fail(game, "unexpected pending boundary", None, None);
        }
        if !self.scripted() {
            return Ok(());
        }
        let Some(turn) = self.baseline.turns.get(self.batch) else {
            return self.fail(game, "pending decision beyond sentinel", None, None);
        };
        let (before, action) = match turn.orders.get(self.offset) {
            Some(order) => (&order.before, &order.action),
            None if self.offset == turn.orders.len() && turn.fallback => {
                (&turn.after_ai, &Action::EndTurn)
            }
            _ => {
                return self.fail(
                    game,
                    "unexpected pending decision at sentinel",
                    Some(&turn.after_ai),
                    None,
                )
            }
        };
        if (turn.seat, turn.turn) != (game.current, game.turn)
            || offer.menu != std::slice::from_ref(action)
            || self.baseline.log.get(self.chain.len) != Some(&(key.seat, action.clone()))
            || self.chain.read(game, key.seat) != *before
            || (self.offset == 0 && turn.before != *before)
        {
            return self.fail(
                game,
                "E0 pre-state or script mismatch",
                Some(before),
                Some(action),
            );
        }
        Ok(())
    }

    // Compare every appended typed entry even if a later turn or summary
    // coincides. The first unequal entry permanently closes this prefix.
    fn append_log(&mut self, before: &Game, after: &Game, attempt: Option<&Attempt>) -> Result<()> {
        if !after.log.continues(&before.log) || self.chain.len != before.log.len() {
            return self.fail(before, "non-continuing reference prefix", None, None);
        }
        if self.aligned == self.chain.len {
            for (batch_offset, entry) in after.log.since(self.chain.len).enumerate() {
                let expected = self.baseline.log.get(self.aligned);
                if expected != Some(entry) {
                    if self.scripted() {
                        return self.fail(
                            after,
                            "E0 changed successful order",
                            None,
                            Some(&entry.1),
                        );
                    }
                    let seat = self.baseline.key.seat;
                    let mut event = self.event(
                        before.turn,
                        "first_log_difference",
                        &self.chain.read(before, seat),
                        &Fingerprint::of(after, seat),
                    );
                    event.seat = before.current;
                    if let Some(attempt) = attempt {
                        observed(&mut event, attempt);
                    } else {
                        event.action = Some(entry.1.clone());
                        event.source = Source::AiLog;
                        // The index identifies a successful log entry. The
                        // only states we observed still bracket the AI batch.
                        event.order_offset = u32::try_from(batch_offset)?;
                        deltas(&mut event, before, after);
                    }
                    event
                        .resources
                        .push(change("log_entry", json!(expected), json!(entry)));
                    event.resources.push(change(
                        "common_prefix",
                        json!(self.aligned),
                        json!(self.aligned),
                    ));
                    self.emit(event)?;
                    break;
                }
                self.aligned += 1;
            }
        }
        self.chain.extend(after)
    }

    fn request(&mut self, action: &Action) {
        self.count("requested");
        *self
            .coverage
            .requested
            .entry(kind_name(action).into())
            .or_default() += 1;
        if let Action::Produce { item, .. } = action {
            *self
                .coverage
                .produce
                .entry(production_label(item).into())
                .or_default() += 1;
        }
    }

    fn covered(&mut self, action: &Action) {
        *self
            .coverage
            .covered
            .entry(kind_name(action).into())
            .or_default() += 1;
    }

    fn step(&mut self, index: usize, role: Role) -> Result<()> {
        self.role = role;
        let menu_len = self.env.candidates().len();
        let action = self.env.candidates()[index].clone();
        let status = self.env.step(index)?;
        *self.branching.entry(u32::try_from(menu_len)?).or_default() += 1;
        if menu_len > 512 {
            self.count("menus_above_512");
        }
        if index >= 512 {
            self.count("chosen_beyond_512");
        }
        if self.offset >= 64 {
            self.count("orders_beyond_64");
        }
        self.drain(status, Some((index, menu_len, action)))
    }

    // Drain once per reset/step. No trace Game is retained across decisions.
    fn drain(
        &mut self,
        status: Status,
        mut submitted: Option<(usize, usize, Action)>,
    ) -> Result<()> {
        if status.truncated {
            return Err("truncated reference episode".into());
        }
        let mut events = self.env.drain_trace().into_iter();
        while let Some(event) = events.next() {
            match event {
                trace::Event::AiTurn {
                    decision,
                    before,
                    after,
                } => {
                    if submitted.is_some()
                        || u64::from(decision) != self.coverage.decisions
                        || before.current == self.baseline.key.seat
                    {
                        return self.fail(&before, "unexpected AI turn", None, None);
                    }
                    let fallback = after.winner.is_none() && after.current == before.current;
                    let end = if fallback {
                        let Some(trace::Event::Attempt(end)) = events.next() else {
                            return self.fail(&after, "missing AI fallback", None, None);
                        };
                        if end.source != trace::Source::AiFallback
                            || end.action != Action::EndTurn
                            || end.error.is_some()
                            || end.seat != before.current
                            || end.decision != decision
                            || end.order_offset.is_some()
                            || !end.before.log.continues(&after.log)
                            || end.before.log.len() != after.log.len()
                        {
                            return self.fail(
                                &end.before,
                                "invalid AI fallback",
                                None,
                                Some(&end.action),
                            );
                        }
                        Some(end)
                    } else {
                        None
                    };
                    self.ai(&before, &after, end.as_ref())?;
                }
                trace::Event::Attempt(attempt) => match attempt.source {
                    trace::Source::Learner { index, menu_len } => {
                        if submitted.take() != Some((index, menu_len, attempt.action.clone()))
                            || status.refused != attempt.error.is_some()
                            || attempt.order_offset != Some(self.offset as u32)
                        {
                            return self.fail(
                                &attempt.before,
                                "wrong scalar attempt",
                                None,
                                Some(&attempt.action),
                            );
                        }
                        self.attempt(&attempt)?;
                        self.coverage.decisions += 1;
                    }
                    trace::Source::DeadSeat
                        if submitted.is_none()
                            && !attempt.before.players[attempt.seat].alive
                            && attempt.action == Action::EndTurn
                            && attempt.order_offset.is_none() =>
                    {
                        self.count("dead_seat_ends");
                        self.attempt(&attempt)?;
                    }
                    _ => {
                        return self.fail(
                            &attempt.before,
                            "unexpected automatic order",
                            None,
                            Some(&attempt.action),
                        )
                    }
                },
                trace::Event::Advance {
                    decision,
                    cause,
                    game,
                    offer,
                } => {
                    if events.len() != 0
                        || submitted.is_some()
                        || u64::from(decision) != self.coverage.decisions
                        || game.log.len() != self.chain.len
                        || status.terminated != cause.is_some()
                    {
                        return self.fail(&game, "unexpected advance boundary", None, None);
                    }
                    match (cause, offer) {
                        (None, Some(offer)) if status.seat == Some(self.baseline.key.seat) => {
                            self.pending(&game, &offer)?
                        }
                        (Some(cause @ (EndCause::Finished | EndCause::TurnCap)), None)
                            if game.is_finished() && status.seat.is_none() =>
                        {
                            let verdict = status.outcomes.ok_or("missing Env verdict")?
                                [self.baseline.key.seat]
                                .code;
                            self.end = Some((cause, u32::try_from(verdict)?));
                        }
                        (Some(EndCause::Stall(_)), _) => {
                            return self.fail(
                                &game,
                                "unexpected pending decision at script sentinel",
                                None,
                                None,
                            )
                        }
                        _ => {
                            return self.fail(
                                &game,
                                "invalid terminal or pending boundary",
                                None,
                                None,
                            )
                        }
                    }
                    return Ok(());
                }
            }
        }
        Err("missing scalar advance trace".into())
    }

    fn ai(&mut self, before: &Game, ai: &Game, end: Option<&Attempt>) -> Result<()> {
        let seat = self.baseline.key.seat;
        let expected = self.baseline.turns.get(self.batch);
        if self.scripted()
            && expected.is_none_or(|t| {
                (t.seat, t.turn, t.fallback) != (before.current, before.turn, end.is_some())
                    || self.chain.read(before, seat) != t.before
            })
        {
            return self.fail(
                before,
                "AI pre-state or fallback mismatch",
                expected.map(|t| &t.before),
                None,
            );
        }
        self.append_log(before, ai, None)?;
        if self.scripted()
            && expected.is_none_or(|t| {
                self.chain.read(ai, seat) != t.after_ai
                    || end.is_some_and(|a| self.chain.read(&a.before, seat) != t.after_ai)
            })
        {
            return self.fail(
                ai,
                "AI post-state mismatch",
                expected.map(|t| &t.after_ai),
                None,
            );
        }
        let after = if let Some(end) = end {
            self.count("ai_fallbacks");
            self.append_log(&end.before, &end.after, Some(end))?;
            &end.after
        } else {
            ai
        };
        self.count("ai_turns");
        self.accounting.observe(before, after, seat)?;
        self.complete_batch(before, after)
    }

    fn complete_batch(&mut self, before: &Game, after: &Game) -> Result<()> {
        let seat = self.baseline.key.seat;
        let expected = self.baseline.turns.get(self.batch);
        if self.scripted() {
            if expected.is_none_or(|turn| self.chain.read(after, seat) != turn.after) {
                return self.fail(
                    after,
                    "E0 batch post-state mismatch",
                    expected.map(|t| &t.after),
                    None,
                );
            }
        } else if self.aligned == self.chain.len
            && !self.counters.contains_key("first_board_difference")
        {
            if let Some(turn) = expected {
                // Native AI notes can diverge while the board still matches.
                // Preserve that fact independently from game/fog divergence.
                let actual = self.chain.read(after, seat);
                let same = (turn.seat, turn.turn) == (before.current, before.turn)
                    && turn.after.game == actual.game
                    && turn.after.log == actual.log
                    && turn.after.log_len == actual.log_len
                    && turn.after.fog_memory == actual.fog_memory
                    && turn.after.view_without_notes == actual.view_without_notes;
                if turn.after != actual || !same {
                    let field = if same {
                        "notes_drift"
                    } else {
                        "first_board_difference"
                    };
                    if self.count(field) == 1 {
                        let mut event = self.event(before.turn, field, &turn.after, &actual);
                        event.seat = before.current;
                        self.emit(event)?;
                    }
                }
            }
        }
        self.batch += 1;
        self.offset = 0;
        Ok(())
    }

    fn attempt(&mut self, a: &Attempt) -> Result<()> {
        let seat = self.baseline.key.seat;
        let before = &*a.before;
        let after = &*a.after;
        if a.seat != seat
            || before.current != seat
            || u64::from(a.decision) != self.coverage.decisions
        {
            return self.fail(
                before,
                "wrong teacher seat or decision",
                None,
                Some(&a.action),
            );
        }
        let ended = after.current != seat || after.turn != before.turn || after.is_finished();
        let effect = match (&a.action, self.role) {
            (Action::MoveTo { unit, to }, _) => Some(movement(before, after, *unit, *to)),
            (Action::Move { unit, .. }, Role::Expansion(target)) => {
                Some(movement(before, after, *unit, target))
            }
            _ => None,
        };
        if let Some(error) = &a.error {
            if after.log.len() != before.log.len()
                || self.chain.read(before, seat) != self.chain.read(after, seat)
            {
                let mut event = self.event(
                    before.turn,
                    "mutable_refusal",
                    &self.chain.read(before, seat),
                    &Fingerprint::of(after, seat),
                );
                observed(&mut event, a);
                self.emit(event)?;
                return Err(format!(
                    "mutable refusal at {:?}, turn {}, offset {}: {error}",
                    self.baseline.key, before.turn, self.offset
                )
                .into());
            }
            self.coverage.refusals.push((before.turn, a.action.clone()));
            if self.scripted() || a.source == trace::Source::DeadSeat {
                return self.fail(
                    before,
                    &format!("refused required order: {error}"),
                    None,
                    Some(&a.action),
                );
            }
        } else if after.log.len() != before.log.len() + 1
            || after.log.last() != Some(&(a.seat, a.action.clone()))
        {
            return self.fail(after, "missing successful order", None, Some(&a.action));
        }
        if matches!(a.action, Action::MoveTo { .. }) && a.error.is_none() {
            if let Some(m) = &effect {
                if m.moved {
                    self.count("move_to_moved");
                }
                if m.advanced {
                    self.count("move_to_advanced");
                }
                self.count(if m.arrived {
                    "move_to_arrived"
                } else {
                    "move_to_short"
                });
            }
        }
        if self.scripted() {
            self.verify_order(a, ended, effect.as_ref().is_some_and(|m| m.advanced))?;
        } else {
            if let trace::Source::Learner { index, menu_len } = a.source {
                let witness = match self.role {
                    Role::Expansion(to) => {
                        if effect.as_ref().is_some_and(|m| m.arrived) && a.error.is_none() {
                            self.count("pre_advance_arrivals");
                        }
                        (self.counters["expansion_steps"] == 1)
                            .then_some(("expansion_step", Some(to)))
                    }
                    Role::MandatoryCapture => Some(("capture_fallback", None)),
                    Role::SyntheticEnd => Some(("synthetic_end", None)),
                    Role::Request => None,
                };
                if let Some((label, target)) = witness {
                    let mut post = Chain {
                        len: self.chain.len,
                        hash: self.chain.hash,
                    };
                    post.extend(after)?;
                    let mut event = self.event(
                        before.turn,
                        label,
                        &self.chain.read(before, seat),
                        &post.read(after, seat),
                    );
                    event.plan = Some(self.coverage.turns - 1);
                    observed(&mut event, a);
                    if target.is_none() {
                        event.source = Source::Fallback;
                    }
                    if let Some(to) = target {
                        event.resources.push(change(
                            "expansion",
                            json!({"offset":self.plan_offset,"target":to}),
                            json!(effect),
                        ));
                    }
                    self.emit(event)?;
                }
                let reason = if a.error.is_some() {
                    Some("refusal")
                } else if matches!(a.action, Action::MoveTo { .. })
                    && effect.as_ref().is_some_and(|m| !m.arrived)
                {
                    Some("partial_move_to")
                } else {
                    None
                };
                if let Some(reason) = reason {
                    self.gap(
                        &Request {
                            turn: before.turn,
                            offset: self.plan_offset,
                            action: &a.action,
                            index: Some(index),
                            len: menu_len,
                            masked: false,
                        },
                        reason,
                        Some(a),
                    )?;
                }
            }
            self.append_log(before, after, Some(a))?;
        }
        if matches!(
            a.action,
            Action::KeepCity { .. } | Action::RazeCity { .. } | Action::LiberateCity { .. }
        ) {
            self.count("capture_decisions");
        }
        self.accounting.observe(before, after, seat)?;
        if ended {
            self.complete_batch(before, after)?;
        } else {
            self.offset += 1;
        }
        Ok(())
    }

    fn verify_order(&mut self, a: &Attempt, ended: bool, advanced: bool) -> Result<()> {
        let seat = self.baseline.key.seat;
        let Some(turn) = self.baseline.turns.get(self.batch) else {
            return self.fail(
                &a.before,
                "order beyond final sentinel",
                None,
                Some(&a.action),
            );
        };
        let offset = self.offset;
        let (action, pre, post, fallback) = match turn.orders.get(offset) {
            Some(order) => (&order.action, &order.before, &order.after, false),
            None if turn.fallback && offset == turn.orders.len() => {
                (&Action::EndTurn, &turn.after_ai, &turn.after, true)
            }
            _ => {
                return self.fail(
                    &a.before,
                    "order beyond turn sentinel",
                    Some(&turn.after_ai),
                    Some(&a.action),
                )
            }
        };
        if (turn.seat, turn.turn) != (a.seat, a.before.turn)
            || action != &a.action
            || self.chain.read(&a.before, seat) != *pre
            || (offset == 0 && turn.before != *pre)
        {
            return self.fail(
                &a.before,
                "E0 trace pre-state mismatch",
                Some(pre),
                Some(action),
            );
        }
        self.append_log(&a.before, &a.after, Some(a))?;
        let actual = self.chain.read(&a.after, seat);
        if *post != actual || (!fallback && advanced != turn.orders[offset].move_to_advanced) {
            return self.fail(
                &a.after,
                "E0 order post-state mismatch",
                Some(post),
                Some(action),
            );
        }
        if offset == 0 {
            self.coverage.turns += 1;
        }
        if fallback {
            self.count("teacher_fallbacks");
        } else {
            self.request(action);
            self.covered(action);
            self.count("exact_applied");
            self.coverage.move_to_progress += u64::from(advanced);
        }
        self.count("verified_orders");
        let last = offset + 1 == turn.orders.len();
        if (last && !fallback && actual != turn.after_ai)
            || ended != (fallback || last && !turn.fallback)
        {
            return self.fail(
                &a.after,
                "E0 end sentinel mismatch",
                Some(&turn.after_ai),
                Some(action),
            );
        }
        if ended {
            self.count("sentinels");
        }
        if fallback
            || a.source == trace::Source::DeadSeat
            || self.sequence == 0
            || matches!(
                action,
                Action::KeepCity { .. } | Action::RazeCity { .. } | Action::LiberateCity { .. }
            )
        {
            let mut event = self.event(
                turn.turn,
                if fallback {
                    "teacher_fallback"
                } else {
                    "verified_order"
                },
                pre,
                post,
            );
            observed(&mut event, a);
            if fallback && a.source != trace::Source::DeadSeat {
                event.source = Source::Fallback;
            }
            self.emit(event)?;
        }
        Ok(())
    }

    fn menu(&self, turn: u32) -> &[Action] {
        match self.env.decision() {
            Some(ctx) if ctx.seat == self.baseline.key.seat && ctx.turn.turn == turn => {
                self.env.candidates()
            }
            _ => &[],
        }
    }

    // Retain the first witness per reason even if the trajectory later
    // rejoins. Capture the actual offer before stepping or expanding.
    fn gap(
        &mut self,
        request: &Request<'_>,
        reason: &str,
        attempt: Option<&Attempt>,
    ) -> Result<()> {
        let first = self.count(reason) == 1;
        let seat = self.baseline.key.seat;
        if reason == "unlisted" {
            // Classify every omission on a disposable copy, after the menu
            // was fixed. Retain the first of each result even after drift.
            let board = self.env.game();
            let mut copy = board.clone();
            let class = if copy.apply(seat, request.action).is_err() {
                "unlisted_refused"
            } else if matches!(*request.action,Action::MoveTo{unit,to} if !movement(board,&copy,unit,to).arrived)
            {
                "unlisted_short"
            } else {
                "unlisted_executable"
            };
            if self.count(class) > 1 {
                return Ok(());
            }
        } else if !first {
            return Ok(());
        }
        let board = attempt.map_or(self.env.game(), |attempt| &*attempt.before);
        let (probe, after) = inspect_effect(board, seat, request.action)?;
        let mut event = self.event(request.turn, reason, &probe.real.before, &probe.real.after);
        event.plan = Some(self.coverage.turns - 1);
        event.order_offset = request.offset;
        event.action = Some(request.action.clone());
        event.prefix_len = request.len;
        event.full_rank = request.index;
        if let Some(attempt) = attempt {
            observed(&mut event, attempt);
            let actual = Fingerprint::of(&attempt.after, seat);
            event.after = digests(&actual);
            event.resources[0].after = state(&actual);
            if actual != probe.real.after || attempt.error != probe.real.error {
                event.error = Some("observed attempt disagrees with clone apply".into());
                self.emit(event)?;
                return Err("observed attempt disagrees with clone apply".into());
            }
        } else {
            event.source = Source::Proposal;
            event.origin = Origin::Reconstructed;
            event.error = probe.real.error.clone();
            deltas(&mut event, board, &after);
        }
        let prior = self.baseline.log.get(self.aligned);
        event.resources.push(change(
            "prefix",
            json!({"aligned":self.aligned,"next":prior}),
            json!({"log_len":board.log.len(),"order_offset":self.offset,"masked":request.masked}),
        ));
        event
            .resources
            .push(change("clone_apply", Value::Null, json!(probe)));
        if [&probe.real, &probe.view]
            .into_iter()
            .any(|p| p.error.is_some() && p.before != p.after)
        {
            event.error = Some("mutation on refused offline apply".into());
            self.emit(event)?;
            return Err("mutation on refused offline apply".into());
        }
        self.emit(event)
    }

    fn expand(&mut self, turn: u32, source: Offers, unit: u32, to: Pos) -> Result<bool> {
        self.count("expansion_requests");
        let mut moved = false;
        while !self.menu(turn).is_empty() {
            let ctx = self.env.decision().ok_or("missing expansion decision")?;
            let Some(index) = closer_move(source.board(&ctx), self.menu(turn), unit, to) else {
                break;
            };
            let prior = self.coverage.refusals.len();
            self.count("expansion_steps");
            self.step(index, Role::Expansion(to))?;
            if self.coverage.refusals.len() != prior {
                break;
            }
            moved = true;
        }
        // The pending view alone drove the loop in F. L checks arrival
        // on the actual game after advance, solely for legacy accounting.
        self.coverage.move_to_progress += u64::from(moved);
        let arrived = moved
            && self
                .env
                .game()
                .units
                .get(&unit)
                .is_some_and(|u| u.pos == to);
        if arrived {
            self.count("expansion_arrivals");
        } else if moved {
            self.count("partial_expansions");
        }
        Ok(arrived)
    }

    fn replay(&mut self, turn: u32, offset: u32, action: &Action, source: Offers) -> Result<()> {
        self.request(action);
        let menu = self.menu(turn);
        let index = exact_index(menu, action);
        let request = Request {
            turn,
            offset,
            action,
            index,
            len: menu.len(),
            masked: !menu.is_empty()
                && self
                    .env
                    .decision()
                    .is_some_and(|ctx| ctx.turn.refused.contains(action)),
        };
        self.plan_offset = offset;
        if let Some(index) = index {
            let prior = self.coverage.refusals.len();
            self.step(index, Role::Request)?;
            if self.coverage.refusals.len() == prior {
                self.covered(action);
                self.count("exact_applied");
            } else {
                self.count("refused_requests");
            }
        } else {
            let reason = if request.len == 0 {
                "advanced"
            } else if request.masked {
                "c10_masked"
            } else {
                "unlisted"
            };
            self.gap(&request, reason, None)?;
            self.count("skipped_exact");
            if let Action::MoveTo { unit, to } = *action {
                if self.variant.expand && request.len != 0 && self.expand(turn, source, unit, to)? {
                    self.covered(action);
                }
            }
        }
        Ok(())
    }

    fn teacher_turn(&mut self, fork: &mut dyn Ai, source: Offers) -> Result<()> {
        let seat = self.baseline.key.seat;
        let mut proposal = self.env.game().clone();
        let turn = proposal.turn;
        let start = proposal.log.len();
        fork.take_turn(&mut proposal, seat);
        self.coverage.turns += 1;
        let mut requested_end = None;
        for (offset, (actor, action)) in proposal.log.since(start).enumerate() {
            if *actor != seat {
                continue;
            }
            if action == &Action::EndTurn {
                requested_end = Some(offset as u32);
                break;
            }
            self.replay(turn, offset as u32, action, source)?;
        }
        // A capture on the actual path can outlive the proposed plan. Use
        // the first offered disposition, and never count it as requested.
        while let Some(first) = self.menu(turn).first() {
            if first == &Action::EndTurn {
                break;
            }
            if !matches!(
                first,
                Action::KeepCity { .. } | Action::RazeCity { .. } | Action::LiberateCity { .. }
            ) {
                return Err("unexpected mandatory decision".into());
            }
            let prior = self.coverage.refusals.len();
            self.coverage.capture_fallbacks += 1;
            self.step(0, Role::MandatoryCapture)?;
            if self.coverage.refusals.len() != prior {
                return Err("mandatory capture refused".into());
            }
        }
        if let Some(offset) = requested_end {
            self.replay(turn, offset, &Action::EndTurn, source)?;
        } else if !self.menu(turn).is_empty() {
            self.count("synthetic_ends");
            self.step(0, Role::SyntheticEnd)?;
        }
        if !self.menu(turn).is_empty() {
            return Err("reference failed to advance teacher turn".into());
        }
        Ok(())
    }

    fn finish(mut self) -> Result<Outcome> {
        let (cause, verdict) = self.end.ok_or("missing reference terminal boundary")?;
        let game = self.env.game();
        let control = self.baseline;
        let seat = control.key.seat;
        let mut audit = std::mem::take(&mut self.accounting);
        let judge = audit.judge.as_mut().ok_or("no reference observations")?;
        judge.end(game, cause).ok_or("missing shadow verdict")?;
        let facts = judge
            .terminal_facts()
            .ok_or("missing reference provenance")?;
        let summary = native::summary(game, seat, facts);
        let provenance = native::provenance(facts);
        let terminal = Fingerprint::of(game, seat);
        let end = audit.snapshot(game, seat, game.turn, true);
        let snapshots = HORIZONS.map(|horizon| {
            audit
                .snapshots
                .iter()
                .find(|s| s.horizon == horizon)
                .cloned()
                .unwrap_or_else(|| Snapshot {
                    horizon,
                    at_risk: horizon <= game.turn.min(game.max_turns),
                    ..end.clone()
                })
        });
        let end_cause = if cause == EndCause::TurnCap {
            "turn_cap"
        } else {
            "finished"
        };
        let equal = same_summary(&summary, &control.summary);
        let same_log = self.aligned == terminal.log_len
            && self.aligned == control.log.len()
            && game.log.iter().eq(&control.log);
        let mut event = self.event(game.turn, "terminal", &control.terminal, &terminal);
        event.end_cause = Some(end_cause.into());
        event
            .resources
            .push(change("summary", json!(control.summary), json!(summary)));
        event.resources.push(change(
            "common_prefix",
            json!(control.log.get(self.aligned)),
            json!(self.aligned),
        ));
        event.captures.push(change(
            "military_provenance",
            json!(control.detail.military_provenance),
            json!(provenance),
        ));
        let count = |field: &str| self.counters.get(field).copied().unwrap_or_default();
        let error = if count("requested")
            != count("exact_applied") + count("skipped_exact") + count("refused_requests")
            || self.coverage.covered.values().sum::<u64>()
                != count("exact_applied") + count("expansion_arrivals")
        {
            Some("reference request totals disagree")
        } else if terminal.log != self.chain.hash || terminal.log_len != self.chain.len {
            Some("terminal log chain mismatch")
        } else if summary.verdict != verdict {
            Some("Env and shadow verdict mismatch")
        } else if self.scripted()
            && (count("requested") != control.detail.counters["replay_requested"]
                || count("exact_applied") != control.detail.counters["replay_applied"]
                || self.coverage.requested != control.coverage.requested
                || count("verified_orders") != count("requested") + count("teacher_fallbacks")
                || count("teacher_fallbacks") + count("ai_fallbacks")
                    != control.detail.counters["ai_fallbacks"])
        {
            Some("U and E0 request provenance mismatch")
        } else if self.scripted()
            && (!same_log
                || !equal
                || terminal != control.terminal
                || self.batch != control.turns.len()
                || self.offset != 0
                || control.detail.military_provenance != provenance
                || control.detail.end_cause != end_cause
                || control.detail.victory_type != game.victory_type.as_deref().unwrap_or_default()
                || control.detail.alive != end.alive
                || control.detail.growth != end.growth
                || control.detail.spend != end.spend
                || digest(&snapshots)? != digest(&control.detail.snapshots)?)
        {
            Some("U and E0 terminal mismatch")
        } else {
            None
        };
        if let Some(error) = error {
            event.error = Some(error.into());
            self.emit(event)?;
            return Err(format!("{error} at {:?}", control.key).into());
        }
        let mut counters = self.counters;
        for (name, value) in [
            ("summary_equal", u64::from(equal)),
            ("log_equal", u64::from(same_log)),
            ("aligned_orders", self.aligned as u64),
            ("successful_orders", terminal.log_len as u64),
            ("teacher_gold_milli", audit.gold[seat]),
            ("teacher_faith_milli", audit.faith[seat]),
            ("opponent_gold_milli", audit.gold[1 - seat]),
            ("opponent_faith_milli", audit.faith[1 - seat]),
        ] {
            counters.insert(name.into(), value);
        }
        self.sink.event(&event)?;
        Ok(Outcome {
            native: control.summary.clone(),
            native_detail: control.detail.clone(),
            ttm: summary,
            coverage: self.coverage,
            ttm_detail: Arm {
                id: self.variant.id.into(),
                victory_type: game
                    .victory_type
                    .clone()
                    .ok_or("missing reference victory")?,
                end_cause: end_cause.into(),
                military_provenance: provenance,
                alive: end.alive,
                turns: game.turn.min(game.max_turns),
                growth: end.growth,
                spend: end.spend,
                branching: self.branching.into_iter().collect(),
                overflows: 0,
                caps: 0,
                replans: 0,
                cpu_ns: 0,
                wall_ns: self.started.elapsed().as_nanos() as u64,
                counters,
                snapshots,
            },
        })
    }
}

struct Request<'a> {
    turn: u32,
    offset: u32,
    action: &'a Action,
    len: usize,
    index: Option<usize>,
    masked: bool,
}
