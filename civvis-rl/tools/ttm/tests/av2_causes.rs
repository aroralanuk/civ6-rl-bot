#![cfg(feature = "v2-lab")]

#[path = "support/av2_blockers.rs"]
mod av2_blockers;
#[path = "support/av2_economic.rs"]
mod av2_economic;
#[path = "support/av2_partners.rs"]
mod av2_partners;
#[path = "support/av2_slot_origins.rs"]
mod av2_slot_origins;

use civvis::game::{Action, Item};
use civvis::name::Name;
use civvis_env::config::{EnvConfig, SeatKind::Basic};
use civvis_env::plugin::TurnState;
use civvis_ttm::lab::{
    attribution::{
        actor_flags, classify, consequential, evaluate, links, reference_version, strike_witness,
        Birth, Lineage, PRIORITY,
    },
    handler,
    native::Fingerprint,
    production_audit::{audit, membership},
    protocol::{CaseKey, DecisionSample, Event, Study},
    runner::TraceSink,
    Result,
};
use serde_json::{json, Value};
use std::collections::BTreeSet;

fn key() -> CaseKey {
    CaseKey {
        study: Study::Engineering,
        seed: 100123,
        seat: 1,
        fog_honest: true,
        opp: Basic,
        free_cities: Basic,
        replicate: 0,
        opponent_seed_salt: 0,
        max_turns: 3,
    }
}

#[test]
fn priority_retains_post_cap_end_partial_and_independent_flags() {
    use civvis_ttm::lab::attribution::{cap_restricts, historical_missing_actor};
    let mut turn = TurnState {
        orders: 64,
        ..Default::default()
    };
    let capture = [Action::KeepCity { city: 3 }, Action::RazeCity { city: 3 }];
    assert!(!cap_restricts(&turn, 64, &capture));
    assert!(cap_restricts(&turn, 64, &[Action::EndTurn]));
    turn.orders -= 1;
    assert!(!cap_restricts(&turn, 64, &[Action::EndTurn]));
    for reason in ["advanced", "overflow"] {
        assert!(!historical_missing_actor(&BTreeSet::from([
            "missing", reason
        ])));
    }
    assert!(historical_missing_actor(&BTreeSet::from(["wrong_owner"])));
    assert!(!historical_missing_actor(&BTreeSet::from(["refusal"])));
    assert!(handler("causes").unwrap().require().is_ok());
    let mut flags = BTreeSet::from(["cap", "advanced", "wrong_owner", "refusal"]);
    assert_eq!(classify(&flags).unwrap(), "advanced");
    assert_eq!(flags.len(), 4);
    flags.remove("advanced");
    assert_eq!(classify(&flags).unwrap(), "wrong_owner");
    let mut all = BTreeSet::new();
    for &label in PRIORITY.iter().rev() {
        all.insert(label);
        assert_eq!(classify(&all).unwrap(), label);
    }
    assert_eq!(
        classify(&BTreeSet::from(["partial", "expansion"])).unwrap(),
        "partial"
    );
    assert!(classify(&BTreeSet::from(["unknown"])).is_err());
}

#[test]
fn actor_reuse_wrong_owner_and_projected_resource_loss_have_different_sources() {
    let mut planned = Lineage::default();
    let mut actual = Lineage::default();
    let birth = Birth {
        step: 4,
        kind: "warrior".into(),
        owner: 1,
        pos: (1, 2),
    };
    planned.birth(7, birth.clone());
    actual.birth(
        7,
        Birth {
            step: 6,
            ..birth.clone()
        },
    );
    let flags = actor_flags(1, Some(1), planned.units.get(&7), actual.units.get(&7));
    assert!(flags.contains("id_collision") && !flags.contains("missing"));
    actual.birth(7, birth);
    assert!(actor_flags(1, Some(1), planned.units.get(&7), actual.units.get(&7)).is_empty());
    assert!(actor_flags(1, Some(0), None, None).contains("wrong_owner"));
    assert!(actor_flags(1, None, planned.units.get(&7), None).contains("missing"));
    planned.change("faith", 2);
    planned.change("gold", 3);
    assert_eq!(planned.source("faith"), Some(2));
    assert_eq!(planned.source("government"), None);
}

