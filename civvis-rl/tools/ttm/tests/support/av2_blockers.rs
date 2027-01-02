//! Plot-addressed strikes on copies of the existing production fixture.
use civvis::game::{Action, Game};
use civvis::name::Name;
use civvis_ttm::lab::attribution::{links, ownership, strike_witness, Lineage};
use serde_json::json;
use std::collections::{BTreeMap, BTreeSet};

pub fn check(game: &Game, city: u32, unit: u32) {
    // Move a linked pair so both the roster and the occupancy index agree.
    let mut war = game.clone();
    war.players[0].gold += 5000.;
    let center = war.cities[&city].pos;
    let buy = |kind: &str| Action::Buy {
        city,
        unit: Name::new(kind),
        formation: 0,
        currency: "gold".into(),
    };
    war.apply(0, &buy("builder")).unwrap();
    let builder = *war
        .unit_ids_at(center)
        .iter()
        .find(|id| war.units[id].kind == "builder")
        .unwrap();
    war.apply(
        0,
        &Action::LinkUnits {
            unit,
            with: builder,
        },
    )
    .unwrap();
    let target = war
        .reachable(unit)
        .into_iter()
        .find(|&p| {
            war.wdist(center, p) == 1
                && war.unit_ids_at(p).is_empty()
                && war.map.get(p).is_some_and(|t| t.improvement.is_none())
        })
        .unwrap();
    war.apply(0, &Action::MoveTo { unit, to: target }).unwrap();
    war.apply(0, &Action::UnlinkUnits { unit }).unwrap();
    assert!(war.unit_ids_at(target).contains(&unit));
    assert!(war.unit_ids_at(target).contains(&builder));
    war.apply(0, &buy("warrior")).unwrap();
    let attacker = war.unit_ids_at(center)[0];
    war.cities.get_mut(&city).unwrap().wall_hp = 50;
    // Use the dormant third seat for the always-hostile Barbarian.
    war.players[2].is_free_city = false;
    war.players[2].alive = true;
    war.barb_pid = Some(2);
    war.units.get_mut(&unit).unwrap().owner = 2;
    war.units.get_mut(&builder).unwrap().owner = 1;
    war.at_war.insert((0, 1));
    let mut peace = war.clone();
    peace.at_war.remove(&(0, 1));
    assert!(peace.is_at_war(0, 2) && !peace.is_at_war(0, 1));
    let attack = Action::Attack {
        unit: attacker,
        target,
    };
    let bombard = Action::CityStrike { city, target };
    for order in [&attack, &bombard] {
        war.clone().apply(0, order).unwrap();
        assert_eq!(
            peace.clone().apply(0, order).unwrap_err(),
            "a unit we are at peace with stands there"
        );
    }

    let initial = Lineage::default();
    let mut treaty = Lineage::default();
    treaty.observe(&war, &peace, 0, 3);
    // The remaining orders exercise the target checks only. Their source
    // unit or district would have separate prerequisites for execution.
    let orders = [
        attack.clone(),
        Action::Ranged {
            unit: attacker,
            target,
        },
        Action::AirStrike {
            unit: attacker,
            target,
        },
        bombard.clone(),
        Action::EncampmentStrike { city, target },
        Action::DistrictStrike {
            city,
            source: center,
            target,
        },
    ];
    for order in &orders {
        let open = strike_witness(&war, 0, order).unwrap();
        let blocked = strike_witness(&peace, 0, order).unwrap();
        assert_eq!(open["units"], blocked["units"]);
        assert!(blocked["units"]
            .as_array()
            .unwrap()
            .contains(&json!([builder, 1])));
        assert_eq!(open["targetable_units"], json!([unit]));
        assert_eq!(open["blocking_units"], json!([]));
        assert_eq!(blocked["targetable_units"], json!([]));
        assert_eq!(blocked["blocking_units"], json!([builder]));
        assert_eq!(open["war"], json!({"1":true,"2":true}));
        assert_eq!(blocked["war"], json!({"1":false,"2":true}));
        assert!(ownership(&war, 0, order, Some(&initial), &initial).is_empty());
        assert_eq!(
            ownership(&peace, 0, order, Some(&initial), &treaty),
            BTreeSet::from(["missing_target"])
        );
        let changed = BTreeMap::from([("war", Some(3))]);
        assert_eq!(links(order, &war, &peace, &initial, &treaty, 0), changed);
        assert_eq!(links(order, &peace, &war, &treaty, &initial, 0), changed);
    }
    assert_eq!(
        links(&attack, &war, &peace, &initial, &initial, 0)["war"],
        None
    );
    let mut injured = peace.clone();
    injured.units.get_mut(&unit).unwrap().hp -= 1;
    let mut competing = treaty.clone();
    competing.observe(&peace, &injured, 0, 4);
    assert_eq!(
        links(&attack, &war, &injured, &initial, &competing, 0),
        BTreeMap::from([("target", None), ("war", None)])
    );
    assert!(links(&attack, &peace, &injured, &treaty, &competing, 0).is_empty());

    // A captured civilian can clear the veto without changing any war.
    // Changing its health later cannot explain that transition.
    let mut captured = peace.clone();
    captured.units.get_mut(&builder).unwrap().owner = 0;
    let mut history = Lineage::default();
    history.observe(&peace, &captured, 0, 4);
    let mut wounded = captured.clone();
    wounded.units.get_mut(&builder).unwrap().hp -= 1;
    history.observe(&captured, &wounded, 0, 5);
    assert_eq!(
        links(&attack, &peace, &wounded, &initial, &history, 0),
        BTreeMap::from([("target", Some(4))])
    );
    assert!(links(&attack, &captured, &wounded, &initial, &history, 0).is_empty());
    assert_eq!(
        links(&attack, &peace, &captured, &initial, &initial, 0)["target"],
        None
    );

    // A physical departure also lifts the veto. No war is involved.
    let mut gone = peace.clone();
    gone.current = 1;
    gone.apply(1, &Action::DisbandUnit { unit: builder })
        .unwrap();
    gone.current = 0;
    assert!(!gone.unit_ids_at(target).contains(&builder));
    let mut departure = Lineage::default();
    departure.observe(&peace, &gone, 0, 5);
    assert_eq!(
        links(&bombard, &gone, &peace, &departure, &initial, 0),
        BTreeMap::from([("target", Some(5))])
    );

    // Theological combat uses opposing religions, independent of war.
    let mut religious = peace.clone();
    let apostle = religious.units.get_mut(&attacker).unwrap();
    apostle.kind = Name::new("apostle");
    apostle.religion = Some("Buddhism".into());
    let missionary = religious.units.get_mut(&builder).unwrap();
    missionary.kind = Name::new("missionary");
    missionary.religion = Some("Hinduism".into());
    let duel = Action::TheologicalAttack {
        unit: attacker,
        target,
    };
    let state = strike_witness(&religious, 0, &duel).unwrap();
    assert_eq!(state["targetable_units"], json!([builder]));
    assert_eq!(state["blocking_units"], json!([]));
    assert_eq!(state["war"], json!({}));

    // The shield remains physical evidence even for a bombardment that
    // cannot hit it. Damage to that pool does not expose the garrison.
    let mut fort = war.clone();
    let tile = fort.map.tiles.get_mut(&target).unwrap();
    tile.owner_city = Some(city);
    tile.district = Some(Name::new("encampment"));
    let parent = fort.cities.get_mut(&city).unwrap();
    parent.encampment_hp = 70;
    parent.encampment_wall_hp = 20;
    let mut shield = Lineage::default();
    shield.observe(&war, &fort, 0, 6);
    let mut hit = fort.clone();
    hit.cities.get_mut(&city).unwrap().encampment_wall_hp -= 10;
    shield.observe(&fort, &hit, 0, 7);
    for order in &orders[3..] {
        let state = strike_witness(&hit, 0, order).unwrap();
        assert_eq!(state["defense"]["hp"], 70);
        assert_eq!(state["defense"]["wall_hp"], 10);
        assert_eq!(state["targetable_defense"], false);
        assert_eq!(state["blocked_by_defense"], true);
        assert_eq!(state["targetable_units"], json!([]));
        assert_eq!(
            links(order, &war, &hit, &initial, &shield, 0),
            BTreeMap::from([("target", Some(6))])
        );
        assert!(links(order, &fort, &hit, &initial, &shield, 0).is_empty());
    }

    // A hostile defense is attacked directly. The Builder underneath
    // cannot veto that attack or supply a war dependency.
    fort.cities.get_mut(&city).unwrap().owner = 2;
    let mut sheltered = fort.clone();
    sheltered.at_war.remove(&(0, 1));
    let state = strike_witness(&sheltered, 0, &attack).unwrap();
    assert_eq!(state["targetable_defense"], true);
    assert_eq!(state["blocking_units"], json!([]));
    assert_eq!(state["war"], json!({"2":true}));
    for order in &orders {
        assert!(links(order, &fort, &sheltered, &initial, &treaty, 0).is_empty());
    }
}
