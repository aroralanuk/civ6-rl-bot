use civvis::setup::MapScript;
use civvis_env::config::{readback, ConfigError, EnvConfig, SeatKind};
use serde_json::json;

const TRAIN_SEED: u64 = 100_000;

#[test]
fn micro_duel_readback_matches_phase0() {
    let game = EnvConfig::micro_duel().build(TRAIN_SEED).unwrap();
    let r = readback(&game);

    assert_eq!(
        (
            r["width"].as_i64(),
            r["height"].as_i64(),
            r["tiles"].as_u64()
        ),
        (Some(28), Some(18), Some(504))
    );
    assert_eq!(
        r["players"],
        json!([
            {"civ": "Rome", "minor": false, "barbarian": false},
            {"civ": "Rome", "minor": false, "barbarian": false},
            {"civ": "Free Cities", "minor": true, "barbarian": true},
        ])
    );
    assert_eq!(r["max_turns"], 100);
    assert_eq!(r["speed"], "online");
    assert_eq!(r["difficulty"], "prince");
    assert_eq!(
        r["victory_conditions"],
        json!({
            "culture": false, "diplomatic": false, "domination": true,
            "religious": false, "science": false, "score": false,
        })
    );
    assert_eq!(r["disaster_intensity"], 2);
    assert_eq!(r["turn_structure"], "Sequential");
    assert_eq!(r["rules_fingerprint"], "fnv1a64:193d6179c1b5efb3");
    assert_eq!(r["start_era"], 0);
    assert_eq!(r["human_seats"], json!([]));
    assert_eq!(r["turn"], 1);
    assert_eq!(r["current"], 0);
    assert_eq!(r["advanced_ai_uses_player_observation"], false);
    assert!(r["game_bytes_json"].as_u64().is_some_and(|bytes| bytes > 0));
    assert!(r["seat0_initial_units"]
        .as_u64()
        .is_some_and(|units| units > 0));
}

#[test]
fn micro_duel_uses_the_planned_controller_defaults_and_limits() {
    let config = EnvConfig::micro_duel();
    assert_eq!(
        config.seats,
        [SeatKind::Learner, SeatKind::Advanced, SeatKind::Advanced]
    );
    assert!(!config.opponents_fog_honest);
    assert_eq!(config.opponent_seed_salt, 0);
    assert_eq!(config.order_cap, 64);
    assert_eq!(config.k_max, 512);
    assert_eq!(config.max_decisions, 0);
}

#[test]
fn game_options_propagate_custom_settings() {
    let mut config = EnvConfig::micro_duel();
    config.players = 3;
    config.width = 44;
    config.height = 26;
    config.max_turns = 150;
    config.city_states = 1;
    config.barbarians = true;
    config.map_script = "continents".into();
    config.speed = "quick".into();
    config.civs = vec!["Rome".into(), "Egypt".into(), "Rome".into()];
    config.victory = "science, score".into();

    let options = config.game_options(TRAIN_SEED + 1);
    assert_eq!(
        (options.players, options.width, options.height),
        (3, 44, 26)
    );
    assert_eq!(
        (options.seed, options.max_turns, options.city_states),
        (100_001, 150, 1)
    );
    assert!(options.barbarians);
    assert_eq!(options.map_script, MapScript::Continents);
    assert_eq!(options.speed, "quick");
    assert_eq!(options.civs, ["Rome", "Egypt", "Rome"]);
    assert_eq!(
        json!(options.victory_conditions),
        json!({
            "culture": false, "diplomatic": false, "domination": false,
            "religious": false, "science": true, "score": true,
        })
    );
}

#[test]
fn two_seats_for_three_players_is_an_error() {
    let mut config = EnvConfig::micro_duel();
    config.seats.truncate(2);

    assert!(matches!(
        config.build(TRAIN_SEED),
        Err(ConfigError::SeatCount {
            expected: 3,
            got: 2
        })
    ));
}

#[test]
fn learner_on_free_cities_is_an_error() {
    let mut config = EnvConfig::micro_duel();
    config.seats[2] = SeatKind::Learner;
    assert!(matches!(
        config.build(TRAIN_SEED),
        Err(ConfigError::LearnerOnFreeCities(2))
    ));
}

#[test]
fn free_cities_are_identified_with_city_states_and_barbarians_enabled() {
    let mut config = EnvConfig::micro_duel();
    config.width = 44;
    config.height = 26;
    config.city_states = 1;
    config.barbarians = true;
    config.seats.extend([SeatKind::Basic, SeatKind::Random]);

    let game = config.build(TRAIN_SEED).unwrap();
    assert_eq!(game.players.len(), 5);
    assert!(game.players[3].is_free_city);
    assert!(game.players[4].is_barbarian);
    assert!(!game.players[4].is_free_city);

    config.seats[3] = SeatKind::Learner;
    assert!(matches!(
        config.build(TRAIN_SEED),
        Err(ConfigError::LearnerOnFreeCities(3))
    ));
}

#[test]
fn build_rejects_an_unknown_map_script() {
    let mut config = EnvConfig::micro_duel();
    config.map_script = "unknown-world".into();
    assert!(
        matches!(config.build(TRAIN_SEED), Err(ConfigError::MapScript(id)) if id == "unknown-world")
    );
}

#[test]
fn build_rejects_an_unknown_or_empty_victory_list() {
    let mut config = EnvConfig::micro_duel();
    for victory in ["domination, invalid", " , "] {
        config.victory = victory.into();
        assert!(matches!(
            config.build(TRAIN_SEED),
            Err(ConfigError::VictoryParse(_))
        ));
    }
}
