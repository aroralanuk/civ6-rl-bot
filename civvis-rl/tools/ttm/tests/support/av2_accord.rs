//! Every treatment begins on the same pending Expanded decision.
//! The menu receives the assigned switches only. Ledger and board audits
//! run after each choice, independently of the next candidate list.
use super::super::{accord_offers, DecisionCtx, MenuOutcome, MenuSource};
use super::{initial, run, state, Action, Attempt, Env, Restore, Settings, Status, Study};
use civvis_env::config::EnvConfig;
use civvis_env::plugin::TurnState;
use serde_json::{json, Value};

#[path = "av2_accord_effects.rs"]
mod effects;

pub(super) fn compare(
    source: &Env,
    pending: &Status,
    profile: &Restore,
    controls: &[Value],
) -> Value {
    let ctx = source.decision().unwrap();
    assert_eq!(ctx.turn.orders, 0);
    let origin = state(source.game(), ctx.seat);
    let mut trials = Vec::with_capacity(16);
    for mask in 0..8 {
        for (extra, control) in controls.iter().enumerate() {
            let mut row = profile.with_mask(mask, || {
                run(
                    source,
                    pending,
                    control["variant"].as_str().unwrap(),
                    Settings::observed(extra as u8),
                    Study::Accord(mask),
                )
            });
            row["phase"] = json!("expanded");
            assert_eq!(initial(&row), initial(control));
            assert_eq!(row["steps"][0]["before"], origin);
            assert_eq!(row["steps"][0]["menu"], json!(source.candidates()));
            if mask == 0 {
                let mut original = row.clone();
                for key in ["mask", "proofs"] {
                    original.as_object_mut().unwrap().remove(key).unwrap();
                }
                assert_eq!(&original, control);
            }
            trials.push(row);
        }
    }
    assert_eq!(state(source.game(), ctx.seat), origin);
    json!({"turn":origin["turn"],"trials":trials})
}

// The same passive source supplies the ordinary Accord control and both
// rechecks. Only the second request's authorization differs between forks.
pub(super) fn purchases(
    source: &Env,
    pending: &Status,
    profile: &Restore,
    decision: &Value,
) -> Vec<Value> {
    let seat = pending.seat.unwrap();
    let turn = source.game().turn;
    let teacher = |extra| super::Teacher::new(seat, true, Settings::observed(extra)).unwrap();
    if seat != 0 || !matches!(turn, 57 | 58) {
        super::retry::deny(source, pending, 1);
        assert!(teacher(0).purchase_fixture(source, pending, true).is_err());
        return vec![];
    }
    super::retry::deny(source, pending, 0);
    super::retry::deny(source, pending, 2);
    assert!(teacher(2).purchase_fixture(source, pending, true).is_err());
    assert!(teacher(0).continuation_fixture(source, pending).is_err());

    let origin = state(source.game(), seat);
    let mut rows = vec![];
    for mask in [3u8, 7] {
        for extra in 0..=1u8 {
            let control = &decision["trials"][usize::from(2 * mask + extra)];
            let variant = control["variant"].as_str().unwrap();
            let refusal = &control["steps"][3];
            assert_eq!(refusal["action"]["peace"], true);
            assert_eq!(refusal["refused"], true);
            let arm = |allow_buy| {
                let mut trial = profile.with_mask(mask, || {
                    run(
                        source,
                        pending,
                        variant,
                        Settings::observed(extra),
                        Study::Purchase { mask, allow_buy },
                    )
                });
                trial["phase"] = json!("expanded");
                assert_eq!(initial(&trial), initial(control));
                for field in ["steps", "payments", "proofs"] {
                    assert_eq!(
                        &trial[field].as_array().unwrap()[..4],
                        &control[field].as_array().unwrap()[..4]
                    );
                }
                assert_eq!(trial["steps"][4]["menu"], control["steps"][4]["menu"]);
                assert!(trial["report"]["rollbacks"].as_u64().unwrap() >= 1);
                assert!(trial["steps"]
                    .as_array()
                    .unwrap()
                    .iter()
                    .all(|s| s["selection"]["synthetic"] == true
                        || s["selection"]["plan"] != 1
                        || s["selection"]["offset"].as_u64().unwrap()
                            <= if allow_buy { 5 } else { 4 }));
                trial
            };
            let scout = arm(false);
            let full = arm(true);
            for field in ["steps", "payments", "proofs"] {
                assert_eq!(
                    &scout[field].as_array().unwrap()[..5],
                    &full[field].as_array().unwrap()[..5]
                );
            }
            for field in ["before", "menu"] {
                assert_eq!(scout["steps"][5][field], full["steps"][5][field]);
            }
            if extra == 1 {
                super::retry::compare(source, pending, profile, mask, [control, &scout, &full]);
                // The disabled offer gives the same prevented repeat, but
                // there was no indexed refusal. It must never release work.
                super::retry::unoffered(
                    source,
                    pending,
                    profile,
                    mask - 2,
                    &decision["trials"][usize::from(2 * (mask - 2) + 1)],
                );
            }
            rows.push(json!({"turn":turn, "mask":mask,"variant":variant,
                             "scout":scout,"full":full}));
        }
    }
    assert_eq!(origin, state(source.game(), seat));
    rows
}

