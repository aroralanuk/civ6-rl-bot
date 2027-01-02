//! Audit V's single public projection on the six choice histories. Only the
//! indexed actions advance it, even when Env subsequently ends the turn.
use std::collections::{BTreeMap, BTreeSet};

use civvis::game::{Action, Game};
use civvis_env::env::Env;
use civvis_env::hash::FOG_MEMORY_FIELDS;
use civvis_env::trace::{Attempt, Source};
use civvis_ttm::lab::observed::View;
use civvis_ttm::lab::protocol::{digest, sha256};
use serde::Serialize;
use serde_json::{json, Map, Value};

pub(super) struct Audit {
    seat: usize,
    projection: Game,
    origin: String,
    steps: Vec<Step>,
}

#[derive(Serialize)]
struct Step {
    step: usize,
    index: usize,
    action: Action,
    before: Comparison,
    after: Comparison,
}

#[derive(Serialize)]
struct Comparison {
    view: String,
    projected_sha256: String,
    actual_sha256: String,
    agenda_view: Value,
    fields: Vec<String>,
    differences: BTreeMap<String, Value>,
}

// Match executor::same_player, including counters and explored ground.
fn panel(game: &Game, seat: usize) -> Map<String, Value> {
    let Value::Object(mut player) = serde_json::to_value(&game.players[seat]).unwrap() else {
        panic!("missing player fields")
    };
    for field in FOG_MEMORY_FIELDS {
        player.remove(field);
    }
    player
}

fn summary(field: Option<&Value>) -> Value {
    let Some(value) = field else {
        return json!({"present":false});
    };
    let bytes = serde_json::to_vec(value).unwrap();
    let mut result = json!({"present":true, "bytes":bytes.len(), "sha256":sha256(&bytes)});
    if bytes.len() <= 256 {
        result["value"] = value.clone();
    }
    result
}

impl Audit {
    pub(super) fn new(source: &Env, seat: usize) -> Self {
        let initial = View::observe(source.game(), seat);
        let majors: Vec<_> = initial
            .game()
            .players
            .iter()
            .filter(|p| !p.is_minor && !p.is_barbarian)
            .map(|p| p.id)
            .collect();
        assert_eq!(majors, [0, 1]);
        assert!(majors.contains(&seat));
        assert_eq!(initial.game().current, seat);
        Self {
            seat,
            projection: initial.game().clone(),
            origin: initial.digest(),
            steps: vec![],
        }
    }

    fn compare(&self, view: &View) -> Comparison {
        let projected = panel(&self.projection, self.seat);
        let actual = panel(view.game(), self.seat);
        let mut differences = BTreeMap::new();
        for key in projected
            .keys()
            .chain(actual.keys())
            .collect::<BTreeSet<_>>()
        {
            let (p, a) = (projected.get(key), actual.get(key));
            if p != a {
                differences.insert(
                    key.clone(),
                    json!({"projected":summary(p), "actual":summary(a)}),
                );
            }
        }
        let other = 1 - self.seat;
        Comparison {
            view: view.digest(),
            projected_sha256: digest(&projected).unwrap(),
            actual_sha256: digest(&actual).unwrap(),
            // A missing entry serializes as null, distinct from indifference (0).
            agenda_view: json!({
                "projected": self.projection.players[self.seat].agenda_view.get(&other),
                "actual": view.game().players[self.seat].agenda_view.get(&other),
            }),
            fields: differences.keys().cloned().collect(),
            differences,
        }
    }

