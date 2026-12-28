#![cfg(feature = "v2-lab")]

//! One serial, externally reserved engineering test. No native controls.
//! Keep the original and treatment together even if replanning changes nothing.

use std::io::{self, Write};

use civvis_ttm::lab::executor::{refresh_fixture, RefreshSplit, Settings, REFRESH_SPLITS};
use civvis_ttm::lab::protocol::{DecisionSample, Event};
use civvis_ttm::lab::runner::TraceSink;
use civvis_ttm::lab::Result;
use serde::Serialize;
use serde_json::{json, Value};

// Keep every transition, including intervening automation and AI batches.
// The standard executor's report carries the original proposal, even when
// the request is cancelled or the final choice is a synthetic fallback.
#[derive(Default, Serialize)]
struct History {
    events: Vec<Value>,
    reports: Vec<Value>,
    terminal: Option<Value>,
    run: Value,
}

impl TraceSink for History {
    fn event(&mut self, e: &Event) -> Result<()> {
        assert_eq!(e.arm, "V");
        match e.status.as_str() {
            "teacher_turn" => {
                let report = &e.resources[0].after;
                self.reports.push(json!({
                    "turn": e.turn, "plans": report["plans"], "ai_clones": report["ai_clones"],
                    "commits": report["commits"], "rollbacks": report["rollbacks"],
                    "ledger": report["ledger"], "attempts": report["attempts"],
                }));
            }
            "terminal" => {
                assert!(self.terminal.is_none());
                self.terminal = Some(json!({
                    "decision": e.decision, "turn": e.turn, "after": e.after, "cause": e.end_cause,
                }));
            }
            _ => {
                let mut row = json!({
                    "decision": e.decision, "turn": e.turn, "seat": e.seat,
                    "source": e.source, "before": e.before, "after": e.after,
                    "action": e.action, "refused": e.refused, "error": e.error,
                    "status": e.status, "order_offset": e.order_offset, "queues": e.queues,
                });
                if let Some(index) = e.index {
                    let offer = &e
                        .resources
                        .iter()
                        .find(|r| r.field == "offered_prefix")
                        .ok_or("missing pre-step menu")?
                        .before;
                    assert_eq!(offer.as_array().unwrap().len(), e.prefix_len);
                    assert_eq!(offer[index], row["action"]);
                    row["index"] = json!(index);
                    row["menu"] = offer.clone();
                    row["plan"] = json!(e.plan);
                    row["parent"] = json!(e.parent);
                }
                self.events.push(row);
            }
        }
        Ok(())
    }

    fn sample(&mut self, _: &DecisionSample) -> Result<()> {
        Err("no learner samples in a refresh fixture".into())
    }
}

impl History {
    fn collect(split: RefreshSplit, treatment: bool) -> Result<Self> {
        let mut history = Self::default();
        history.run = refresh_fixture(split, treatment, &mut history)?;
        Ok(history)
    }

    fn choices(&self) -> Vec<&Value> {
        self.events
            .iter()
            .filter(|e| e["index"].is_number())
            .collect()
    }
}

fn check_effect(h: &History, choice: &Value) {
    // These are the snapshots around Game::apply, before any automatic
    // EndTurn, other seat, or turn-limit finalization in the same Env step.
    let effect = &h.run["effect"];
    let (before, after) = (&effect["before"], &effect["after"]);
    assert_eq!(before["current"], choice["seat"]);
    assert_eq!(before["turn"], choice["turn"]);
    assert_eq!(before["owner"], choice["seat"]);
    assert_eq!(before["queue"], json!([]));
    assert_eq!(effect["city"], h.run["guard"]["city"]);
    if choice["refused"] == true {
        assert_eq!(choice["before"], choice["after"]);
        assert_eq!(before, after);
        assert_eq!(effect["log"], json!([]));
        return;
    }
    let action = &choice["action"];
    assert_eq!(choice["refused"], false);
    assert_eq!(effect["log"], json!([[choice["seat"], action]]));
    match action["type"].as_str().unwrap() {
        "end_turn" => {
            assert!(after["turn"] != before["turn"] || after["current"] != before["current"]);
            assert_eq!(after["queue"], before["queue"]);
        }
        "produce" => {
            assert_eq!(action["city"], effect["city"]);
            assert_eq!(after["owner"], choice["seat"]);
            assert_eq!(after["queue"], json!([action["item"]]));
            assert_eq!(after["turn"], before["turn"]);
            assert_eq!(after["current"], before["current"]);
        }
        _ => panic!("selection outside the archived five-action menu"),
    }
}

