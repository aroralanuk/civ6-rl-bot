//! Explain a failed identity check after one move on the redacted projection.
use serde::Serialize;
use serde_json::{json, Value};

use super::super::observed::redact_rival;
use super::{Bindings, City, DefendingDistrict, Game, Unit, View};

fn difference(
    field: &str,
    id: Option<u32>,
    expected: impl Serialize,
    observed: impl Serialize,
) -> Value {
    json!({"field": field, "id": id, "expected": expected, "observed": observed})
}

// Keep the comparison order explicit and serialize only the differing field.
macro_rules! fields {
    ($prefix:literal, $id:expr, $a:ident, $b:ident; $($field:ident),+ $(,)?) => {
        $(if $a.$field != $b.$field {
            return difference(concat!($prefix, ".", stringify!($field)), $id, &$a.$field, &$b.$field);
        })+
    };
}

fn first_mismatch<T: PartialEq>(
    mut a: impl Iterator<Item = T>,
    mut b: impl Iterator<Item = T>,
) -> Option<(Option<T>, Option<T>)> {
    loop {
        match (a.next(), b.next()) {
            (None, None) => return None,
            (Some(x), Some(y)) if x == y => continue,
            pair => return Some(pair),
        }
    }
}

// Report one ordered entry per side, including null at the end of a collection.
macro_rules! entries {
    ($field:literal, $id:expr, $a:expr, $b:expr) => {
        if let Some((x, y)) = first_mismatch($a.iter(), $b.iter()) {
            return difference($field, $id, x, y);
        }
    };
}

// Both rosters are in ascending ID order. At the first unequal pair, the
// smaller key (or the only remaining key) occurs on exactly one side.
fn roster_id<'a>(a: impl Iterator<Item = &'a u32>, b: impl Iterator<Item = &'a u32>) -> u32 {
    let (left, right) = first_mismatch(a, b).expect("different roster lengths");
    *left.into_iter().chain(right).min().unwrap()
}