#[test]
fn log_and_private_notes_do_not_prove_consequences() {
    let a = Fingerprint {
        game: 12,
        log: 1,
        log_len: 1,
        visible: "v".into(),
        view_without_notes: "v".into(),
        notes: "n".into(),
        fog_memory: "f".into(),
    };
    let mut b = Fingerprint {
        log: 2,
        log_len: 2,
        notes: "x".into(),
        visible: "y".into(),
        ..a.clone()
    };
    assert!(!consequential(&a, &b, false, false));
    b.game += 1;
    // An unexplained gameplay digest alone is not a measured mechanism.
    assert!(!consequential(&a, &b, false, false));
    assert!(consequential(&a, &b, true, false));
    assert!(consequential(&a, &b, false, true));
    b.fog_memory = "new".into();
    assert!(consequential(&a, &b, false, false));
}

#[test]
fn absence_of_site_is_not_absence_of_item_or_tier() {
    let site = |pos| Item::District {
        district: Name::new("campus"),
        pos,
    };
    let a = Action::Produce {
        city: 1,
        item: site((1, 1)),
    };
    assert_eq!(
        membership(std::slice::from_ref(&a), 1, &site((2, 2))),
        "site_absent"
    );
    assert_eq!(
        membership(std::slice::from_ref(&a), 2, &site((2, 2))),
        "item_absent"
    );
    assert_eq!(membership(&[a], 1, &site((1, 1))), "exact");
    let tier = |formation| Item::Formation {
        unit: Name::new("warrior"),
        formation,
    };
    assert_eq!(
        membership(
            &[Action::Produce {
                city: 1,
                item: tier(1)
            }],
            1,
            &tier(2)
        ),
        "item_absent"
    );
}