fn verify(split: RefreshSplit, old: &History, new: &History, anchor: &Value) {
    let (seed, seat, budget, turn, decision) = split;
    let d = decision as usize;
    let last = u64::from(budget) + 1;
    assert_eq!(old.run["key"], new.run["key"]);
    assert_eq!(old.run["initial"], new.run["initial"]);
    assert_eq!(old.run["guard"], new.run["guard"]);
    let guard = &old.run["guard"];
    assert_eq!(guard["turn"], turn);
    assert_eq!(guard["decision"], decision);
    assert_eq!(guard["plan"], last);
    assert_eq!(guard["city"], anchor["city"]);
    assert_eq!(guard["owner"], seat);
    assert_eq!(guard["queue"], json!([]));
    let offset = guard["offset"].as_u64().unwrap() as usize;
    assert_eq!(guard["proposal"][offset]["action"], guard["menu"][0]);
    assert!(old.run["refreshed"].is_null());
    let refreshed = &new.run["refreshed"];
    assert_eq!(refreshed["plan"], last + 1);
    for field in ["turn", "decision", "view", "menu"] {
        assert_eq!(guard[field], refreshed[field], "{field}");
    }

    let until = |h: &History| {
        h.events
            .iter()
            .position(|e| e["index"].is_number() && e["decision"] == decision)
            .unwrap()
    };
    assert_eq!(old.events[..until(old)], new.events[..until(new)]);
    let prior = |h: &History| h.reports.iter().position(|r| r["turn"] == turn).unwrap();
    assert_eq!(old.reports[..prior(old)], new.reports[..prior(new)]);
    assert_eq!(
        old.choices()[d]["order_offset"],
        new.choices()[d]["order_offset"]
    );

    let queue_field = guard["city"].as_u64().unwrap().to_string();
    for (h, treatment) in [(old, false), (new, true)] {
        let choices = h.choices();
        assert_eq!(h.run["key"]["seed"], seed);
        assert_eq!(h.run["key"]["seat"], seat);
        assert_eq!(h.run["key"]["study"], "engineering");
        assert_eq!(h.run["key"]["max_turns"], 3);
        assert_eq!(h.run["settings"], json!(Settings::observed(budget)));
        assert_eq!(h.run["variant"], format!("M-V-{budget}-checkpoint"));
        assert_eq!(h.run["coverage"]["decisions"], choices.len());
        let terminal = h.terminal.as_ref().unwrap();
        assert_eq!(terminal["decision"], choices.len());
        assert_eq!(terminal["cause"], "turn_cap");
        assert_eq!(terminal["turn"], 4);
        assert_eq!(terminal["after"], h.run["final"]);
        for (i, event) in choices.iter().enumerate() {
            assert_eq!(event["decision"], i);
        }
        for report in &h.reports {
            let plans = report["plans"].as_u64().unwrap();
            let limit = last + u64::from(treatment && report["turn"] == turn);
            assert!((1..=limit).contains(&plans));
            assert_eq!(plans, report["ai_clones"]);
        }
        let choice = choices[d];
        assert_eq!(choice["turn"], turn);
        assert_eq!(choice["seat"], seat);
        assert_eq!(choice["before"], anchor["before"]);
        assert_eq!(choice["menu"], guard["menu"]);
        assert_eq!(choice["plan"], last + u64::from(treatment));
        let found = choices[d - 2];
        let moved = choices[d - 1];
        assert_eq!(found["action"]["type"], "found_city");
        assert_eq!(moved["action"]["type"], "move");
        for step in [found, moved] {
            assert_eq!(step["turn"], turn);
            assert_eq!(step["plan"], last);
            assert_eq!(step["refused"], false);
        }
        assert!(found["queues"]
            .as_array()
            .unwrap()
            .iter()
            .any(|q| q["field"] == queue_field
                && q["before"].is_null()
                && q["after"] == json!([])));
        assert!(moved["menu"]
            .as_array()
            .unwrap()
            .contains(&choice["menu"][2]));
        assert_eq!(choice["menu"][0]["type"], "end_turn");
        let items: Vec<_> = choice["menu"].as_array().unwrap()[1..]
            .iter()
            .map(|a| {
                assert_eq!(a["city"], guard["city"]);
                assert_eq!(a["type"], "produce");
                a["item"]["unit"].as_str().unwrap()
            })
            .collect();
        assert_eq!(items, ["builder", "scout", "slinger", "warrior"]);
        let report = &h.reports[prior(h)];
        assert_eq!(report["plans"], choice["plan"]);
        let ledger = report["ledger"].as_array().unwrap();
        let end = ledger
            .iter()
            .find(|r| r["plan"] == last && r["offset"] == guard["offset"])
            .unwrap();
        assert_eq!(end["action"], choice["menu"][0]);
        if treatment {
            assert_eq!(end["status"], "production_opened");
            if choice["source"] == "learner_attempt" {
                let i = choice["parent"].as_u64().unwrap() as usize;
                assert_eq!(refreshed["proposal"][i]["action"], choice["action"]);
            } else {
                assert_eq!(choice["source"], "fallback");
                assert_eq!(choice["index"], 0);
            }
        } else {
            assert_eq!(end["status"], anchor["v_status"]);
            assert_eq!(choice["source"], "learner_attempt");
            assert_eq!(choice["index"], 0);
            assert_eq!(choice["parent"], guard["offset"]);
            assert_eq!(choice["refused"], false);
        }
        check_effect(h, choice);
    }
}

