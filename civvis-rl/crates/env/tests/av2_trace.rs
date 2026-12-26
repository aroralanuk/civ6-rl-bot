//! Scalar audit fixtures. Every fresh game goes through start() on one of
//! two fixed engineering seeds. No campaign files are needed by Rust CI.

use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::Arc;

use civvis::game::{Action, Game};
use civvis_domination::menu::{domination_profile, CapPolicy, DominationMenu};
use civvis_env::config::{
    EnvConfig,
    SeatKind::{Basic, Learner},
};
use civvis_env::env::{Env, Status, StepError};
use civvis_env::hash::{gameplay_hash, log_hash};
use civvis_env::layout::{split_rows, BatchBuffers, BatchSpec};
use civvis_env::plugin::{
    DecisionCtx, EndCause, Judge, JudgeState, MenuOutcome, MenuSource, Outcome, Profile,
};
use civvis_env::raw::raw_profile;
use civvis_env::trace::{Attempt, Event, Source};

const A: u64 = 100_123;
const B: u64 = 100_139;

fn start(env: &mut Env, seed: u64, setup: fn(&mut Game)) -> Status {
    assert!(matches!(seed, A | B));
    // With RUST_TEST_NOCAPTURE=1 the external ledger sees even an interrupted start.
    println!("av2_trace start {seed}");
    env.reset_with(seed, setup)
}

fn duel() -> EnvConfig {
    EnvConfig {
        seats: vec![Learner, Learner, Basic],
        max_turns: 3,
        ..EnvConfig::micro_duel()
    }
}

fn domination(cap_policy: CapPolicy) -> Profile {
    domination_profile(
        DominationMenu {
            cap_policy,
            autopilot: vec![],
            ..Default::default()
        },
        Default::default(),
    )
}

fn same_game(a: &Game, b: &Game) -> (u64, u64) {
    let hashes = (gameplay_hash(a), log_hash(a));
    assert_eq!(hashes, (gameplay_hash(b), log_hash(b)));
    assert_eq!(a.log, b.log);
    // Includes agent notes and fog memory omitted by gameplay_hash.
    assert!(serde_json::to_vec(a).unwrap() == serde_json::to_vec(b).unwrap());
    hashes
}

fn encoded(env: &Env, profile: &Profile) -> Vec<u8> {
    let ctx = env.decision().unwrap();
    let spec = BatchSpec {
        num_envs: 1,
        players: ctx.cfg.seats.len(),
        k_max: ctx.cfg.k_max,
        obs: profile.encoder.spec(ctx.cfg),
    };
    let mut buffers = BatchBuffers::new(&spec);
    let row = split_rows(buffers.as_mut(), &spec).unwrap().pop().unwrap();
    let menu = env.candidates();
    profile
        .encoder
        .encode(&ctx, &menu[..menu.len().min(spec.k_max)], row.obs);
    buffers
        .spatial
        .iter()
        .chain(&buffers.global)
        .chain(&buffers.cand_feats)
        .flat_map(|v| v.to_le_bytes())
        .chain(
            buffers
                .cand_id
                .iter()
                .chain(&buffers.cand_tiles)
                .flat_map(|v| v.to_le_bytes()),
        )
        .collect()
}

// Independently initialized arms. Compare after every reset and step,
// including Status's private bootstrap menu at a time limit.
struct Pair {
    off: Env,
    on: Env,
    profile: Profile,
}

impl Pair {
    fn new(
        cfg: EnvConfig,
        profile: Profile,
        seed: u64,
        setup: fn(&mut Game),
    ) -> (Self, Status, Vec<Event>) {
        let mut pair = Self {
            off: Env::new(cfg.clone(), profile.clone()),
            on: Env::new(cfg, profile.clone()),
            profile,
        };
        pair.on.set_trace(true);
        let off = start(&mut pair.off, seed, setup);
        let on = start(&mut pair.on, seed, setup);
        let events = pair.check(&off, &on);
        (pair, on, events)
    }

    fn step(&mut self, index: usize) -> (Status, Vec<Event>) {
        let action = self.off.candidates()[index].clone();
        let len = self.off.candidates().len();
        let off = self.off.step(index).unwrap();
        let on = self.on.step(index).unwrap();
        let events = self.check(&off, &on);
        let first = attempt(&events[0]);
        assert_eq!(
            first.source,
            Source::Learner {
                index,
                menu_len: len
            }
        );
        assert_eq!(first.action, action);
        assert_eq!(first.error.is_some(), on.refused);
        println!("av2_trace index {index} menu {len}");
        (on, events)
    }