#[test]
fn same_front_can_still_place_a_foundation() {
    let cfg = EnvConfig {
        max_turns: 3,
        ..EnvConfig::micro_duel()
    };
    eprintln!("av2_causes start 100123 production seat=0 fog=false");
    let mut game = cfg.build(100123).unwrap();
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    // Clone an existing fixture. Linked escort movement may log Ok short
    // of the requested destination when its partner runs out of movement.
    let mut short = game.clone();
    let id = |name: &str| {
        game.units
            .values()
            .find(|u| u.owner == 0 && u.kind == name)
            .unwrap()
            .id
    };
    let unit = id("warrior");
    let with = id("settler");
    // An omitted link does not change Fortify's preconditions or effect.
    // It still matters for a later movement order involving the partner.
    let mut linked = game.clone();
    linked.apply(0, &Action::LinkUnits { unit, with }).unwrap();
    let mut lineage = Lineage::default();
    lineage.observe(&game, &linked, 0, 1);
    let fortify = Action::Fortify { unit };
    let fortify_inputs = links(&fortify, &linked, &game, &lineage, &Lineage::default(), 0);
    let mut unlinked = game.clone();
    for board in [&mut linked, &mut unlinked] {
        board.apply(0, &fortify).unwrap();
    }
    let effect = |g: &civvis::game::Game| {
        let u = &g.units[&unit];
        (u.fortified, u.fortify_turns, u.moves_left)
    };
    assert_eq!(effect(&linked), effect(&unlinked));
    short.apply(0, &Action::LinkUnits { unit, with }).unwrap();
    short.units.get_mut(&with).unwrap().moves_left = 1.;
    for tile in short.map.tiles.values_mut() {
        tile.road = 2;
    }
    let to = short
        .reachable(unit)
        .into_iter()
        .find(|&p| short.wdist(short.units[&unit].pos, p) == 2)
        .unwrap();
    let movement = Action::MoveTo { unit, to };
    let mut partial = short.clone();
    partial.apply(0, &movement).unwrap();
    let moved = civvis_ttm::lab::reference::movement(&short, &partial, unit, to);
    assert!(moved.advanced && !moved.arrived);
    let found = game
        .legal_actions(0)
        .into_iter()
        .find(|a| matches!(a, Action::FoundCity { .. }))
        .unwrap();
    game.apply(0, &found).unwrap();
    for name in [
        "writing",
        "mining",
        "astrology",
        "irrigation",
        "bronze_working",
    ] {
        game.players[0].techs.insert(Name::new(name));
    }
    let (city, item) = game
        .legal_actions(0)
        .into_iter()
        .find_map(|a| match a {
            Action::Produce {
                city,
                item: item @ Item::District { .. },
            } => Some((city, item)),
            _ => None,
        })
        .unwrap();
    game.cities.get_mut(&city).unwrap().queue = vec![item.clone()];
    check_boundaries(&game, &cfg, city);
    av2_blockers::check(&game, city, unit);
    av2_economic::check(&game, city, unit);
    av2_partners::check(&game, city, unit);
    eprintln!("av2_causes verified strike blockers, payment constraints and partner dependencies");
    av2_slot_origins::check(&game, city, unit);
    let before = Fingerprint::of(&game, 0);
    let mut after = game.clone();
    let action = Action::Produce { city, item };
    after.apply(0, &action).unwrap();
    let turn = TurnState {
        produced: vec![city],
        ..TurnState::default()
    };
    let view = game.player_decision_view(0);
    let result = audit(
        &game,
        &view,
        &after,
        &turn,
        &action,
        &game.legal_actions(0),
        &view.legal_actions(0),
    )
    .unwrap();
    assert!(result.same_front && result.repeat_city && result.foundation_changed);
    assert_eq!(before, Fingerprint::of(&game, 0));
    let mut planned = Lineage::default();
    let real = Lineage::default();
    planned.observe(&game, &after, 0, 2);
    assert_eq!(
        links(&action, &after, &game, &planned, &real, 0)["site"],
        Some(2)
    );
    let mut rich = game.clone();
    rich.players[0].gold += 100000.;
    planned.observe(&game, &rich, 0, 3);
    for order in [
        action.clone(),
        Action::SlotPolicy {
            policy: Name::new("discipline"),
        },
        Action::AssignGovernor { city },
        Action::TradeRoute { unit, city },
    ] {
        assert!(links(&order, &rich, &game, &planned, &real, 0).is_empty());
    }
    for relocate in [true, false] {
        let mut reused = game.clone();
        let replacement = reused.cities.get_mut(&city).unwrap();
        if relocate {
            replacement.pos = to;
        } else {
            replacement.original_owner = 1;
        }
        let mut other = real.clone();
        other.observe(&game, &reused, 0, 3);
        assert_eq!(
            links(&action, &game, &reused, &real, &other, 0)["city"],
            Some(3)
        );
    }
    // Move the warrior off the city center on both trajectories.
    let mut vacant = game.clone();
    let unstack = vacant
        .legal_actions(0)
        .into_iter()
        .find(|a| matches!(a,Action::Move{unit:id,..} if *id==unit))
        .unwrap();
    vacant.apply(0, &unstack).unwrap();
    rich.apply(0, &unstack).unwrap();
    let buy = Action::Buy {
        city,
        unit: Name::new("warrior"),
        formation: 0,
        currency: "gold".into(),
    };
    assert_eq!(
        links(&buy, &rich, &vacant, &planned, &real, 0)["gold"],
        Some(3)
    );
    // A 25-gold gap survives a shared 60-gold debit. Both budgets
    // start above the quote, only projection still covers it afterward.
    let mut budgets = [Lineage::default(), Lineage::default()];
    let mut boards = [vacant.clone(), vacant.clone()];
    let cost = rich.purchase_quote(0, &buy).unwrap();
    for g in &mut boards {
        g.players[0].gold = cost + 35.;
    }
    let mut sources = Vec::new();
    for (step, deltas) in [
        (1, [25., 0.]),
        (2, [-60., -60.]),
        (3, [0., 1.]),
        (4, [0., 24.]),
        (5, [0., -10.]),
    ] {
        for ((g, ledger), delta) in boards.iter_mut().zip(&mut budgets).zip(deltas) {
            let from = g.clone();
            g.players[0].gold += delta;
            ledger.observe(&from, g, 0, step);
        }
        let paired = links(&buy, &boards[0], &boards[1], &budgets[0], &budgets[1], 0);
        sources.push(paired.get("gold").copied());
    }
    assert_eq!(
        (sources, fortify_inputs.get("movement").copied()),
        (
            vec![None, Some(Some(1)), Some(None), None, Some(Some(5))],
            None
        )
    );
    let mut funded = rich.clone();
    funded.players[0].gold += 1.;
    let mut other = planned.clone();
    other.observe(&rich, &funded, 0, 4);
    assert!(links(&buy, &rich, &funded, &planned, &other, 0).is_empty());
    let mut bought = rich.clone();
    bought.apply(0, &buy).unwrap();
    planned.observe(&rich, &bought, 0, 4);
    let new_id = *bought
        .units
        .keys()
        .find(|id| !rich.units.contains_key(id))
        .unwrap();
    let attack = Action::Attack {
        unit: new_id,
        target: to,
    };
    assert_eq!(
        links(&attack, &bought, &vacant, &planned, &real, 0)["birth"],
        Some(4)
    );
    // A shared birth establishes identity, even if the later budget diverges.
    let mut spent = bought.clone();
    spent.units.get_mut(&new_id).unwrap().attacks_left -= 1;
    let mut other = planned.clone();
    other.observe(&bought, &spent, 0, 5);
    for order in [
        attack.clone(),
        Action::Ranged {
            unit: new_id,
            target: to,
        },
    ] {
        assert!(links(&order, &bought, &bought, &planned, &planned, 0).is_empty());
        let inputs = links(&order, &bought, &spent, &planned, &other, 0);
        assert_eq!(inputs.len(), 1);
        assert_eq!(inputs["movement"], Some(5));
    }
    other.birth(
        new_id,
        Birth {
            step: 6,
            ..planned.units[&new_id].clone()
        },
    );
    assert_eq!(
        links(&attack, &bought, &bought, &planned, &other, 0)["birth"],
        Some(4)
    );
    let mut lost = bought.clone();
    // Keep the roster and spatial index consistent for all later probes.
    lost.apply(0, &Action::DisbandUnit { unit: new_id })
        .unwrap();
    assert!(!lost.units.contains_key(&new_id));
    assert!(!lost
        .unit_ids_at(bought.units[&new_id].pos)
        .contains(&new_id));
    let mut other = planned.clone();
    other.observe(&bought, &lost, 0, 5);
    let inputs = links(&attack, &bought, &lost, &planned, &other, 0);
    assert_eq!(inputs["loss"], Some(5));
    assert!(!inputs.contains_key("birth"));
    let unobserved = links(&attack, &bought, &lost, &planned, &planned, 0);
    assert_eq!(unobserved["loss"], None);
    assert!(!unobserved.contains_key("birth"));

    // A depleted off-center fort is still a target until pillaged. Its
    // defender is the owning city, even without a unit on the tile.
    let mut fort = bought.clone();
    fort.at_war.insert((0, 1));
    fort.cities.get_mut(&city).unwrap().owner = 1;
    let target = fort.cities[&city]
        .owned_tiles
        .iter()
        .copied()
        .find(|&pos| {
            fort.wdist(fort.cities[&city].pos, pos) == 1
                && fort.unit_ids_at(pos).is_empty()
                && fort.player_can_see(0, pos)
        })
        .unwrap();
    let order = Action::Attack {
        unit: new_id,
        target,
    };
    let kind = Name::new("encampment");
    let tile = fort.map.tiles.get_mut(&target).unwrap();
    tile.district = Some(kind);
    tile.owner_city = Some(city);
    // A public legacy city can lack the district roster.
    fort.cities.get_mut(&city).unwrap().encampment_hp = 0;
    let mut pillaged = fort.clone();
    pillaged.cities.get_mut(&city).unwrap().encampment_pillaged = true;
    let depleted = strike_witness(&fort, 0, &order).unwrap();
    assert!(depleted["city"].is_null());
    assert_eq!(depleted["defense"]["district"], "encampment");
    assert_eq!(depleted["defense"]["city"], city);
    assert_eq!(depleted["defense"]["hp"], 0);
    assert!(strike_witness(&pillaged, 0, &order).unwrap()["defense"].is_null());
    assert!(strike_witness(&fort, 0, &Action::EndTurn).is_none());
    let mut other = planned.clone();
    other.observe(&fort, &pillaged, 0, 6);
    let inputs = links(&order, &fort, &pillaged, &planned, &other, 0);
    assert_eq!(inputs.len(), 1);
    assert_eq!(inputs["target"], Some(6));
    assert!(!links(
        &Action::CityStrike { city, target },
        &fort,
        &pillaged,
        &planned,
        &other,
        0
    )
    .contains_key("target"));
    let mut transferred = fort.clone();
    transferred.cities.get_mut(&city).unwrap().owner = 0;
    let mut other = planned.clone();
    other.observe(&fort, &transferred, 0, 7);
    assert_eq!(
        links(&order, &fort, &transferred, &planned, &other, 0)["target"],
        Some(7)
    );

    // An Oppidum has a separate pool, keyed by its own tile. An unrelated
    // change to the parent city must not replace its damage source.
    let kind = Name::new("oppidum");
    fort.map.tiles.get_mut(&target).unwrap().district = Some(kind);
    let parent = fort.cities.get_mut(&city).unwrap();
    parent.districts.insert(kind, target);
    parent
        .defending_districts
        .push(civvis::game::DefendingDistrict {
            kind,
            pos: target,
            hp: 100,
            wall_hp: 0,
            struck: false,
            extra_strikes_used: 0,
            last_attacked: 0,
            pillaged: false,
        });
    let mut hit = fort.clone();
    hit.cities.get_mut(&city).unwrap().defending_districts[0].hp -= 10;
    let damage = strike_witness(&hit, 0, &order).unwrap();
    assert_eq!(damage["defense"]["district"], "oppidum");
    assert_eq!(damage["defense"]["hp"], 90);
    assert_eq!(damage["defense"]["wall_hp"], 0);
    let mut other = planned.clone();
    other.observe(&fort, &hit, 0, 8);
    let mut damaged = hit.clone();
    damaged.cities.get_mut(&city).unwrap().hp -= 5;
    other.observe(&hit, &damaged, 0, 9);
    assert_eq!(
        links(&order, &fort, &damaged, &planned, &other, 0)["target"],
        Some(8)
    );
    assert_eq!(
        links(&order, &fort, &damaged, &planned, &planned, 0)["target"],
        None
    );
    let mut second = fort.clone();
    second.cities.get_mut(&city).unwrap().defending_districts[0].hp -= 20;
    let mut competing = planned.clone();
    competing.observe(&fort, &second, 0, 10);
    assert_eq!(
        links(&order, &second, &damaged, &competing, &other, 0)["target"],
        None
    );

    // The fort protects the garrison from direct shots.
    let target = fort.units[&unit].pos;
    fort.units.get_mut(&unit).unwrap().owner = 1;
    let kind = Name::new("encampment");
    let tile = fort.map.tiles.get_mut(&target).unwrap();
    tile.owner_city = Some(city);
    tile.district = Some(kind);
    fort.cities
        .get_mut(&city)
        .unwrap()
        .districts
        .insert(kind, target);
    let mut wounded = fort.clone();
    wounded.units.get_mut(&unit).unwrap().hp -= 1;
    let mut other = planned.clone();
    other.observe(&fort, &wounded, 0, 11);
    let shot = Action::Ranged {
        unit: new_id,
        target,
    };
    assert!(links(&shot, &fort, &wounded, &planned, &other, 0).is_empty());
    // A bombardment can target that same unit only once it is exposed.
    let mut exposed = fort.clone();
    exposed.map.tiles.get_mut(&target).unwrap().pillaged = true;
    let mut other = planned.clone();
    other.observe(&fort, &exposed, 0, 12);
    let bombard = Action::CityStrike { city, target };
    assert_eq!(
        links(&bombard, &fort, &exposed, &planned, &other, 0)["target"],
        Some(12)
    );
}

