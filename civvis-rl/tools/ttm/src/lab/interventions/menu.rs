//! One F or M entry from Task 29's Step 1 `variants` object. These controls
//! belong to the scalar lab only. They neither authorize cases nor start games.
use std::borrow::Cow;
use std::fmt;
use std::sync::Arc;

use civvis::game::Action;
use civvis_domination::menu::{domination_profile, DominationMenu};
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource, Profile, TurnState};
use serde::de::value::{MapAccessDeserializer, StringDeserializer};
use serde::de::{self, MapAccess, Visitor};
use serde::{Deserialize, Deserializer, Serialize};

use crate::lab::executor::{Mode, Settings};
use crate::lab::protocol::{CaseKey, Study};
use crate::lab::supplements::Offers;
use crate::lab::Result as LabResult;

#[derive(Clone, Copy, Debug, Eq, PartialEq, Deserialize, Serialize)]
enum Baseline {
    F,
    M,
}

// Require literal names even when serde would accept an enum object.
fn enum_name<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<T, D::Error> {
    T::deserialize(StringDeserializer::<D::Error>::new(String::deserialize(d)?))
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Variant {
    #[serde(deserialize_with = "enum_name")]
    profile: Baseline,
    automation: bool,
    auto_single: bool,
    mask_refused: bool,
    // A missing bound is a malformed entry. Only explicit null disables it.
    #[serde(deserialize_with = "Deserialize::deserialize")]
    k: Option<u32>,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    cap: Option<u32>,
    #[serde(deserialize_with = "enum_name")]
    mode: Mode,
    extra: u8,
    fresh_per_turn: bool,
}

impl Variant {
    fn validate(self) -> Result<(), &'static str> {
        if !matches!(self.k, None | Some(512 | 1024)) {
            return Err("Step 1 requires k of 512, 1024 or null");
        }
        if !matches!(self.cap, None | Some(64 | 128)) {
            return Err("Step 1 requires cap of 64, 128 or null");
        }
        let m = self.profile == Baseline::M;
        let changes = [
            self.automation != m,
            self.auto_single != m,
            !self.mask_refused,
            self.k != m.then_some(512),
            self.cap != m.then_some(64),
        ]
        .into_iter()
        .filter(|changed| *changed)
        .count();
        match (self.mode, self.fresh_per_turn, self.extra) {
            (Mode::L, false, 0) if changes <= 1 => Ok(()),
            (Mode::L, false, 0) => Err("L permits at most one menu change from its baseline"),
            (Mode::L, _, _) => Err("L requires legacy planner settings"),
            (Mode::R | Mode::V, _, _) if changes != 0 => {
                Err("R and V require their unchanged F or M menu")
            }
            (Mode::R | Mode::V, false, 0..=2) | (Mode::R | Mode::V, true, 0 | 2) => Ok(()),
            (Mode::R | Mode::V, _, _) => {
                Err("R and V require 0/1/2 extra checkpoint plans or 0/2 fresh plans")
            }
        }
    }
}

/// Validated on deserialization so neither a profile nor a teacher can be
/// obtained from a partial, mixed or unregistered treatment.
#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize)]
#[serde(transparent)]
pub struct MenuControl(Variant);

impl<'de> Deserialize<'de> for MenuControl {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        // Require a named object, preserving duplicate fields for serde's
        // checks. The default struct decoder also accepts positional arrays.
        struct Object;
        impl<'de> Visitor<'de> for Object {
            type Value = MenuControl;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                f.write_str("one Step 1 F or M variant object")
            }

            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<MenuControl, A::Error> {
                let variant = Variant::deserialize(MapAccessDeserializer::new(map))?;
                variant.validate().map_err(de::Error::custom)?;
                Ok(MenuControl(variant))
            }
        }
        d.deserialize_map(Object)
    }
}

