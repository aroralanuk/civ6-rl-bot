#![no_main]

use civvis::ai::{Ai, BasicAi};
use civvis::game::{Action, Game};
use civvis_env::config::EnvConfig;
use libfuzzer_sys::fuzz_target;

// Game is !Sync. Keep a populated board and clone it for each parsed input.
thread_local! {
    static TURN_FIVE: Game = {
        let mut game = EnvConfig::micro_duel().build(100_001).unwrap();
        let mut ais = vec![BasicAi::new(); game.players.len()];
        while game.turn < 5 {
            let seat = game.current;
            ais[seat].take_turn(&mut game, seat);
            if game.current == seat {
                game.apply(seat, &Action::EndTurn).unwrap();
            }
        }
        game
    };
}

fuzz_target!(|data: &[u8]| {
    if let Ok(action) = serde_json::from_slice::<Action>(data) {
        let mut game = TURN_FIVE.with(Game::clone);
        let _ = game.apply(game.current, &action);
    }
});
