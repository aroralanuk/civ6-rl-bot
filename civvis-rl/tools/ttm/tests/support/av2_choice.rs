//! Start a fresh teacher at a pending decision. Only the audit code sees
//! these traces and the separate hypothetical treasury projections.
use super::{matched, Action, Env, Fingerprint, Restore};
use civvis::ai::{AdvancedAi, Ai};
use civvis::game::Game;
use civvis_env::env::Status;
use civvis_env::trace::{Attempt, Event, Source};
use civvis_ttm::lab::executor::{Settings, Teacher};
use civvis_ttm::lab::observed::{self, View};
use civvis_ttm::lab::protocol::digest;
use serde_json::{json, Value};

#[path = "av2_accord.rs"]
mod accord;
#[path = "av2_earned.rs"]
mod earned;
#[path = "av2_payments.rs"]
mod payments;
#[path = "av2_player_diff.rs"]
mod player_diff;
#[path = "av2_retry.rs"]
mod retry;

pub(super) fn search(
    stock: &Env,
    expanded: &Env,
    profile: &Restore,
    purchases: &mut Vec<Value>,
) -> (Value, Vec<Value>, Value, Vec<Value>) {
    earned::search(stock, expanded, profile, purchases)
}

pub(super) fn take_audits(runs: &mut [Value]) -> Vec<Value> {
    runs.iter_mut()
        .filter_map(|row| {
            let mut audit = row.as_object_mut()?.remove("audit")?;
            audit["variant"] = row["variant"].clone();
            audit["phase"] = row["phase"].clone();
            Some(audit)
        })
        .collect()
}

fn state(game: &Game, seat: usize) -> Value {
    let board = Fingerprint::of(game, seat);
    let view = View::observe(game, seat);
    let public = view.game();
    let units: Vec<_> = public
        .player_unit_ids(seat)
        .into_iter()
        .map(|id| {
            let u = &public.units[&id];
            json!({"id": id, "kind": u.kind, "owner": u.owner, "formation": u.formation,
            "pos": u.pos, "moves": u.moves_left, "linked_to": u.linked_to})
        })
        .collect();
    let mut cities = json!({});
    for id in public.player_city_ids(seat) {
        let c = &public.cities[&id];
        cities[id.to_string()] = json!([c.owner, c.captured_from]);
    }
    json!({"game": format!("{:016x}",board.game), "log":format!("{:016x}",board.log),
        "length":board.log_len, "view":view.digest(), "turn":game.turn, "current":game.current,
        "gold":public.players[seat].gold, "faith":public.players[seat].faith,
        "units":units, "cities":cities})
}

fn observe(view: &View) -> Value {
    let mut ai = AdvancedAi::new();
    ai.set_fog_honest(true);
    let first = observed::plan(&mut ai, view);
    let requests: Vec<_> = first
        .requests
        .iter()
        .map(|r| json!({"target": r.target, "action": r.action}))
        .collect();
    // PlanReport is observer-only and has no Serialize implementation.
    // Preserve the optional coordinated-war report verbatim for inspection.
    let strategy = ai.plan_report().map(|p| {
        let forces: Vec<_> = p
            .forces
            .iter()
            .map(|f| {
                json!({"domain":f.domain,"posture":f.posture,"units":f.units,
                "objective":f.objective,"readiness":f.readiness,"strength_ratio":f.strength_ratio})
            })
            .collect();
        json!({"strategy":p.strategy, "victory_target":p.victory_target, "rush":p.rush,
            "target_player":p.target_player, "target_city":p.target_city,
            "threatened_city":p.threatened_city, "desired_cities":p.desired_cities,
            "assessed_turn":p.assessed_turn, "peace_offers":p.peace_offers,
            "peace_routed":p.peace_routed, "peace_asks_city":p.peace_asks_city, "forces":forces,
            "war":p.war.map(|w| format!("{w:?}"))})
    });
    json!({"requests":requests, "overflow":first.overflow, "strategy":strategy,
           "view":view.digest(), "gold":view.game().players[view.seat()].gold})
}

