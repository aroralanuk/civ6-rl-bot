//! A receipt cannot waive terminal identity. The script has to match U
//! exactly. N and U can differ in AI notes, but not in play or fog memory.
use super::{CaseKey, Event, Outcome, Result};
use crate::lab::controls::same_summary;
use crate::lab::protocol::Summary;
use serde::Deserialize;
use std::collections::BTreeMap;

#[derive(Deserialize, PartialEq)]
struct Endpoint {
    game: String,
    log: String,
    log_len: u64,
    without_notes: String,
    fog_memory: String,
}

#[derive(Default)]
pub(super) struct Controls(BTreeMap<(u64, usize, bool), (Endpoint, Summary)>);

impl Controls {
    pub(super) fn join(&mut self, key: &CaseKey, row: &Outcome, event: &Event) -> Result<()> {
        let mut states = event.resources.iter().filter(|r| r.field == "state");
        let state = states.next().ok_or("missing reference terminal state")?;
        let left: Endpoint = serde_json::from_value(state.before.clone())?;
        let right: Endpoint = serde_json::from_value(state.after.clone())?;
        let n = &row.native_detail.counters;
        let t = &row.ttm_detail.counters;
        if states.next().is_some()
            || event.turn != row.ttm.turn
            || event.seat != key.seat
            || event.before.game != left.game
            || event.before.log != left.log
            || event.after.game != right.game
            || event.after.log != right.log
            || state.before["visible"] != event.before.visible
            || state.after["visible"] != event.after.visible
            || n.get("successful_orders") != Some(&left.log_len)
            || t.get("successful_orders") != Some(&right.log_len)
        {
            return Err(format!("detached reference terminal for {key:?}").into());
        }
        if event.arm == "E0"
            && (state.before != state.after
                || !same_summary(&row.native, &row.ttm)
                || t.get("log_equal") != Some(&1)
                || t.get("summary_equal") != Some(&1))
        {
            return Err(format!("E0 differs from U for {key:?}").into());
        }
        // This reader is only used on the registered C panel. map_keys
        // verifies every other key component and the required variants.
        let slot = (key.seed, key.seat, key.fog_honest);
        if let Some((prior, summary)) = self.0.get(&slot) {
            if *prior != left || !same_summary(summary, &row.native) {
                return Err(format!("inconsistent N/U reference for {key:?}").into());
            }
        } else {
            self.0.insert(slot, (left, row.native.clone()));
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::lab::protocol::{Change, Study};
    use civvis_env::config::SeatKind::Basic;
    use serde_json::json;

    fn fixture() -> (Outcome, Event) {
        let mut row = Outcome::example();
        row.native_detail
            .counters
            .insert("successful_orders".into(), 3);
        row.ttm_detail.counters = BTreeMap::from([
            ("log_equal".into(), 1),
            ("summary_equal".into(), 1),
            ("successful_orders".into(), 3),
        ]);
        let mut event = Event::example(CaseKey {
            study: Study::C,
            seed: 10_000,
            seat: 0,
            fog_honest: true,
            replicate: 0,
            opponent_seed_salt: 0,
            opp: Basic,
            free_cities: Basic,
            max_turns: 250,
        });
        event.arm = "E0".into();
        event.turn = row.ttm.turn;
        event.status = "terminal".into();
        let state = json!({"game":event.before.game,"log":event.before.log,"log_len":3,
            "visible":event.before.visible,"notes":"note","without_notes":"cleared","fog_memory":"memory"});
        event.resources.push(Change {
            field: "state".into(),
            before: state.clone(),
            after: state,
        });
        (row, event)
    }

    #[test]
    fn script_identity_includes_notes_counters_and_summary() {
        let (mut row, mut terminal) = fixture();
        let check = |row: &Outcome, e: &Event| Controls::default().join(&e.key, row, e);
        check(&row, &terminal).unwrap();
        terminal.resources[0].after["notes"] = json!("mismatch");
        assert!(check(&row, &terminal).is_err());
        terminal.resources[0].after["notes"] = json!("note");
        row.ttm.score[1] += 1;
        assert!(check(&row, &terminal).is_err());
        row.ttm.score[1] -= 1;
        row.ttm_detail.counters.remove("log_equal");
        assert!(check(&row, &terminal).is_err());
    }

    #[test]
    fn only_notes_can_differ_between_control_arms() {
        let (row, mut e) = fixture();
        let mut controls = Controls::default();
        controls.join(&e.key, &row, &e).unwrap();
        e.arm = "F-exact".into();
        e.resources[0].before["notes"] = json!("different");
        e.before.visible = "different-view".into();
        e.resources[0].before["visible"] = json!(e.before.visible);
        // The treatment can have a different board from its control.
        e.after.game = "different-game".into();
        e.resources[0].after["game"] = json!(e.after.game);
        controls.join(&e.key, &row, &e).unwrap();
        e.resources[0].before["fog_memory"] = json!("different");
        assert!(controls.join(&e.key, &row, &e).is_err());
        e.key.fog_honest = false;
        controls.join(&e.key, &row, &e).unwrap();
        e.before.game = "detached".into();
        assert!(controls.join(&e.key, &row, &e).is_err());
    }
}
