//! The learner sees only actions on its own decision board. Policy and
//! government orders run once at the start of the seat's turn.

use std::collections::BTreeSet;
use std::sync::Arc;

use civvis::action_space::kind_name;
use civvis::game::{Action, ActionFamilies};
use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource, Profile};

use crate::encoder::DominationEncoder;
use crate::verdict::{DominationJudge, VerdictRewards};

mod order;

#[rustfmt::skip]
pub const MENU_KINDS: [&str; 17] = [
    "end_turn", "found_city", "produce", "improve", "research", "civic", "move",
    "attack", "ranged", "city_strike", "fortify", "promote", "upgrade_unit",
    "pillage", "declare_war", "keep_city", "raze_city",
];

/// The four families that contain all the learner's orders. CIVVIS returns
/// capture decisions independently of the requested families.
pub fn menu_families() -> ActionFamilies {
    ActionFamilies::CORE
        | ActionFamilies::UNITS
        | ActionFamilies::PURCHASES
        | ActionFamilies::DIPLOMACY
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum CapPolicy {
    ForceEndTurn,
    Stall,
}

#[derive(Clone, Copy, Debug)]
pub enum Autopilot {
    Government(&'static str),
    Policy(&'static str),
}

impl Autopilot {
    fn matches(self, action: &Action) -> bool {
        match (self, action) {
            (Self::Government(name), Action::Government { government }) => {
                government.as_str() == name
            }
            (Self::Policy(name), Action::SlotPolicy { policy }) => policy.as_str() == name,
            _ => false,
        }
    }
}

#[derive(Clone, Debug)]
pub struct DominationMenu {
    pub cap_policy: CapPolicy,
    /// In priority order. An empty list disables automatic orders.
    pub autopilot: Vec<Autopilot>,
    /// Filter production by CIVVIS item name. None permits all items.
    pub produce_allowlist: Option<BTreeSet<String>>,
}

impl Default for DominationMenu {
    fn default() -> Self {
        Self {
            cap_policy: CapPolicy::ForceEndTurn,
            autopilot: vec![
                Autopilot::Government("oligarchy"),
                Autopilot::Policy("agoge"),
                Autopilot::Policy("discipline"),
            ],
            produce_allowlist: None,
        }
    }
}

/// Optional Ancient/Classical military and economic preset for Rome.
pub fn ancient_classical_produce_allowlist() -> BTreeSet<String> {
    #[rustfmt::skip]
    let items = [
        "settler", "builder", "trader", "scout", "warrior", "slinger", "archer",
        "spearman", "swordsman", "legion", "heavy_chariot", "horseman", "catapult",
        "battering_ram", "galley", "quadrireme",
        "monument", "granary", "water_mill", "walls", "library", "market", "barracks",
        "stable", "lighthouse", "warlords_throne", "ancestral_hall", "audience_chamber",
        "campus", "encampment", "commercial_hub", "harbor", "aqueduct", "bath",
        "government_plaza",
    ];
    items.into_iter().map(String::from).collect()
}

impl MenuSource for DominationMenu {
    fn wants_view(&self) -> bool {
        true
    }

    fn auto_single(&self) -> bool {
        true
    }

    fn auto_actions(&self, ctx: &DecisionCtx<'_>) -> Vec<Action> {
        if self.autopilot.is_empty() {
            return vec![];
        }
        let mut legal = ctx
            .game
            .legal_actions_within(ctx.seat, ActionFamilies::EMPIRE);
        let mut preview = None;
        let mut orders = Vec::new();
        for (i, rule) in self.autopilot.iter().enumerate() {
            let Some(action) = legal.iter().find(|a| rule.matches(a)) else {
                continue;
            };
            let game = preview.get_or_insert_with(|| ctx.game.clone());
            if game.apply(ctx.seat, action).is_err() {
                continue;
            }
            orders.push(action.clone());
            // A government can open slots and a card can fill the last one.
            if i + 1 < self.autopilot.len() {
                legal = game.legal_actions_within(ctx.seat, ActionFamilies::EMPIRE);
            }
        }
        orders
    }

    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        let view = ctx
            .view
            .expect("DominationMenu requires a player decision view");
        *out = view.legal_actions_within(ctx.seat, menu_families());
        if !ctx.turn.refused.is_empty() {
            out.retain(|a| !ctx.turn.refused.contains(a));
        }
        // Only mandatory capture menus omit EndTurn (legal.rs:812-815,954).
        if ctx.turn.orders >= ctx.cfg.order_cap && out.last() == Some(&Action::EndTurn) {
            out.clear();
            if self.cap_policy == CapPolicy::Stall {
                return MenuOutcome::Stall;
            }
            out.push(Action::EndTurn);
            return MenuOutcome::Ready;
        }
        let allowed = |action: &Action| match action {
            Action::Produce { city, item } => {
                !ctx.turn.produced.contains(city)
                    && ctx.game.cities[city].queue.first() != Some(item)
                    && self
                        .produce_allowlist
                        .as_ref()
                        .is_none_or(|set| set.contains(order::item_name(item)))
            }
            _ => MENU_KINDS.contains(&kind_name(action)),
        };
        // With no allowed choice, keep the remaining view menu. This lets a
        // mandatory capture offer liberation without restoring refusals (C10).
        if out.iter().any(allowed) {
            out.retain(allowed);
        }
        order::sort(out, view.map.width);
        MenuOutcome::Ready
    }
}

pub fn domination_profile(menu: DominationMenu, rewards: VerdictRewards) -> Profile {
    Profile {
        menu: Arc::new(menu),
        encoder: Arc::new(DominationEncoder),
        judge: Arc::new(DominationJudge { rewards }),
    }
}
