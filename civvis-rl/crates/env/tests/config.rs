use civvis::setup::{battlefield_sizes, MapScript};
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
    assert_eq!(
        (game.map.width, game.map.height, game.map.tiles.len()),
        (44, 26, 1_144)
    );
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

#[test]
fn build_rejects_an_unknown_speed() {
    let mut config = EnvConfig::micro_duel();
    config.speed = "onlien".into();
    assert!(
        matches!(config.build(TRAIN_SEED), Err(ConfigError::Speed(speed)) if speed == "onlien")
    );
}

#[test]
fn build_rejects_invalid_map_dimensions() {
    let mut config = EnvConfig::micro_duel();
    for (width, height) in [(0, 18), (28, -1), (i32::MAX, 2)] {
        config.width = width;
        config.height = height;
        assert!(matches!(
            config.build(TRAIN_SEED),
            Err(ConfigError::MapDimensions { width: w, height: h, players: 2 }) if (w, h) == (width, height)
        ));
    }
}

#[test]
fn build_rejects_a_map_with_fewer_tiles_than_majors() {
    let mut config = EnvConfig::micro_duel();
    config.width = 1;
    config.height = 1;
    assert!(matches!(
        config.build(TRAIN_SEED),
        Err(ConfigError::MapDimensions {
            width: 1,
            height: 1,
            players: 2
        })
    ));
}

#[test]
fn build_rejects_a_game_without_major_players() {
    let mut config = EnvConfig::micro_duel();
    config.players = 0;
    config.seats = vec![SeatKind::Advanced];
    assert!(matches!(
        config.build(TRAIN_SEED),
        Err(ConfigError::NoMajorPlayers)
    ));
}

#[test]
fn build_rejects_an_unavailable_civilization() {
    let mut config = EnvConfig::micro_duel();
    config.civs[0] = "Rmoe".into();
    assert!(matches!(
        config.build(TRAIN_SEED),
        Err(ConfigError::Civilization { seat: 0, civ }) if civ == "Rmoe"
    ));
}

#[test]
fn build_allows_the_stock_roster_to_fill_unspecified_civilizations() {
    let mut config = EnvConfig::micro_duel();
    config.civs.clear();

    let game = config.build(TRAIN_SEED).unwrap();
    assert_eq!(
        game.players
            .iter()
            .filter(|player| !player.is_minor)
            .count(),
        2
    );
}

#[test]
fn build_honors_a_scenario_roster() {
    let size = battlefield_sizes()
        .into_iter()
        .find(|size| size.script == MapScript::Trafalgar)
        .unwrap();
    let mut config = EnvConfig::micro_duel();
    config.map_script = size.script.id().into();
    config.width = size.width;
    config.height = size.height;
    config.civs[0] = "unavailable-in-a-world-game".into();

    let game = config.build(TRAIN_SEED).unwrap();
    assert_eq!(game.players[0].civ, "England");
    assert_eq!(game.players[1].civ, "France");
}

#[test]
fn c6_rejects_a_script_that_changes_board_dimensions() {
    let cfg = EnvConfig {
        map_script: "duel_pangaea".into(),
        ..EnvConfig::micro_duel()
    };
    let err = cfg
        .build(TRAIN_SEED)
        .err()
        .expect("changed board shape")
        .to_string();
    for value in ["duel_pangaea", "28×18", "35×16"] {
        assert!(err.contains(value), "{err}");
    }
}
