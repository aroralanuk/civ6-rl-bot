//! External, observable movement history and proposal-local entity bindings.
//! The pin's private AI reversal history cannot be repaired from this ledger.
use std::collections::{BTreeMap, BTreeSet};

use civvis::game::{Action, City, DefendingDistrict, Game, Player, TradeRoute, Unit};
use civvis::name::Name;
use civvis::Pos;
use civvis_env::hash;
use serde::Serialize;

use super::observed::View;

mod difference;

#[derive(Clone, Debug, Serialize)]
pub struct Movement {
    pub turn: u32,
    pub unit: u32,
    pub kind: Name,
    pub from: Pos,
    pub to: Pos,
    pub remaining: f64,
    pub previous_link: Option<u32>,
    pub linked_to: Option<u32>,
}

#[derive(Default)]
pub struct Memory {
    pub watches: BTreeMap<u32, Movement>,
}

impl Memory {
    pub fn refresh(&mut self, view: &View) {
        let g = view.game();
        self.watches.retain(|id, m| {
            g.turn >= m.turn
                && g.turn - m.turn <= 1
                && g.units.get(id).is_some_and(|u| {
                    u.owner == view.seat
                        && u.kind == m.kind
                        && u.pos == m.to
                        && u.linked_to == m.linked_to
                })
        });
    }

    /// Record the actual endpoints, including a follower the order didn't name.
    pub(super) fn observe(&mut self, before: &View, after: &View, log: &mut Vec<Movement>) {
        self.refresh(after);
        for u in before
            .game()
            .units
            .values()
            .filter(|u| u.owner == before.seat)
        {
            let Some(v) = after
                .game()
                .units
                .get(&u.id)
                .filter(|v| v.owner == u.owner && u.kind == v.kind)
            else {
                continue;
            };
            if (u.pos, u.linked_to, u.moves_left) == (v.pos, v.linked_to, v.moves_left) {
                continue;
            }
            let m = Movement {
                turn: before.game().turn,
                unit: u.id,
                kind: u.kind,
                from: u.pos,
                to: v.pos,
                remaining: v.moves_left,
                previous_link: u.linked_to,
                linked_to: v.linked_to,
            };
            if m.from != m.to {
                self.watches.insert(u.id, m.clone());
            }
            log.push(m);
        }
    }

    pub(super) fn reverses(&self, view: &View, action: &Action) -> bool {
        let (Action::Move { unit, to } | Action::MoveTo { unit, to }) = *action else {
            return false;
        };
        let Some(u) = view.game().units.get(&unit) else {
            return false;
        };
        std::iter::once(unit).chain(u.linked_to).any(|id| {
            self.watches
                .get(&id)
                .is_some_and(|watch| watch.from == to && watch.to == u.pos)
        })
    }
}

/// Identity is initially known only for entities in the seat's observation.
/// A binding is valid within one verified prefix and is never carried to a
/// replan. A new observation there already names the real entities.
#[derive(Default)]
pub(super) struct Bindings {
    units: BTreeMap<u32, u32>,
    cities: BTreeMap<u32, u32>,
}

type Check<T> = Result<T, &'static str>;

impl Bindings {
    pub fn new(before: &View) -> Self {
        Self {
            units: before.game().units.keys().map(|&id| (id, id)).collect(),
            cities: before.game().cities.keys().map(|&id| (id, id)).collect(),
        }
    }

    pub fn remapped(&self) -> bool {
        self.units.iter().chain(&self.cities).any(|(a, b)| a != b)
    }

    /// Compare every field of every owned city record, without demanding
    /// freshly recomputed fog-view yield adjustments mid-turn.
    pub(super) fn same_owned_cities(
        &self,
        expected: &Game,
        actual: &View,
    ) -> serde_json::Result<bool> {
        let seat = actual.seat;
        for projected in expected.cities.values().filter(|c| c.owner == seat) {
            let Some(id) = self.cities.get(&projected.id) else {
                return Ok(false);
            };
            let Some(observed) = actual.game().cities.get(id) else {
                return Ok(false);
            };
            let mut mapped = projected.clone();
            mapped.id = *id;
            if serde_json::to_value(mapped)? != serde_json::to_value(observed)? {
                return Ok(false);
            }
        }
        Ok(true)
    }