fn check_boundaries(game: &civvis::game::Game, cfg: &EnvConfig, city: u32) {
    use civvis_ttm::lab::attribution::{effect_class, reachable};
    let turn = TurnState {
        seat: 0,
        turn: game.turn,
        ..Default::default()
    };
    let offered = reachable(game, &turn, cfg);
    let mut spent = turn.clone();
    spent.produced.push(city);
    assert_ne!(offered, reachable(game, &spent, cfg));
    let mut refused = turn.clone();
    refused.refused.push(
        offered
            .iter()
            .find(|a| matches!(a, Action::Produce { .. }))
            .unwrap()
            .clone(),
    );
    assert_ne!(offered, reachable(game, &refused, cfg));
    let mut capped = turn;
    capped.orders = cfg.order_cap;
    assert_eq!(reachable(game, &capped, cfg), [Action::EndTurn]);

    // Equal owner and allocator handles do not bind a city founded elsewhere.
    let mut other = game.clone();
    other.cities.get_mut(&city).unwrap().pos.0 += 1;
    let mut after = game.clone();
    after.cities.get_mut(&city).unwrap().queue.clear();
    let mut after_other = other.clone();
    after_other.cities.get_mut(&city).unwrap().queue.clear();
    assert_eq!(effect_class(Some((game, &after)), game, &after, 0), "exact");
    assert_eq!(
        effect_class(Some((game, &after)), &other, &after_other, 0),
        "partial"
    );
    assert_eq!(effect_class(None, game, &after, 0), "unknown_effect");
    assert_eq!(effect_class(Some((game, game)), game, game, 0), "noop");

    // Unequal research progress is not an exact effect.
    let mut tech_new = game.clone();
    tech_new.players[0].research = Some(game.available_techs(0)[0].as_str().to_string());
    let mut tech_after = tech_new.clone();
    tech_after.players[0].research_progress += 99.0;
    assert_eq!(
        effect_class(Some((game, &tech_new)), game, &tech_after, 0),
        "partial"
    );

    // Governor reassignment changes gameplay state even when available titles stay 0.
    let mut gov_before = game.clone();
    gov_before.players[0].governor_roster.insert(
        "pingala".to_string(),
        civvis::game::GovernorState {
            city: Some(city),
            assigned_turn: game.turn,
            disabled_until: 0,
            promotions: Default::default(),
        },
    );
    let mut gov_after = gov_before.clone();
    gov_after
        .players[0]
        .governor_roster
        .get_mut("pingala")
        .unwrap()
        .city = Some(city + 1);
    assert_eq!(
        effect_class(Some((&gov_before, &gov_after)), &gov_before, &gov_after, 0),
        "exact"
    );

    // Irrelevant action log, chronicle narration, and private planner notes stay excluded.
    let mut noisy = game.clone();
    noisy.log.push(0, Action::EndTurn);
    noisy.chronicle.events.push(civvis::game::Event {
        turn: game.turn,
        player: 0,
        category: "Note".to_string(),
        text: "diagnostic".to_string(),
        pos: None,
        important: false,
    });
    noisy
        .players[0]
        .counters
        .insert("campaign:planner_note".to_string(), 7);
    assert_eq!(effect_class(Some((game, game)), game, &noisy, 0), "noop");
    let mut exact_noisy = after.clone();
    exact_noisy.log.push(0, Action::EndTurn);
    exact_noisy
        .players[0]
        .counters
        .insert("campaign:planner_note".to_string(), 3);
    assert_eq!(
        effect_class(Some((game, &after)), game, &exact_noisy, 0),
        "exact"
    );

    check_strategic_effects(game, city);
}

