#![no_main]

use civvis::ai::{Ai, BasicAi};
use civvis::game::{Action, Game};
use civvis_env::config::EnvConfig;
use civvis_env::hash::gameplay_hash;
use libfuzzer_sys::fuzz_target;

// Game is !Sync. Keep a populated board and clone it for each parsed input.
thread_local! {
    static TURN_FIVE: (Game, u64) = {
        let mut game = EnvConfig::micro_duel().build(100_001).unwrap();
        let mut ais = vec![BasicAi::new(); game.players.len()];
        while game.turn < 5 {
            let seat = game.current;
            ais[seat].take_turn(&mut game, seat);
            if game.current == seat {
                game.apply(seat, &Action::EndTurn).unwrap();
            }
        }
        let hash = gameplay_hash(&game);
        (game, hash)
    };
}

fuzz_target!(|data: &[u8]| {
    let Ok(action) = serde_json::from_slice::<Action>(data) else {
        return;
    };
    TURN_FIVE.with(|(start, hash)| {
        let mut game = start.clone();
        if game.apply(game.current, &action).is_err() {
            assert_eq!(
                gameplay_hash(&game),
                *hash,
                "C10: refused {action:?} changed the game"
            );
            assert_eq!(game.log.len(), start.log.len());
        }
    });
});
