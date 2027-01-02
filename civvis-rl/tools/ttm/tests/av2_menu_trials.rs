//! Three-turn smoke test of the real scalar F/M menus and the common judge.
//! The treatment templates identify controls only. No screen maps are used.
#![cfg(feature = "v2-lab")]

#[path = "support/av2_fixture_clock.rs"]
mod av2_fixture_clock;

use civvis_env::config::SeatKind::Basic;
use civvis_ttm::lab::interventions::paired;
use civvis_ttm::lab::protocol::{CaseKey, DecisionSample, Event, OutcomeRow, Study, OUTCOME};
use civvis_ttm::lab::runner::TraceSink;
use civvis_ttm::lab::{contrasts, executor, handler, Handler, Result};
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
            return Err("denied menu start".into());
        }
        Ok(())
    }
    fn event(&mut self, event: &Event) -> Result<()> {
        self.events.push(json!(event));
        Ok(())
    }
    fn sample(&mut self, _: &DecisionSample) -> Result<()> {
        panic!("teacher comparisons must never emit learner samples")
    }
}

#[test]
fn both_seats_share_a_native_trace_across_legacy_full_and_observed_menus() {
    let designs = contrasts::templates(include_bytes!("fixtures/av2_screen1.json")).unwrap();
    assert!(handler("interventions").unwrap().require().is_err());
    assert!(matches!(
        handler("interventions").unwrap(),
        Handler::Pending(29)
    ));
    let mut cases = vec![];
    for seat in 0..2 {
        let key = CaseKey {
            study: Study::Engineering,
            opp: Basic,
            max_turns: 3,
            seat,
            seed: 100_123,
            fog_honest: true,
            replicate: 0,
            opponent_seed_salt: 0,
            free_cities: Basic,
        };

        for label in [
            "M",
            "F",
            "F-V-2-checkpoint",
            "F-V-0-checkpoint",
            "F-R-2-checkpoint",
            "F-R-0-checkpoint",
        ] {
            let design = designs
                .iter()
                .find(|d| d.variant == label && d.config.seats[1] == Basic)
                .unwrap();
            let mut trace = Trace::default();
            let mut changed = design.clone();
            changed.config.width += 1;
            assert!(executor::menu_fixture(&key, &changed, &mut trace).is_err());
            let wrong = CaseKey {
                max_turns: 4,
                ..key.clone()
            };
            assert!(executor::menu_fixture(&wrong, design, &mut trace).is_err());
            let other = CaseKey {
                seed: 100_139,
                ..key.clone()
            };
            assert!(paired::engineering_fixture(&other, design, &mut trace).is_err());
            assert!(trace.events.is_empty() && trace.starts.is_empty());
            if cases.is_empty() {
                let err = paired::engineering_fixture(&key, design, &mut trace).unwrap_err();
                assert_eq!(err.to_string(), "denied menu start");
                assert_eq!(trace.starts, [(key.clone(), "N".to_owned(), 0)]);
                assert!(trace.events.is_empty());
            }
            let mut trace = Trace {
                allow_pair: true,
                ..Trace::default()
            };
            let result = paired::engineering_fixture(&key, design, &mut trace);
            cases.push((key.clone(), label, design, trace, result));
        }
    }
    // Compare only after collecting the fixed schedule for both seats.
    let mut paths = [None, None];
    let mut observed = [None, None];
    assert_eq!(cases.len(), 12);
    for (key, label, design, trace, result) in cases {
        let native = &mut paths[key.seat];
        let outcome = result.unwrap();
        outcome.validate(&key, design).unwrap();
        assert_eq!(
            trace.starts,
            [
                (key.clone(), "N".to_owned(), 0),
                (key.clone(), design.executor.clone(), 7)
            ]
        );
        let events = trace.events;
        let (n, player) = events.split_at(7);
        av2_fixture_clock::check(n, &outcome.native_detail);
        av2_fixture_clock::check(player, &outcome.ttm_detail);
        assert!(n[..6].iter().all(|e| e["status"] == "ai_batch"));
        assert_eq!(n[6]["status"], "terminal");
        assert_eq!(n[6]["end_cause"], "turn_cap");
        assert_eq!(n[0]["before"], player[0]["before"]);
        for (arm, id) in [(n, "N"), (player, design.executor.as_str())] {
            assert!(arm
                .iter()
                .enumerate()
                .all(|(i, e)| e["arm"] == id && e["sequence"] == i && e["key"] == json!(key)));
            assert_eq!(arm.iter().filter(|e| !e["end_cause"].is_null()).count(), 1);
        }
        let path = json!([outcome.native, n]);
        assert_eq!(native.get_or_insert_with(|| path.clone()), &path);
        let count = outcome.coverage.decisions;
        assert!(count > 0);
        assert_eq!(
            player.iter().filter(|e| !e["index"].is_null()).count() as u64,
            count
        );
        // The F teachers can arrive at identical choices by different
        // routes. Compare actual choices, effects and finalization, without
        // requiring a single-frame V proposal to equal a whole R turn.
        if matches!(label, "F-V-2-checkpoint" | "F-R-2-checkpoint") {
            let decisions: Vec<_> = player
                .iter()
                .filter(|e| !e["index"].is_null())
                .map(|e| {
                    json!([
                        e["before"],
                        e["action"],
                        e["index"],
                        e["status"],
                        e["after"]
                    ])
                })
                .collect();
            let terminal = player.iter().find(|e| e["end_cause"].is_string()).unwrap();
            if key.seat == 0 {
                let path = json!([decisions, terminal["after"], outcome.ttm]);
                assert_eq!(
                    observed[key.seat].get_or_insert_with(|| path.clone()),
                    &path
                );
            } else {
                // On seat 1 turn 1, FoundCity reveals natural wonder Lake Retba
                // (+3 era_score / discovered_natural_wonders). Fog-honest V
                // must cancel its remaining suffix immediately after FoundCity
                // and replan Plan 3 [Produce(scout), Move(4), EndTurn], while
                // authoritative R already projected Lake Retba in Plan 2.
                // Both still converge to the identical terminal state and ttm.
                let end_state = json!([
                    terminal["after"]["game"],
                    terminal["after"]["visible"],
                    outcome.ttm
                ]);
                assert_eq!(
                    observed[key.seat].get_or_insert_with(|| end_state.clone()),
                    &end_state
                );
                if design.executor == "V" {
                    let move_after = player
                        .iter()
                        .find(|e| e["decision"] == 5 && !e["index"].is_null())
                        .unwrap();
                    assert_eq!(move_after["turn"], 1);
                    assert_eq!(move_after["plan"], 3);
                    assert_eq!(
                        move_after["action"],
                        json!({"type":"move","unit":4,"to":[3,10]})
                    );
                }
                let (scout_dec, scout_plan, game_hash, log_hash) = if design.executor == "V" {
                    (
                        4,
                        3,
                        "fnv1a64:33823956fa199df7",
                        "fnv1a64:09c96b94a7643e34",
                    )
                } else {
                    (
                        5,
                        2,
                        "fnv1a64:c961f45f51319e63",
                        "fnv1a64:ddf8cec19a311c44",
                    )
                };
                let scout = player
                    .iter()
                    .find(|e| e["decision"] == scout_dec && !e["index"].is_null())
                    .unwrap();
                assert_eq!(scout["turn"], 1);
                assert_eq!(scout["plan"], scout_plan);
                assert_eq!(scout["before"]["game"], game_hash);
                assert_eq!(scout["before"]["log"], log_hash);
                assert_eq!(
                    scout["action"],
                    json!({"type":"produce","city":5,"item":{"unit":"scout"}})
                );
                assert_eq!(scout["status"], "applied");
                assert_eq!(
                    scout["queues"],
                    json!([{"field":"5","before":[],"after":[{"unit":"scout"}]}])
                );
            }
        }
        let labels = if label == "M" {
            "labels_checked"
        } else {
            "unencoded_choices"
        };
        assert_eq!(outcome.ttm_detail.counters[labels], count);
        let row = OutcomeRow {
            schema: OUTCOME.into(),
            key: key.clone(),
            variant: label.into(),
            executor: design.executor.clone(),
            run_sha256: "engineering-fixture".into(),
            outcome,
        };
        eprintln!(
            "av2_menu_trials case {}",
            json!({"row":row,"events":events})
        );
    }
}
