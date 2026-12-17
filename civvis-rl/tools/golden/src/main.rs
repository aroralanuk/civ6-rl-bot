//! Native CIVVIS oracle. Keep setup, play and hashing independent of civvis-env.
#![forbid(unsafe_code)]

use std::fmt::Write;
use std::process::ExitCode;

use civvis::ai::{run_game, AdvancedAi, Ai, BasicAi, RandomAi};
use civvis::game::{is_agent_note, Action, Game, GameOptions, VictoryConditions};
use civvis::rng::Rng;
use civvis::setup::MapScript;
use serde_json::{json, Value};

mod cli;

const PIN: &str = include_str!("../../../../manifests/civvis_pin.txt");
const POLICY_SALT: u64 = 0x00C1_0CC1_5EED;
const P_END: f64 = 0.06;
const ORDER_CAP: usize = 64;

fn micro_duel(seed: u64) -> Game {
    let mut options = GameOptions::new(2, 28, 18, seed, 100, 0);
    options.barbarians = false;
    options.map_script = MapScript::Pangaea;
    options.speed = "online".into();
    options.civs = vec!["Rome".into(), "Rome".into()];
    options.victory_conditions = VictoryConditions::parse("domination").unwrap();
    let mut game = Game::new_with(options);
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    game
}

/// C14: FNV-1a over the game without agent notes or fog memory.
fn oracle_hash(game: &Game) -> u64 {
    let mut state = serde_json::to_value(game).expect("serialize native game");
    for player in state["players"].as_array_mut().expect("player list") {
        let fields = player.as_object_mut().expect("player object");
        for key in [
            "remembered_cities",
            "remembered_tiles",
            "turn_units",
            "turn_visible",
        ] {
            fields.remove(key);
        }
        fields["counters"]
            .as_object_mut()
            .expect("player counters")
            .retain(|key, _| !is_agent_note(key));
    }
    let mut hash = 0xcbf2_9ce4_8422_2325_u64;
    for byte in serde_json::to_vec(&state).unwrap() {
        hash ^= u64::from(byte);
        hash = hash.wrapping_mul(0x0100_0000_01b3);
    }
    hash
}

/// First output of SplitMix64, as in CIVVIS Rng::new (C5).
fn splitmix64(seed: u64) -> u64 {
    let mut z = seed.wrapping_add(0x9e37_79b9_7f4a_7c15);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    z ^ (z >> 31)
}

#[derive(Clone, Copy)]
enum Opponent {
    Advanced,
    Basic,
    Random,
}

impl Opponent {
    fn name(self) -> &'static str {
        match self {
            Self::Advanced => "advanced",
            Self::Basic => "basic",
            Self::Random => "random",
        }
    }

    fn controller(self, seed: u64, seat: usize) -> Box<dyn Ai> {
        match self {
            Self::Advanced => Box::new(AdvancedAi::new()),
            Self::Basic => Box::new(BasicAi::new()),
            Self::Random => Box::new(RandomAi::new(splitmix64(seed ^ seat as u64))),
        }
    }
}

