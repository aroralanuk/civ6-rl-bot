//! Two independent game constructors per engineering case, including
//! distinct RandomAI streams. No Screen1 map or learner sample is used.
#![cfg(feature = "v2-lab")]

#[path = "support/av2_fixture_clock.rs"]
mod av2_fixture_clock;

use civvis_env::config::SeatKind::{self, Basic, Random};
use civvis_ttm::lab::interventions::{episode::paired_fixture, paired};
use civvis_ttm::lab::protocol::{CaseKey, DecisionSample, Event, OutcomeRow, Study, OUTCOME};
use civvis_ttm::lab::runner::TraceSink;
use civvis_ttm::lab::{contrasts, handler, Handler, Result};
use serde_json::{json, Value};

#[derive(Default)]
struct Trace {
    events: Vec<Value>,
    starts: Vec<(CaseKey, String, usize)>,
    allow_pair: bool,
}

impl TraceSink for Trace {
    fn screen_start(&mut self, key: &CaseKey, arm: &str) -> Result<()> {
        self.starts
            .push((key.clone(), arm.into(), self.events.len()));
        if !self.allow_pair || self.starts.len() > 2 {
            return Err("denied replay start".into());
        }
        Ok(())
    }
    fn event(&mut self, e: &Event) -> Result<()> {
        self.events.push(json!(e));
        Ok(())
    }
    fn sample(&mut self, _: &DecisionSample) -> Result<()> {
        panic!("no samples allowed in the replay control")
    }
}

fn key(opp: SeatKind, replicate: u64, seat: usize) -> CaseKey {
    let seed = 100_123;
    let opponent_seed_salt = if opp == Basic {
        0
    } else {
        let c5 = (0xb1u64 << 56) | (seed << 8) | ((seat as u64) << 4) | replicate;
        c5 ^ seed ^ (1 - seat as u64)
    };
    CaseKey {
        study: Study::Engineering,
        opp,
        max_turns: 3,
        seat,
        seed,
        fog_honest: true,
        replicate,
        opponent_seed_salt,
        free_cities: Basic,
    }
}