    /// Compare the owner's economic readings, including corrections from
    /// unseen infrastructure. Never inspect the infrastructure itself.
    /// A city founded in this proposal can still have a local ID.
    pub(super) fn same_owned_economy(
        &self,
        expected: &Game,
        actual: &View,
    ) -> serde_json::Result<bool> {
        let seat = actual.seat;
        let live = actual.game();
        let map_id = |id| self.cities.get(&id).copied().unwrap_or(id);
        let planned = expected
            .routes
            .iter()
            .filter(|r| r.owner == seat)
            .map(|r| (map_id(r.origin), map_id(r.dest), r.ends));
        let observed = live
            .routes
            .iter()
            .filter(|r| r.owner == seat)
            .map(|r| (r.origin, r.dest, r.ends));
        if planned.ne(observed)
            || expected.player_yield_extras(seat) != live.player_yield_extras(seat)
            || expected.rules.resources.iter().any(|(name, rule)| {
                rule.class == "strategic"
                    && expected.strategic_resource_rate(seat, name.as_str())
                        != live.strategic_resource_rate(seat, name.as_str())
            })
            || !self.same_owned_cities(expected, actual)?
        {
            return Ok(false);
        }
        for projected in expected.cities.values().filter(|c| c.owner == seat) {
            let Some(id) = self.cities.get(&projected.id) else {
                return Ok(false);
            };
            if expected.city_yields(projected.id) != live.city_yields(*id) {
                return Ok(false);
            }
        }
        Ok(true)
    }

    fn remap_city(&self, id: u32) -> u32 {
        self.cities.get(&id).copied().unwrap_or(id)
    }

    pub(super) fn projected_player_panel(
        &self,
        expected: &Game,
        seat: usize,
        mid_turn: bool,
    ) -> serde_json::Result<serde_json::Value> {
        let mut projected = expected.players[seat].clone();
        projected.holy_city = projected.holy_city.map(|id| self.remap_city(id));
        projected.converted_cities = projected
            .converted_cities
            .into_iter()
            .map(|id| self.remap_city(id))
            .collect();
        for id in &mut projected.governors {
            *id = self.remap_city(*id);
        }
        for gov in projected.governor_roster.values_mut() {
            gov.city = gov.city.map(|id| self.remap_city(id));
        }
        projected.city_directives = projected
            .city_directives
            .into_iter()
            .map(|(id, v)| (self.remap_city(id), v))
            .collect();
        projected.citizen_locks = projected
            .citizen_locks
            .into_iter()
            .map(|(id, v)| (self.remap_city(id), v))
            .collect();
        projected.specialist_locks = projected
            .specialist_locks
            .into_iter()
            .map(|(id, v)| (self.remap_city(id), v))
            .collect();
        projected.citizen_focus = projected
            .citizen_focus
            .into_iter()
            .map(|(id, v)| (self.remap_city(id), v))
            .collect();
        projected.city_power = projected
            .city_power
            .into_iter()
            .map(|(id, v)| (self.remap_city(id), v))
            .collect();
        Self::player_panel(&projected, mid_turn)
    }

    pub(super) fn observed_player_panel(
        actual: &View,
        mid_turn: bool,
    ) -> serde_json::Result<serde_json::Value> {
        Self::player_panel(&actual.game().players[actual.seat], mid_turn)
    }

    fn player_panel(player: &Player, mid_turn: bool) -> serde_json::Result<serde_json::Value> {
        let mut value = serde_json::to_value(player)?;
        if let Some(fields) = value.as_object_mut() {
            for field in hash::FOG_MEMORY_FIELDS {
                fields.remove(field);
            }
            if mid_turn {
                // Mid-turn line-of-sight exploration sets depend on unseen
                // terrain, and agent notes are narration only. Closing checks
                // keep the full panel, including agenda_view and explored.
                for field in ["explored", "lap_bands"] {
                    fields.remove(field);
                }
                if let Some(counters) = fields
                    .get_mut("counters")
                    .and_then(serde_json::Value::as_object_mut)
                {
                    counters.retain(|key, _| !civvis::game::is_agent_note(key));
                }
            }
        }
        Ok(value)
    }