/// Follow run_game_observed up to the next living learner decision or end.
/// Report whether we applied EndTurn for an eliminated learner.
fn advance(game: &mut Game, ais: &mut [Box<dyn Ai>]) -> Result<bool, String> {
    let mut skipped_dead = false;
    while !game.is_finished() && game.turn <= game.max_turns {
        let seat = game.current;
        if seat == 0 {
            if game.players[0].alive {
                break;
            }
            skipped_dead = true;
        } else {
            ais[seat].take_turn(game, seat);
        }
        if game.winner.is_none() && game.current == seat {
            game.apply(seat, &Action::EndTurn)
                .map_err(|e| format!("turn {} seat {seat} refused EndTurn: {e}", game.turn))?;
        }
    }
    if game.winner.is_none() && game.turn > game.max_turns {
        run_game::<BasicAi>(game, &mut []);
        game.set_fog_memory(true);
    }
    Ok(skipped_dead)
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Policy {
    Random,
    Passive,
}

#[derive(Default)]
struct LearnerTurn {
    orders: usize,
    refused: Vec<Action>,
}

impl LearnerTurn {
    fn random_action(&self, game: &Game, rng: &mut Rng) -> Result<Action, String> {
        let mut legal = game.legal_actions(0);
        // EndTurn is last except in mandatory capture menus, where it is
        // illegal even after the order cap (src/game/actions/legal.rs).
        if legal.pop_if(|a| *a == Action::EndTurn).is_some() {
            legal.retain(|a| !self.refused.contains(a));
            if legal.is_empty() || self.orders >= ORDER_CAP || rng.chance(P_END) {
                return Ok(Action::EndTurn);
            }
        }
        if legal.is_empty() {
            return Err(format!("turn {}: empty native menu", game.turn));
        }
        Ok(legal.swap_remove(rng.below(legal.len())))
    }
}

struct Scenario {
    seed: u64,
    opponent: Opponent,
    policy: Policy,
}

impl Scenario {
    fn filename(&self) -> String {
        let suffix = if self.policy == Policy::Passive {
            "_passive"
        } else {
            ""
        };
        format!(
            "micro_duel_{}_{}{suffix}.jsonl",
            self.seed,
            self.opponent.name()
        )
    }

    fn header(&self) -> Value {
        let mut header = json!({
            "config": "micro_duel", "civvis_commit": PIN.trim(),
            "seed": self.seed, "opponent": self.opponent.name(),
        });
        match self.policy {
            Policy::Passive => header["policy"] = json!("passive"),
            Policy::Random => {
                header["policy"] = json!("random");
                header["rng"] = json!(format!("0x{POLICY_SALT:012X}"));
                header["p_end"] = json!(P_END);
            }
        }
        header
    }

    fn generate(&self) -> Result<String, String> {
        let mut game = micro_duel(self.seed);
        let mut ais: Vec<_> = (0..game.players.len())
            .map(|seat| self.opponent.controller(self.seed, seat))
            .collect();
        let mut rng = Rng::new(self.seed ^ POLICY_SALT);
        let mut trace = format!("{}\n", self.header());
        let mut turn = LearnerTurn::default();
        let mut skipped_dead = advance(&mut game, &mut ais)?;
        let mut i = 0_u32;
        while !game.is_finished() {
            let action = match self.policy {
                Policy::Random => turn.random_action(&game, &mut rng)?,
                Policy::Passive if i == 0 => game
                    .legal_actions(0)
                    .into_iter()
                    .find(|a| matches!(a, Action::FoundCity { .. }))
                    .ok_or("passive learner cannot found its capital")?,
                Policy::Passive => Action::EndTurn,
            };
            let before = game.turn;
            turn.orders += 1;
            if let Err(e) = game.apply(0, &action) {
                if self.policy == Policy::Passive
                    || matches!(
                        action,
                        Action::EndTurn | Action::KeepCity { .. } | Action::RazeCity { .. }
                    )
                {
                    return Err(format!(
                        "decision {i} turn {before} refused {action:?}: {e}"
                    ));
                }
                turn.refused.push(action.clone());
            }
            skipped_dead |= advance(&mut game, &mut ais)?;
            if game.turn != before {
                turn = LearnerTurn::default();
            }
            let row =
                json!({"i": i, "action": action, "hash": format!("{:016x}", oracle_hash(&game))});
            writeln!(trace, "{row}").unwrap();
            i += 1;
        }
        if self.policy == Policy::Passive && !skipped_dead {
            return Err("passive trace never applied EndTurn for a dead learner".into());
        }
        let footer = json!({"end": {
            "turn": game.turn, "winner": game.winner, "victory_type": game.victory_type,
            "hash": format!("{:016x}", oracle_hash(&game)),
        }});
        writeln!(trace, "{footer}").unwrap();
        Ok(trace)
    }
}

fn run() -> Result<(), String> {
    if let Some((key, _)) =
        std::env::vars_os().find(|(k, _)| k.as_encoded_bytes().starts_with(b"CIVVIS_"))
    {
        return Err(format!("unset {key:?} to generate deterministic traces"));
    }
    let (out, scenarios) = cli::parse_args(std::env::args().skip(1))?;
    std::fs::create_dir_all(&out).map_err(|e| format!("create {}: {e}", out.display()))?;
    for scenario in scenarios {
        let path = out.join(scenario.filename());
        let text = scenario
            .generate()
            .map_err(|e| format!("{}: {e}", path.display()))?;
        std::fs::write(&path, text).map_err(|e| format!("write {}: {e}", path.display()))?;
        println!("{}", path.display());
    }
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("civvis-golden: {error}");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn oracle_hash_agrees() {
        let mut game = micro_duel(100_001);
        let check = |g: &Game| {
            assert_eq!(oracle_hash(g), civvis_env::hash::gameplay_hash(g));
        };
        check(&game);
        game.players[0].counters.insert("commit:made".into(), 1);
        game.apply(0, &Action::EndTurn).unwrap();
        check(&game);
        game.players[1]
            .counters
            .insert("goody_huts_claimed".into(), 1);
        game.apply(1, &Action::EndTurn).unwrap();
        check(&game);
    }
}
