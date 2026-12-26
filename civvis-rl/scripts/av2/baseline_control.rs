//! Standalone Task 24 driver. Compiled by baseline.py against clean BASE rlibs.
#![forbid(unsafe_code)]

mod baseline_factors;
mod baseline_menu;

use baseline_factors::Factor;
use baseline_menu::Menu;
use civvis::ai::{AdvancedAi, Ai, BasicAi};
use civvis::game::{Action, Game};
use civvis_domination::verdict::DominationJudge;
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::hash::{finish_turn_cap, gameplay_hash, log_hash};
use civvis_env::plugin::{EndCause, JudgeState};
use serde_json::{json, Value};

fn teacher() -> Box<dyn Ai + Send> {
    let mut ai = AdvancedAi::new();
    ai.set_fog_honest(true);
    assert!(ai.uses_player_observation());
    Box::new(ai)
}

fn outcome(game: &Game, seat: usize, verdict: i8) -> Value {
    let ids = [seat, 1 - seat];
    json!({
        "ttm": {
            "winner": game.winner, "turn": game.turn, "verdict": verdict,
            "score": ids.map(|s| game.score(s)),
            "cities": ids.map(|s| game.player_city_ids(s).len()),
            "power": ids.map(|s| game.military_power(s)),
        },
        "rules_fingerprint": game.rules.source_fingerprint(),
        "hashes": {"gameplay": gameplay_hash(game), "log": log_hash(game)},
    })
}

fn full_log(cfg: EnvConfig, seed: u64, seat: usize, factor: Factor) -> Value {
    let mut game = cfg.build(seed).unwrap();
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    let mut judge = DominationJudge::default().start_episode(&game);
    judge.observe(&game, &[]);
    let mut planner = teacher();
    let mut rivals = [BasicAi::new(), BasicAi::new(), BasicAi::new()];
    for ai in &mut rivals {
        ai.set_fog_honest(true);
    }
    let (mut orders, mut skipped, mut refused, mut substitutions) = (0, 0, 0, 0);
    while !game.is_finished() && game.turn <= game.max_turns {
        let start = game.log.len();
        let current = game.current;
        if current == seat {
            let mut proposal = game.clone();
            let mut fork = planner.fork().unwrap();
            fork.take_turn(&mut proposal, seat);
            // Retain the speculative state even if this turn subsequently diverges.
            planner = fork;
            let mut produced = Vec::new();
            for (actor, request) in proposal.log.since(start) {
                if *actor != seat {
                    continue;
                }
                orders += 1;
                let Some(action) = factor.select(&game, seat, &produced, request) else {
                    skipped += 1;
                    continue;
                };
                if action != *request {
                    substitutions += 1;
                }
                if game.apply(seat, &action).is_err() {
                    refused += 1;
                } else if let Action::Produce { city, .. } = action {
                    produced.push(city);
                }
                if action == Action::EndTurn {
                    break;
                }
            }
        } else {
            rivals[current].take_turn(&mut game, current);
        }
        if game.winner.is_none() && game.current == current {
            game.apply(current, &Action::EndTurn).unwrap();
        }
        judge.observe(&game, &game.log.since(start).cloned().collect::<Vec<_>>());
    }
    let cause = if game.is_finished() {
        EndCause::Finished
    } else {
        EndCause::TurnCap
    };
    finish_turn_cap(&mut game, true);
    let mut row = outcome(&game, seat, judge.end(&game, cause).unwrap()[seat].code);
    row["orders"] = json!(orders);
    row["skipped"] = json!(skipped);
    row["refused"] = json!(refused);
    row["substitutions"] = json!(substitutions);
    row
}

fn run() {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [arm, map, player, tracing] = args.as_slice() else {
        panic!("expected condition seed seat trace-on/off")
    };
    let seed = map.parse::<u64>().unwrap();
    let seat = player.parse::<usize>().unwrap();
    assert!((10000..10050).contains(&seed) && seat < 2);
    let witness = (arm.as_str(), seed, seat) == ("trace", 10028, 1);
    let detail = match tracing.as_str() {
        "off" => false,
        "on" if witness => true,
        _ => panic!("unregistered trace"),
    };
    let mut cfg = EnvConfig::micro_duel();
    cfg.seats = vec![SeatKind::Advanced, SeatKind::Basic, SeatKind::Basic];
    cfg.seats.swap(0, seat);
    cfg.max_turns = 250;
    cfg.opponents_fog_honest = true;
    assert_eq!(
        (
            cfg.k_max,
            cfg.order_cap,
            cfg.max_decisions,
            cfg.opponent_seed_salt
        ),
        (512, 64, 0, 0)
    );
    let mut row = if let Some(factor) = Factor::parse(arm) {
        full_log(cfg, seed, seat, factor)
    } else {
        let menu = Menu::parse(arm);
        cfg.seats[seat] = SeatKind::Learner;
        menu.play(cfg, seed, seat, witness, detail)
    };
    row["condition"] = json!(arm);
    row["seed"] = json!(seed);
    row["seat"] = json!(seat);
    println!("{row}");
}

fn main() {
    std::thread::Builder::new()
        .stack_size(32 << 20)
        .spawn(run)
        .unwrap()
        .join()
        .unwrap();
}
