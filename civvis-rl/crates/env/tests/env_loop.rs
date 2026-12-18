//! The single-env state machine against native CIVVIS (C1, C2, C3, C10).

use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use civvis::ai::{run_game, run_game_observed, AdvancedAi, Ai, BasicAi, RandomAi};
use civvis::game::{Action, Game, GameOptions, VictoryConditions};
use civvis::rng::Rng;
use civvis::setup::MapScript;
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::env::{Env, Status, StepError};
use civvis_env::hash::gameplay_hash;
use civvis_env::plugin::{
    DecisionCtx, EndCause, Judge, JudgeState, MenuOutcome, MenuSource, Outcome, Profile, TurnState,
};
use civvis_env::raw::raw_profile;
use civvis_env::seed::splitmix64;

/// The random learner's chance of taking index 0, which is EndTurn whenever it is legal.
const P_END: f64 = 0.03;
/// Separates the learner's random stream from the game's own seed.
const POLICY_SALT: u64 = 0x00C1_0CC1_5EED;

fn policy(seed: u64) -> Rng {
    Rng::new(seed ^ POLICY_SALT)
}

fn pick(rng: &mut Rng, count: usize) -> usize {
    if rng.chance(P_END) {
        0
    } else {
        rng.below(count)
    }
}

fn config(seats: [SeatKind; 3]) -> EnvConfig {
    EnvConfig {
        seats: seats.to_vec(),
        ..EnvConfig::micro_duel()
    }
}

#[test]
fn decision_view_is_reused_until_an_order_changes_the_board() {
    use std::collections::BTreeSet;

    use civvis::name::Name;

    // CIVVIS gives each decision view its own set, even on turn one
    // (game/player_view.rs:112). Keep the Arc alive across both callbacks.
    #[derive(Default)]
    struct WatchView(Mutex<Option<Arc<BTreeSet<Name>>>>);
    impl MenuSource for WatchView {
        fn wants_view(&self) -> bool {
            true
        }
        fn auto_actions(&self, ctx: &DecisionCtx<'_>) -> Vec<Action> {
            *self.0.lock().unwrap() = Some(ctx.view.unwrap().blocked_pantheons.clone());
            vec![]
        }
        fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
            let view = ctx.view.unwrap();
            if let Some(first) = self.0.lock().unwrap().take() {
                assert!(Arc::ptr_eq(&first, &view.blocked_pantheons));
            }
            assert_eq!(view.turn, ctx.game.turn);
            assert_eq!(
                view.player_city_ids(ctx.seat),
                ctx.game.player_city_ids(ctx.seat)
            );
            out.extend(view.legal_actions(ctx.seat));
            MenuOutcome::Ready
        }
    }

    let profile = Profile {
        menu: Arc::new(WatchView::default()),
        ..raw_profile()
    };
    let mut env = Env::new(
        config([SeatKind::Learner, SeatKind::Learner, SeatKind::Basic]),
        profile,
    );
    assert!(env.decision().is_none());
    env.reset(100_001);
    assert_eq!(env.decision().unwrap().turn.orders, 0);
    let found = env
        .candidates()
        .iter()
        .position(|a| matches!(a, Action::FoundCity { .. }))
        .unwrap();
    assert!(!env.step(found).unwrap().refused);
    let pending = env.decision().unwrap();
    assert_eq!(pending.turn.orders, 1);
    assert_eq!(pending.view.unwrap().player_city_ids(pending.seat).len(), 1);
    let end = env
        .candidates()
        .iter()
        .position(|a| *a == Action::EndTurn)
        .unwrap();
    assert!(!env.step(end).unwrap().refused);
    let next = env.decision().unwrap();
    assert_eq!((next.seat, next.turn.turn, next.turn.orders), (1, 1, 0));
    assert_eq!(next.view.unwrap().current, 1);
}

