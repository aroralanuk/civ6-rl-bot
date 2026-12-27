//! Independent control for the four three-turn Task 28 engineering cases.
//! Use the pin's loop and its own finalizer. No Env, lab replay or judge.
#![cfg(feature = "v2-lab")]

use std::cell::RefCell;

use civvis::ai::{run_game_observed, AdvancedAi, Ai, BasicAi};
use civvis::game::Game;
use civvis_env::config::{EnvConfig, SeatKind::*};
use civvis_env::hash::{gameplay_hash, log_hash};
use civvis_ttm::lab::protocol::{digest, sha256};
use serde_json::{json, Value};

const EXPECTED: &[u8] = include_bytes!("fixtures/av2_native_paths.json");

fn snapshot(game: &Game, teacher: usize) -> Value {
    json!({
        "game": format!("fnv1a64:{:016x}", gameplay_hash(game)),
        "log": format!("fnv1a64:{:016x}", log_hash(game)),
        "visible": digest(&game.player_decision_view(teacher)).unwrap(),
    })
}

struct Batch {
    turn: u32,
    seat: usize,
    before: Value,
    after: Value,
}

// run_game_observed visits world turns only. Observe individual controller
// calls separately to distinguish the final AI batch from finish_at_turn_limit.
struct Observer<'a> {
    inner: Box<dyn Ai>,
    teacher: usize,
    batches: &'a RefCell<Vec<Batch>>,
}

impl Ai for Observer<'_> {
    fn uses_player_observation(&self) -> bool {
        self.inner.uses_player_observation()
    }
    fn take_turn(&mut self, game: &mut Game, seat: usize) {
        let turn = game.turn;
        let before = snapshot(game, self.teacher);
        self.inner.take_turn(game, seat);
        // None of these short cases needs run_game_observed's fallback.
        assert_ne!(game.current, seat, "unobserved fallback after seat {seat}");
        self.batches.borrow_mut().push(Batch {
            turn,
            seat,
            before,
            after: snapshot(game, self.teacher),
        });
    }
}

fn direct(seed: u64, seat: usize) -> Value {
    let mut config = EnvConfig {
        seats: vec![Advanced, Basic, Basic],
        max_turns: 3,
        opponents_fog_honest: true,
        ..EnvConfig::micro_duel()
    };
    config.seats.swap(0, seat);
    let mut teacher = AdvancedAi::new();
    teacher.set_fog_honest(true);
    assert!(teacher.uses_player_observation());
    let agents: [Box<dyn Ai>; 3] = [
        Box::new(teacher),
        Box::new(BasicAi::new()),
        Box::new(BasicAi::new()),
    ];
    let batches = RefCell::new(Vec::new());
    let mut ais = agents.map(|inner| Observer {
        inner,
        teacher: seat,
        batches: &batches,
    });
    ais.swap(0, seat);
    let mut turns = vec![];
    eprintln!("av2_native_paths start {seed} seat{seat}");
    let mut game = config.build(seed).unwrap();
    run_game_observed(&mut game, &mut ais, |g| turns.push(g.turn));
    assert_eq!(turns, [1, 2, 3]);
    assert!(game.winner.is_none() && game.turn == game.max_turns + 1);
    let batches = batches.borrow();
    assert_eq!(batches.len(), 6);
    let mut states = vec![batches[0].before.clone()];
    for (i, batch) in batches.iter().enumerate() {
        assert_eq!((batch.turn as usize, batch.seat), (i / 2 + 1, i % 2));
        assert_eq!(states.last().unwrap(), &batch.before);
        states.push(batch.after.clone());
    }
    let finalized = snapshot(&game, seat);
    assert_ne!(states[6]["game"], finalized["game"]);
    assert_eq!(states[6]["log"], finalized["log"]);
    states.push(finalized);
    let players = [seat, 1 - seat];
    json!({
        "seed": seed, "seat": seat, "states": states,
        "summary": {
            "winner": game.winner, "turn": game.turn, "verdict": 2,
            "score": players.map(|p| game.score(p)),
            "cities": players.map(|p| game.player_city_ids(p).len()),
            "power": players.map(|p| game.military_power(p)),
        },
    })
}

#[test]
fn three_turn_native_paths_and_finalizers_match_the_frozen_controls() {
    // Constructor keys never come from the file being checked.
    let actual = [100_123, 100_139]
        .into_iter()
        .flat_map(|seed| [0, 1].map(|seat| direct(seed, seat)))
        .collect::<Vec<_>>();
    let expected: Vec<Value> = serde_json::from_slice(EXPECTED).unwrap();
    assert_eq!(actual.len(), expected.len());
    for (path, reference) in actual.iter().zip(expected) {
        eprintln!("direct_native {path}");
        assert_eq!(path, &reference);
    }
    eprintln!("native_paths_sha256 {}", sha256(EXPECTED));
}