#[test]
#[ignore = "requires a separate reservation for ten serial engineering starts"]
fn preserved_prefix_production_refresh() -> Result<()> {
    let archive: Value = serde_json::from_str(include_str!(
        "../../../results/action_v2/screen-receipts-394fdab/report.json"
    ))?;
    let anchors = archive["planners"]["splits"].as_array().unwrap();
    assert_eq!(anchors.len(), REFRESH_SPLITS.len());
    let schedule = REFRESH_SPLITS.map(|split @ (seed, seat, budget, turn, decision)| {
        let anchor = anchors
            .iter()
            .find(|a| {
                a["seed"] == seed
                    && a["seat"] == seat
                    && a["budget"] == budget
                    && a["turn"] == turn
                    && a["decision"] == decision
            })
            .expect("not an archived split");
        (split, anchor)
    });
    let mut pairs = Vec::new();
    for (split @ (seed, seat, budget, turn, decision), anchor) in schedule {
        let original = History::collect(split, false)?;
        let refresh = History::collect(split, true)?;
        let a = original.choices();
        let b = refresh.choices();
        // After the first divergence this is a positional comparison only.
        // Retain unmatched tails and unchanged/failed treatments as well.
        let choice = |e: &&Value| json!([e["turn"], e["index"], e["action"], e["refused"]]);
        let changed: Vec<_> = (0..a.len().max(b.len()))
            .filter(|&i| a.get(i).map(choice) != b.get(i).map(choice))
            .collect();
        let record = json!({
            "seed": seed, "seat": seat, "budget": budget, "turn": turn, "decision": decision,
            "original": original, "refresh": refresh, "changed_decisions": changed,
            "same_final": original.run["final"] == refresh.run["final"],
            "same_summary": original.run["ttm"] == refresh.run["ttm"],
        });
        let mut out = io::stderr().lock();
        writeln!(out, "av2_refresh record {record}")?;
        out.flush()?;
        pairs.push((split, original, refresh, anchor));
    }
    for (split, original, refresh, anchor) in pairs {
        verify(split, &original, &refresh, anchor);
    }
    Ok(())
}
