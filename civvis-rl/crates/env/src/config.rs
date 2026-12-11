//! Configuration and diagnostic readback for a native CIVVIS game.

use civvis::ai::{AdvancedAi, Ai};
use civvis::game::{Game, GameOptions, VictoryConditions};
use civvis::setup::MapScript;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use thiserror::Error;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum SeatKind {
    Learner,
    Advanced,
    Basic,
    Random,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct EnvConfig {
    pub players: usize,
    pub width: i32,
    pub height: i32,
    pub max_turns: u32,
    pub city_states: usize,
    pub barbarians: bool,
    pub map_script: String,
    pub speed: String,
    pub civs: Vec<String>,
    pub victory: String,
    pub seats: Vec<SeatKind>,
    pub opponents_fog_honest: bool,
    pub opponent_seed_salt: u64,
    pub order_cap: u32,
    pub k_max: usize,
    /// Zero disables the decision limit.
    pub max_decisions: u32,
}

#[derive(Debug, Error)]
pub enum ConfigError {
    #[error("expected {expected} seat controllers for the CIVVIS roster, got {got}")]
    SeatCount { expected: usize, got: usize },
    #[error("Free Cities seat {0} cannot be a learner")]
    LearnerOnFreeCities(usize),
    #[error("invalid victory conditions: {0}")]
    VictoryParse(String),
    #[error("unknown CIVVIS map script {0:?}")]
    MapScript(String),
}

impl EnvConfig {
    pub fn micro_duel() -> Self {
        Self {
            players: 2,
            width: 28,
            height: 18,
            max_turns: 100,
            city_states: 0,
            barbarians: false,
            map_script: MapScript::Pangaea.id().into(),
            speed: "online".into(),
            civs: vec!["Rome".into(), "Rome".into()],
            victory: "domination".into(),
            seats: vec![SeatKind::Learner, SeatKind::Advanced, SeatKind::Advanced],
            opponents_fog_honest: false,
            opponent_seed_salt: 0,
            order_cap: 64,
            k_max: 512,
            max_decisions: 0,
        }
    }

    /// Converts a known-valid configuration for use with native CIVVIS callers.
    ///
    /// # Panics
    ///
    /// Panics if the map script or victory list is invalid. Use [Self::build]
    /// to handle these errors and validate the seat assignments.
    pub fn game_options(&self, seed: u64) -> GameOptions {
        self.try_game_options(seed)
            .expect("invalid CIVVIS game options")
    }

    /// Builds a game and checks the controller seats against the generated roster.
    ///
    /// # Panics
    ///
    /// CIVVIS requires valid native settings such as a supported game speed
    /// and can panic during world generation if those requirements are violated.
    pub fn build(&self, seed: u64) -> Result<Game, ConfigError> {
        let game = Game::new_with(self.try_game_options(seed)?);
        let expected = game.players.len();
        let got = self.seats.len();
        if got != expected {
            return Err(ConfigError::SeatCount { expected, got });
        }
        if let Some(seat) = game
            .players
            .iter()
            .zip(&self.seats)
            .position(|(player, kind)| player.is_free_city && *kind == SeatKind::Learner)
        {
            return Err(ConfigError::LearnerOnFreeCities(seat));
        }
        Ok(game)
    }

    fn try_game_options(&self, seed: u64) -> Result<GameOptions, ConfigError> {
        let mut options = GameOptions::new(
            self.players,
            self.width,
            self.height,
            seed,
            self.max_turns,
            self.city_states,
        );
        options.barbarians = self.barbarians;
        options.map_script = MapScript::from_id(&self.map_script)
            .ok_or_else(|| ConfigError::MapScript(self.map_script.clone()))?;
        options.speed.clone_from(&self.speed);
        options.civs.clone_from(&self.civs);
        options.victory_conditions =
            VictoryConditions::parse(&self.victory).map_err(ConfigError::VictoryParse)?;
        // CIVVIS's default empty human_seats and handicap_exempt sets keep
        // learner and AI seats under the same game rules.
        Ok(options)
    }
}

/// Reads the Phase 0 diagnostics from a game, including its JSON byte size.
pub fn readback(game: &Game) -> Value {
    let players: Vec<_> = game
        .players
        .iter()
        .map(|player| {
            json!({
                "civ": player.civ,
                "minor": player.is_minor,
                "barbarian": player.is_barbarian,
            })
        })
        .collect();
    let game_bytes = serde_json::to_vec(game).expect("CIVVIS game should serialize");
    json!({
        "width": game.map.width,
        "height": game.map.height,
        "tiles": game.map.tiles.len(),
        "players": players,
        "max_turns": game.max_turns,
        "speed": game.speed,
        "difficulty": game.difficulty,
        "victory_conditions": game.victory_conditions,
        "disaster_intensity": game.disaster_intensity,
        "turn": game.turn,
        "current": game.current,
        "turn_structure": format!("{:?}", game.turn_structure),
        "rules_fingerprint": game.rules.source_fingerprint(),
        "advanced_ai_uses_player_observation": AdvancedAi::new().uses_player_observation(),
        "game_bytes_json": game_bytes.len(),
        "seat0_initial_units": game.player_unit_ids(0).len(),
        "start_era": game.start_era,
        "human_seats": game.human_seats,
    })
}
