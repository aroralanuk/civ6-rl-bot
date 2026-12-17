//! Replay the seven native traces through the public raw learner interface.

use std::path::Path;

use civvis::game::Action;
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::env::Env;
use civvis_env::hash::gameplay_hash;
use civvis_env::raw::raw_profile;
use serde::Deserialize;
use serde_json::{json, Value};

#[test]
fn c1_golden_traces_replay_bit_identically() {
    // Name every expected trace. A missing directory or scenario must fail.
    for seed in [100_001, 100_002] {
        for opponent in [SeatKind::Advanced, SeatKind::Basic, SeatKind::Random] {
            replay(seed, opponent, false);
        }
    }
    replay(100_139, SeatKind::Advanced, true);
}

fn replay(seed: u64, opponent: SeatKind, passive: bool) {
    let name = format!("{opponent:?}").to_ascii_lowercase();
    let suffix = if passive { "_passive" } else { "" };
    let file = format!("micro_duel_{seed}_{name}{suffix}.jsonl");
    let path = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../tests/golden")
        .join(&file);
    let trace =
        std::fs::read_to_string(&path).unwrap_or_else(|e| panic!("read {}: {e}", path.display()));
    let mut rows = trace.lines();
    let parse = |text: &str, at: &str| {
        serde_json::from_str::<Value>(text).unwrap_or_else(|e| panic!("{at}: {e}"))
    };
    let mut header = json!({
        "config": "micro_duel", "seed": seed, "opponent": name,
        "civvis_commit": include_str!("../../../../manifests/civvis_pin.txt").trim(),
        "policy": if passive { "passive" } else { "random" },
    });
    if !passive {
        header["p_end"] = json!(0.06);
        header["rng"] = json!("0x00C10CC15EED");
    }
    assert_eq!(
        parse(rows.next().expect("missing golden header"), "header"),
        header,
        "{file} header"
    );
    let footer = parse(rows.next_back().expect("missing golden footer"), "footer");

    let mut cfg = EnvConfig::micro_duel();
    cfg.seats = vec![SeatKind::Learner, opponent, opponent];
    let mut env = Env::new(cfg, raw_profile());
    let mut status = env.reset(seed);
    let mut count = 0;
    for (i, line) in rows.enumerate() {
        let decision = parse(line, &format!("decision {i}"));
        let at = format!("{file} decision {i}");
        assert_eq!(decision["i"], i, "{at}");
        assert_eq!(status.seat, Some(0), "{at}");
        assert!(env.game().players[0].alive, "{at}: dead learner");
        // Match by typed action, then check the exact JSON of the selected candidate.
        let action =
            Action::deserialize(&decision["action"]).unwrap_or_else(|e| panic!("{at}: {e}"));
        let index = env
            .candidates()
            .iter()
            .position(|a| *a == action)
            .unwrap_or_else(|| panic!("{at}: action not offered: {}", decision["action"]));
        assert_eq!(
            serde_json::to_value(&env.candidates()[index]).unwrap(),
            decision["action"],
            "{at}"
        );
        if passive {
            assert!(
                matches!(
                    (i, &action),
                    (0, Action::FoundCity { .. }) | (1.., Action::EndTurn)
                ),
                "{at}: {action:?}"
            );
        }
        status = env.step(index).unwrap_or_else(|e| panic!("{at}: {e}"));
        assert_eq!(
            decision["hash"],
            format!("{:016x}", gameplay_hash(env.game())),
            "{at}"
        );
        count += 1;
    }
    let game = env.game();
    assert!(
        status.terminated && !status.truncated && game.is_finished(),
        "{file}"
    );
    assert_eq!(
        footer,
        json!({"end": {
            "turn": game.turn, "winner": game.winner, "victory_type": game.victory_type,
            "hash": format!("{:016x}", gameplay_hash(game)),
        }}),
        "{file} footer"
    );
    if passive {
        assert_eq!(count, 84);
        assert!(!game.players[0].alive);
        assert_eq!(
            (game.turn, game.winner, game.victory_type.as_deref()),
            (101, None, Some("draw"))
        );
    }
}