impl MenuControl {
    pub fn settings(self) -> Settings {
        Settings {
            mode: self.0.mode,
            extra: self.0.extra,
            fresh_per_turn: self.0.fresh_per_turn,
        }
    }

    /// Teacher-first screen1 design, before resolving the seat and C5 salt.
    /// Only scalar `executor::Teacher` may use the unsliced sentinel. Its
    /// offer takes min(menu length, K). Never size tensor buffers from it.
    pub fn template(self, opp: SeatKind) -> LabResult<EnvConfig> {
        let max_turns = match opp {
            SeatKind::Basic => 250,
            SeatKind::Random => 100,
            _ => return Err("Step 1 requires a Basic or Random opponent".into()),
        };
        Ok(EnvConfig {
            seats: vec![SeatKind::Learner, opp, SeatKind::Basic],
            max_turns,
            opponents_fog_honest: true,
            // Keep the serialized scalar bound identical on 32- and 64-bit hosts.
            k_max: self.0.k.unwrap_or(u32::MAX) as usize,
            order_cap: self.0.cap.unwrap_or(u32::MAX),
            max_decisions: 0,
            ..EnvConfig::micro_duel()
        })
    }

    /// Standalone counterpart of `CaseKey::config` for a single variant.
    /// The caller still owns split authorization and design identity.
    pub fn config(self, key: &CaseKey) -> LabResult<EnvConfig> {
        key.validate()?;
        if key.study != Study::Screen1 || !key.fog_honest {
            return Err("Step 1 menu controls require a fog-honest screen1 case".into());
        }
        let mut cfg = self.template(key.opp)?;
        cfg.seats.swap(0, key.seat);
        cfg.opponent_seed_salt = key.opponent_seed_salt;
        Ok(cfg)
    }

    /// Keep the stock judge, encoder and complete pre-K candidate source.
    /// Env owns turn accounting, mandatory advances and the decision view.
    pub fn profile(self) -> Profile {
        let v = self.0;
        let mut profile = match v.profile {
            Baseline::F => Offers::F.profile(),
            Baseline::M => {
                let mut menu = DominationMenu::default();
                if !v.automation {
                    menu.autopilot.clear();
                }
                domination_profile(menu, Default::default())
            }
        };
        let preview = (v.profile == Baseline::F && v.automation).then(DominationMenu::default);
        if preview.is_some() || v.auto_single != profile.menu.auto_single() || !v.mask_refused {
            profile.menu = Arc::new(ControlledMenu {
                stock: profile.menu,
                preview,
                auto_single: v.auto_single,
                mask_refused: v.mask_refused,
            });
        }
        profile
    }
}

struct ControlledMenu {
    stock: Arc<dyn MenuSource>,
    preview: Option<DominationMenu>,
    auto_single: bool,
    mask_refused: bool,
}

// C10-off affects candidate filtering alone. The Env ledger remains intact
// for feedback, trace, refusal checks, queue restrictions and the order cap.
fn candidate_turn(turn: &TurnState, mask_refused: bool) -> Cow<'_, TurnState> {
    if mask_refused || turn.refused.is_empty() {
        Cow::Borrowed(turn)
    } else {
        Cow::Owned(TurnState {
            seat: turn.seat,
            turn: turn.turn,
            orders: turn.orders,
            produced: turn.produced.clone(),
            refused: Vec::new(),
        })
    }
}

impl MenuSource for ControlledMenu {
    fn wants_view(&self) -> bool {
        true
    }

    fn auto_single(&self) -> bool {
        self.auto_single
    }

    fn auto_actions(&self, ctx: &DecisionCtx<'_>) -> Vec<Action> {
        let Some(preview) = &self.preview else {
            return self.stock.auto_actions(ctx);
        };
        // F automation uses the stock rules, including their sequential
        // preview, entirely on the same player view used for enumeration.
        let game = Offers::F.board(ctx);
        preview.auto_actions(&DecisionCtx { game, ..*ctx })
    }

    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        let turn = candidate_turn(ctx.turn, self.mask_refused);
        self.stock.candidates(
            &DecisionCtx {
                turn: turn.as_ref(),
                ..*ctx
            },
            out,
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};