#[test]
fn c1_ai_only_env_matches_run_game_observed() {
    for (kind, seed) in [
        (SeatKind::Advanced, 100_010),
        (SeatKind::Basic, 100_011),
        (SeatKind::Random, 100_012),
    ] {
        let cfg = config([kind; 3]);
        let (native, native_turn_hashes) = native_observed(&cfg, kind, seed);
        let (profile, env_turn_hashes) = recording_profile();
        let mut env = Env::new(cfg, profile);
        let st = env.reset(seed);

        assert_eq!(
            *env_turn_hashes.lock().unwrap(),
            native_turn_hashes,
            "{kind:?} seed {seed}"
        );
        assert!(st.terminated && !st.truncated, "{kind:?} seed {seed}");
        assert_eq!(st.seat, None, "{kind:?} seed {seed}");
        assert!(env.candidates().is_empty(), "{kind:?} seed {seed}");
        assert_eq!(env.game().winner, native.winner, "{kind:?} seed {seed}");
        assert_eq!(
            env.game().victory_type,
            native.victory_type,
            "{kind:?} seed {seed}"
        );
        // Bit-identical even on turn-101 draws (seed 100011).
        assert_eq!(
            gameplay_hash(env.game()),
            gameplay_hash(&native),
            "{kind:?} seed {seed}"
        );
        if native.winner.is_none() {
            assert_eq!(env.game().victory_type.as_deref(), Some("draw"));
        }
    }
}

#[test]
fn c1_random_learner_matches_independent_native_loop() {
    for seed in [100_020, 100_021, 100_022] {
        let ours = drive_random(
            &mut Env::new(EnvConfig::micro_duel(), raw_profile()),
            seed,
            400,
        );
        let theirs = independent_native_loop(seed, 400);
        assert_eq!(theirs.len(), 400, "seed {seed}");
        assert_eq!(ours, theirs, "seed {seed}");
    }
}

#[test]
fn c10_refusal_is_a_noop_and_masks_the_action() {
    const SEEDS: std::ops::Range<u64> = 100_030..100_040;
    const DECISIONS: usize = 3_000;
    for seed in SEEDS {
        let mut env = Env::new(EnvConfig::micro_duel(), raw_profile());
        let mut rng = policy(seed);
        let mut status = env.reset(seed);
        for decision in 0..DECISIONS {
            if status.seat.is_none() {
                break;
            }
            let index = pick(&mut rng, env.candidates().len());
            let action = env.candidates()[index].clone();
            let before =
                matches!(action, Action::ProposeDeal { .. }).then(|| gameplay_hash(env.game()));
            status = env.step(index).unwrap();
            let Some(before) = before.filter(|_| status.refused) else {
                continue;
            };

            let at = format!("seed {seed} decision {decision}: {action:?}");
            assert_eq!(gameplay_hash(env.game()), before, "{at}");
            assert!(!env.candidates().contains(&action), "{at}");
            assert_eq!(status.seat, Some(0), "{at}");
            assert!(!status.terminated && !status.truncated, "{at}");
            assert!(status.rewards.iter().all(|reward| *reward == 0.0), "{at}");
            println!("refused propose_deal at {at}");
            return;
        }
    }
    panic!("no refused propose_deal within {DECISIONS} random decisions on seeds {SEEDS:?}");
}

#[test]
fn c3_turn_cap_is_a_terminal_draw() {
    let seed = 100_011;
    let cfg = config([SeatKind::Basic; 3]);
    let mut native = Game::new_with(cfg.game_options(seed));
    let mut fleet = BasicAi::fleet(&native);
    run_game(&mut native, &mut fleet);

    let mut env = Env::new(cfg, raw_profile());
    let st = env.reset(seed);
    let g = env.game();
    assert!(st.terminated && !st.truncated);
    assert_eq!(g.turn, 101);
    assert_eq!(g.winner, None);
    assert_eq!(g.victory_type.as_deref(), Some("draw"));
    assert!(g.is_finished());
    assert_eq!(gameplay_hash(g), gameplay_hash(&native));
    assert_eq!(st.rewards, [0.0; 3]);

    // The same finalisation runs when a learner's own EndTurn crosses the cap.
    let mut cfg = EnvConfig::micro_duel();
    cfg.max_turns = 3;
    let mut env = Env::new(cfg, raw_profile());
    let mut st = env.reset(seed);
    while st.seat.is_some() {
        assert_eq!(env.candidates()[0], Action::EndTurn);
        st = env.step(0).unwrap();
    }
    let g = env.game();
    assert!(st.terminated && !st.truncated);
    assert_eq!(g.turn, 4);
    assert_eq!(g.victory_type.as_deref(), Some("draw"));
    assert!(g.is_finished());
    assert_eq!(st.rewards, [0.0; 3]);
}