fn check_strategic_effects(game: &civvis::game::Game, city: u32) {
    use civvis::game::TradeRoute;
    use civvis_ttm::lab::attribution::effect_class;

    // Both governors have already spent their titles. Reassignment displaces
    // Magnus without changing any budget, tile, unit or queue.
    let mut before = game.clone();
    before.players[0]
        .counters
        .insert("district_governor_titles".into(), 2);
    for governor in ["pingala", "magnus"] {
        before
            .apply(
                0,
                &Action::AppointGovernor {
                    governor: Name::new(governor),
                    city,
                },
            )
            .unwrap();
    }
    let mut moved = before.clone();
    moved
        .apply(
            0,
            &Action::ReassignGovernor {
                governor: Name::new("pingala"),
                city,
            },
        )
        .unwrap();
    assert_eq!(
        before.governor_titles_available(0),
        moved.governor_titles_available(0)
    );
    assert_eq!(moved.players[0].governor_roster["pingala"].city, Some(city));
    assert_eq!(moved.players[0].governor_roster["magnus"].city, None);
    assert_eq!(
        effect_class(Some((&before, &moved)), &before, &moved, 0),
        "exact"
    );
    assert_eq!(
        effect_class(Some((&before, &moved)), &before, &before, 0),
        "partial"
    );

    // Isolate one operand at a time. These are comparison fixtures, not a
    // claim that either invented destination is reachable on this opening.
    let mut routed = before.clone();
    routed.routes.push(TradeRoute {
        origin: city,
        dest: city + 1,
        owner: 0,
        ends: 31,
    });
    let mut other = routed.clone();
    other.routes.last_mut().unwrap().dest += 1;
    assert_eq!(
        effect_class(Some((&before, &routed)), &before, &other, 0),
        "partial"
    );

    let differs = |edit: fn(&mut civvis::game::City)| {
        let mut omission = before.clone();
        edit(omission.cities.get_mut(&city).unwrap());
        assert_eq!(
            effect_class(Some((&before, &omission)), &before, &before, 0),
            "partial"
        );
    };
    differs(|c| c.buildings.push(Name::new("granary")));
    differs(|c| c.food += 1.);
    differs(|c| {
        c.production_progress.insert("unit:warrior".into(), 3.);
    });
    differs(|c| {
        c.strategic_resource_commitments
            .insert("unit:swordsman".into(), 20.);
    });
}