    pub(super) fn step(&mut self, a: &Attempt) {
        let Source::Learner { index, menu_len } = a.source else {
            panic!("expected an indexed attempt")
        };
        assert_eq!(a.seat, self.seat);
        assert!(index < menu_len && a.error.is_none());
        let prior = View::observe(&a.before, self.seat);
        let before = self.compare(&prior);
        if let Some(last) = self.steps.last() {
            assert_ne!(last.action, Action::EndTurn);
            assert_eq!(before.view, last.after.view);
        } else {
            assert_eq!(before.view, self.origin);
            // A conditional finishing volley would precede ordinary research.
            assert!(matches!(a.action, Action::Research { .. }));
        }
        match &a.action {
            Action::Move { to, .. } => {
                for g in [&self.projection, prior.game()] {
                    assert!(!g.barb_camps.contains_key(to));
                    assert_ne!(
                        g.map.get(*to).and_then(|t| t.improvement).as_deref(),
                        Some("barbarian_camp")
                    );
                }
            }
            Action::Research { .. }
            | Action::Civic { .. }
            | Action::Produce { .. }
            | Action::Improve { .. }
            | Action::EndTurn => {}
            _ => panic!("unsupported choice order"),
        }
        self.projection
            .apply(self.seat, &a.action)
            .expect("public projection refused an indexed order");
        let next = View::observe(&a.after, self.seat);
        for g in [&self.projection, next.game()] {
            assert!(
                g.player_unit_ids(self.seat)
                    .iter()
                    .all(|id| prior.game().units.contains_key(id)),
                "unexpected unit birth"
            );
            assert!(
                g.player_city_ids(self.seat)
                    .iter()
                    .all(|id| prior.game().cities.contains_key(id)),
                "unexpected city birth"
            );
        }
        let after = self.compare(&next);
        self.steps.push(Step {
            step: self.steps.len(),
            index,
            action: a.action.clone(),
            before,
            after,
        });
    }

    pub(super) fn finish(self, report: &Value) -> Value {
        assert_eq!(report["plans"], 1);
        for count in [
            "bindings",
            "skipped_conditions",
            "expansions",
            "synthetic",
            "overflows",
        ] {
            assert_eq!(report[count], 0, "unsupported {count}");
        }
        let last = self.steps.last().expect("no indexed choice actions");
        let explicit = last.action == Action::EndTurn;
        let attempts = report["attempts"].as_array().unwrap();
        let ledger = report["ledger"].as_array().unwrap();
        assert_eq!(attempts.len(), self.steps.len());
        assert_eq!(ledger.len(), self.steps.len() + usize::from(!explicit));
        let mut first_difference = None;
        for ((row, attempt), entry) in self.steps.iter().zip(attempts).zip(ledger) {
            let selection = &attempt["selection"];
            assert_eq!(selection["index"], row.index);
            assert_eq!(selection["plan"], 1);
            assert_eq!(selection["offset"], row.step);
            assert_eq!(selection["expansion"], false);
            assert_eq!(selection["synthetic"], false);
            assert_eq!(attempt["refused"], false);
            assert_eq!(attempt["action"], json!(row.action));
            assert_eq!(entry["plan"], selection["plan"]);
            assert_eq!(entry["offset"], selection["offset"]);
            assert_eq!(entry["action"], attempt["action"]);
            if row.action != Action::EndTurn {
                assert_eq!(entry["status"], "exact");
            }
            for (side, comparison) in [("before", &row.before), ("after", &row.after)] {
                if first_difference.is_none() && !comparison.fields.is_empty() {
                    first_difference =
                        Some(json!({"step":row.step, "side":side, "fields":comparison.fields}));
                }
            }
        }
        let end = ledger.last().unwrap();
        assert_eq!(end["action"], json!(Action::EndTurn));
        assert_eq!(end["plan"], 1);
        assert_eq!(end["offset"], ledger.len() - 1);
        let expected = if !explicit {
            "advanced"
        } else if last.after.fields.is_empty() {
            "exact"
        } else {
            "closing_player_changed"
        };
        assert_eq!(end["status"], expected);
        json!({
            "seat": self.seat,
            "other_major": 1 - self.seat,
            "steps": self.steps,
            "first_difference": first_difference,
            "closing_status": explicit.then_some(&end["status"]),
        })
    }
}