    /// Compare the acting player's full observable record at closing/commit
    /// boundaries, preserving the agenda_view and exploration vetoes while
    /// excluding fog memory.
    pub(super) fn same_player(&self, expected: &Game, actual: &View) -> serde_json::Result<bool> {
        Ok(self.projected_player_panel(expected, actual.seat, false)?
            == Self::observed_player_panel(actual, false)?)
    }

    /// Compare the acting player's observable gameplay record mid-turn,
    /// including research/civic progress, governors, diplomacy, era score,
    /// and natural-wonder discoveries, while ignoring unseen-terrain LoS
    /// caches and narration notes.
    pub(super) fn same_step_player(
        &self,
        expected: &Game,
        actual: &View,
    ) -> serde_json::Result<bool> {
        Ok(self.projected_player_panel(expected, actual.seat, true)?
            == Self::observed_player_panel(actual, true)?)
    }

    fn same_public_world(&self, expected: &Game, actual: &View) -> bool {
        let g = actual.game();
        let seat = actual.seat;
        if expected.players.len() != g.players.len() {
            return false;
        }
        let routes_match = expected.routes.len() == g.routes.len()
            && expected.routes.iter().zip(&g.routes).all(|(a, b)| {
                let mapped = TradeRoute {
                    origin: self.remap_city(a.origin),
                    dest: self.remap_city(a.dest),
                    owner: a.owner,
                    ends: a.ends,
                };
                mapped == *b
            });
        let effective_pantheons = |game: &Game| -> BTreeSet<Name> {
            game.blocked_pantheons
                .iter()
                .copied()
                .chain(
                    game.players
                        .iter()
                        .filter_map(|p| p.pantheon.as_deref())
                        .map(Name::new),
                )
                .collect()
        };
        let effective_wonders = |game: &Game| -> BTreeSet<Name> {
            game.host_unavailable_wonders
                .iter()
                .copied()
                .chain(game.cities.values().flat_map(|c| c.wonders.keys().copied()))
                .chain(game.map.tiles.values().filter_map(|t| t.wonder))
                .collect()
        };
        let rivals_match = (0..expected.players.len())
            .filter(|&other| other != seat)
            .all(|other| {
                let a = &expected.players[other];
                let b = &g.players[other];
                a.civ == b.civ
                    && a.alive == b.alive
                    && a.team == b.team
                    && a.religion == b.religion
                    && a.religion_beliefs == b.religion_beliefs
                    && a.government == b.government
                    && a.gold == b.gold
                    && a.gold_per_turn == b.gold_per_turn
                    && a.age == b.age
                    && a.pantheon == b.pantheon
                    && a.envoys == b.envoys
                    && a.dvp == b.dvp
                    && a.diplomatic_favor == b.diplomatic_favor
                    && a.science_projects == b.science_projects
                    && a.exoplanet_distance == b.exoplanet_distance
                    && a.friends_until == b.friends_until
                    && a.open_borders_until == b.open_borders_until
                    && a.alliances == b.alliances
            });

        let camps_match = expected
            .barb_camps
            .keys()
            .chain(g.barb_camps.keys())
            .all(|&pos| {
                !actual.sees(pos) || {
                    let expected_camp = expected.barb_camps.contains_key(&pos)
                        || expected
                            .map
                            .get(pos)
                            .and_then(|t| t.improvement)
                            .as_deref()
                            == Some("barbarian_camp");
                    expected_camp == g.barb_camps.contains_key(&pos)
                }
            });

        expected.spies == g.spies
            && expected.at_war == g.at_war
            && expected.peace_treaties == g.peace_treaties
            && expected.pending_deals == g.pending_deals
            && expected.active_trade_deals == g.active_trade_deals
            && routes_match
            && expected.world_era == g.world_era
            && expected.world_era_since == g.world_era_since
            && expected.world_era_countdown_end == g.world_era_countdown_end
            && expected.climate_phase == g.climate_phase
            && expected.meteor_strikes == g.meteor_strikes
            && expected.black_swans == g.black_swans
            && expected.retired_great_people == g.retired_great_people
            && expected.great_person_offer_costs == g.great_person_offer_costs
            && expected.congress == g.congress
            && expected.active_congress_effects == g.active_congress_effects
            && expected.competition == g.competition
            && expected.competition_lockout_until == g.competition_lockout_until
            && expected.last_special_session == g.last_special_session
            && expected.pending_emergencies == g.pending_emergencies
            && expected.active_emergencies == g.active_emergencies
            && expected.moon_deposits == g.moon_deposits
            && expected.arena_flags == g.arena_flags
            && expected.victories_won == g.victories_won
            && expected.decided == g.decided
            && expected.mercy_lanes == g.mercy_lanes
            && camps_match
            && effective_pantheons(expected) == effective_pantheons(g)
            && effective_wonders(expected) == effective_wonders(g)
            && rivals_match
    }

