//! After an observed teacher founds its first city, account for the public
//! production correction on disposable copies. Nothing here selects an order.
use civvis::game::{Action, Game};
use civvis_env::env::{Env, Status};
use civvis_env::trace::Event;
use civvis_ttm::lab::{
    executor::{Settings, Teacher},
    native::Fingerprint,
    observed::View,
};
use serde_json::{json, Value};

fn fingerprint(g: &Game, seat: usize) -> Value {
    let f = Fingerprint::of(g, seat);
    json!({"game":format!("fnv1a64:{:016x}", f.game),"log":format!("fnv1a64:{:016x}",f.log),
           "visible":f.visible})
}

fn yields(g: &Game, id: u32) -> Value {
    json!({"city":id, "pos":g.cities[&id].pos, "total":g.city_yields(id),
           "model":g.city_yields_model(id), "ledger":g.city_yield_ledger(id),
           "adjustment":g.observed_city_yield_adjustments.get(&id)})
}

fn compare(g: &Game, seat: usize, id: u32) -> Value {
    let view = View::observe(g, seat);
    json!({"native":yields(g,id), "public":yields(view.game(),id)})
}

fn panels(g: &Game, projection: &Game, seat: usize) -> Value {
    let [city]: [u32; 1] = g.player_city_ids(seat).try_into().unwrap();
    let [handle]: [u32; 1] = projection.player_city_ids(seat).try_into().unwrap();
    let view = View::observe(g, seat);
    let mut candidates = vec![];
    let mut cleared = g.clone();
    for &pos in &g.cities[&city].owned_tiles {
        let Some(resource) = g.map.tiles[&pos].resource else {
            continue;
        };
        if g.resource_visible_to(seat, resource.as_str()) {
            continue;
        }
        assert_eq!(view.game().map.tiles[&pos].resource, None);
        cleared.map.tiles.get_mut(&pos).unwrap().resource = None;
        candidates.push((pos, resource));
    }
    candidates.sort();
    let mut restored = Vec::new();
    for &(pos, resource) in &candidates {
        let mut alone = cleared.clone();
        alone.map.tiles.get_mut(&pos).unwrap().resource = Some(resource);
        let mut without = g.clone();
        without.map.tiles.get_mut(&pos).unwrap().resource = None;
        restored.push(json!({"pos":pos,"resource":resource,
          "tile":g.modeled_tile_yields(pos), "bare_tile":cleared.modeled_tile_yields(pos),
          "alone":compare(&alone,seat,city), "without":compare(&without,seat,city)}));
    }
    json!({"projected":yields(projection,handle), "baseline":compare(g,seat,city),
           "cleared":compare(&cleared,seat,city), "candidates":restored})
}

// Both hashes include max_turns. Preserve the real stamps and set
// only this field on a separate copy for comparison to the T3 archive.
fn historical(g: &Game, seat: usize) -> Value {
    assert_eq!(g.max_turns, 250);
    let mut copy = g.clone();
    copy.max_turns = 3;
    fingerprint(&copy, seat)
}

pub(super) fn audit(source: &Env, mut status: Status) -> Value {
    let mut env = source.fork();
    let seat = status.seat.unwrap();
    let mut teacher = Teacher::new(seat, true, Settings::observed(0)).unwrap();
    let mut path = vec![];
    for _ in 0..3 {
        let mut menu = env.candidates().to_vec();
        let mut projection = View::observe(env.game(), seat).game().clone();
        let mut founded = None;
        let report = teacher
            .play_turn(&mut env, &mut status, |s, events| {
                if founded.is_some() {
                    return Ok(());
                }
                let Some(Event::Attempt(a)) = events.first() else {
                    panic!("missing indexed order")
                };
                assert_eq!(a.seat, seat);
                assert!(a.error.is_none());
                menu.truncate(s.prefix_len);
                assert_eq!(menu[s.index], a.action);
                let source = if s.synthetic {
                    "fallback"
                } else {
                    "learner_attempt"
                };
                path.push(json!({
                    "turn": a.before.turn, "action": a.action, "index": s.index,
                    "prefix_len": s.prefix_len, "source": source, "menu": menu,
                    "before": fingerprint(&a.before,seat), "after": fingerprint(&a.after,seat),
                    "at_three": [historical(&a.before, seat), historical(&a.after, seat)]
                }));
                if a.action != Action::EndTurn {
                    projection.apply(seat, &a.action).unwrap();
                }
                if matches!(a.action, Action::FoundCity { .. }) {
                    founded = Some(a.after.clone());
                } else if let Some(Event::Advance {
                    offer: Some(next), ..
                }) = events.last()
                {
                    menu.clone_from(&next.menu);
                }
                Ok(())
            })
            .unwrap();
        assert_eq!(report.plans, 1);
        if let Some(board) = founded {
            return json!({"path":path, "panels":panels(&board,&projection,seat),
                "closing":report.ledger,"rollbacks":report.rollbacks, "commits":report.commits});
        }
    }
    panic!("archived V0 opening failed to found by turn three")
}