impl Bindings {
    /// Only for an Err from check with the original Bindings::new identities.
    pub(in super::super) fn step_difference(
        &self,
        expected: &Game,
        actual: &View,
        reason: &str,
    ) -> Value {
        let g = actual.game();
        let seat = actual.seat;
        let unit = |u: &Unit| json!({"owner": u.owner, "kind": u.kind, "pos": u.pos});
        let city = |c: &City| json!({"owner": c.owner, "pos": c.pos});
        if reason == "roster_changed" {
            if expected.units.len() != g.units.len() {
                let id = roster_id(expected.units.keys(), g.units.keys());
                return difference(
                    "units.present",
                    Some(id),
                    expected.units.get(&id).map(unit),
                    g.units.get(&id).map(unit),
                );
            }
            let id = roster_id(expected.cities.keys(), g.cities.keys());
            return difference(
                "cities.present",
                Some(id),
                expected.cities.get(&id).map(city),
                g.cities.get(&id).map(city),
            );
        }

        for a in expected.units.values() {
            let id = Some(a.id);
            if !self.units.contains_key(&a.id) {
                return difference("units.binding", id, a.id, Value::Null);
            }
            let Some(b) = g.units.get(&a.id) else {
                return difference("units.present", id, unit(a), Value::Null);
            };
            if b.id == a.id && self.unit_matches(a, b, seat) {
                continue;
            }
            fields!("units", id, a, b; id);
            let mut a = a.clone();
            if a.owner != seat {
                redact_rival(&mut a);
            }
            if let Some(link) = a.linked_to.filter(|key| !self.units.contains_key(key)) {
                return difference("units.linked_to.binding", id, link, Value::Null);
            }
            // Unit derives PartialEq in declaration order.
            fields!("units", id, a, b; kind, owner, pos, hp, damage_dealt, production_cost,
                moves_left, charges, xp, album_sales, level, promotions, extra_first_promotion,
                free_upkeep, formation, linked_to, religion, attacks_left, moved, fortified,
                fortify_turns, acted, zoc_stopped, host_embarked, started_turn_in_zoc,
                air_patrol, air_patrol_pos, bonus_moves, xp_bonus_pct, levied_from, levied_until);
        }

        for a in expected.cities.values() {
            let id = Some(a.id);
            if !self.cities.contains_key(&a.id) {
                return difference("cities.binding", id, a.id, Value::Null);
            }
            let Some(b) = g.cities.get(&a.id) else {
                return difference("cities.present", id, city(a), Value::Null);
            };
            fields!("cities", id, a, b; id, owner, pos, original_owner, captured_from, pop,
                queue, buildings, production, hp, wall_hp, encampment_hp, encampment_wall_hp,
                encampment_pillaged);
            let owned = a.owner == seat;
            if owned {
                fields!("cities", id, a, b; struck, extra_strikes_used, last_attacked,
                    encampment_struck, encampment_extra_strikes_used, encampment_last_attacked);
            }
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
            if let Some((x, y)) = first_mismatch(
                a.defending_districts.iter().map(fort),
                b.defending_districts.iter().map(fort),
            ) {
                return difference("cities.defending_districts", id, x, y);
            }
            let (x, y) = (expected.city_max_wall_hp(a), g.city_max_wall_hp(b));
            if x != y {
                return difference("cities.max_wall_hp", id, x, y);
            }
            entries!("cities.districts", id, a.districts, b.districts);
        }
        let (tiles, live) = (&expected.map.tiles, &g.map.tiles);
        if tiles.len() != live.len() {
            return difference("map.tiles.len", None, tiles.len(), live.len());
        }
        for (a, b) in tiles.values().zip(live.values()) {
            if a.district.is_none() && b.district.is_none() {
                continue;
            }
            if let Some(id) = a.owner_city.filter(|key| !self.cities.contains_key(key)) {
                return difference("cities.binding", Some(id), id, Value::Null);
            }
            fields!("map.tiles", None, a, b; pos, district, owner_city, pillaged);
        }

        let (a, b) = (&expected.players[seat], &g.players[seat]);
        fields!("players", None, a, b; gold, faith);
        entries!(
            "players.strategic_resources",
            None,
            a.strategic_resources,
            b.strategic_resources
        );
        entries!("players.civics", None, a.civics, b.civics);
        entries!("players.techs", None, a.techs, b.techs);
        entries!("spies", None, expected.spies, g.spies);
        fields!("players", None, a, b; government, pending_government);
        entries!("players.policies", None, a.policies, b.policies);
        fields!("players", None, a, b; research, civic);
        entries!("at_war", None, expected.at_war, g.at_war);
        if let (Ok(Value::Object(exp)), Ok(Value::Object(obs))) = (
            self.projected_player_panel(expected, seat, true),
            Self::observed_player_panel(actual, true),
        ) {
            for (k, ev) in &exp {
                let ov = obs.get(k);
                if ov != Some(ev) {
                    return difference(&format!("players.{k}"), None, ev, ov);
                }
            }
            for (k, ov) in &obs {
                if !exp.contains_key(k) {
                    return difference(&format!("players.{k}"), None, Value::Null, ov);
                }
            }
        }
        if !self.same_owned_cities(expected, actual).unwrap_or(false) {
            for projected in expected.cities.values().filter(|c| c.owner == seat) {
                let Some(id) = self.cities.get(&projected.id) else {
                    return difference("cities.binding", Some(projected.id), projected.id, Value::Null);
                };
                let Some(observed) = g.cities.get(id) else {
                    return difference("cities.present", Some(*id), city(projected), Value::Null);
                };
                if let (Ok(Value::Object(exp)), Ok(Value::Object(obs))) = (
                    serde_json::to_value(projected),
                    serde_json::to_value(observed),
                ) {
                    for (k, ev) in &exp {
                        if k != "id" && obs.get(k) != Some(ev) {
                            return difference(&format!("cities.{k}"), Some(*id), ev, obs.get(k));
                        }
                    }
                }
            }
        }
        if !self.same_public_world(expected, actual) {
            return difference("public_world", None, reason, Value::Null);
        }
        unreachable!("no difference for failed identity check: {reason}")
    }
}