// One changing input, no edits to an Env, and no application to a real game.
pub(super) fn balances(source: &Env) -> Vec<Value> {
    let seat = source.decision().unwrap().seat;
    let original = View::observe(source.game(), seat);
    let starting = original.game().players[seat].gold;
    assert_eq!(starting, 80.);
    let public = digest(original.game()).unwrap();
    let mut rows = vec![];
    for bank in [
        80, 129, 130, 179, 180, 204, 205, 279, 280, 379, 380, 404, 405, 454, 455, 800,
    ] {
        let mut board = source.game().clone();
        board.players[seat].gold = f64::from(bank);
        let view = View::observe(&board, seat);
        let mut normal = view.game().clone();
        normal.players[seat].gold = starting;
        assert_eq!(digest(&normal).unwrap(), public);
        rows.push(observe(&view));
    }
    assert_eq!(rows[0], observe(&original));
    rows
}

fn receipt(a: &Attempt) -> Value {
    let mut log = a.after.log.since(a.before.log.len());
    if a.error.is_none() {
        assert_eq!(
            log.next().map(|(id, action)| (*id, action)),
            Some((a.seat, &a.action))
        );
    }
    assert!(log.next().is_none());
    json!({"action":a.action, "refused":a.error.is_some(),
           "before":state(&a.before,a.seat), "after":state(&a.after,a.seat)})
}

#[derive(Clone, Copy, PartialEq)]
enum Study {
    Choice,
    Earned,
    Accord(u8),
    Continuation(u8),
    Purchase {
        mask: u8,
        allow_buy: bool,
    },
    Retry {
        mask: u8,
        prefix: civvis_ttm::lab::executor::RetryPrefix,
    },
}

fn run(source: &Env, pending: &Status, variant: &str, settings: Settings, study: Study) -> Value {
    let mut env = source.fork();
    let mut status = pending.clone();
    let seat = status.seat.unwrap();
    let turn = env.game().turn;
    let historical = study == Study::Choice;
    let mut panels = match study {
        Study::Continuation(mask)
        | Study::Accord(mask)
        | Study::Purchase { mask, .. }
        | Study::Retry { mask, .. } => Some(accord::Audit::new(source, mask)),
        _ => None,
    };
    let mut audit =
        (historical && variant.starts_with('V')).then(|| player_diff::Audit::new(source, seat));
    let mut charges = vec![];
    let mut work = None;
    let retrying = matches!(study, Study::Retry { .. });
    let mut teacher = Teacher::new(seat, true, settings).unwrap();
    if matches!(study, Study::Continuation(_)) {
        teacher = teacher.continuation_fixture(&env, &status).unwrap();
    }
    if let Study::Retry { prefix, .. } = study {
        teacher = teacher.retry_fixture(&env, &status, prefix).unwrap();
    }
    if let Study::Purchase { allow_buy, .. } = study {
        teacher = teacher.purchase_fixture(&env, &status, allow_buy).unwrap();
    }
    let mut menu = env.candidates().to_vec();
    let mut steps = vec![];
    let mut automatic = vec![];
    let report = teacher
        .play_turn(&mut env, &mut status, |selection, events| {
            let Some(Event::Attempt(a)) = events.first() else {
                panic!("missing attempt")
            };
            assert_eq!((a.seat, a.before.turn), (seat, turn));
            assert_eq!(selection.prefix_len, menu.len());
            assert_eq!(menu[selection.index], a.action);
            assert!(matches!(a.source, Source::Learner { index, menu_len }
            if index == selection.index && menu_len == menu.len()));
            if let Some(record) = &mut audit {
                record.step(a);
            }
            if !historical {
                charges.push(payments::payment(a));
                if retrying && matches!(a.action, Action::Improve { .. }) {
                    assert!(work.replace(retry::work(a)).is_none());
                }
            }
            if let Some(panels) = &mut panels {
                panels.push(a, &menu);
            }
            let mut step = receipt(a);
            step["selection"] = json!(selection);
            step["menu"] = json!(menu);
            steps.push(step);
            // Keep only the immediate teacher actions. In particular do not
            // attribute later opponent orders or next-turn movement to this plan.
            for event in &events[1..] {
                let Event::Attempt(next) = event else { break };
                if next.seat != seat || next.before.turn != turn {
                    break;
                }
                assert!(matches!(next.source, Source::AutoSingle));
                assert_eq!(next.action, Action::EndTurn);
                assert!(next.error.is_none());
                automatic.push(receipt(next));
            }
            let Some(Event::Advance { offer, .. }) = events.last() else {
                panic!("missing advance")
            };
            menu = offer.as_ref().map(|o| o.menu.clone()).unwrap_or_default();
            Ok(())
        })
        .unwrap();
    assert_eq!(report.attempts.len(), steps.len());
    assert!(!steps.is_empty() && automatic.len() <= 1);
    assert!(report.plans >= 1 && report.plans <= 1 + u64::from(settings.extra));
    for (attempt, step) in report.attempts.iter().zip(&steps) {
        assert_eq!(json!(attempt.action), step["action"]);
        assert_eq!(json!(attempt.selection), step["selection"]);
        assert_eq!(attempt.refused, step["refused"]);
    }
    let projection = report.continuation_audit.as_ref();
    assert_eq!(
        projection.is_some(),
        matches!(study, Study::Continuation(_)) || retrying
    );
    let mut report = json!(report);
    for field in ["planning_ns", "replan_ns", "wall_ns"] {
        report.as_object_mut().unwrap().remove(field).unwrap();
    }
    let mut out = json!({"variant":variant,"steps":steps,"automatic":automatic,"report":report});
    if let Some(projection) = projection {
        if retrying {
            out["frames"] = projection.clone();
            out["work"] = json!(work);
        } else {
            out["projection"] = projection.clone();
        }
    }
    if let Some(audit) = audit {
        out["audit"] = audit.finish(&report);
    }
    if !historical {
        out["payments"] = json!(charges);
    }
    if let Some(panels) = panels {
        panels.finish(&mut out);
    }
    out
}