#[test]
fn c3_max_decisions_truncates() {
    let seed = 100_040;
    let cfg = EnvConfig {
        max_decisions: 50,
        ..EnvConfig::micro_duel()
    };
    let mut env = Env::new(cfg, raw_profile());
    let mut rng = policy(seed);
    let mut status = env.reset(seed);
    for decision in 1..=50 {
        assert_eq!(status.seat, Some(0), "decision {decision} was not offered");
        status = env.step(pick(&mut rng, env.candidates().len())).unwrap();
        assert!(!status.terminated, "decision {decision}");
        assert_eq!(status.truncated, decision == 50, "decision {decision}");
    }
    assert!(env.decision().is_none());
    assert_eq!(status.seat, None);
    assert!(env.candidates().is_empty());
    assert!(matches!(env.step(0), Err(StepError::NotAwaitingDecision)));
}

#[test]
fn c2_only_learner_seats_yield() {
    let seed = 100_050;
    let mut env = Env::new(
        config([SeatKind::Learner, SeatKind::Basic, SeatKind::Basic]),
        raw_profile(),
    );
    let mut rng = policy(seed);
    let mut status = env.reset(seed);
    for decision in 0..300 {
        assert_eq!(status.seat, Some(0), "decision {decision}");
        assert_eq!(env.game().current, 0, "decision {decision}");
        status = env.step(pick(&mut rng, env.candidates().len())).unwrap();
    }
    assert_eq!(status.seat, Some(0));

    // Free Cities stays dormant until a city revolts, so only seat 1 must act.
    let g = env.game();
    assert!(g.turn > 1, "the AI seats never played");
    assert!(g.log.iter().any(|(actor, _)| *actor == 1));
}

#[test]
fn eliminated_learner_ends_episode() {
    // A loyalty flip at the start of seat 0's own turn 65 kills it; seat 1 wins.
    let (env, status) = passive_learner_eliminated(100_100, 250);
    assert_eq!(env.game().winner, Some(1));
    assert_eq!(status.rewards, [-1.0, 1.0, 0.0]);
    // Seat 0 dies at its own turn start on turn 84, and the game runs on to a
    // turn-cap draw inside that same step: still a loss for the dead seat.
    let (env, status) = passive_learner_eliminated(100_139, 100);
    let g = env.game();
    assert_eq!((g.winner, g.victory_type.as_deref()), (None, Some("draw")));
    assert_eq!(status.rewards, [-1.0, 0.0, 0.0]);
}

/// Found the first capital and hand control to a second learner with no auto actions.
struct FoundAndPass;

impl MenuSource for FoundAndPass {
    fn auto_actions(&self, ctx: &DecisionCtx<'_>) -> Vec<Action> {
        if ctx.seat != 0 {
            return vec![];
        }
        let found = ctx
            .game
            .legal_actions(0)
            .into_iter()
            .find(|a| matches!(a, Action::FoundCity { .. }))
            .expect("initial settler can found a city");
        vec![found, Action::EndTurn]
    }

    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        raw_profile().menu.candidates(ctx, out)
    }
}

#[derive(Clone)]
struct Observations(std::sync::mpsc::Sender<(usize, usize, usize)>);

impl Judge for Observations {
    fn start(&self, _: &Game, _: &EnvConfig) -> Box<dyn JudgeState> {
        Box::new(self.clone())
    }
}

impl JudgeState for Observations {
    fn observe(&mut self, g: &Game, applied: &[(usize, Action)]) {
        self.0
            .send((g.current, g.cities.len(), applied.len()))
            .unwrap();
    }

    fn end(&mut self, _: &Game, _: EndCause) -> Option<Vec<Outcome>> {
        None
    }

