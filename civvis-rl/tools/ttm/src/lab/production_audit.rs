//! Independent production gates on the two boards at one pending decision.
//! The effect is from a disposable apply, even for a filtered queue front.
use civvis::game::{Action, Game, Item};
use civvis_env::plugin::TurnState;
use serde::Serialize;
use serde_json::{json, Value};

fn same_item(a: &Item, b: &Item) -> bool {
    match (a, b) {
        (Item::District { district: a, .. }, Item::District { district: b, .. })
        | (Item::Wonder { wonder: a, .. }, Item::Wonder { wonder: b, .. })
        | (Item::Repair { repair: a, .. }, Item::Repair { repair: b, .. }) => a == b,
        _ => a == b, // includes formation tier
    }
}

pub fn membership(list: &[Action], city: u32, item: &Item) -> &'static str {
    let mut found = "item_absent";
    for order in list {
        if let Action::Produce {
            city: id,
            item: other,
        } = order
        {
            if *id == city && same_item(item, other) {
                if item == other {
                    return "exact";
                }
                found = "site_absent";
            }
        }
    }
    found
}

#[derive(Serialize)]
pub struct Production {
    pub family: &'static str,
    pub real: &'static str,
    pub view: &'static str,
    pub real_can: Option<bool>,
    pub view_can: Option<bool>,
    pub same_front: bool,
    pub repeat_city: bool,
    pub prior_changes: usize,
    pub foundation_changed: bool,
    pub site_changed: bool,
    pub bank_changed: bool,
    pub commitments_changed: bool,
    pub queue_changed: bool,
    pub owner: Option<usize>,
    pub site_owner: Option<u32>,
}

pub fn audit(
    game: &Game,
    view: &Game,
    applied: &Game,
    turn: &TurnState,
    action: &Action,
    real_list: &[Action],
    view_list: &[Action],
) -> Option<Production> {
    let Action::Produce { city, item } = action else {
        return None;
    };
    let (family, pos) = match item {
        Item::District { pos, .. } => ("district", Some(*pos)),
        Item::Wonder { pos, .. } => ("wonder", Some(*pos)),
        Item::Repair { pos, .. } => ("repair", Some(*pos)),
        Item::Unit { .. } => ("unit", None),
        Item::Formation { .. } => ("formation", None),
        Item::Building { .. } => ("building", None),
        Item::Project { .. } => ("project", None),
        Item::Product { .. } => ("product", None),
    };
    let can = |g: &Game| {
        g.cities
            .get(city)
            .filter(|c| c.owner == turn.seat)
            .map(|_| g.can_produce(turn.seat, *city, item))
    };
    let a = game.cities.get(city);
    let b = applied.cities.get(city);
    let before = pos.and_then(|p| game.map.get(p));
    let after = pos.and_then(|p| applied.map.get(p));
    let prior_changes = turn.produced.iter().filter(|&id| id == city).count();
    Some(Production {
        family,
        real: membership(real_list, *city, item),
        view: membership(view_list, *city, item),
        real_can: can(game),
        view_can: can(view),
        same_front: a.and_then(|c| c.queue.first()) == Some(item),
        repeat_city: prior_changes != 0,
        prior_changes,
        foundation_changed: before.and_then(|t| t.district_foundation)
            != after.and_then(|t| t.district_foundation),
        site_changed: before != after,
        bank_changed: a.map(|c| (&c.production_progress, c.production))
            != b.map(|c| (&c.production_progress, c.production)),
        commitments_changed: a.map(|c| &c.strategic_resource_commitments)
            != b.map(|c| &c.strategic_resource_commitments),
        queue_changed: a.map(|c| &c.queue) != b.map(|c| &c.queue),
        owner: a.map(|c| c.owner),
        site_owner: before.and_then(|t| t.owner_city),
    })
}

pub(super) fn queue(game: &Game, id: u32) -> Value {
    game.cities.get(&id).map_or(Value::Null, |c| {
        json!({
            "owner":c.owner,"pos":c.pos,"queue":c.queue,"active":c.production,
            "bank":c.production_progress,"commitments":c.strategic_resource_commitments,
            "center_units":game.unit_ids_at(c.pos)
        })
    })
}
