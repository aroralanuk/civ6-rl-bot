//! Audit only the snapshots bracketing one indexed order, before any advance.
use civvis::game::{Action, DiplomaticDeal, Game, Player};
use civvis_env::trace::{Attempt, Source};
use serde_json::{json, Value};
use std::collections::BTreeSet;

fn peace(a: &Attempt, to: usize) -> Value {
    let (before, after, from) = (a.before.as_ref(), a.after.as_ref(), a.seat);
    let duration = before.standard_duration(10);
    let state = |game: &Game| {
        let ids: Vec<_> = game.pending_deals.iter().map(|deal| deal.id).collect();
        json!({"at_war":game.is_at_war(from, to), "peace_until":game.peace_treaty_until(from, to),
               "next_deal_id":game.next_deal_id, "pending_ids":ids})
    };

    // A proposal leaves the war open. Only a later acceptance can settle it.
    assert_eq!(before.at_war, after.at_war);
    assert_eq!(before.wars, after.wars);
    assert_eq!(before.peace_treaties, after.peace_treaties);
    assert_eq!(before.active_trade_deals, after.active_trade_deals);
    for seat in [from, to] {
        assert_eq!(before.players[seat].gold, after.players[seat].gold);
    }
    let added = if a.error.is_none() {
        assert_ne!(from, to);
        assert!(before.is_at_war(from, to) && after.is_at_war(from, to));
        assert_eq!(after.peace_treaty_until(from, to), None);
        let (deal, prior) = after
            .pending_deals
            .split_last()
            .expect("missing peace offer");
        assert_eq!(prior, before.pending_deals.as_slice());
        assert!(prior.iter().all(|old| old.id != deal.id));
        assert_eq!(after.next_deal_id, before.next_deal_id.saturating_add(1));
        assert_eq!(
            deal,
            &DiplomaticDeal {
                id: before.next_deal_id,
                from,
                to,
                give_gold: 0.0,
                request_gold: 0.0,
                open_borders: false,
                friendship: false,
                peace: true,
                alliance: None,
                defensive_pact: false,
                joint_war_target: None,
                promise: None,
                demand: false,
                expires: before.turn + duration,
            }
        );
        Some(deal)
    } else {
        assert_eq!(after.pending_deals, before.pending_deals);
        assert_eq!(after.next_deal_id, before.next_deal_id);
        None
    };
    json!({"kind":"propose_deal", "before":state(before), "after":state(after),
           "duration":duration, "added":added})
}

fn pantheon(a: &Attempt, belief: &str) -> Value {
    let (before, after, seat) = (a.before.as_ref(), a.after.as_ref(), a.seat);
    let (old, new) = (&before.players[seat], &after.players[seat]);
    let cost = before.pantheon_faith_cost();
    let mut free_births = Vec::new();
    if a.error.is_none() {
        assert!(old.pantheon.is_none());
        assert_eq!(new.pantheon.as_deref(), Some(belief));
        assert!(old.faith >= cost);
        assert_eq!(new.faith, old.faith - cost);

        // A grant can fail to place, even on success. Units iterate in ID
        // order. Count only new IDs here, never births from a later Buy.
        let effects = &before.rules.beliefs.pantheon[belief].effects;
        let mut seen = BTreeSet::new();
        for (&id, unit) in after.units.iter() {
            if before.units.contains_key(&id) {
                continue;
            }
            let grant = match unit.kind.as_str() {
                "builder" => "free_builder",
                "settler" => "free_settler",
                _ => panic!("unexpected pantheon unit"),
            };
            assert!(effects.get(grant).is_some_and(|&value| value > 0.0));
            assert!(seen.insert(unit.kind));
            assert_eq!((unit.id, unit.owner, unit.formation), (id, seat, 0));
            assert!(after.unit_ids_at(unit.pos).contains(&id));
            free_births
                .push(json!({"id":id, "owner":unit.owner, "kind":unit.kind, "pos":unit.pos}));
        }
        assert_eq!(after.units.len(), before.units.len() + free_births.len());
    } else {
        assert_eq!(new.pantheon, old.pantheon);
        assert_eq!(new.faith, old.faith);
        assert!(before.units.iter().eq(after.units.iter()));
    }
    let state = |p: &Player| json!({"pantheon":p.pantheon, "faith":p.faith});
    json!({"kind":"choose_pantheon", "before":state(old), "after":state(new),
           "cost":cost, "free_births":free_births})
}

pub(super) fn effect(a: &Attempt) -> Value {
    let evidence = match &a.action {
        Action::ProposeDeal {
            player,
            give_gold,
            request_gold,
            open_borders,
            friendship,
            peace: true,
            alliance,
        } => {
            assert_eq!((*give_gold, *request_gold), (0.0, 0.0));
            assert!(!*open_borders && !*friendship && alliance.is_none());
            peace(a, *player)
        }
        Action::ChooseDedication { dedication } => {
            let (old, new) = (&a.before.players[a.seat], &a.after.players[a.seat]);
            let mut expected = old.dedications.clone();
            let mut remaining = old.dedication_choices;
            if a.error.is_none() {
                assert!(expected.insert(dedication.to_string()));
                remaining = remaining.checked_sub(1).expect("no dedication choice left");
            }
            assert_eq!(new.dedications, expected);
            assert_eq!(new.dedication_choices, remaining);
            let state = |p: &Player| {
                json!({
                    "dedications": p.dedications, "dedication_choices": p.dedication_choices
                })
            };
            json!({"kind":"choose_dedication", "before":state(old), "after":state(new)})
        }
        Action::ChoosePantheon { belief } => pantheon(a, belief.as_str()),
        Action::Produce { city, item } => {
            let (old, new) = (a.before.cities.get(city), a.after.cities.get(city));
            let before = old.and_then(|c| c.queue.first());
            let after = new.and_then(|c| c.queue.first());
            if a.error.is_none() {
                assert_eq!((old.unwrap().owner, new.unwrap().owner), (a.seat, a.seat));
                // Re-selecting the exact head also succeeds at the pin.
                assert_eq!(after, Some(item));
            } else {
                assert_eq!(old.map(|c| &c.queue), new.map(|c| &c.queue));
            }
            json!({"kind":"produce", "city":city, "before":before, "after":after})
        }
        _ => return Value::Null,
    };
    assert!(matches!(a.source, Source::Learner { index, menu_len } if index < menu_len));
    assert_eq!((a.before.current, a.after.current), (a.seat, a.seat));
    assert_eq!(a.before.turn, a.after.turn);
    evidence
}