    fn design() -> Value {
        serde_json::from_str(include_str!("../../../../../scripts/av2/contrasts.json")).unwrap()
    }

    fn baseline(profile: &str) -> Value {
        let mut variant = design()["menus"][profile].clone();
        variant["profile"] = json!(profile);
        variant["mode"] = json!("L");
        variant["extra"] = json!(0);
        variant["fresh_per_turn"] = json!(false);
        variant
    }

    fn parse(value: &Value) -> MenuControl {
        let control: MenuControl = serde_json::from_value(value.clone()).unwrap();
        assert_eq!(&serde_json::to_value(control).unwrap(), value);
        control
    }

    #[test]
    fn step_one_matches_the_menu_and_planner_grids() {
        let plan = design();
        for name in ["F", "M"] {
            let base = baseline(name);
            let baseline_cfg = parse(&base).template(SeatKind::Random).unwrap();
            let mut count = 1;
            for (field, levels) in plan["levels"].as_object().unwrap() {
                for level in levels.as_array().unwrap() {
                    if level == &base[field] {
                        continue;
                    }
                    let mut variant = base.clone();
                    variant[field] = level.clone();
                    let control = parse(&variant);
                    assert_eq!(control.settings(), Settings::legacy());
                    let cfg = control.template(SeatKind::Basic).unwrap();
                    assert_eq!(
                        cfg.k_max,
                        variant["k"]
                            .as_u64()
                            .map_or(u32::MAX as usize, |k| k as usize)
                    );
                    assert_eq!(
                        cfg.order_cap,
                        variant["cap"].as_u64().map_or(u32::MAX, |c| c as u32)
                    );
                    let profile = control.profile();
                    assert!(profile.menu.wants_view());
                    assert_eq!(
                        profile.menu.auto_single(),
                        variant["auto_single"].as_bool().unwrap()
                    );
                    assert_eq!(profile.encoder.wants_view(), name == "M");
                    count += 1;
                }
            }
            assert_eq!(count, 8);
            for mode in [Mode::R, Mode::V] {
                for (memory, budgets) in plan["planners"].as_object().unwrap() {
                    for extra in budgets.as_array().unwrap() {
                        let fresh = memory == "fresh";
                        let mut variant = base.clone();
                        variant["mode"] = json!(mode);
                        variant["extra"] = extra.clone();
                        variant["fresh_per_turn"] = json!(fresh);
                        let control = parse(&variant);
                        assert_eq!(
                            control.settings(),
                            Settings {
                                mode,
                                extra: extra.as_u64().unwrap() as u8,
                                fresh_per_turn: fresh,
                            }
                        );
                        assert_eq!(control.template(SeatKind::Random).unwrap(), baseline_cfg);
                        count += 1;
                    }
                }
            }
            assert_eq!(count, 18);
        }
    }

    #[test]
    fn standalone_resolution_keeps_seat_and_salt_and_rejects_other_panels() {
        let control = parse(&baseline("F"));
        let mut key = CaseKey {
            study: Study::Screen1,
            seed: 760_000,
            seat: 1,
            fog_honest: true,
            replicate: 1,
            opponent_seed_salt: 0,
            opp: SeatKind::Random,
            free_cities: SeatKind::Basic,
            max_turns: 100,
        };
        key.opponent_seed_salt = key.salt();
        let cfg = control.config(&key).unwrap();
        assert_eq!(
            cfg.seats,
            [SeatKind::Random, SeatKind::Learner, SeatKind::Basic]
        );
        assert_eq!(cfg.opponent_seed_salt, key.opponent_seed_salt);
        key.fog_honest = false;
        assert!(control.config(&key).is_err());
        key.fog_honest = true;
        key.study = Study::Screen2;
        assert!(control.config(&key).is_err());
        key.study = Study::Screen1;
        key.opponent_seed_salt ^= 1;
        assert!(control.config(&key).is_err());
    }