    fn check(&mut self, off: &Status, on: &Status) -> Vec<Event> {
        assert_eq!(off, on);
        assert!(off
            .rewards
            .iter()
            .map(|v| v.to_bits())
            .eq(on.rewards.iter().map(|v| v.to_bits())));
        let (game_hash, log_hash) = same_game(self.off.game(), self.on.game());
        assert_eq!(self.off.candidates(), self.on.candidates());
        assert!(self.off.snapshot() == self.on.snapshot());
        assert!(self.off.drain_trace().is_empty());
        let events = self.on.drain_trace();
        assert!(self.on.drain_trace().is_empty());
        let Some(Event::Advance {
            game, cause, offer, ..
        }) = events.last()
        else {
            panic!("missing advance exit")
        };
        same_game(self.on.game(), game);
        assert_eq!(cause.is_none(), on.seat.is_some());
        assert_eq!(offer.is_some(), !on.terminated);
        if let Some(ctx) = self.on.decision() {
            let other = self.off.decision().unwrap();
            let offer = offer.as_ref().unwrap();
            assert_eq!(other.turn, ctx.turn);
            assert_eq!(&offer.turn, ctx.turn);
            assert_eq!(offer.menu, self.on.candidates());
            assert_eq!(other.view.is_some(), ctx.view.is_some());
            assert_eq!(offer.view.is_some(), ctx.view.is_some());
            if let Some(view) = ctx.view {
                same_game(other.view.unwrap(), view);
                same_game(offer.view.as_deref().unwrap(), view);
                same_game(view, &game.player_decision_view(ctx.seat));
                let bytes = encoded(&self.off, &self.profile);
                assert!(!bytes.is_empty() && bytes == encoded(&self.on, &self.profile));
                println!("av2_trace visible {} {}", game.seed, bytes.len());
            }
        }
        println!(
            "av2_trace matched {} {:?} {} {game_hash:016x} {log_hash:016x}",
            game.seed,
            cause,
            events.len()
        );
        events
    }
}

fn attempt(event: &Event) -> &Attempt {
    let Event::Attempt(attempt) = event else {
        panic!("missing observed attempt")
    };
    attempt
}

fn find(env: &Env, predicate: impl Fn(&Action) -> bool) -> usize {
    env.candidates().iter().position(predicate).unwrap()
}

#[test]
fn ai_turns_stop_before_the_next_seat_and_draw_finalization() {
    let cfg = EnvConfig {
        seats: vec![Basic; 3],
        max_turns: 1,
        ..duel()
    };
    let (_, status, events) = Pair::new(cfg, raw_profile(), B, |_| {});
    assert!(status.terminated);
    let [Event::AiTurn { before, after, .. }, Event::AiTurn {
        before: second,
        after: last,
        ..
    }, Event::Advance {
        cause: Some(EndCause::TurnCap),
        game,
        decision: 0,
        ..
    }] = &events[..]
    else {
        panic!("expected exactly two opaque AI turns and a turn-cap exit")
    };
    assert_eq!((before.current, after.current), (0, 1));
    assert!(after.log.len() > before.log.len());
    same_game(after, second);
    assert_eq!(last.turn, 2);
    assert!(!last.is_finished());
    assert!(game.is_draw());
    assert_eq!(last.log, game.log);
}

struct AutoBatch;

// Make the judge's observation cadence and empty refusal delta observable.
// It ends the episode on the next seat before that seat can issue orders.
#[derive(Clone)]
struct Applied(Vec<usize>);

impl Judge for AutoBatch {
    fn start(&self, _: &Game, _: &EnvConfig) -> Box<dyn JudgeState> {
        Box::new(Applied(Vec::new()))
    }
}

impl JudgeState for Applied {
    fn observe(&mut self, _: &Game, applied: &[(usize, Action)]) {
        self.0.push(applied.len());
    }

    fn reward(&mut self, _: &Game, _: usize) -> f32 {
        self.0.len() as f32
    }

