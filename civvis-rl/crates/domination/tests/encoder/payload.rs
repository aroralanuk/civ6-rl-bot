use std::collections::BTreeSet;

use civvis::game::{Action, Item};
use civvis::name::Name;
use civvis_domination::encoder::production_label;
use civvis_env::config::EnvConfig;

use super::{add_unit, encode, profile, rome, unit_id};

#[test]
fn payload_ids_match_the_published_vocabulary() {
    let mut game = rome();
    let encoder = profile().encoder;
    let vocab = encoder.cand_vocab();
    let spec = encoder.spec(&EnvConfig::micro_duel());
    assert_eq!(spec.cand_vocab_size, vocab.len());
    assert_eq!(vocab.iter().collect::<BTreeSet<_>>().len(), vocab.len());
    let units = vocab.iter().filter_map(|s| s.strip_prefix("unit:"));
    assert!(units.eq(game.rules.units.keys().map(|name| name.as_str())));

    let (&city, capital) = game.cities.iter().next().unwrap();
    let pos = capital.pos;
    let warrior = unit_id(&game, 0, "warrior");
    let builder = add_unit(&mut game, 0, "builder", pos);
    let unit = Name::new("slinger");
    let produce = |item| Action::Produce { city, item };
    let project = Name::new("campus_research_grants");
    #[rustfmt::skip]
    let cases = [
        (produce(Item::Unit { unit }), "unit:slinger"),
        (produce(Item::Formation { unit, formation: 1 }), "formation:slinger:1"),
        (produce(Item::Formation { unit, formation: 2 }), "formation:slinger:2"),
        (produce(Item::Building { building: Name::new("granary") }), "building:granary"),
        (produce(Item::District { district: Name::new("campus"), pos }), "district:campus"),
        (produce(Item::Wonder { wonder: Name::new("alhambra"), pos }), "wonder:alhambra"),
        (produce(Item::Repair { repair: Name::new("district"), pos }), "repair:district"),
        (produce(Item::Repair { repair: Name::new("granary"), pos }), "repair:granary"),
        (produce(Item::Project { project }), "project:campus_research_grants"),
        (produce(Item::Product { product: Name::new("amber") }), "product:amber"),
        (Action::Research { tech: Name::new("mining") }, "research:mining"),
        (Action::Civic { civic: Name::new("code_of_laws") }, "civic:code_of_laws"),
        (Action::Promote { unit: warrior, promotion: Name::new("battlecry") }, "promote:battlecry"),
        (Action::DeclareWar { player: 1 }, "declare_war:0"),
    ];
    let (actions, names): (Vec<_>, Vec<_>) = cases.into_iter().unzip();
    let row = encode(&game, &actions);
    for (i, name) in names.iter().enumerate() {
        assert!(row.ids[i] > 0, "{name}");
        assert_eq!(vocab[(row.ids[i] - 1) as usize], *name);
        if let Action::Produce { item, .. } = &actions[i] {
            assert_eq!(production_label(item), *name);
        }
        assert!(
            row.features(i)[136..].iter().all(|x| x.is_finite()),
            "{name}"
        );
    }

    let improvements = [
        "farm",
        "chop_rainforest",
        "chop_woods",
        "clear_marsh",
        "harvest_resource",
        "plant_woods",
    ];
    let actions = improvements.map(|name| Action::Improve {
        unit: builder,
        improvement: Name::new(name),
    });
    let row = encode(&game, &actions);
    for (i, name) in improvements.iter().enumerate() {
        assert_eq!(vocab[(row.ids[i] - 1) as usize], format!("improve:{name}"));
    }
}

#[test]
fn payload_summaries_use_city_and_game_speed_costs() {
    let game = rome();
    let city = *game.cities.keys().next().unwrap();
    let unit = |name| Action::Produce {
        city,
        item: Item::Unit {
            unit: Name::new(name),
        },
    };
    let actions = [
        Action::EndTurn,
        unit("slinger"),
        unit("builder"),
        Action::Produce {
            city,
            item: Item::Building {
                building: Name::new("granary"),
            },
        },
        Action::Research {
            tech: Name::new("mining"),
        },
        Action::Civic {
            civic: Name::new("code_of_laws"),
        },
    ];
    let row = encode(&game, &actions);
    assert_eq!(row.ids[0], 0);
    assert_eq!(&row.features(0)[136..], &[0.0; 8]);
    let view = game.player_decision_view(0);
    let rate = view.city_yields(city).production;
    for (i, action) in actions.iter().enumerate() {
        if let Action::Produce { item, .. } = action {
            let cost = view.item_cost_for_city(0, city, item);
            let per_turn = rate * view.item_prod_mult(0, city, Some(item));
            let turns = (cost / per_turn).ceil();
            assert_eq!(row.features(i)[136], cost as f32 / 500.0);
            assert_eq!(row.features(i)[137], turns as f32 / 50.0);
        }
    }
    assert_eq!(&row.features(1)[138..], &[0.05, 0.15, 1., 0., 0., 0.]);
    assert_eq!(&row.features(2)[138..], &[0., 0., 0., 1., 0., 0.]);
    assert_eq!(&row.features(3)[138..], &[0., 0., 0., 0., 1., 0.]);
    assert_eq!(row.features(4)[143], view.tech_cost("mining") as f32 / 500.);
    assert_eq!(
        row.features(5)[143],
        view.civic_cost("code_of_laws") as f32 / 500.
    );
}

#[test]
fn production_turns_distinguish_paused_work_active_work_and_overflow() {
    let mut game = rome();
    let capital = game.cities.values_mut().next().unwrap();
    let city = capital.id;
    let (q, r) = capital.pos;
    capital.queue = vec![Item::Unit {
        unit: Name::new("builder"),
    }];
    capital.production = 500.;
    capital
        .production_progress
        .insert(format!("district:campus:{q},{r}"), 500.);
    let actions = [q, q + 1].map(|x| Action::Produce {
        city,
        item: Item::District {
            district: Name::new("campus"),
            pos: (x, r),
        },
    });
    let row = encode(&game, &actions);
    assert_eq!(row.ids[0], row.ids[1]);
    assert_eq!(row.features(0)[137], 0.);
    assert!(row.features(1)[137] > 0.);
    assert_eq!(row.features(0)[142], 1.);
    // Only an idle city's unassigned production may pay for the other site.
    game.cities.get_mut(&city).unwrap().queue.clear();
    assert_eq!(encode(&game, &actions).features(1)[137], 0.);
}

#[test]
fn declaration_slots_skip_self_and_free_cities_and_include_larger_rosters() {
    let mut game = rome();
    game.current = 1;
    // Additional players after Free Cities stress the mapping from player ID to slot.
    for id in 3..=10 {
        let mut rival = game.players[0].clone();
        rival.id = id;
        rival.is_minor = id == 3;
        game.players.push(rival);
    }
    let actions = [0, 4, 5, 6, 7, 8, 9, 10, 3].map(|player| Action::DeclareWar { player });
    let encoder = profile().encoder;
    let row = encode(&game, &actions);
    for i in 0..actions.len() {
        assert!(row.ids[i] > 0);
        assert_eq!(
            encoder.cand_vocab()[(row.ids[i] - 1) as usize],
            format!("declare_war:{i}")
        );
    }
}
