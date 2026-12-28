//! Exercise both unit operands on copies of the existing production fixture.
use civvis::game::{Action, CongressEffect, Game};
use civvis::name::Name;
use civvis_ttm::lab::attribution::{links, ownership as flags, partner_evidence, Lineage};
use std::collections::{BTreeMap, BTreeSet};

fn purchase(game: &Game, city: u32, kind: &str) -> (Game, Lineage, u32) {
    let mut bought = game.clone();
    let buy = Action::Buy {
        city,
        unit: Name::new(kind),
        formation: 0,
        currency: "gold".into(),
    };
    bought.apply(0, &buy).unwrap();
    let mut planned = Lineage::default();
    planned.observe(game, &bought, 0, 4);
    assert_eq!(planned.units.len(), 1);
    let id = *planned.units.keys().next().unwrap();
    assert_eq!(bought.units[&id].kind, kind);
    (bought, planned, id)
}

pub fn check(game: &Game, city: u32, unit: u32) {
    let mut funded = game.clone();
    funded.players[0].gold += 100000.;
    funded.players[0].techs.insert(Name::new("masonry"));
    let (bought, planned, with) = purchase(&funded, city, "battering_ram");
    // AdvancedAi gives the order to the existing escort with the ram second.
    let link = Action::LinkUnits { unit, with };
    bought.clone().apply(0, &link).unwrap();
    assert!(funded.clone().apply(0, &link).is_err());
    let inputs = |actual: &Game, real: &Lineage| links(&link, &bought, actual, &planned, real, 0);
    let empty = Lineage::default();
    let birth = BTreeMap::from([("birth", Some(4))]);
    let sources = BTreeMap::from([(
        4,
        serde_json::json!({"step":4, "kind":"buy", "action":{"type":"buy","unit":"battering_ram"}}),
    )]);
    let input = Some((&bought, &planned));
    let observed = (&funded, Some(&empty));
    let event = partner_evidence(&link, input, observed, 5, &sources)
        .unwrap()
        .unwrap();
    assert_eq!(event.before["birth"]["step"], 4);
    assert_eq!(event.before["source"], sources[&4]);
    assert!(event.after["owner"].is_null());
    assert!(partner_evidence(&link, input, observed, 4, &sources).is_err());
    assert!(partner_evidence(&link, input, observed, 5, &BTreeMap::new()).is_err());
    let cutoff = partner_evidence(&link, None, (&bought, None), 5, &sources)
        .unwrap()
        .unwrap();
    assert!(cutoff.before.is_null() && cutoff.after["birth"].is_null());
    assert_eq!(cutoff.after["owner"], 0);
    eprintln!(
        "av2_partner {}",
        serde_json::json!({"seat":0,"action":link,"units":[event]})
    );
    let missing = BTreeSet::from(["missing_target"]);
    let collision = BTreeSet::from(["partner_collision", "wrong_target"]);
    assert_eq!(flags(&funded, 0, &link, Some(&planned), &empty), missing);
    assert!(flags(&bought, 0, &link, Some(&planned), &planned).is_empty());
    assert_eq!(inputs(&funded, &empty), birth);
    assert!(inputs(&bought, &planned).is_empty());

    // An identical number and kind can belong to a different purchase.
    let mut other = Lineage::default();
    other.observe(&funded, &bought, 0, 5);
    assert_eq!(inputs(&bought, &other), birth);
    assert_eq!(flags(&bought, 0, &link, Some(&planned), &other), collision);
    // Without a reconstructed prefix the live partner's owner is still
    // observed, but its identity cannot be compared to the plan.
    assert!(flags(&bought, 0, &link, None, &other).is_empty());

    let mut lost = bought.clone();
    lost.apply(0, &Action::DisbandUnit { unit: with }).unwrap();
    let mut real = planned.clone();
    real.observe(&bought, &lost, 0, 6);
    assert_eq!(inputs(&lost, &real), BTreeMap::from([("loss", Some(6))]));
    assert_eq!(inputs(&lost, &planned), BTreeMap::from([("loss", None)]));
    assert_eq!(flags(&lost, 0, &link, Some(&planned), &real), missing);
    real.observe(&lost, &bought, 0, 7);
    assert_eq!(flags(&bought, 0, &link, Some(&planned), &real), collision);
    assert_eq!(inputs(&bought, &real), BTreeMap::from([("loss", Some(6))]));
    // Losing an unrelated occupant of this ID cannot explain the missing ram.
    other.observe(&bought, &lost, 0, 6);
    assert_eq!(inputs(&lost, &other), birth);

    let mut changed = bought.clone();
    changed.units.get_mut(&with).unwrap().kind = Name::new("siege_tower");
    let mut real = planned.clone();
    real.observe(&bought, &changed, 0, 7);
    assert_eq!(
        inputs(&changed, &real),
        BTreeMap::from([("replacement", Some(7))])
    );

    // Preserve a common producer and leave competing producers unresolved.
    let mut captured = bought.clone();
    captured.units.get_mut(&with).unwrap().owner = 1;
    let mut real = planned.clone();
    real.observe(&bought, &captured, 0, 8);
    let ownership = BTreeMap::from([("ownership", Some(8))]);
    assert_eq!(inputs(&captured, &real), ownership);
    for projection in [Some(&planned), None] {
        assert_eq!(
            flags(&captured, 0, &link, projection, &real),
            BTreeSet::from(["wrong_target"])
        );
    }
    let mut both = captured.clone();
    both.units.get_mut(&unit).unwrap().owner = 1;
    real.observe(&captured, &both, 0, 9);
    assert_eq!(inputs(&both, &real), BTreeMap::from([("ownership", None)]));
    let mut same = planned.clone();
    same.observe(&bought, &both, 0, 8);
    assert_eq!(inputs(&both, &same), ownership);

    let mut spent = bought.clone();
    spent.units.get_mut(&with).unwrap().moves_left = 0.;
    let mut other = planned.clone();
    other.observe(&bought, &spent, 0, 10);
    assert!(inputs(&spent, &other).is_empty());
    // Linking is symmetric. Neither partner needs unspent movement.
    let reversed = Action::LinkUnits {
        unit: with,
        with: unit,
    };
    spent.clone().apply(0, &reversed).unwrap();
    assert!(links(&reversed, &bought, &spent, &planned, &other, 0).is_empty());

    // Only one path walks away from the ram. Fortifying on both paths
    // spends the remaining movement but does not undo that separation.
    let mut apart = bought.clone();
    let step = apart
        .legal_actions(0)
        .into_iter()
        .find(|a| matches!(a, Action::Move { unit: id, .. } if *id == unit))
        .unwrap();
    apart.apply(0, &step).unwrap();
    assert_ne!(apart.units[&unit].pos, bought.units[&unit].pos);
    let mut moved = planned.clone();
    moved.observe(&bought, &apart, 0, 14);
    let fortify = |base: &Game, mut history: Lineage| {
        let mut next = base.clone();
        next.apply(0, &Action::Fortify { unit }).unwrap();
        history.observe(base, &next, 0, 15);
        (next, history)
    };
    let (joined, left) = fortify(&bought, planned.clone());
    let (apart, right) = fortify(&apart, moved);
    for action in [&link, &reversed] {
        joined.clone().apply(0, action).unwrap();
        assert!(apart.clone().apply(0, action).is_err());
        assert_eq!(
            links(action, &joined, &apart, &left, &right, 0),
            BTreeMap::from([("movement", Some(14))])
        );
    }

    // The ram's ZOC stop blocks either direction. The escort's does not.
    let mut stopped = bought.clone();
    stopped.units.get_mut(&with).unwrap().zoc_stopped = true;
    let mut real = planned.clone();
    real.observe(&bought, &stopped, 0, 11);
    let mut escort = bought.clone();
    escort.units.get_mut(&unit).unwrap().zoc_stopped = true;
    let mut escort_history = planned.clone();
    escort_history.observe(&bought, &escort, 0, 11);
    let blocked = BTreeMap::from([("movement", Some(11))]);
    for action in [&link, &reversed] {
        bought.clone().apply(0, action).unwrap();
        assert!(stopped.clone().apply(0, action).is_err());
        escort.clone().apply(0, action).unwrap();
        assert_eq!(
            links(action, &bought, &stopped, &planned, &real, 0),
            blocked
        );
        assert!(links(action, &bought, &escort, &planned, &escort_history, 0).is_empty());
    }
    // Spending movement later cannot replace the stop as the cause.
    let mut exhausted = stopped.clone();
    exhausted.units.get_mut(&with).unwrap().moves_left = 0.;
    real.observe(&stopped, &exhausted, 0, 12);
    assert_eq!(inputs(&exhausted, &real), blocked);
    // A reused ID has no evidence for the stop in its new lifetime.
    real.observe(&exhausted, &lost, 0, 13);
    real.observe(&lost, &stopped, 0, 14);
    assert_eq!(
        inputs(&stopped, &real),
        BTreeMap::from([("loss", Some(13))])
    );
    let mut reborn = planned.clone();
    reborn.observe(&bought, &lost, 0, 13);
    reborn.observe(&lost, &bought, 0, 14);
    assert_eq!(
        links(&link, &bought, &stopped, &reborn, &real, 0),
        BTreeMap::from([("movement", None)])
    );

    // The hostile target is also an explicit unit ID. Treat it as present
    // at plan entry so its loss has no purchase provenance.
    let mut enemy = bought.clone();
    let target = enemy.units.get_mut(&with).unwrap();
    target.kind = Name::new("missionary");
    target.owner = 1;
    target.religion = Some("Buddhism".into());
    enemy.at_war.insert((0, 1));
    lost.at_war.insert((0, 1));
    let condemn = Action::CondemnHeretic {
        unit,
        target_unit: with,
    };
    enemy.clone().apply(0, &condemn).unwrap();
    assert!(flags(&enemy, 0, &condemn, Some(&empty), &empty).is_empty());
    assert_eq!(
        flags(&bought, 0, &condemn, None, &planned),
        BTreeSet::from(["wrong_target"])
    );
    let mut real = Lineage::default();
    real.observe(&enemy, &lost, 0, 11);
    assert_eq!(
        links(&condemn, &enemy, &lost, &empty, &real, 0),
        BTreeMap::from([("loss", Some(11))])
    );

    let mut peace = enemy.clone();
    assert!(peace.at_war.remove(&(0, 1)));
    assert!(peace.clone().apply(0, &condemn).is_err());
    let mut real = Lineage::default();
    real.observe(&enemy, &peace, 0, 12);
    assert_eq!(
        links(&condemn, &enemy, &peace, &empty, &real, 0),
        BTreeMap::from([("war", Some(12))])
    );
    lost.at_war.remove(&(0, 1));
    let mut replaced = real.clone();
    replaced.observe(&peace, &lost, 0, 13);
    replaced.observe(&lost, &peace, 0, 14);
    assert_eq!(
        links(&condemn, &enemy, &peace, &empty, &replaced, 0),
        BTreeMap::from([("loss", Some(13))])
    );
    // Restoring war cannot rescue a spent actor.
    let mut exhausted = peace.clone();
    exhausted.units.get_mut(&unit).unwrap().moves_left = 0.;
    let mut spent_history = real.clone();
    spent_history.observe(&peace, &exhausted, 0, 13);
    let mut restored = exhausted.clone();
    restored.at_war.insert((0, 1));
    for board in [&exhausted, &restored] {
        assert!(board.clone().apply(0, &condemn).is_err());
    }
    assert_eq!(
        links(&condemn, &enemy, &exhausted, &empty, &spent_history, 0),
        BTreeMap::from([("movement", Some(13))])
    );
    // Congress authorizes condemnation of this religion even at peace.
    for board in [&mut enemy, &mut peace] {
        board.active_congress_effects.push(CongressEffect {
            resolution: "world_religion".into(),
            outcome: "B".into(),
            target: "Buddhism".into(),
            expires: board.turn + 1,
        });
        board.clone().apply(0, &condemn).unwrap();
    }
    assert!(links(&condemn, &enemy, &peace, &empty, &real, 0).is_empty());

    // Move the existing warrior off the center to make room for a second one.
    let step = funded
        .legal_actions(0)
        .into_iter()
        .find(|a| matches!(a, Action::Move { unit: id, .. } if *id == unit))
        .unwrap();
    funded.apply(0, &step).unwrap();
    funded.units.get_mut(&unit).unwrap().moves_left = game.units[&unit].moves_left;
    funded.players[0].civics.insert(Name::new("nationalism"));
    let (pair, planned, other) = purchase(&funded, city, "warrior");
    let mut spent = pair.clone();
    spent.units.get_mut(&other).unwrap().moves_left = 0.;
    let mut real = planned.clone();
    real.observe(&pair, &spent, 0, 12);
    for action in [
        Action::CombineUnits { unit, with: other },
        Action::Swap { unit, other },
    ] {
        pair.clone().apply(0, &action).unwrap();
        assert!(spent.clone().apply(0, &action).is_err());
        assert_eq!(links(&action, &pair, &funded, &planned, &empty, 0), birth);
        assert_eq!(flags(&funded, 0, &action, Some(&planned), &empty), missing);
        assert_eq!(
            links(&action, &pair, &spent, &planned, &real, 0),
            BTreeMap::from([("movement", Some(12))])
        );
        // Either half of a swap must be free to step. Combining these same
        // warriors only needs unspent movement, even after a ZOC stop.
        for id in [unit, other] {
            let mut stopped = pair.clone();
            stopped.units.get_mut(&id).unwrap().zoc_stopped = true;
            let mut history = planned.clone();
            history.observe(&pair, &stopped, 0, 13);
            let inputs = links(&action, &pair, &stopped, &planned, &history, 0);
            let result = stopped.apply(0, &action);
            if matches!(action, Action::Swap { .. }) {
                assert!(result.is_err());
                assert_eq!(inputs, BTreeMap::from([("movement", Some(13))]));
            } else {
                result.unwrap();
                assert!(inputs.is_empty());
            }
        }
    }
}
