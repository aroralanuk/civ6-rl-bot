//! Exercise every proposed U filter on clones of one engineering start.
//! The proposal must match U through the entire first changed batch.
#![cfg(feature = "v2-lab")]

use civvis_env::config::{EnvConfig, SeatKind};
use civvis_ttm::lab::contrasts;
use civvis_ttm::lab::interventions::episode::on_fixture;
use civvis_ttm::lab::native::Fingerprint;
use civvis_ttm::lab::protocol::{CaseKey, Study};
use civvis_ttm::lab::reference::state;
use serde_json::{json, Value};

fn first_change(control: &[Value], trial: &[Value]) -> Option<(usize, usize)> {
    for (batch, (left, right)) in control.iter().zip(trial).enumerate() {
        for field in ["before", "proposal"] {
            assert_eq!(left[field], right[field], "unexpected {field} drift");
        }
        let a = left["requests"].as_array().unwrap();
        let b = right["requests"].as_array().unwrap();
        assert_eq!(a.len(), b.len());
        // A treatment is applied after the teacher plans the whole turn.
        // A miss must never erase or replace the already-proposed suffix.
        assert!(a
            .iter()
            .zip(b)
            .all(|(x, y)| x["requested"] == y["requested"]));
        if let Some(i) = a.iter().zip(b).position(|(x, y)| x != y) {
            return Some((batch, i));
        }
        assert_eq!(left, right);
    }
    assert_eq!(control.len(), trial.len());
    None
}

#[test]
fn filters_retain_the_original_first_changed_proposal() {
    let designs = contrasts::templates(include_bytes!("fixtures/av2_screen1.json")).unwrap();
    let mut replay: Vec<_> = designs
        .iter()
        .filter(|d| d.profile == "U" && d.config.seats[1] == SeatKind::Basic)
        .collect();
    replay.sort_by_key(|d| &d.variant);
    assert_eq!(replay.len(), 20);
    assert_eq!(replay[0].variant, "U");
    let cfg = EnvConfig {
        max_turns: 3,
        ..EnvConfig::micro_duel()
    };
    eprintln!("av2_replay_variants start 100123 fixture");
    let mut initial = cfg.build(100123).unwrap();
    initial.set_fog_memory(true);
    initial.set_war_ledger(false);
    for seat in 0..=1 {
        let key = CaseKey {
            study: Study::Engineering,
            seed: initial.seed,
            seat,
            fog_honest: true,
            replicate: 0,
            opponent_seed_salt: 0,
            opp: SeatKind::Basic,
            free_cities: SeatKind::Basic,
            max_turns: cfg.max_turns,
        };
        let origin = Fingerprint::of(&initial, seat);
        let mut baseline = None;
        for design in &replay {
            let filter = serde_json::from_value(design.settings["treatment"].clone()).unwrap();
            let mut batches = Vec::new();
            let trial = on_fixture(&key, &initial, &origin, filter, |before, played, after| {
                batches.push(played.receipt(before, after));
                Ok(())
            })
            .unwrap();
            assert_eq!(batches.len(), 3);
            assert_eq!(Fingerprint::of(&initial, seat), origin);
            let (control, terminal) =
                baseline.get_or_insert_with(|| (batches.clone(), trial.terminal.clone()));
            let changed = first_change(control, &batches);
            if changed.is_none() {
                assert_eq!(trial.terminal, *terminal);
            }
            if design.variant == "U-without-Q" {
                let (turn, order) = changed.expect("the opening proposes production");
                let request = &batches[turn]["requests"][order];
                assert_eq!(request["requested"]["type"], "produce");
                assert_eq!(request["reason"], "family");
                assert_eq!(request["attempts"], json!([]));
                assert_ne!(trial.terminal.log, terminal.log);
            }
            eprintln!(
                "av2_replay_variants case {}",
                json!({
                    "schema":"task29.replay-engineering/1", "key":key, "variant":design.variant,
                    "executor":"U", "plan_sha256":design.settings["contrast_sha256"],
                    "initial":state(&origin), "before_finalization":state(&trial.before_finalization),
                    "terminal":state(&trial.terminal), "first_change":changed, "batches":batches,
                    "ttm":trial.summary,"ttm_detail":trial.detail,"coverage":trial.coverage,
                })
            );
        }
    }
}