    fn end(&mut self, game: &Game, cause: EndCause) -> Option<Vec<Outcome>> {
        if game.current == 0 {
            return None;
        }
        assert_eq!(cause, EndCause::Continuing);
        assert_eq!(self.0, [0, 1, 0, 1]);
        Some(vec![
            Outcome {
                code: 2,
                reward: 0.25
            };
            game.players.len()
        ])
    }

    fn box_clone(&self) -> Box<dyn JudgeState> {
        Box::new(self.clone())
    }
}

impl MenuSource for AutoBatch {
    fn wants_view(&self) -> bool {
        true
    }

    fn auto_actions(&self, ctx: &DecisionCtx<'_>) -> Vec<Action> {
        let found = ctx
            .view
            .unwrap()
            .legal_actions(ctx.seat)
            .into_iter()
            .find(|a| matches!(a, Action::FoundCity { .. }))
            .unwrap();
        // The first action consumes the settler. The second is now stale.
        vec![found.clone(), found]
    }

    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        DominationMenu::default().candidates(ctx, out)
    }
}

#[test]
fn automatic_refusal_uses_the_post_order_board_and_refreshes_the_view() {
    let profile = Profile {
        menu: Arc::new(AutoBatch),
        judge: Arc::new(AutoBatch),
        ..domination(CapPolicy::ForceEndTurn)
    };
    let (mut pair, status, events) = Pair::new(duel(), profile, A, |_| {});
    assert!(!status.refused);
    assert_eq!(status.rewards, [3.; 3]);
    assert_eq!(events.len(), 3);
    let first = attempt(&events[0]);
    let refused = attempt(&events[1]);
    assert_eq!(
        (first.source, refused.source),
        (Source::Automatic, Source::Automatic)
    );
    assert_eq!(first.action, refused.action);
    assert!(first.error.is_none());
    assert!(!refused.error.as_deref().unwrap().is_empty());
    assert!(first.before.cities.is_empty());
    assert_eq!(first.after.cities.len(), 1);
    same_game(&first.after, &refused.before);
    same_game(&refused.before, &refused.after);
    let ctx = pair.on.decision().unwrap();
    assert_eq!(ctx.turn.orders, 0);
    assert_eq!(ctx.turn.refused, std::slice::from_ref(&refused.action));
    assert_eq!(ctx.view.unwrap().player_city_ids(0).len(), 1);

    let (ended, events) = pair.step(0);
    assert!(ended.terminated);
    assert_eq!(ended.rewards, [4.25; 3]);
    assert!(matches!(
        &events[..],
        [
            _,
            Event::Advance {
                cause: Some(EndCause::Continuing),
                ..
            }
        ]
    ));
}

struct RefusingMenu {
    singleton: bool,
}

impl MenuSource for RefusingMenu {
    fn auto_single(&self) -> bool {
        true
    }
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        if !self.singleton {
            out.push(Action::EndTurn);
        }
        if ctx.turn.orders < ctx.cfg.order_cap {
            out.push(Action::FoundCity { unit: u32::MAX });
        }
        MenuOutcome::Ready
    }
}

#[test]
fn cap_one_refusal_is_bracketed_before_forced_end_and_ai() {
    let cfg = EnvConfig {
        seats: vec![Learner, Basic, Basic],
        order_cap: 1,
        ..duel()
    };
    let profile = Profile {
        menu: Arc::new(RefusingMenu { singleton: false }),
        ..raw_profile()
    };
    let (mut pair, _, _) = Pair::new(cfg, profile, A, |_| {});
    assert!(matches!(
        pair.on.step(2),
        Err(StepError::IndexOutOfRange { .. })
    ));
    assert!(pair.on.drain_trace().is_empty());
    let (status, events) = pair.step(1);
    assert!(status.refused);
    assert_eq!(status.rewards, [0.; 3]);
    let [_, _, Event::AiTurn {
        decision: 1,
        before,
        after,
    }, Event::Advance { decision: 1, .. }] = &events[..]
    else {
        panic!("refusal, forced end, AI and decision must be distinct")
    };
    let refused = attempt(&events[0]);
    assert_eq!(
        (refused.decision, refused.order_offset, refused.seat),
        (0, Some(0), 0)
    );
    assert!(!refused.error.as_deref().unwrap().is_empty());
    same_game(&refused.before, &refused.after);
    let forced = attempt(&events[1]);
    assert_eq!(forced.source, Source::AutoSingle);
    assert_eq!(forced.action, Action::EndTurn);
    assert_eq!((forced.decision, forced.order_offset), (1, Some(1)));
    assert!(forced.error.is_none());
    same_game(&refused.after, &forced.before);
    same_game(&forced.after, before);
    assert_eq!((before.current, after.current, after.turn), (1, 0, 2));
    same_game(after, pair.on.game());
}

