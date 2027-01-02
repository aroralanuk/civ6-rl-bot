//! Two independent starts on the public engineering fixture. The comparison
//! templates supply settings only. No campaign or split is opened here.
use civvis_env::config::{
    EnvConfig,
    SeatKind::{Basic, Random},
};

use super::{episode, menu::MenuControl, replay::ReplayFilter};
use crate::lab::{
    contrasts, executor, native,
    protocol::{CaseKey, Design, Outcome, Study},
    runner::TraceSink,
    Result,
};

enum Member<'a> {
    Replay(EnvConfig, ReplayFilter),
    Menu(MenuStart<'a>),
}

// Only this dispatcher can hand a resolved menu to the scalar driver.
// Consume it once, after N's final event has reached the sink.
pub(in crate::lab) struct MenuStart<'a> {
    key: &'a CaseKey,
    design: &'a Design,
    cfg: EnvConfig,
    control: MenuControl,
}

impl<'a> MenuStart<'a> {
    pub(in crate::lab) fn into_parts(self) -> (&'a CaseKey, &'a Design, EnvConfig, MenuControl) {
        (self.key, self.design, self.cfg, self.control)
    }
}

fn resolve<'a>(key: &'a CaseKey, design: &'a Design) -> Result<(EnvConfig, Member<'a>)> {
    if key.study != Study::Engineering
        || key.seed != 100_123
        || !key.fog_honest
        || key.max_turns != 3
    {
        return Err("outside the engineering comparison fixture".into());
    }
    let native_cfg = native::config(key)?;
    contrasts::validate_treatment(design)?;
    let mut cfg = design.config.clone();
    cfg.seats.swap(0, key.seat);
    cfg.max_turns = key.max_turns;
    cfg.opponent_seed_salt = key.opponent_seed_salt;
    let treatment = design.settings["treatment"].clone();
    let member = match (key.opp, key.replicate, design.variant.as_str()) {
        (Basic, 0, "U" | "U-without-Q" | "U-no-endpoints") | (Random, 0 | 1, "U") => {
            if design.profile != "U" || cfg != native_cfg {
                return Err("wrong replay matchup or world".into());
            }
            Member::Replay(cfg, serde_json::from_value(treatment)?)
        }
        (
            Basic,
            0,
            "M" | "F" | "F-V-2-checkpoint" | "F-V-0-checkpoint" | "F-R-2-checkpoint"
            | "F-R-0-checkpoint",
        ) => {
            let control: MenuControl = serde_json::from_value(treatment)?;
            if design.config != control.template(key.opp)? {
                return Err("wrong fixture opponent or world".into());
            }
            Member::Menu(MenuStart {
                key,
                design,
                cfg,
                control,
            })
        }
        _ => return Err("outside the engineering comparison allowlist".into()),
    };
    Ok((native_cfg, member))
}

/// Resolve the entire pair before the first gate. The engineering sink must
/// accept each real constructor separately, with the original engineering key.
pub fn engineering_fixture(
    key: &CaseKey,
    design: &Design,
    sink: &mut dyn TraceSink,
) -> Result<Outcome> {
    let (native_cfg, member) = resolve(key, design)?;
    let n = native::gated_env_episode(key, native_cfg, |key| sink.screen_start(key, "N"))?;
    executor::emit_native(design.study, &n, sink)?;
    let initial = &n.turns.first().ok_or("missing native opening")?.before;
    let (ttm, ttm_detail, coverage) = match member {
        Member::Replay(cfg, filter) => {
            sink.screen_start(key, "U")?;
            native::start(key, "U");
            let mut game = cfg.build(key.seed)?;
            game.set_fog_memory(true);
            game.set_war_ledger(false);
            let trial = episode::replay_member(key, &game, initial, filter, sink)?;
            (trial.summary, trial.detail, trial.coverage)
        }
        Member::Menu(start) => executor::menu_member(start, initial, sink)?,
    };
    let outcome = Outcome {
        native: n.summary,
        native_detail: n.detail,
        ttm,
        ttm_detail,
        coverage,
    };
    outcome.validate(key, design)?;
    Ok(outcome)
}