    #[test]
    fn templates_keep_the_registered_fog_panels_and_scalar_bounds() {
        for (name, k_max, order_cap) in [("F", u32::MAX as usize, u32::MAX), ("M", 512, 64)] {
            let control = parse(&baseline(name));
            assert_eq!(control.settings(), Settings::legacy());
            for (opp, max_turns) in [(SeatKind::Basic, 250), (SeatKind::Random, 100)] {
                assert_eq!(
                    control.template(opp).unwrap(),
                    EnvConfig {
                        seats: vec![SeatKind::Learner, opp, SeatKind::Basic],
                        opponents_fog_honest: true,
                        max_turns,
                        k_max,
                        order_cap,
                        ..EnvConfig::micro_duel()
                    }
                );
            }
            assert!(control.template(SeatKind::Advanced).is_err());
            assert!(control.template(SeatKind::Learner).is_err());
        }
    }

    #[test]
    fn only_complete_typed_objects_are_controls() {
        let base = baseline("F");
        for field in base.as_object().unwrap().keys() {
            let mut missing = base.clone();
            missing.as_object_mut().unwrap().remove(field);
            assert!(
                serde_json::from_value::<MenuControl>(missing).is_err(),
                "{field}"
            );
        }
        for (field, bad) in [
            ("profile", json!("U")),
            ("profile", json!({"F":null})),
            ("mode", json!("L-expanded")),
            ("mode", json!({"R":null})),
            ("automation", json!(1)),
            ("auto_single", json!(null)),
            ("mask_refused", json!("true")),
            ("extra", json!(false)),
            ("k", json!(0)),
            ("k", json!(512.0)),
            ("cap", json!(65)),
            ("cap", json!("128")),
            ("teacher", json!({})),
        ] {
            let mut variant = base.clone();
            variant[field] = bad;
            assert!(
                serde_json::from_value::<MenuControl>(variant).is_err(),
                "{field}"
            );
        }
        let encoded = base.to_string().replacen('{', "{\"k\":null,", 1);
        assert!(serde_json::from_str::<MenuControl>(&encoded).is_err());
        let positional = json!(["F", false, false, true, null, null, "L", 0, false]);
        assert!(serde_json::from_value::<MenuControl>(positional).is_err());
    }

    #[test]
    fn no_mixed_changes_or_unregistered_budgets() {
        for name in ["F", "M"] {
            for patch in [
                json!({"cap":128, "k":1024}),
                json!({"automation":name == "F", "mask_refused":false}),
                json!({"mode":"R", "auto_single":name == "F"}),
                json!({"mode":"V", "mask_refused":false}),
                json!({"mode":"V", "cap":128}),
                json!({"extra":1}),
                json!({"fresh_per_turn":true}),
                json!({"mode":"R", "extra":1, "fresh_per_turn":true}),
                json!({"mode":"V", "extra":3}),
            ] {
                let mut variant = baseline(name);
                variant
                    .as_object_mut()
                    .unwrap()
                    .extend(patch.as_object().unwrap().clone());
                assert!(
                    serde_json::from_value::<MenuControl>(variant).is_err(),
                    "{name} {patch}"
                );
            }
        }
    }

    #[test]
    fn unmask_only_changes_the_candidate_read_of_refusals() {
        let turn = TurnState {
            seat: 1,
            turn: 12,
            orders: 64,
            produced: vec![7, 8],
            refused: vec![Action::Fortify { unit: 4 }],
        };
        let before = turn.clone();
        assert_eq!(candidate_turn(&turn, true).as_ref(), &before);
        let mut expected = before.clone();
        expected.refused.clear();
        assert_eq!(candidate_turn(&turn, false).as_ref(), &expected);
        assert_eq!(turn, before);
    }
}