#[test]
fn pair_real_native_and_replay_on_each_opponent_stream() {
    let designs = contrasts::templates(include_bytes!("fixtures/av2_screen1.json")).unwrap();
    let design = |opp, name: &str| {
        designs
            .iter()
            .find(|d| d.variant == name && d.config.seats[1] == opp)
            .unwrap()
    };
    assert!(handler("interventions").unwrap().require().is_err());
    assert!(matches!(
        handler("interventions").unwrap(),
        Handler::Pending(29)
    ));
    let mut trace = Trace::default();
    let normal = key(Basic, 0, 0);
    for other in [
        CaseKey {
            study: Study::Screen1,
            ..normal.clone()
        },
        CaseKey {
            max_turns: 4,
            ..normal.clone()
        },
        CaseKey {
            seed: 100_139,
            ..normal.clone()
        },
        CaseKey {
            fog_honest: false,
            ..normal.clone()
        },
        key(Random, 2, 0),
        CaseKey {
            opponent_seed_salt: 0,
            ..key(Random, 1, 0)
        },
    ] {
        assert!(paired_fixture(&other, design(other.opp, "U"), &mut trace).is_err());
    }
    for bad in [design(Random, "U"), design(Basic, "F"), design(Basic, "M")] {
        assert!(paired_fixture(&normal, bad, &mut trace).is_err());
    }
    let mut edited = design(Basic, "U").clone();
    edited.settings.get_mut("treatment").unwrap()["queue"] = json!(true);
    assert!(paired_fixture(&normal, &edited, &mut trace).is_err());
    assert!(paired::engineering_fixture(
        &key(Random, 0, 0),
        design(Random, "U-without-Q"),
        &mut trace,
    )
    .is_err());
    assert!(trace.events.is_empty() && trace.starts.is_empty());

    let err = paired::engineering_fixture(&normal, design(Basic, "U"), &mut trace).unwrap_err();
    assert_eq!(err.to_string(), "denied replay start");
    assert_eq!(trace.starts, [(normal, "N".to_owned(), 0)]);
    assert!(trace.events.is_empty());

    let mut cases = vec![];
    for seat in 0..2 {
        for (opp, rep, label) in [
            (Basic, 0, "U"),
            (Basic, 0, "U-no-endpoints"),
            (Basic, 0, "U-without-Q"),
            (Random, 0, "U"),
            (Random, 1, "U"),
        ] {
            let k = key(opp, rep, seat);
            let d = design(opp, label);
            let mut trace = Trace {
                allow_pair: true,
                ..Trace::default()
            };
            let result = paired::engineering_fixture(&k, d, &mut trace);
            cases.push((k, d, trace, result));
        }
    }
    let mut random_logs = std::collections::BTreeSet::new();
    let mut streams = std::collections::BTreeMap::new();
    assert_eq!(cases.len(), 10);
    for (key, d, trace, result) in cases {
        let outcome = result.unwrap();
        outcome.validate(&key, d).unwrap();
        assert_eq!(
            trace.starts,
            [
                (key.clone(), "N".to_owned(), 0),
                (key.clone(), "U".to_owned(), 7)
            ]
        );
        let events = trace.events;
        assert_eq!(events.len(), 14);
        let (native, replay) = events.split_at(7);
        av2_fixture_clock::check(native, &outcome.native_detail);
        av2_fixture_clock::check(replay, &outcome.ttm_detail);
        for (arm, log) in [("N", native), ("U", replay)] {
            for (i, e) in log.iter().enumerate() {
                assert_eq!(e["key"], json!(key));
                assert_eq!(e["sequence"], i);
                assert_eq!(e["arm"], arm);
                assert_eq!(e["turn"], i / 2 + 1);
                assert!(e["index"].is_null());
                if i > 0 {
                    assert_eq!(e["before"], log[i - 1]["after"]);
                }
                if i < 6 {
                    assert_eq!(e["seat"], i % 2);
                    assert!(e["end_cause"].is_null());
                    let resources = e["resources"].as_array().unwrap();
                    if arm == "U" && key.seat == i % 2 {
                        assert_eq!(e["status"], "replay_batch");
                        assert_eq!(resources.len(), 2);
                        let receipt = &resources[0];
                        assert_eq!(receipt["field"], "replay");
                        let batch = &receipt["after"];
                        let ended = batch["requests"]
                            .as_array()
                            .unwrap()
                            .iter()
                            .flat_map(|r| r["attempts"].as_array().unwrap())
                            .rfind(|a| a["error"].is_null())
                            .is_some_and(|a| a["action"]["type"] == "end_turn");
                        assert_eq!(batch["fallback"], !ended);
                        // Observe eligibility at selection, before the next seat's upkeep.
                        assert_eq!(batch["end_turn_alive"], json!([true, true, false]));
                        for edge in ["before", "after"] {
                            for field in ["game", "log", "visible"] {
                                assert_eq!(e[edge][field], batch[edge][field]);
                            }
                        }
                    } else {
                        assert_eq!(e["status"], "ai_batch");
                        assert_eq!(resources.len(), 1);
                    }
                } else {
                    assert_eq!(e["end_cause"], "turn_cap");
                    assert_eq!(e["status"], "terminal");
                    assert_eq!(e["before"]["log"], e["after"]["log"]);
                }
            }
        }
        assert_eq!(native[0]["before"], replay[0]["before"]);
        if d.variant == "U" {
            assert_eq!(json!(outcome.native), json!(outcome.ttm));
            for (l, r) in native.iter().zip(replay) {
                for field in ["game", "log"] {
                    assert_eq!(l["after"][field], r["after"][field]);
                }
            }
            if key.opp == Random {
                assert!(random_logs.insert(native[6]["after"]["log"].as_str().unwrap().to_string()));
                if key.replicate == 0 {
                    streams.insert(key.seat, native.to_vec());
                } else {
                    // A distinct final log is insufficient if the map or
                    // teacher changes before RandomAI can use its own salt.
                    let other = streams.remove(&key.seat).unwrap();
                    assert_eq!(native[0]["before"], other[0]["before"]);
                    let (left, right) = native
                        .iter()
                        .zip(&other)
                        .find(|(a, b)| a["after"] != b["after"])
                        .expect("replicate did not change an opponent batch");
                    assert_eq!(left["seat"], 1 - key.seat);
                    assert_eq!(left["source"], "ai_log");
                    assert_eq!(left["before"], right["before"]);
                    assert_ne!(left["after"]["log"], right["after"]["log"]);
                }
            }
        } else {
            assert_ne!(native[6]["after"]["log"], replay[6]["after"]["log"]);
            assert_eq!(
                native[6]["after"]["game"] == replay[6]["after"]["game"],
                d.variant == "U-no-endpoints"
            );
        }
        let row = OutcomeRow {
            schema: OUTCOME.into(),
            key,
            variant: d.variant.clone(),
            executor: d.executor.clone(),
            run_sha256: "engineering-fixture".into(),
            outcome,
        };
        eprintln!(
            "av2_replay_pairs case {}",
            json!({"row":row,"events":events})
        );
    }
    assert!(streams.is_empty());
    assert_eq!(random_logs.len(), 4);
}
