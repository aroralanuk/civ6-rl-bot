//! Task 29 offline intervention at the two Task 24 Pikeman requests.
//! Disposable forks only. No result is available to a selector or an encoder.
use civvis::game::{Action, Game, Item};
use civvis::name::Name;
use civvis_env::hash::{gameplay_hash, log_hash};
use serde_json::{json, Value};

fn stamp(game: &Game) -> Value {
    json!({"game":format!("fnv1a64:{:016x}", gameplay_hash(game)),
           "log":format!("fnv1a64:{:016x}", log_hash(game))})
}

// Call once per independent branch. Evaluate both membership on the pending
// view and actual acceptance. A refusal must leave the branch unchanged.
fn purchase(game: &mut Game, seat: usize, buy: &Action, city: u32) -> (Value, Option<u32>) {
    let before = stamp(game);
    // An ID transferred from a rival is not a birth.
    let prior_units = game.units.clone();
    let player = &game.players[seat];
    let faith = player.faith;
    let unit = Name::new("pikeman");
    let resource = game.rules.units["pikeman"].requires_resource;
    let stock = resource.map(|r| game.strategic_stockpile(seat, r));
    let quote = game.purchase_quote(seat, buy);
    let mut detail = json!({
        "before":before, "government":player.government, "anarchy":player.anarchy_turns,
        "civic":player.civics.contains(&Name::new("reformed_church")),
        "tech":player.techs.contains(&Name::new("military_tactics")),
        "trainable":game.can_produce(seat,city,&Item::Unit{unit}),
        "center":game.cities[&city].pos, "queue":game.cities[&city].queue.first(),
        "visible_offer":game.player_decision_view(seat).legal_actions(seat).contains(buy),
        "faith":faith, "quote":quote, "resource":resource,"stock":stock,
    });
    let error = game.apply(seat, buy).err();
    let births: Vec<_> = game
        .player_unit_ids(seat)
        .into_iter()
        .filter(|id| !prior_units.contains_key(id))
        .collect();
    let id = match births.as_slice() {
        [id] if error.is_none() && game.units[id].kind == unit && game.units[id].formation == 0 => {
            Some(*id)
        }
        _ => None,
    };
    detail["births"] = Value::Array(births.iter().map(|id| {
        let u = &game.units[id];
        json!({"id":id,"owner":u.owner,"kind":u.kind,"formation":u.formation,"pos":u.pos,"moves":u.moves_left})
    }).collect());
    detail["error"] = json!(error);
    detail["paid"] = json!(faith - game.players[seat].faith);
    detail["remaining_stock"] = json!(resource.map(|r| game.strategic_stockpile(seat, r)));
    detail["after"] = stamp(game);
    (detail, id)
}

fn deploy(initial: &Game, game: &mut Game, seat: usize, id: u32) -> Value {
    // Fix eligibility at the original decision. Never search the actual
    // board for a destination, retry a refused move or change the target.
    let known = initial.player_decision_view(seat);
    let visible = initial.player_visibility(seat);
    let from = game.units[&id].pos;
    let mut objectives = Vec::new();
    let mut flat = Vec::new();
    for action in game.player_decision_view(seat).legal_actions(seat) {
        let Action::Move { unit, to } = action else {
            continue;
        };
        if unit != id
            || !visible.contains(&to)
            || known.wdist(from, to) != 1
            || !known.unit_ids_at(to).is_empty()
        {
            continue;
        }
        if let Some(tile) = known.map.get(to) {
            if tile.hills {
                objectives.push(to);
            } else {
                flat.push(to);
            }
        }
    }
    objectives.sort_unstable();
    flat.sort_unstable();
    let mut result = json!({"actor":id,"from":from,"hills":objectives,"flat":flat,
        "before": stamp(game), "attempt": Value::Null});
    if let Some(&to) = objectives.first() {
        let action = Action::Move { unit: id, to };
        let error = game.apply(seat, &action).err();
        let arrived = game
            .units
            .get(&id)
            .filter(|u| u.owner == seat)
            .map(|u| u.pos);
        // Score actual occupancy after the choice is fixed. It may never
        // influence the offered targets, their order, or the selected move.
        result["attempt"] = json!({"action":action,"error":error,"position":arrived,
            "initially_empty":initial.unit_ids_at(to).is_empty(),"after":stamp(game)});
    }
    result
}

/// A direct same-prefix test on the real board. The original shadow could
/// also have changed cards, the balance, or the occupancy before requesting
/// the buy. This test changes only the government using a normal order.
pub fn probe(initial: &Game, seat: usize, buy: &Action) -> Option<Value> {
    let Action::Buy {
        city,
        unit,
        formation: 0,
        currency,
    } = buy
    else {
        return None;
    };
    if unit.as_str() != "pikeman"
        || currency != "faith"
        || initial.current != seat
        || initial.is_finished()
        || initial.cities.get(city)?.owner != seat
    {
        return None;
    }
    let gov = Action::Government {
        government: Name::new("theocracy"),
    };
    let player = &initial.players[seat];
    let (control, _) = purchase(&mut initial.clone(), seat, buy, *city);
    let mut changed = initial.clone();
    let error = changed.apply(seat, &gov).err();
    let adoption = json!({"action":gov,"error":error,
        "first":!player.past_governments.contains("theocracy"),
        "visible_offer":initial.player_decision_view(seat).legal_actions(seat).contains(&gov),
        "before":stamp(initial),"after":stamp(&changed)});
    let (enabled, birth) = purchase(&mut changed, seat, buy, *city);
    let deployment = birth.map(|id| deploy(initial, &mut changed, seat, id));
    Some(
        json!({"schema":"task29.faith/1","seat":seat,"turn":initial.turn,
        "buy":buy,"control":control,"adoption":adoption,"enabled":enabled,"deploy":deployment}),
    )
}