    fn unit_matches(&self, a: &Unit, b: &Unit, seat: usize) -> bool {
        let mut mapped = a.clone();
        mapped.id = b.id;
        // Melee credits the defender for counter-damage even on V's
        // disposable board. Feedback has already hidden rival ledgers.
        if mapped.owner != seat {
            super::observed::redact_rival(&mut mapped);
        }
        if let Some(link) = mapped.linked_to {
            let Some(&id) = self.units.get(&link) else {
                return false;
            };
            mapped.linked_to = Some(id);
        }
        &mapped == b
    }

    fn defenses_match(a: &City, b: &City, seat: usize) -> bool {
        // The pin exposes rival health and pillage state, but clears strike
        // counters and attack timers in public_city and remembered forts.
        let owned = a.owner == seat;
        let fort = |d: &DefendingDistrict| {
            (
                d.kind,
                d.pos,
                d.hp,
                d.wall_hp,
                d.pillaged,
                owned.then_some((d.struck, d.extra_strikes_used, d.last_attacked)),
            )
        };
        a.hp == b.hp
            && a.wall_hp == b.wall_hp
            && a.encampment_hp == b.encampment_hp
            && a.encampment_wall_hp == b.encampment_wall_hp
            && a.encampment_pillaged == b.encampment_pillaged
            && (!owned
                || (a.struck == b.struck
                    && a.extra_strikes_used == b.extra_strikes_used
                    && a.last_attacked == b.last_attacked
                    && a.encampment_struck == b.encampment_struck
                    && a.encampment_extra_strikes_used == b.encampment_extra_strikes_used
                    && a.encampment_last_attacked == b.encampment_last_attacked))
            && a.defending_districts
                .iter()
                .map(fort)
                .eq(b.defending_districts.iter().map(fort))
    }

    fn check_cities(
        expected: &Game,
        actual: &View,
        city_id: impl Fn(u32) -> Option<u32>,
    ) -> Check<()> {
        let g = actual.game();
        for city in expected.cities.values() {
            let id = city_id(city.id).ok_or("unbound_city")?;
            let c = g.cities.get(&id).ok_or("missing_city")?;
            if c.id != id
                || city.owner != c.owner
                || city.pos != c.pos
                || city.original_owner != c.original_owner
                || city.captured_from != c.captured_from
                || city.pop != c.pop
                || city.queue != c.queue
                || city.buildings != c.buildings
                || city.production != c.production
                || !Self::defenses_match(city, c, actual.seat)
                || expected.city_max_wall_hp(city) != g.city_max_wall_hp(c)
                || !city.districts.iter().eq(c.districts.iter())
            {
                return Err("city_changed");
            }
        }
        // A public Encampment can be absent from the city roster. Its tile
        // also has an independent pillage bit that disables its defenses.
        if expected.map.tiles.len() != g.map.tiles.len() {
            return Err("city_changed");
        }
        for (a, b) in expected.map.tiles.values().zip(g.map.tiles.values()) {
            if a.district.is_none() && b.district.is_none() {
                continue;
            }
            let owner = match a.owner_city {
                Some(id) => Some(city_id(id).ok_or("unbound_city")?),
                None => None,
            };
            if (a.pos, a.district, owner, a.pillaged)
                != (b.pos, b.district, b.owner_city, b.pillaged)
            {
                return Err("city_changed");
            }
        }
        Ok(())
    }

    /// A surviving unit can mask a simultaneous city mismatch because the
    /// unit check runs first. Require unchanged defenses across both real
    /// observations, even if a changed strike counter could be legitimate.
    pub(super) fn districts_unchanged(before: &View, after: &View) -> bool {
        before.seat == after.seat
            && before.game().cities.len() == after.game().cities.len()
            && Self::check_cities(before.game(), after, Some).is_ok()
    }