    fn box_clone(&self) -> Box<dyn JudgeState> {
        Box::new(self.clone())
    }
}

#[test]
fn judge_observes_each_automatic_action_once() {
    let (tx, rx) = std::sync::mpsc::channel();
    let profile = Profile {
        menu: Arc::new(FoundAndPass),
        judge: Arc::new(Observations(tx)),
        ..raw_profile()
    };
    let cfg = config([SeatKind::Learner, SeatKind::Learner, SeatKind::Basic]);
    let mut env = Env::new(cfg, profile);
    assert_eq!(env.reset(100_001).seat, Some(1));
    // (current seat, city count, new log entries) at reset, FoundCity, EndTurn.
    assert_eq!(
        rx.try_iter().collect::<Vec<_>>(),
        [(0, 0, 0), (0, 1, 1), (1, 1, 1)]
    );
}

/// Offers one action CIVVIS always refuses, to be applied without asking.
struct LoneRefusedMenu;

impl MenuSource for LoneRefusedMenu {
    fn auto_single(&self) -> bool {
        true
    }

    fn candidates(&self, _ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        out.push(Action::FoundCity { unit: u32::MAX });
        MenuOutcome::Ready
    }
}

#[test]
fn refused_auto_single_candidate_panics_instead_of_looping() {
    let profile = Profile {
        menu: Arc::new(LoneRefusedMenu),
        ..raw_profile()
    };
    let cfg = config([SeatKind::Learner, SeatKind::Basic, SeatKind::Basic]);
    let worker = std::thread::spawn(move || Env::new(cfg, profile).reset(100_070));
    // A hang cannot be caught by the batched pool's catch_unwind (C11); a panic can.
    let deadline = Instant::now() + Duration::from_secs(5);
    while !worker.is_finished() {
        assert!(
            Instant::now() < deadline,
            "advance() keeps re-applying a refused auto-single candidate"
        );
        std::thread::sleep(Duration::from_millis(10));
    }
    let panic = worker
        .join()
        .expect_err("a refused auto-single candidate must panic");
    let message = panic.downcast_ref::<String>().map_or("", String::as_str);
    assert!(message.contains("auto-single"), "{message}");
}

#[test]
fn all_refused_turn_still_offers_end_turn() {
    let cfg = EnvConfig::micro_duel();
    let mut env = Env::new(cfg.clone(), raw_profile());
    env.reset(100_060);
    let game = env.game();
    let orders: Vec<Action> = game
        .legal_actions(0)
        .into_iter()
        .filter(|action| *action != Action::EndTurn)
        .collect();
    let refused = orders.len() as u32;
    assert!(refused > 0 && refused < cfg.order_cap);

    let menu = raw_profile().menu;
    let candidates = |turn: TurnState| {
        let ctx = DecisionCtx {
            game,
            view: None,
            seat: 0,
            turn: &turn,
            cfg: &cfg,
        };
        let mut out = Vec::new();
        let outcome = menu.candidates(&ctx, &mut out);
        (outcome, out)
    };
    let fresh = TurnState {
        seat: 0,
        turn: game.turn,
        ..TurnState::default()
    };

    let full: Vec<Action> = std::iter::once(Action::EndTurn)
        .chain(orders.iter().cloned())
        .collect();
    assert_eq!(candidates(fresh.clone()), (MenuOutcome::Ready, full));
    let all_refused = TurnState {
        orders: refused,
        refused: orders,
        ..fresh.clone()
    };
    assert_eq!(
        candidates(all_refused),
        (MenuOutcome::Ready, vec![Action::EndTurn])
    );
    let capped = TurnState {
        orders: cfg.order_cap,
        ..fresh
    };
    assert_eq!(
        candidates(capped),
        (MenuOutcome::Ready, vec![Action::EndTurn])
    );
}