#[test]
fn dead_learner_has_an_explicit_end_attempt() {
    let (_, status, events) = Pair::new(duel(), raw_profile(), B, |game| {
        game.players[0].alive = false;
    });
    let end = attempt(&events[0]);
    assert_eq!((end.source, end.seat), (Source::DeadSeat, 0));
    assert_eq!(end.action, Action::EndTurn);
    assert!(end.error.is_none());
    assert!(!end.before.players[0].alive);
    assert_ne!(status.seat, Some(0));
    assert_eq!(events.len(), 2);
}

// Prepare a genuine one-hit capital capture, including CIVVIS's private
// occupancy index, in the same way as the military verdict fixture.
fn near_capture(game: &mut Game) {
    for seat in [0, 1] {
        let found = game
            .legal_actions(seat)
            .into_iter()
            .find(|a| matches!(a, Action::FoundCity { .. }))
            .unwrap();
        game.apply(seat, &found).unwrap();
        game.apply(seat, &Action::EndTurn).unwrap();
    }
    game.players[0].met.insert(1);
    game.players[1].met.insert(0);
    let capital = game.player_city_ids(1)[0];
    let city = game.cities.get_mut(&capital).unwrap();
    city.hp = 1;
    city.wall_hp = 0;
    let warrior = game
        .units
        .values()
        .find(|u| u.owner == 0 && u.kind == "warrior")
        .unwrap()
        .id;
    let from = game
        .nbrs(game.cities[&capital].pos)
        .into_iter()
        .find(|&tile| game.unit_ids_at(tile).is_empty() && game.unit_can_traverse(warrior, tile))
        .unwrap();
    game.units.get_mut(&warrior).unwrap().pos = from;
    *game = serde_json::from_slice(&serde_json::to_vec(game).unwrap()).unwrap();
    game.apply(0, &Action::DeclareWar { player: 1 }).unwrap();
}

#[test]
fn pending_capture_at_cap_is_still_a_decision() {
    let cfg = EnvConfig {
        order_cap: 1,
        ..duel()
    };
    let profile = Profile {
        judge: domination(CapPolicy::ForceEndTurn).judge,
        ..raw_profile()
    };
    let (mut pair, _, _) = Pair::new(cfg, profile, A, near_capture);
    let city = pair.on.game().player_city_ids(1)[0];
    let target = pair.on.game().cities[&city].pos;
    let index = find(
        &pair.on,
        |a| matches!(a, Action::Attack { target: t, .. } if *t == target),
    );
    let (pending, attack) = pair.step(index);
    assert_eq!(pending.seat, Some(0));
    assert_eq!(pair.on.candidates(), [Action::KeepCity { city }]);
    assert_eq!(
        attempt(&attack[0]).after.cities[&city].captured_from,
        Some(1)
    );
    let (won, keep) = pair.step(0);
    assert_eq!(attempt(&keep[0]).order_offset, Some(1));
    assert_eq!(attempt(&keep[0]).after.cities[&city].captured_from, None);
    assert!(won.terminated && !won.truncated);
    assert!(won.rewards[0] > 0.);
    assert!(matches!(
        keep.last(),
        Some(Event::Advance {
            cause: Some(EndCause::Finished),
            ..
        })
    ));
}

#[test]
fn refused_auto_single_is_recorded_before_the_existing_panic() {
    let profile = Profile {
        menu: Arc::new(RefusingMenu { singleton: true }),
        ..raw_profile()
    };
    for enabled in [false, true] {
        let mut env = Env::new(duel(), profile.clone());
        env.set_trace(enabled);
        let panic = catch_unwind(AssertUnwindSafe(|| start(&mut env, B, |_| {}))).unwrap_err();
        assert!(panic
            .downcast_ref::<String>()
            .unwrap()
            .contains("auto-single"));
        let events = env.drain_trace();
        assert_eq!(events.len(), usize::from(enabled));
        if enabled {
            let refused = attempt(&events[0]);
            assert_eq!(refused.source, Source::AutoSingle);
            assert!(refused.error.is_some());
            same_game(&refused.before, &refused.after);
        }
    }
}

