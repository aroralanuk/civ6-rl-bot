//! Gameplay fingerprints and action-log replay against native CIVVIS.

use civvis::ai::{run_game, BasicAi};
use civvis::game::{is_agent_note, Action, Game, GameOptions};
use serde_json::Value;

/// The serialized fog-memory fields flattened into each CIVVIS player.
pub const FOG_MEMORY_FIELDS: [&str; 4] = [
    "remembered_cities",
    "remembered_tiles",
    "turn_units",
    "turn_visible",
];

/// Serializes the game with agent notes and per-player fog memory removed.
pub fn gameplay_value(game: &Game) -> Value {
    let mut state = serde_json::to_value(game).expect("CIVVIS game should serialize");
    let players = state["players"]
        .as_array_mut()
        .expect("CIVVIS game should serialize its players as an array");

    for player in players {
        let player = player
            .as_object_mut()
            .expect("CIVVIS player should serialize as an object");
        for field in FOG_MEMORY_FIELDS {
            player.remove(field);
        }
        let counters = player
            .get_mut("counters")
            .and_then(Value::as_object_mut)
            .expect("CIVVIS player should serialize its counters as an object");
        counters.retain(|key, _| !is_agent_note(key));
    }

    state
}

/// Computes the contract's FNV-1a-64 hash of the filtered game JSON.
pub fn gameplay_hash(game: &Game) -> u64 {
    fnv1a(serde_json::to_vec(&gameplay_value(game)).expect("gameplay value should serialize"))
}

/// Hashes the ordered action log using the Phase 0 probe's chained FNV-1a format.
pub fn log_hash(game: &Game) -> u64 {
    game.log.iter().fold(0u64, |previous, entry| {
        let bytes = serde_json::to_vec(entry).expect("CIVVIS log entry should serialize");
        fnv1a(previous.to_le_bytes().into_iter().chain(bytes))
    })
}

/// Reapplies a log to a fresh game, returning the zero-based index and native
/// error message of the first rejected action.
pub fn replay(
    options: GameOptions,
    log: &[(usize, Action)],
    fog_memory: bool,
) -> Result<Game, (usize, String)> {
    let mut game = Game::new_with(options);
    game.set_fog_memory(fog_memory);
    game.set_war_ledger(false);

    for (index, (seat, action)) in log.iter().enumerate() {
        game.apply(*seat, action).map_err(|error| (index, error))?;
    }
    finish_turn_cap(&mut game, fog_memory);
    Ok(game)
}

/// Gives a game past its turn cap the result native `run_game` records (C3):
/// the empty controller list plays no turn and calls `finish_at_turn_limit`
/// (`src/ai.rs:871`, `src/game/victory.rs:799-825`). That entry point also
/// turns fog memory off, so `fog_memory` is restored.
pub fn finish_turn_cap(game: &mut Game, fog_memory: bool) {
    if game.winner.is_none() && game.turn > game.max_turns {
        run_game::<BasicAi>(game, &mut []);
        game.set_fog_memory(fog_memory);
    }
}

fn fnv1a(bytes: impl IntoIterator<Item = u8>) -> u64 {
    bytes.into_iter().fold(0xcbf2_9ce4_8422_2325, |hash, byte| {
        (hash ^ u64::from(byte)).wrapping_mul(0x0100_0000_01b3)
    })
}