fn initial(run: &Value) -> Vec<&Value> {
    run["report"]["ledger"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|e| e["plan"] == 1 && e["status"] != "synthetic")
        .map(|e| &e["action"])
        .collect()
}

pub(super) fn phase(name: &str, source: &Env, status: &Status) -> Vec<Value> {
    let origin = state(source.game(), status.seat.unwrap());
    let control = observe(&View::observe(source.game(), status.seat.unwrap()));
    let mut runs = vec![];
    for (variant, settings) in [
        ("L", Settings::legacy()),
        ("R0", Settings::corrected(0)),
        ("R1", Settings::corrected(1)),
        ("R2", Settings::corrected(2)),
        ("V0", Settings::observed(0)),
        ("V1", Settings::observed(1)),
        ("V2", Settings::observed(2)),
    ] {
        let mut row = run(source, status, variant, settings, Study::Choice);
        assert_eq!(row["steps"][0]["before"], origin);
        assert_eq!(row["steps"][0]["menu"], json!(source.candidates()));
        if variant.starts_with('V') {
            assert_eq!(
                initial(&row),
                control["requests"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .map(|r| &r["action"])
                    .collect::<Vec<_>>()
            );
        }
        row["phase"] = json!(name);
        runs.push(row);
    }
    assert_eq!(state(source.game(), status.seat.unwrap()), origin);
    assert!(control["requests"]
        .as_array()
        .unwrap()
        .iter()
        .all(|r| r["target"].is_null()));
    runs[4]["observed"] = control;
    runs
}

pub(super) fn paired(
    stock: &Env,
    stock_status: &Status,
    one: &Env,
    one_status: &Status,
) -> Vec<Value> {
    matched(stock, one);
    let mut runs = phase("stock", stock, stock_status);
    let added = phase("one", one, one_status);
    for (a, b) in runs.iter().zip(&added) {
        assert_eq!(initial(a), initial(b));
        assert_eq!(a["steps"][0]["before"], b["steps"][0]["before"]);
    }
    assert_eq!(runs[4]["observed"], added[4]["observed"]);
    runs.extend(added);
    runs
}