    /// Compare the live frame against the projection, never against an
    /// authority enumeration. Loss of sight also ends a dependent prefix.
    pub fn check(&self, expected: &Game, actual: &View) -> Check<()> {
        let g = actual.game();
        let seat = actual.seat;
        if expected.units.len() != g.units.len() || expected.cities.len() != g.cities.len() {
            return Err("roster_changed");
        }
        for unit in expected.units.values() {
            let id = self.units.get(&unit.id).ok_or("unbound_unit")?;
            let u = g.units.get(id).ok_or("missing_unit")?;
            if u.id != *id || !self.unit_matches(unit, u, seat) {
                return Err("unit_changed");
            }
        }
        Self::check_cities(expected, actual, |id| self.cities.get(&id).copied())?;
        if !self.same_owned_cities(expected, actual).unwrap_or(false) {
            return Err("city_changed");
        }
        if !self.same_step_player(expected, actual).unwrap_or(false)
            || !self.same_public_world(expected, actual)
        {
            return Err("economy_or_relations_changed");
        }
        Ok(())
    }

    fn district_target(view: &View, pos: Pos) -> bool {
        let g = view.game();
        let Some(tile) = g.map.get(pos) else {
            return false;
        };
        let (Some(kind), Some(city)) = (
            tile.district,
            tile.owner_city.and_then(|id| g.cities.get(&id)),
        ) else {
            return false;
        };
        let districts = &g.rules.districts;
        if tile.pillaged
            || city.owner == view.seat
            || !g.is_at_war(view.seat, city.owner)
            || !g.player_can_see(view.seat, pos)
            || kind == "city_center"
            || !districts
                .get_interned(kind)
                .is_some_and(|s| s.defense > 0.0)
        {
            return false;
        }
        // As in the pin's defending_district_at, even a depleted fort is a
        // melee target until pillaged. Only Encampments have a tile fallback.
        let mut family = kind;
        for _ in 0..districts.len() {
            let Some(parent) = districts.get_interned(family).and_then(|s| s.replaces) else {
                break;
            };
            family = parent;
        }
        if family == "encampment" {
            !city.encampment_pillaged
        } else {
            city.districts.positions(kind).contains(&pos)
                && city
                    .defending_districts
                    .iter()
                    .any(|d| d.kind == kind && d.pos == pos && !d.pillaged)
        }
    }

