//! Change the authoritative board only. No refresh of either player's fog
//! memory or advancement of time is appropriate for these counterfactuals.

use std::collections::BTreeSet;

use civvis::game::{Action, Game, Item};
use civvis::name::Name;
use civvis::Pos;
use civvis_env::plugin::DecisionCtx;

use super::Mutation;

type Sight = BTreeSet<Pos>;

impl Mutation {
    /// None means the decision lacks a suitable hidden target.
    pub(super) fn edit(self, g: &mut Game, candidates: &[Action], visible: &Sight) -> Option<()> {
        let met = g.has_met(0, 1);
        match self {
            Self::M1 => move_unit(g, visible),
            Self::M2 => damage_city(g, visible, met),
            Self::M3 => toggle_improvement(g, visible),
            Self::M4 => change_research(g, met),
            Self::M5 => block_settlement(g, visible, candidates),
        }
    }

    /// Reject changes to public information before consulting the menu or encoder.
    pub(super) fn prepare_view(
        self,
        g: Game,
        ctx: &DecisionCtx<'_>,
        visible: &Sight,
    ) -> Option<(Game, Game)> {
        let game = self.reindex(g);
        // A City Center adds one to the line-of-sight height of a tile
        // (visibility.rs:district_viewpoint_bonus). Bare land can be hidden
        // but the same site with a city visible.
        if self == Self::M5 && game.player_visibility(0) != *visible {
            return None;
        }
        // Even an unseen city's population and position can affect the
        // observer's own city panels and a met rival's science and culture
        // rates (player_view.rs:161, 467-507). Only their causes are hidden.
        let original = ctx
            .view
            .expect("fog sampling requires a player decision view");
        let view = game.player_decision_view(0);
        if view.observed_city_loyalty_per_turn != original.observed_city_loyalty_per_turn
            || view.observed_city_yield_adjustments != original.observed_city_yield_adjustments
            || view.observed_yield_adjustments != original.observed_yield_adjustments
            || view.observed_strategic_income_adjustments
                != original.observed_strategic_income_adjustments
        {
            return None;
        }
        Some((game, view))
    }

    /// Moving units or cities by editing the roster alone leaves stale
    /// occupancy and city_at indexes. CIVVIS rebuilds both private indexes
    /// on load (game.rs:9661). Rebuild both arms identically, carrying over
    /// the original in-memory data (including floating point values, fog
    /// memory and the unsaved action log). No actions run on these clones.
    pub(super) fn reindex(self, g: Game) -> Game {
        if !matches!(self, Self::M1 | Self::M5) {
            return g;
        }
        let mut indexed: Game = serde_json::from_slice(&serde_json::to_vec(&g).unwrap()).unwrap();
        indexed.rules = g.rules;
        indexed.players = g.players;
        indexed.map = g.map;
        indexed.cities = g.cities;
        indexed.units = g.units;
        indexed.log = g.log;
        indexed.set_fog_memory(true);
        indexed.set_war_ledger(false);
        indexed
    }
}

fn move_unit(g: &mut Game, visible: &Sight) -> Option<()> {
    let (uid, dest) = g.units.values().find_map(|u| {
        if u.owner != 1 || u.linked_to.is_some() || visible.contains(&u.pos) {
            return None;
        }
        g.map
            .tiles
            .values()
            .find(|t| {
                !visible.contains(&t.pos)
                    && t.owner_city.is_none()
                    && g.unit_ids_at(t.pos).is_empty()
                    && g.rules.is_passable(t)
                    && g.unit_can_traverse(u.id, t.pos)
            })
            .map(|t| (u.id, t.pos))
    })?;
    g.units.get_mut(&uid)?.pos = dest;
    Some(())
}

fn damage_city(g: &mut Game, visible: &Sight, met: bool) -> Option<()> {
    let city = g.cities.values().find(|c| {
        c.owner == 1 && !visible.contains(&c.pos) && c.hp > 30 && (!met || !c.queue.is_empty())
    })?;
    let id = city.id;
    if met {
        let alternative = ["scout", "builder", "warrior", "slinger"]
            .into_iter()
            .map(|kind| Item::Unit {
                unit: Name::new(kind),
            })
            .find(|item| city.queue.first() != Some(item) && g.can_produce(1, id, item))?;
        g.cities.get_mut(&id)?.queue[0] = alternative;
    } else {
        g.cities.get_mut(&id)?.pop += 1;
    }
    g.cities.get_mut(&id)?.hp -= 30;
    Some(())
}

fn toggle_improvement(g: &mut Game, visible: &Sight) -> Option<()> {
    let p = &g.players[0];
    let pos = p.explored.iter().copied().find(|pos| {
        let t = &g.map.tiles[pos];
        !visible.contains(pos)
            && p.remembered_tiles.contains_key(pos)
            && t.owner_city.is_none()
            && t.improvement_owner.is_none()
            && t.district.is_none()
            && t.district_foundation.is_none()
            && t.wonder.is_none()
            && t.feature.is_none()
            && !t.pillaged
            && !g.rules.is_water(t)
            && g.rules.is_passable(t)
    })?;
    let t = g.map.tiles.get_mut(&pos)?;
    t.improvement = t
        .improvement
        .is_none()
        .then(|| Name::new(if t.hills { "mine" } else { "farm" }));
    Some(())
}

fn change_research(g: &mut Game, met: bool) -> Option<()> {
    let p = &g.players[1];
    let tech = g
        .available_techs(1)
        .into_iter()
        .find(|name| !p.techs.contains(name) && p.research.as_deref() != Some(name.as_str()))?;
    let p = &mut g.players[1];
    if met {
        *p.research.as_mut()? = tech.to_string();
    } else {
        p.gold += 500.;
        p.techs.insert(tech);
    }
    p.faith += 500.;
    Some(())
}

fn block_settlement(g: &mut Game, visible: &Sight, candidates: &[Action]) -> Option<()> {
    let settler = candidates.iter().find_map(|action| match *action {
        Action::FoundCity { unit } if g.can_found_city(unit) => Some(g.units[&unit].pos),
        _ => None,
    })?;
    // Every former border tile must be hidden too. Leave no detached
    // districts, foundations or wonders behind when removing its territory.
    let id = g
        .cities
        .values()
        .find(|c| {
            c.owner == 1
                && !visible.contains(&c.pos)
                && c.districts.is_empty()
                && c.wonders.is_empty()
                && c.owned_tiles.iter().all(|pos| {
                    !visible.contains(pos) && g.map.tiles[pos].district_foundation.is_none()
                })
        })?
        .id;
    let dest = g.wring(settler, 3).into_iter().find(|&pos| {
        let tile = &g.map.tiles[&pos];
        !visible.contains(&pos)
            && !g.players[0].explored.contains(&pos)
            && g.unit_ids_at(pos).is_empty()
            && tile.owner_city.is_none()
            && tile.feature.is_none()
            && tile.improvement.is_none()
            && tile.district.is_none()
            && tile.wonder.is_none()
            && g.rules.is_passable(tile)
            && !g.rules.is_water(tile)
            && g.cities
                .values()
                .all(|c| c.id == id || g.wdist(c.pos, pos) >= 4)
    })?;
    let city = g.cities.get_mut(&id)?;
    for pos in city.owned_tiles.drain(..) {
        g.map.tiles.get_mut(&pos)?.owner_city = None;
    }
    city.pos = dest;
    city.owned_tiles.push(dest);
    g.map.tiles.get_mut(&dest)?.owner_city = Some(id);
    Some(())
}