#[derive(Default)]
struct Witnesses(Vec<Value>);
impl TraceSink for Witnesses {
    fn event(&mut self, event: &Event) -> Result<()> {
        assert_eq!(event.sequence, self.0.len() as u64);
        assert_eq!(event.arm, "M");
        assert_eq!(event.key, key());
        if event.status == "request" {
            let field = |name: &str| event.resources.iter().find(|c| c.field == name).unwrap();
            let request = &field("request").after;
            if request["kind"] == "move_to" {
                // The same one-hex outcome reached through different typed
                // orders is a log split, with identical remaining budgets.
                let reachable = field("reachable");
                assert_eq!(reachable.before, reachable.after);
                let survival = &field("survival").after;
                assert_eq!(survival["consequential"], false);
                assert_eq!(survival["options"], false);
                assert_eq!(field("projected_vs_actual").after, field("state").after);
            } else if request["primary"] == "advanced" {
                // This EndTurn arrived after auto-single. Freeze the actor
                // state at the cutoff, excluding the following BasicAI batch.
                let auto = self
                    .0
                    .iter()
                    .find(|v| v["status"] == "auto_single")
                    .unwrap();
                assert_eq!(auto["turn"], event.turn);
                assert_eq!(auto["before"], json!(event.before));
                assert_eq!(auto["before"], json!(event.after));
                assert_eq!(request["prior_auto"]["source"], "auto_single");
                assert_eq!(request["kind"], "end_turn");
                assert_eq!(
                    field("survival").after["automatic_end"],
                    request["prior_auto"]["step"]
                );
                assert_eq!(
                    field("projected_vs_actual").after["game"],
                    auto["after"]["game"]
                );
            }
        }
        self.0.push(json!(event));
        Ok(())
    }
    fn sample(&mut self, _: &DecisionSample) -> Result<()> {
        panic!("lab evidence leaked")
    }
}

