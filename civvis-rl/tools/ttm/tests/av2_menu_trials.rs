//! Three-turn smoke test of the real scalar F/M menus and the common judge.
//! The treatment templates identify controls only. No screen maps are used.
#![cfg(feature = "v2-lab")]

use civvis_env::config::SeatKind::Basic;
use civvis_ttm::lab::protocol::{CaseKey, DecisionSample, Event, OutcomeRow, Study, OUTCOME};
use civvis_ttm::lab::runner::TraceSink;
use civvis_ttm::lab::{contrasts, executor, handler, Result};
use serde_json::{json, Value};

#[derive(Default)]
struct Trace(Vec<Value>);

impl TraceSink for Trace {
    fn event(&mut self, event: &Event) -> Result<()> {
        self.0.push(json!(event));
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
            let mut events = Trace::default();
            let mut changed = design.clone();
            changed.config.width += 1;
            assert!(executor::menu_fixture(&key, &changed, &mut events).is_err());
            let wrong = CaseKey {
                max_turns: 4,
                ..key.clone()
            };
            assert!(executor::menu_fixture(&wrong, design, &mut events).is_err());
            assert!(events.0.is_empty());
            let result = executor::menu_fixture(&key, design, &mut events);
            cases.push((key.clone(), label, design, events, result));
        }
    }
    // Compare only after collecting the fixed schedule for both seats.
    let mut paths = [None, None];
    let mut observed = [None, None];
    for (key, label, design, events, result) in cases {
        let native = &mut paths[key.seat];
        let outcome = result.unwrap();
        outcome.validate(&key, design).unwrap();
        let n: Vec<_> = events.0.iter().filter(|e| e["arm"] == "N").collect();
        let player: Vec<_> = events
            .0
            .iter()
            .filter(|e| e["arm"] == design.executor)
            .collect();
        assert_eq!(n.len() + player.len(), events.0.len());
        assert_eq!(n[0]["before"], player[0]["before"]);
        for arm in [&n, &player] {
            assert!(arm
                .iter()
                .enumerate()
                .all(|(i, e)| e["sequence"] == i && e["key"] == json!(key)));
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
            let path = json!([decisions, terminal["after"], outcome.ttm]);
            assert_eq!(
                observed[key.seat].get_or_insert_with(|| path.clone()),
                &path
            );
            if key.seat == 1 {
                let scout = player
                    .iter()
                    .find(|e| e["decision"] == 5 && !e["index"].is_null())
                    .unwrap();
                assert_eq!(scout["turn"], 1);
                assert_eq!(scout["plan"], if design.executor == "V" { 3 } else { 2 });
                assert_eq!(scout["before"]["game"], "fnv1a64:c961f45f51319e63");
                assert_eq!(scout["before"]["log"], "fnv1a64:ddf8cec19a311c44");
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
            json!({"row":row,"events":events.0})
        );
    }
}
