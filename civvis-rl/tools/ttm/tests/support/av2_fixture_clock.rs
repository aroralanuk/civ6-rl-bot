use civvis_ttm::lab::protocol::Arm;
use serde_json::{json, Value};

// On 100123 both majors stay alive and Free Cities stays dormant.
// The sixth EndTurn wraps to T4 before the separate draw finalizer.
fn state(ends: usize) -> Value {
    json!({"turn": ends / 2 + 1, "seat": ends % 2, "alive": [true, true, false], "finished": false})
}

pub fn check(events: &[Value], detail: &Arm) {
    let key = &events[0]["key"];
    assert_eq!(key["study"], "engineering");
    assert_eq!(key["seed"], 100_123);
    assert_eq!(key["max_turns"], 3);
    let mut ends = 0;
    let mut terminal = false;
    for e in events {
        let resources = e["resources"].as_array().unwrap();
        let advance = match e["status"].as_str().unwrap() {
            "teacher_turn" => {
                // The final teacher report can follow the terminal event.
                assert_eq!(resources.len(), 1);
                assert_eq!(resources[0]["field"], "executor");
                continue;
            }
            "terminal" => {
                assert!(resources.is_empty());
                assert!(!terminal);
                assert_eq!(ends, 6);
                assert_eq!(e["turn"], 4);
                assert_eq!(e["end_cause"], "turn_cap");
                terminal = true;
                continue;
            }
            // Each batch includes its fallback EndTurn, if needed.
            "ai_batch" | "replay_batch" => true,
            "applied" | "expansion_applied" => {
                assert_eq!(e["refused"], false);
                e["action"]["type"] == "end_turn"
            }
            "refused" | "expansion_refused" => {
                assert_eq!(e["refused"], true);
                assert_eq!(e["before"], e["after"]);
                false
            }
            status => panic!("unexpected fixture status {status}"),
        };
        assert!(ends < 6);
        let before = state(ends);
        assert_eq!(e["turn"], before["turn"]);
        assert_eq!(e["seat"], before["seat"]);
        ends += usize::from(advance);
        let (clock, prior) = resources.split_last().expect("missing seat_clock");
        assert!(prior.iter().all(|c| c["field"] != "seat_clock"));
        assert_eq!(
            clock,
            &json!({"field": "seat_clock", "before": before, "after": state(ends)})
        );
    }
    assert!(terminal);
    assert_eq!(detail.victory_type, "draw");
    assert_eq!(detail.alive, [true; 2]);
}
