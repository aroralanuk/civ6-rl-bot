use std::collections::BTreeSet;

use civvis::ai::{run_game, AdvancedAi};
use civvis::game::{Action, Game, GameOptions};
use civvis_env::config::EnvConfig;
use civvis_env::hash::{gameplay_hash, gameplay_value, log_hash, replay, FOG_MEMORY_FIELDS};
use serde_json::{json, to_value};

fn native_advanced(seed: u64) -> (Game, GameOptions) {
    let options = EnvConfig::micro_duel().game_options(seed);
    let mut game = Game::new_with(options.clone());
    let mut fleet = AdvancedAi::fleet(&game);
    run_game(&mut game, &mut fleet);
    (game, options)
}

#[test]
fn advanced_replay_matches_gameplay_hash() {
    for seed in 100_000..100_004 {
        let (native, options) = native_advanced(seed);
        let log: Vec<_> = native.log.iter().cloned().collect();
        let replayed = replay(options, &log, false).unwrap();

        assert_eq!(
            gameplay_hash(&native),
            gameplay_hash(&replayed),
            "seed {seed}"
        );
        assert_eq!(native.victory_type, replayed.victory_type, "seed {seed}");
        assert_eq!(native.log, replayed.log, "seed {seed}");
        // Native AI writes agent notes outside the action log.
        assert!(
            to_value(&native).unwrap() != to_value(&replayed).unwrap(),
            "seed {seed}"
        );
    }
}

#[test]
fn fog_memory_does_not_change_gameplay() {
    let (native, options) = native_advanced(100_004);
    let log: Vec<_> = native.log.iter().cloned().collect();
    let on = replay(options.clone(), &log, true).unwrap();
    let off = replay(options, &log, false).unwrap();

    assert_eq!(gameplay_hash(&on), gameplay_hash(&off));
    let on = to_value(&on).unwrap();
    let off = to_value(&off).unwrap();
    let mut differing_fields = BTreeSet::new();
    for (on_player, off_player) in on["players"]
        .as_array()
        .unwrap()
        .iter()
        .zip(off["players"].as_array().unwrap())
    {
        let on_player = on_player.as_object().unwrap();
        let off_player = off_player.as_object().unwrap();
        differing_fields.extend(
            on_player
                .keys()
                .chain(off_player.keys())
                .filter(|key| on_player.get(*key) != off_player.get(*key))
                .map(String::as_str),
        );
    }
    assert_eq!(differing_fields, BTreeSet::from(FOG_MEMORY_FIELDS));
}

#[test]
fn gameplay_keeps_rule_tallies_and_ignores_agent_notes() {
    let mut game = EnvConfig::micro_duel().build(100_005).unwrap();
    let original_hash = gameplay_hash(&game);
    let mut expected_counters = to_value(&game.players[0].counters).unwrap();

    game.players[0].counters.insert("commit:made".into(), 1);
    assert_eq!(gameplay_hash(&game), original_hash);

    game.players[0]
        .counters
        .insert("goody_huts_claimed".into(), 1);
    expected_counters["goody_huts_claimed"] = json!(1);
    let state = gameplay_value(&game);
    assert_eq!(state["players"][0]["counters"], expected_counters);
    assert_ne!(gameplay_hash(&game), original_hash);
}

#[test]
fn log_hash_matches_phase_zero_chained_fnv() {
    let mut game = EnvConfig::micro_duel().build(100_006).unwrap();
    let original_hash = gameplay_hash(&game);
    assert_eq!(log_hash(&game), 0);

    game.log.push(0, Action::EndTurn);
    game.log.push(1, Action::EndTurn);
    // FNV-1a over the previous hash's little-endian bytes and each entry's JSON.
    assert_eq!(log_hash(&game), 0x6d29_4c25_c61a_68ec);
    assert_eq!(gameplay_hash(&game), original_hash);
}

#[test]
fn replay_reports_the_first_rejected_action_index() {
    let options = EnvConfig::micro_duel().game_options(100_007);
    let log = [(0, Action::EndTurn), (0, Action::EndTurn)];

    let error = replay(options, &log, false)
        .err()
        .expect("second action should be rejected");
    assert_eq!(error, (1, "not your turn".into()));
}