    /// Rewrite only typed handles. Coordinates, currencies, formation levels,
    /// item operands and all other action parameters must match exactly.
    pub fn resolve(&self, action: &Action, view: &View) -> Check<Action> {
        use Action::*;
        let g = view.game();
        let own = |unit: &mut u32| -> Check<()> {
            *unit = *self.units.get(unit).ok_or("unbound_unit")?;
            if !g.units.get(unit).is_some_and(|u| u.owner == view.seat) {
                return Err("wrong_unit_owner");
            }
            Ok(())
        };
        let place = |city: &mut u32, owned: bool| -> Check<()> {
            *city = *self.cities.get(city).ok_or("unbound_city")?;
            if !g
                .cities
                .get(city)
                .is_some_and(|c| !owned || c.owner == view.seat)
            {
                return Err("wrong_city_owner");
            }
            Ok(())
        };
        let mut order = action.clone();
        match &mut order {
            Move { unit, .. }
            | MoveTo { unit, .. }
            | Attack { unit, .. }
            | Ranged { unit, .. }
            | FoundCity { unit }
            | Improve { unit, .. }
            | PerformConcert { unit }
            | UpgradeUnit { unit }
            | DisbandUnit { unit }
            | Pillage { unit }
            | RepairImprovement { unit }
            | CoastalRaid { unit, .. }
            | AirRebase { unit, .. }
            | AirStrike { unit, .. }
            | AirPillage { unit, .. }
            | PriorityTarget { unit, .. }
            | AirPatrol { unit, .. }
            | Fortify { unit }
            | Promote { unit, .. }
            | Upgrade { unit, .. }
            | UnlinkUnits { unit }
            | Spread { unit }
            | TheologicalAttack { unit, .. }
            | HealReligious { unit }
            | RemoveHeresy { unit }
            | LaunchInquisition { unit }
            | EvangelizeBelief { unit, .. }
            | ConvertBarbarians { unit }
            | BuildRailroad { unit } => own(unit)?,
            Swap { unit, other: with } | CombineUnits { unit, with } | LinkUnits { unit, with } => {
                own(unit)?;
                own(with)?;
            }
            CondemnHeretic { unit, target_unit } => {
                own(unit)?;
                *target_unit = *self.units.get(target_unit).ok_or("unbound_target")?;
                if !g
                    .units
                    .get(target_unit)
                    .is_some_and(|u| u.owner != view.seat)
                {
                    return Err("missing_target");
                }
            }
            ContributeProject { unit, city } | ContributeDistrict { unit, city } => {
                own(unit)?;
                place(city, true)?;
            }
            TradeRoute { unit, city } => {
                own(unit)?;
                place(city, false)?;
            }
            MoveProduct { from, to, .. } => {
                place(from, true)?;
                place(to, true)?;
            }
            Produce { city, .. }
            | Buy { city, .. }
            | BuyBuilding { city, .. }
            | BuyDistrict { city, .. }
            | BuyPlot { city, .. }
            | AssignGovernor { city }
            | AppointGovernor { city, .. }
            | ReassignGovernor { city, .. }
            | CityStrike { city, .. }
            | WmdStrike { city, .. }
            | EncampmentStrike { city, .. }
            | DistrictStrike { city, .. }
            | KeepCity { city }
            | RazeCity { city }
            | LiberateCity { city } => place(city, true)?,
            AssignSpy { spy, .. } | SpyMission { spy, .. } | PromoteSpy { spy, .. } => {
                if !g.spies.get(spy).is_some_and(|s| s.owner == view.seat) {
                    return Err("wrong_spy_owner");
                }
                if let AssignSpy { city, .. } = &mut order {
                    place(city, false)?;
                }
            }
            Trade { offer, request, .. } => {
                for id in &mut offer.cities {
                    place(id, true)?;
                }
                for id in &mut request.cities {
                    place(id, false)?;
                }
            }
            _ => {}
        }
        if let Attack { target, .. }
        | Ranged { target, .. }
        | CityStrike { target, .. }
        | EncampmentStrike { target, .. }
        | DistrictStrike { target, .. }
        | TheologicalAttack { target, .. } = order
        {
            let has_target = g
                .units
                .values()
                .any(|u| u.owner != view.seat && u.pos == target && u.hp > 0)
                || g.cities
                    .values()
                    .any(|c| c.owner != view.seat && c.pos == target)
                || matches!(order, Attack { .. } | Ranged { .. })
                    && Self::district_target(view, target);
            if !has_target {
                return Err("missing_target");
            }
        }
        Ok(order)
    }

    /// Bind both ends of a producing event by set difference. This check
    /// happens only after a successful selected order, before any auto-play.
    pub fn bind(
        &mut self,
        action: &Action,
        predicted: &Game,
        before: &View,
        after: &View,
    ) -> Check<bool> {
        let (a, b) = (before.game(), after.game());
        let seat = before.seat;
        let created: Vec<_> = b
            .units
            .values()
            .filter(|u| u.owner == seat && !a.units.contains_key(&u.id))
            .collect();
        let founded: Vec<_> = b
            .cities
            .values()
            .filter(|c| c.owner == seat && !a.cities.contains_key(&c.id))
            .collect();
        match action {
            Action::Buy {
                unit,
                city,
                formation,
                currency,
            } => {
                let expected: Vec<_> = predicted
                    .units
                    .values()
                    .filter(|u| u.owner == seat && !self.units.contains_key(&u.id))
                    .collect();
                let ([u], [v]) = (expected.as_slice(), created.as_slice()) else {
                    return Err("ambiguous_buy");
                };
                let debited = match currency.as_str() {
                    "gold" => b.players[seat].gold < a.players[seat].gold,
                    "faith" => b.players[seat].faith < a.players[seat].faith,
                    _ => false,
                };
                if !debited
                    || !founded.is_empty()
                    || a.cities[city].owner != seat
                    || *unit != v.kind
                    || *formation != v.formation
                    || !self.unit_matches(u, v, seat)
                    || self.units.values().any(|id| *id == v.id)
                {
                    return Err("ambiguous_buy");
                }
                self.units.insert(u.id, v.id);
            }
            Action::FoundCity { unit } => {
                let expected: Vec<_> = predicted
                    .cities
                    .values()
                    .filter(|c| c.owner == seat && !self.cities.contains_key(&c.id))
                    .collect();
                let ([c], [d]) = (expected.as_slice(), founded.as_slice()) else {
                    return Err("ambiguous_city");
                };
                if !created.is_empty()
                    || b.units.contains_key(unit)
                    || c.pos != d.pos
                    || d.pos != a.units[unit].pos
                    || d.original_owner != seat
                    || self.cities.values().any(|id| *id == d.id)
                {
                    return Err("ambiguous_city");
                }
                self.cities.insert(c.id, d.id);
            }
            _ if !created.is_empty() || !founded.is_empty() => return Err("unexpected_creation"),
            _ => return Ok(false),
        }
        Ok(true)
    }
}