#[test]
fn reset_restore_and_fork_have_independent_buffers() {
    let mut env = Env::new(duel(), raw_profile());
    env.set_trace(true);
    start(&mut env, A, |_| {});
    let save = env.snapshot();
    let mut branch = env.try_fork().unwrap();
    assert!(branch.drain_trace().is_empty());
    branch.step(0).unwrap();
    let retained = env.drain_trace();
    assert_eq!(retained.len(), 1);
    assert_eq!(branch.drain_trace().len(), 2);
    assert_eq!(env.game().current, 0);
    branch.set_trace(false);
    assert_eq!(env.step(0).unwrap().seat, Some(1));
    assert!(env.restore(b"not a save").is_err());
    assert_eq!(env.drain_trace().len(), 2);
    env.step(0).unwrap();
    env.restore(&save).unwrap();
    assert!(env.drain_trace().is_empty());
    env.step(0).unwrap();
    assert_eq!(env.drain_trace().len(), 2);
    env.step(0).unwrap();
    start(&mut env, B, |_| {});
    let fresh = env.drain_trace();
    assert!(matches!(&fresh[..], [Event::Advance { game, decision: 0, .. }] if game.seed == B));
    assert!(
        matches!(&retained[..], [Event::Advance { game, .. }] if game.seed == A && game.current == 0)
    );
    env.set_trace(false);
    env.step(0).unwrap();
    assert!(env.drain_trace().is_empty());
}

#[test]
fn stall_at_cap_has_no_stale_decision() {
    let cfg = EnvConfig {
        order_cap: 1,
        ..duel()
    };
    let (mut pair, _, _) = Pair::new(cfg, domination(CapPolicy::Stall), A, |_| {});
    let index = find(&pair.on, |a| matches!(a, Action::FoundCity { .. }));
    let (status, events) = pair.step(index);
    assert!(status.terminated && !status.truncated);
    assert!(matches!(
        &events[..],
        [
            _,
            Event::Advance {
                cause: Some(EndCause::Stall(0)),
                offer: None,
                ..
            }
        ]
    ));
}

#[test]
fn seat_zero_preserves_indices_views_and_truncated_bootstrap() {
    check_swapped_seat(A, 0);
}

#[test]
fn seat_one_preserves_indices_views_and_truncated_bootstrap() {
    check_swapped_seat(B, 1);
}

fn check_swapped_seat(seed: u64, seat: usize) {
    let mut cfg = EnvConfig {
        seats: vec![Learner, Basic, Basic],
        order_cap: 1,
        max_decisions: 2,
        ..duel()
    };
    cfg.seats.swap(0, seat);
    let (mut pair, status, _) = Pair::new(cfg, domination(CapPolicy::ForceEndTurn), seed, |_| {});
    assert_eq!(status.seat, Some(seat));
    let index = find(&pair.on, |a| matches!(a, Action::FoundCity { .. }));
    assert_ne!(index, 0);
    let (status, events) = pair.step(index);
    assert_eq!(status.seat, Some(seat));
    let found = attempt(&events[0]);
    assert_eq!(found.seat, seat);
    assert!(found.before.player_city_ids(seat).is_empty());
    assert_eq!(found.after.player_city_ids(seat).len(), 1);
    let forced = attempt(&events[1]);
    assert_eq!(
        (forced.source, &forced.action),
        (Source::AutoSingle, &Action::EndTurn)
    );
    same_game(&found.after, &forced.before);
    assert_eq!(pair.on.candidates()[0], Action::EndTurn);
    let (status, events) = pair.step(0);
    assert!(status.truncated && !status.terminated);
    assert!(pair.on.candidates().is_empty() && pair.on.decision().is_none());
    let Some(Event::Advance {
        cause: Some(EndCause::DecisionLimit),
        offer: Some(offer),
        game,
        ..
    }) = events.last()
    else {
        panic!("expected the time-limit bootstrap")
    };
    assert_eq!(offer.menu[0], Action::EndTurn);
    assert_eq!(offer.turn.seat, seat);
    same_game(
        offer.view.as_deref().unwrap(),
        &game.player_decision_view(seat),
    );
    assert_eq!(pair.on.step(0), Err(StepError::NotAwaitingDecision));
    assert!(pair.on.drain_trace().is_empty());
}
