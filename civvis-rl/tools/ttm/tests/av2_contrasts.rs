//! Cross-language contract only. No split, board or campaign required.
#![cfg(feature = "v2-lab")]

use std::collections::BTreeSet;

use civvis_env::config::SeatKind::{Advanced, Basic, Learner, Random};
use civvis_ttm::lab::contrasts;
use civvis_ttm::lab::protocol::{digest, Study};
use serde_json::{json, Value};

const DRAFT: &[u8] = include_bytes!("fixtures/av2_screen1.json");

#[test]
fn both_panels_use_every_switch_once_and_keep_the_same_baseline() {
    let source: Value = serde_json::from_slice(DRAFT).unwrap();
    let designs = contrasts::templates(DRAFT).unwrap();
    let mut seen = BTreeSet::new();
    let mut pairs = 0;
    assert_eq!(designs.len(), 112);
    for d in designs {
        let spec = &source["variants"][d.variant.as_str()];
        assert!(!spec.is_null());
        assert_eq!(d.study, Study::Screen1);
        assert_eq!(d.modes, [true]);
        assert_eq!(d.settings["treatment"], *spec);
        assert_eq!(d.settings["contrast_sha256"], source["design_sha256"]);
        assert_eq!(d.profile, spec["profile"].as_str().unwrap());
        assert_eq!(d.executor, spec["mode"].as_str().unwrap_or("U"));
        assert_eq!(d.arms, ["N".to_owned(), d.executor.clone()]);
        assert_eq!(
            d.config.seats[0],
            if d.profile == "U" { Advanced } else { Learner }
        );
        assert_eq!(d.config.seats[2], Basic);
        assert_eq!(d.config.max_decisions, 0);
        assert_eq!(d.config.opponent_seed_salt, 0);
        assert!(d.config.opponents_fog_honest);
        let (opp, reps) = match d.config.max_turns {
            250 => (Basic, 1),
            100 => (Random, 2),
            _ => panic!("wrong study"),
        };
        assert_eq!(d.config.seats[1], opp);
        assert!(seen.insert((d.config.max_turns, d.variant.clone())));
        pairs += reps * 2 * 12;
        if d.profile == "M" {
            assert_eq!(d.encoder, "DominationEncoder");
            assert!(!d.vocabulary.is_empty());
        } else {
            assert_eq!(d.encoder, "none");
            assert!(d.vocabulary.is_empty());
        }
        if d.profile != "U" {
            assert_eq!(
                d.config.order_cap as u64,
                spec["cap"].as_u64().unwrap_or(u32::MAX.into())
            );
            assert_eq!(
                d.config.k_max as u64,
                spec["k"].as_u64().unwrap_or(u32::MAX.into())
            );
        }
        if d.executor != "L" && d.executor != "U" {
            assert_eq!(d.settings["teacher"]["extra"], spec["extra"]);
            assert_eq!(
                d.settings["teacher"]["fresh_per_turn"],
                spec["fresh_per_turn"]
            );
        }
    }
    assert_eq!(pairs, 4032);
}

#[test]
fn changed_rehashed_partial_or_ambiguous_plans_are_rejected() {
    let mut changed: Value = serde_json::from_slice(DRAFT).unwrap();
    changed["variants"]["M"]["cap"] = json!(128);
    let obj = changed.as_object_mut().unwrap();
    obj.remove("design_sha256");
    let hash = digest(&obj).unwrap();
    obj.insert("design_sha256".into(), hash.into());
    assert!(contrasts::templates(&serde_json::to_vec(&changed).unwrap()).is_err());
    let mut duplicated = br#"{"maps":1,"#.to_vec();
    duplicated.extend_from_slice(&DRAFT[1..]);
    assert!(contrasts::templates(&duplicated).is_err());
    assert!(contrasts::templates(&DRAFT[..DRAFT.len() - 2]).is_err());
}
