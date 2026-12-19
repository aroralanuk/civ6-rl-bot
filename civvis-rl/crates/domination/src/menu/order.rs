//! C7 orders payloads by text, independently of Name interning order.

use civvis::action_space::kind_index;
use civvis::game::{Action, Item};
use civvis::hex::{axial_to_offset, canon};
use civvis::Pos;

#[derive(Default, PartialEq, Eq, PartialOrd, Ord)]
struct ActionSortKey {
    kind: usize,
    entity: usize,
    tile: Option<Pos>,
    variant: u8,
    name: &'static str,
    formation: u8,
}

fn item_fields(item: &Item) -> (u8, &'static str, Option<Pos>, u8) {
    match *item {
        Item::Formation { unit, formation } => (0, unit.as_str(), None, formation),
        Item::Unit { unit } => (1, unit.as_str(), None, 0),
        Item::Building { building } => (2, building.as_str(), None, 0),
        Item::District { district, pos } => (3, district.as_str(), Some(pos), 0),
        Item::Wonder { wonder, pos } => (4, wonder.as_str(), Some(pos), 0),
        Item::Repair { repair, pos } => (5, repair.as_str(), Some(pos), 0),
        Item::Project { project } => (6, project.as_str(), None, 0),
        Item::Product { product } => (7, product.as_str(), None, 0),
    }
}

pub(super) fn item_name(item: &Item) -> &'static str {
    item_fields(item).1
}

impl ActionSortKey {
    fn new(action: &Action, width: i32) -> Self {
        use Action::*;
        let mut key = Self::default();
        match *action {
            EndTurn => return key,
            FoundCity { unit } | Fortify { unit } | UpgradeUnit { unit } | Pillage { unit } => {
                key.entity = unit as usize;
            }
            Move { unit, to } | Attack { unit, target: to } | Ranged { unit, target: to } => {
                key.entity = unit as usize;
                key.tile = Some(to);
            }
            CityStrike { city, target } => {
                key.entity = city as usize;
                key.tile = Some(target);
            }
            KeepCity { city } | RazeCity { city } | LiberateCity { city } => {
                key.entity = city as usize;
            }
            Produce { city, ref item } => {
                key.entity = city as usize;
                (key.variant, key.name, key.tile, key.formation) = item_fields(item);
            }
            Improve { unit, improvement }
            | Promote {
                unit,
                promotion: improvement,
            } => {
                key.entity = unit as usize;
                key.name = improvement.as_str();
            }
            Research { tech } => key.name = tech.as_str(),
            Civic { civic } => key.name = civic.as_str(),
            DeclareWar { player } => key.entity = player,
            _ => unreachable!("action outside the Domination menu: {action:?}"),
        }
        key.kind = 1 + kind_index(action);
        key.tile = key.tile.map(|p| {
            let (q, r) = canon(p, width);
            axial_to_offset(q, r)
        });
        key
    }
}

pub(super) fn sort(actions: &mut [Action], width: i32) {
    actions.sort_by_cached_key(|action| ActionSortKey::new(action, width));
}