#[test]
fn bad_inputs_fail_closed_before_any_start() {
    let design = civvis_ttm::lab::attribution::design(Study::C, 250);
    assert_eq!(design.settings["attribution_diagnostics"], 2);
    assert_eq!(design.settings["starts"], json!(["N", "M", "M-toggle"]));
    assert_eq!(design.config.k_max, 512);
    assert_eq!(design.config.order_cap, 64);
    eprintln!(
        "av2_causes design {}",
        serde_json::to_string(&design).unwrap()
    );
    let mut case = key();
    case.opp = civvis_env::config::SeatKind::Random;
    assert!(evaluate(&case, &mut std::io::sink()).is_err());
    let mut build = civvis_ttm::lab::protocol::BuildStamp::current().unwrap();
    build.clean = true;
    let (mut split, _) = civvis_ttm::lab::runner::fixture(build.clone()).unwrap();
    split.roles.dev = (10000..10050).collect();
    let mut input = civvis_ttm::lab::runner::Inputs {
        root: Default::default(),
        command: "causes".into(),
        workers: 1,
        split,
        protocol: civvis_ttm::lab::runner::Protocol::new(build),
    };
    assert!(handler("causes").unwrap().require().unwrap()(&input).is_err());
    input.command = "reference".into();
    let plans = handler("reference").unwrap().require().unwrap()(&input).unwrap();
    assert_eq!(plans.len(), 9);
    for plan in plans {
        let current = plan.design;
        let mut prior = current.clone();
        assert_eq!(reference_version(current.clone(), &prior).unwrap(), 2);
        assert_eq!(
            prior.settings.remove("reference_diagnostics"),
            Some(json!(2))
        );
        assert_eq!(reference_version(current.clone(), &prior).unwrap(), 1);
        prior
            .settings
            .insert("reference_diagnostics".into(), json!(3));
        assert!(reference_version(current.clone(), &prior).is_err());
        prior.settings.remove("reference_diagnostics");
        prior.config.width += 1;
        assert!(reference_version(current, &prior).is_err());
    }
}