/// `run_game_observed` (`src/ai.rs:848-873`) with every seat played by `kind`;
/// its observer records the gameplay hash at the start of every turn.
fn native_observed(cfg: &EnvConfig, kind: SeatKind, seed: u64) -> (Game, Vec<u64>) {
    fn observed<A: Ai>(mut game: Game, mut fleet: Vec<A>) -> (Game, Vec<u64>) {
        let mut hashes = Vec::new();
        run_game_observed(&mut game, &mut fleet, |g| hashes.push(gameplay_hash(g)));
        (game, hashes)
    }

    let game = Game::new_with(cfg.game_options(seed));
    match kind {
        SeatKind::Advanced => {
            let fleet = AdvancedAi::fleet(&game);
            observed(game, fleet)
        }
        SeatKind::Basic => {
            let fleet = BasicAi::fleet(&game);
            observed(game, fleet)
        }
        SeatKind::Random => {
            let fleet = (0..game.players.len())
                .map(|seat| RandomAi::new(splitmix64(seed ^ cfg.opponent_seed_salt ^ seat as u64)))
                .collect();
            observed(game, fleet)
        }
        SeatKind::Learner => unreachable!("native CIVVIS has no learner seat"),
    }
}

/// The raw profile with a judge that records the gameplay hash at the start of
/// every turn the native loop plays.
fn recording_profile() -> (Profile, Arc<Mutex<Vec<u64>>>) {
    let hashes = Arc::new(Mutex::new(Vec::new()));
    let raw = raw_profile();
    let judge = TurnHashes {
        raw: Arc::clone(&raw.judge),
        hashes: Arc::clone(&hashes),
    };
    let profile = Profile {
        judge: Arc::new(judge),
        ..raw
    };
    (profile, hashes)
}

struct TurnHashes {
    raw: Arc<dyn Judge>,
    hashes: Arc<Mutex<Vec<u64>>>,
}

struct TurnHashState {
    raw: Box<dyn JudgeState>,
    hashes: Arc<Mutex<Vec<u64>>>,
    last_turn: Option<u32>,
}

impl Judge for TurnHashes {
    fn start(&self, g: &Game, cfg: &EnvConfig) -> Box<dyn JudgeState> {
        Box::new(TurnHashState {
            raw: self.raw.start(g, cfg),
            hashes: Arc::clone(&self.hashes),
            last_turn: None,
        })
    }
}

impl JudgeState for TurnHashState {
    fn observe(&mut self, g: &Game, applied: &[(usize, Action)]) {
        // The native loop's condition and new-turn check (`src/ai.rs:858-863`).
        if g.winner.is_none() && g.turn <= g.max_turns && self.last_turn != Some(g.turn) {
            self.last_turn = Some(g.turn);
            self.hashes.lock().unwrap().push(gameplay_hash(g));
        }
        self.raw.observe(g, applied);
    }

    fn end(&mut self, g: &Game, cause: EndCause) -> Option<Vec<Outcome>> {
        self.raw.end(g, cause)
    }

    fn box_clone(&self) -> Box<dyn JudgeState> {
        Box::new(TurnHashState {
            raw: self.raw.box_clone(),
            hashes: Arc::clone(&self.hashes),
            last_turn: self.last_turn,
        })
    }
}

/// Plays up to `decisions` random learner decisions, returning the gameplay
/// hash after each step.
fn drive_random(env: &mut Env, seed: u64, decisions: usize) -> Vec<u64> {
    let mut rng = policy(seed);
    let mut status = env.reset(seed);
    let mut hashes = Vec::new();
    while status.seat.is_some() && hashes.len() < decisions {
        status = env.step(pick(&mut rng, env.candidates().len())).unwrap();
        hashes.push(gameplay_hash(env.game()));
    }
    hashes
}