// The observer remembers the improvement, but live camp entries are
// removed under fog. Confirm the public entry before projecting a later
// collection. A hidden cooldown is never needed to clear the camp.
pub(super) fn confirm_camp(projection: &mut Game, view: &View, action: &Action) {
    let (Action::Move { to, .. } | Action::MoveTo { to, .. }) = action else {
        return;
    };
    if view.sees(*to)
        && view.game().barb_camps.contains_key(to)
        && projection
            .map
            .get(*to)
            .and_then(|tile| tile.improvement)
            .as_deref()
            == Some("barbarian_camp")
    {
        projection.barb_camps.entry(*to).or_insert(0);
    }
}

pub(super) fn sighting(before: &View, after: &View) -> bool {
    let g = before.game();
    let h = after.game();
    let seat = before.seat;
    let claim_counter = |improvement: Option<Name>| match improvement.as_deref() {
        Some("goody_hut") => Some("goody_huts_claimed"),
        Some("meteor_goody") => Some("meteor_goodies_claimed"),
        Some("barbarian_camp") => Some("camps"),
        _ => None,
    };
    let collected = |pos, counter: &str| {
        // A direct MoveTo can collect the expected objective before its
        // first feedback. Tie the public claim to an arrival at this hex.
        let count = |game: &Game| {
            game.players[seat]
                .counters
                .get(counter)
                .copied()
                .unwrap_or(0)
        };
        // The counter is per player. An intermediate tile on a MoveTo
        // can also pay it. Require one claim and no competing removal.
        count(h) - count(g) == 1
            && !g.map.tiles.values().any(|old| {
                old.pos != pos
                    && claim_counter(old.improvement) == Some(counter)
                    && h.map.get(old.pos).and_then(|t| t.improvement) != old.improvement
            })
            && h.units.values().any(|unit| {
                unit.owner == seat
                    && unit.pos == pos
                    && g.units.get(&unit.id).is_some_and(|old| old.pos != pos)
            })
    };
    h.units
        .values()
        .any(|u| u.owner != seat && !g.units.contains_key(&u.id))
        || h.cities.values().any(|c| {
            c.owner != seat
                && (!g.cities.contains_key(&c.id) || !before.sees(c.pos) && after.sees(c.pos))
        })
        // The player view lists only live, visible camps. Its map also
        // remembers objectives charted en route, which the village planner
        // can pursue even after the unit moves out of sight.
        || h.barb_camps.keys().any(|pos| {
            !g.barb_camps.contains_key(pos)
                && g.map.get(*pos).and_then(|t| t.improvement).as_deref() != Some("barbarian_camp")
        })
        || h.map.tiles.values().any(|tile| {
            let old = g.map.get(tile.pos).and_then(|t| t.improvement);
            if old == tile.improvement {
                return false;
            }
            // Only renewed sight confirms a remembered target is gone.
            // Losing sight or collecting a visible prize isn't a discovery.
            claim_counter(tile.improvement).is_some()
                || claim_counter(old).is_some_and(|key| {
                    !before.sees(tile.pos) && after.sees(tile.pos) && !collected(tile.pos, key)
                })
        })
}