// Preserve the original four continuations verbatim, and emit the
// independent diagnostics and the single additional fork separately.
pub(super) fn continuation(
    source: &Env,
    pending: &Status,
    profile: &Restore,
    controls: &Value,
) -> (Vec<Value>, Vec<Value>) {
    let seat = pending.seat.unwrap();
    let origin = state(source.game(), seat);
    let mask = if seat == 1 { 3 } else { 7 };
    let mut rows = vec![];
    let mut checks = vec![];
    if seat == 0 {
        let denied = super::Teacher::new(seat, true, Settings::observed(0)).unwrap();
        assert!(denied.continuation_fixture(source, pending).is_err());
    }
    for extra in usize::from(seat == 0)..=1 {
        let control = &controls["trials"][2 * usize::from(mask) + extra];
        let mut trial = profile.with_mask(mask, || {
            run(
                source,
                pending,
                control["variant"].as_str().unwrap(),
                Settings::observed(extra as u8),
                Study::Continuation(mask),
            )
        });
        let projection = trial.as_object_mut().unwrap().remove("projection").unwrap();
        trial["phase"] = json!("expanded");
        assert_eq!(initial(&trial), initial(control));
        let prefix = control["steps"]
            .as_array()
            .unwrap()
            .iter()
            .position(|s| s["refused"] == true);
        if let Some(idx) = prefix {
            for field in ["steps", "payments", "proofs"] {
                assert_eq!(
                    &trial[field].as_array().unwrap()[..=idx],
                    &control[field].as_array().unwrap()[..=idx]
                );
            }
        } else {
            assert_eq!(control, &trial);
        }
        let mut check = json!({"variant":trial["variant"], "turn":origin["turn"],
            "mask":mask, "projection":projection});
        if seat == 1 {
            rows.push(trial);
        } else {
            check["trial"] = trial;
        }
        checks.push(check);
    }
    assert_eq!(state(source.game(), seat), origin);
    (rows, checks)
}

pub(super) struct Audit<'a> {
    cfg: &'a EnvConfig,
    turn: TurnState,
    mask: u8,
    proofs: Vec<Value>,
}

impl<'a> Audit<'a> {
    pub(super) fn new(source: &'a Env, mask: u8) -> Self {
        let ctx = source.decision().unwrap();
        Self {
            cfg: ctx.cfg,
            turn: ctx.turn.clone(),
            mask,
            proofs: vec![],
        }
    }

    pub(super) fn push(&mut self, a: &Attempt, menu: &[Action]) {
        assert_eq!(a.order_offset, Some(self.turn.orders));
        let public = a.before.player_decision_view(a.seat);
        let ctx = DecisionCtx {
            cfg: self.cfg,
            seat: a.seat,
            turn: &self.turn,
            game: &a.before,
            view: Some(&public),
        };
        // Rebuild the unchanged prefix without access to the active mask.
        let mut base = vec![];
        assert_eq!(
            Restore::default().candidates(&ctx, &mut base),
            MenuOutcome::Ready
        );
        assert!(menu.starts_with(&base));
        let mut eligible = vec![];
        if self.turn.orders >= 2
            && self.turn.orders < self.cfg.order_cap
            && base.first() == Some(&Action::EndTurn)
        {
            if self.mask == 7 && self.turn.orders == 2 {
                accord_offers::check(&public, a.seat);
            }
            eligible = accord_offers::additions(&public, a.seat, 7);
            eligible.retain(|x| !self.turn.refused.contains(x) && !base.contains(x));
        }
        let mut expected = base.clone();
        for order in &eligible {
            let bit = match order {
                Action::ChooseDedication { .. } => 1,
                Action::ProposeDeal { peace: true, .. } => 2,
                Action::ChoosePantheon { .. } => 4,
                _ => panic!("unassigned order"),
            };
            if self.mask & bit != 0 && expected.len() < self.cfg.k_max {
                expected.push(order.clone());
            }
        }
        assert_eq!(menu, expected);
        self.proofs
            .push(json!({"base":base.len(),"eligible":eligible,
            "effect":effects::effect(a),"error":a.error}));
        self.turn.orders += 1;
        if a.error.is_some() {
            self.turn.refused.push(a.action.clone());
        } else if let Action::Produce { city, .. } = &a.action {
            self.turn.produced.push(*city);
        }
    }

    pub(super) fn finish(self, row: &mut Value) {
        row["mask"] = json!(self.mask);
        row["proofs"] = json!(self.proofs);
    }
}