#[test]
fn legacy_fog_t3_preserves_coverage_counts_tails_and_aligns_a_single_branch() {
    let mut sink = Witnesses::default();
    let outcome = evaluate(&key(), &mut sink).unwrap();
    let c = &outcome.ttm_detail.counters;
    assert_eq!(outcome.ttm.score, [10, 7]);
    assert_eq!(outcome.ttm.verdict, 2);
    assert_eq!(outcome.coverage.decisions, 10);
    assert_eq!(outcome.coverage.requested["end_turn"], 3);
    assert_eq!(outcome.coverage.covered["end_turn"], 2);
    assert_eq!(c["primary.advanced"], 1);
    assert_eq!(
        c["requested"],
        outcome.coverage.requested.values().sum::<u64>()
    );
    assert_eq!(
        c["requested"],
        c.iter()
            .filter(|(k, _)| k.starts_with("primary."))
            .map(|(_, v)| v)
            .sum::<u64>()
    );
    assert_eq!(outcome.ttm_detail.replans, 0);
    assert_eq!(sink.0.last().unwrap()["status"], "terminal");
    assert_eq!(
        sink.0
            .iter()
            .filter(|e| e["status"] == "counterfactual")
            .count(),
        1
    );
    let branch = sink
        .0
        .iter()
        .find(|e| e["status"] == "counterfactual")
        .unwrap();
    let field = |name: &str| {
        branch["resources"]
            .as_array()
            .unwrap()
            .iter()
            .find(|change| change["field"] == name)
            .unwrap()
    };
    let start = field("switch")["before"]["log_len"].as_u64().unwrap();
    assert_eq!(
        field("intervention_result")["after"]["action"],
        branch["action"]
    );
    // Seat 1 auto-ends before BasicAI gets its first order on turn 2.
    // A later learner Advance is still on turn 2 but has the wrong board.
    let wrap = sink
        .0
        .iter()
        .find(|e| {
            e["turn"] == branch["turn"]
                && e["seat"] == 1
                && e["status"] == "auto_single"
                && e["action"] == json!({"type": "end_turn"})
        })
        .expect("first turn must end through automatic EndTurn");
    let wrapped = &wrap["resources"]
        .as_array()
        .unwrap()
        .iter()
        .find(|change| change["field"] == "state")
        .unwrap()["after"];
    assert_eq!(wrapped["log_len"], 12);
    assert_eq!(field("next_turn")["before"]["state"], *wrapped);
    // The toggle substitutes MoveTo for Move. Only the action log changes.
    let mut alternate = wrapped.clone();
    alternate["log"] = json!("fnv1a64:a09e424e1f170014");
    assert_ne!(wrapped["log"], alternate["log"]);
    assert_eq!(field("next_turn")["after"]["state"], alternate);
    for side in ["before", "after"] {
        let result = &field("intervention_result")[side];
        let order = &field("next_order")[side];
        assert_eq!(result["decision"], branch["decision"]);
        if result["status"] == "applied" {
            assert_eq!(order["action"], result["action"]);
            assert_eq!(order["state"], result["state"]);
        } else {
            assert!(result["status"] == "skipped" || result["status"] == "refused");
            assert_eq!(result["state"], field("switch")["before"]);
        }
        if order.is_null() {
            assert_eq!(field("state")[side]["log_len"], start);
        } else {
            assert_eq!(order["log_index"], start);
            assert!(!order["action"].is_null());
            if order["source"] == "ai_log" {
                assert!(order["state"].is_null());
            } else {
                assert_eq!(order["state"]["log_len"], start + 1);
            }
        }
        let turn = &field("next_turn")[side];
        assert_eq!(turn["turn"], branch["turn"].as_u64().unwrap() + 1);
        assert_eq!(turn["seat"], 0);
        assert_eq!(turn["source"], "auto_single");
        assert_eq!(turn["terminal"], false);
    }
    for e in &sink.0 {
        eprintln!("av2_causes witness {e}");
    }
    eprintln!(
        "av2_causes outcome {}",
        json!({"key":key(),"outcome":outcome})
    );
}