/// The learner loop written against `civvis` alone: a hand-built Micro-Duel,
/// seat 0 picking from the raw menu, AdvancedAi on every other seat.
fn independent_native_loop(seed: u64, decisions: usize) -> Vec<u64> {
    const ORDER_CAP: u32 = 64;
    let mut options = GameOptions::new(2, 28, 18, seed, 100, 0);
    options.barbarians = false;
    options.map_script = MapScript::Pangaea;
    options.speed = "online".into();
    options.civs = vec!["Rome".into(), "Rome".into()];
    options.victory_conditions = VictoryConditions::parse("domination").unwrap();
    let mut game = Game::new_with(options);
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    let mut ais = AdvancedAi::fleet(&game);
    let mut rng = policy(seed);

    let mut hashes = Vec::new();
    let mut learner_turn = 0;
    let mut orders = 0;
    let mut refused: Vec<Action> = Vec::new();
    play_ai_seats(&mut game, &mut ais);
    while !game.is_finished() && hashes.len() < decisions {
        if learner_turn != game.turn {
            learner_turn = game.turn;
            orders = 0;
            refused.clear();
        }
        let legal = game.legal_actions(0);
        let menu: Vec<Action> = if !legal.contains(&Action::EndTurn) {
            legal // a pending capture menu
        } else if orders >= ORDER_CAP {
            vec![Action::EndTurn]
        } else {
            std::iter::once(Action::EndTurn)
                .chain(
                    legal
                        .into_iter()
                        .filter(|action| *action != Action::EndTurn && !refused.contains(action)),
                )
                .collect()
        };
        let action = menu[pick(&mut rng, menu.len())].clone();
        orders += 1;
        if game.apply(0, &action).is_err() {
            refused.push(action);
        }
        play_ai_seats(&mut game, &mut ais);
        hashes.push(gameplay_hash(&game));
    }
    hashes
}

/// Runs every seat but 0 as `run_game_observed` does (`src/ai.rs:859-870`),
/// finalising the turn cap as native `run_game` would (`src/ai.rs:871`). An
/// eliminated seat 0 only ends its turn.
fn play_ai_seats(game: &mut Game, ais: &mut [AdvancedAi]) {
    while game.winner.is_none()
        && game.turn <= game.max_turns
        && (game.current != 0 || !game.players[0].alive)
    {
        let pid = game.current;
        if pid != 0 {
            ais[pid].take_turn(game, pid);
        }
        if game.winner.is_none() && game.current == pid {
            let _ = game.apply(pid, &Action::EndTurn);
        }
    }
    if game.winner.is_none() && game.turn > game.max_turns {
        run_game::<BasicAi>(game, &mut []);
        game.set_fog_memory(true);
    }
}

/// Seat 0 founds its capital on turn 1 and then always ends its turn until the
/// episode ends. Asserts that it was alive and holding its capital at every
/// decision, and that it is dead after the terminating step.
fn passive_learner_eliminated(seed: u64, max_turns: u32) -> (Env, Status) {
    let mut cfg = config([SeatKind::Learner, SeatKind::Advanced, SeatKind::Advanced]);
    cfg.max_turns = max_turns;
    let mut env = Env::new(cfg, raw_profile());
    env.reset(seed);
    let found = env
        .candidates()
        .iter()
        .position(|action| matches!(action, Action::FoundCity { .. }))
        .unwrap_or_else(|| panic!("seed {seed}: no FoundCity on turn 1"));
    let mut status = env.step(found).unwrap();
    let capital = *env
        .game()
        .player_city_ids(0)
        .first()
        .unwrap_or_else(|| panic!("seed {seed}: FoundCity founded no city"));
    let capital_owner = |game: &Game| game.cities.get(&capital).map(|city| city.owner);

    while status.seat.is_some() {
        let g = env.game();
        let at = format!("seed {seed} turn {}", g.turn);
        assert_eq!(status.seat, Some(0), "{at}");
        assert!(!status.terminated && !status.truncated, "{at}");
        assert!(
            g.players[0].alive,
            "{at}: a dead seat was offered a decision"
        );
        assert_eq!(capital_owner(g), Some(0), "{at}: the capital fell earlier");
        assert_eq!(env.candidates().first(), Some(&Action::EndTurn), "{at}");
        status = env.step(0).unwrap();
    }
    let g = env.game();
    assert!(!g.players[0].alive, "seed {seed}: the learner survived");
    assert_ne!(capital_owner(g), Some(0), "seed {seed}");
    assert!(status.terminated && !status.truncated, "seed {seed}");
    assert!(env.candidates().is_empty(), "seed {seed}");
    (env, status)
}
