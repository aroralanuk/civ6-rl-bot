//! Disposable forks of the existing production fixture. Quotes alone cannot
//! establish that a purchase will execute, or which budget gates it.
use civvis::game::{Action, Game, Item};
use civvis::name::Name;
use civvis_ttm::lab::attribution::{links, Lineage};
use std::collections::BTreeMap;

pub fn check(game: &Game, city: u32, unit: u32) {
    check_placement(game, city, unit);
    // Rome replaces Swordsmen with Legions. Babylon has a standard Swordsman
    // and a 35-production predecessor for an exact 60 Gold online upgrade.
    let mut base = game.clone();
    let player = &mut base.players[0];
    player.civ = "Babylon".into();
    player.techs.insert(Name::new("iron_working"));
    player.strategic_resources.insert(Name::new("iron"), 20.);
    check_upgrade(&base, unit);
    check_commitment(&base, city, unit);
}

fn check_commitment(game: &Game, city: u32, unit: u32) {
    let mut start = game.clone();
    start.apply(0, &Action::DisbandUnit { unit }).unwrap();
    start.players[0].gold = 1000.;
    let iron = Name::new("iron");
    let swordsman = Name::new("swordsman");
    let train = Action::Produce {
        city,
        item: Item::Unit { unit: swordsman },
    };
    let pause = Action::Produce {
        city,
        item: Item::Unit {
            unit: Name::new("builder"),
        },
    };
    let buy = Action::Buy {
        city,
        unit: swordsman,
        formation: 0,
        currency: "gold".into(),
    };
    let (mut projected, mut actual) = (start.clone(), start.clone());
    let (mut plan, mut real) = (Lineage::default(), Lineage::default());
    projected.players[0].strategic_resources.insert(iron, 40.);
    plan.observe(&start, &projected, 0, 1);
    for (board, history) in [(&mut projected, &mut plan), (&mut actual, &mut real)] {
        for (step, order) in [(2, &train), (3, &pause)] {
            let prior = board.clone();
            board.apply(0, order).unwrap();
            history.observe(&prior, board, 0, step);
        }
        // Resuming uses the saved commitment. A separate purchase must pay again.
        let mut resumed = board.clone();
        resumed.apply(0, &train).unwrap();
        assert_eq!(
            resumed.strategic_stockpile(0, iron),
            board.strategic_stockpile(0, iron)
        );
    }
    assert!(links(&train, &projected, &actual, &plan, &real, 0).is_empty());
    assert_eq!(actual.strategic_stockpile(0, iron), 0.);
    let quote = projected.purchase_quote(0, &buy).unwrap();
    assert_eq!(actual.purchase_quote(0, &buy), Some(quote));
    let mut paid = projected.clone();
    paid.apply(0, &buy).unwrap();
    assert_eq!(paid.strategic_stockpile(0, iron), 0.);
    assert_eq!(
        actual.clone().apply(0, &buy).unwrap_err(),
        "insufficient strategic resources"
    );
    // The shared debit at step 2 did not create the gap.
    assert_eq!(
        links(&buy, &projected, &actual, &plan, &real, 0),
        BTreeMap::from([("strategic", Some(1))])
    );
    // At equal zero stock only the committed city can resume. Neither
    // can buy, so the commitment is irrelevant to that order.
    let mut fresh = actual.clone();
    fresh
        .cities
        .get_mut(&city)
        .unwrap()
        .strategic_resource_commitments
        .clear();
    let mut forgotten = real.clone();
    forgotten.observe(&actual, &fresh, 0, 4);
    assert!(fresh.clone().apply(0, &train).is_err());
    assert_eq!(
        links(&train, &actual, &fresh, &real, &forgotten, 0),
        BTreeMap::from([("strategic", Some(4))])
    );
    assert!(links(&buy, &actual, &fresh, &real, &forgotten, 0).is_empty());

    let prior = actual.clone();
    actual.players[0].strategic_resources.insert(iron, 1.);
    real.observe(&prior, &actual, 0, 4);
    assert_eq!(
        links(&buy, &projected, &actual, &plan, &real, 0),
        BTreeMap::from([("strategic", None)])
    );
}

fn check_upgrade(game: &Game, unit: u32) {
    let mut start = game.clone();
    start.units.get_mut(&unit).unwrap().kind = Name::new("sabum_kibittum");
    start.players[0].gold = 60.;
    let (mut projected, mut actual) = (start.clone(), start.clone());
    let (mut plan, mut real) = (Lineage::default(), Lineage::default());
    projected.players[0]
        .policies
        .insert(Name::new("professional_army"));
    plan.observe(&start, &projected, 0, 1);
    actual.players[0].gold = 45.;
    real.observe(&start, &actual, 0, 2);
    let upgrade = Action::UpgradeUnit { unit };
    for (board, price) in [(&projected, 30.), (&start, 60.)] {
        let mut paid = board.clone();
        paid.apply(0, &upgrade).unwrap();
        assert_eq!(paid.units[&unit].kind, "swordsman");
        assert_eq!(board.players[0].gold - paid.players[0].gold, price);
    }
    assert!(actual.clone().apply(0, &upgrade).is_err());
    // 45 suffices on the discount side. Restoring 60 on the full-price
    // side is independently sufficient, as is restoring the card there.
    let expected = BTreeMap::from([("cards", Some(1)), ("gold", Some(2))]);
    assert_eq!(
        links(&upgrade, &projected, &actual, &plan, &real, 0),
        expected
    );
    assert_eq!(
        links(&upgrade, &actual, &projected, &real, &plan, 0),
        expected
    );
    assert_eq!(
        links(&upgrade, &projected, &start, &plan, &Lineage::default(), 0),
        BTreeMap::from([("cards", Some(1))])
    );

    // Retinues now covers a material shortfall only on the projected
    // side. The two discounts have distinct producers.
    let prior = projected.clone();
    projected.players[0].policies.insert(Name::new("retinues"));
    plan.observe(&prior, &projected, 0, 3);
    let mut short = start.clone();
    short.players[0]
        .strategic_resources
        .insert(Name::new("iron"), 15.);
    let mut short_history = Lineage::default();
    short_history.observe(&start, &short, 0, 4);
    assert!(short.clone().apply(0, &upgrade).is_err());
    assert_eq!(
        links(&upgrade, &projected, &short, &plan, &short_history, 0),
        BTreeMap::from([("cards", None), ("strategic", Some(4))])
    );
}

fn check_placement(game: &Game, city: u32, unit: u32) {
    let item = game.cities[&city].queue[0].clone();
    let Item::District { district, pos } = item else {
        unreachable!()
    };
    let produce = Action::Produce { city, item };
    let buy = Action::BuyDistrict {
        city,
        district,
        pos,
        currency: "gold".into(),
    };
    let empty = Lineage::default();
    let mut rich = game.clone();
    rich.players[0].gold = 100000.;
    let mut plan = Lineage::default();
    plan.observe(game, &rich, 0, 1);
    // A district has a quoted price even without a purchasing governor.
    assert!(rich.purchase_quote(0, &buy).is_some());
    assert!(rich.clone().apply(0, &buy).is_err());
    assert!(links(&buy, &rich, game, &plan, &empty, 0).is_empty());

    let mut changed = game.clone();
    let mut history = Lineage::default();
    changed.map.tiles.get_mut(&pos).unwrap().pillaged = true;
    history.observe(game, &changed, 0, 2);
    changed.clone().apply(0, &produce).unwrap();
    assert!(links(&produce, game, &changed, &empty, &history, 0).is_empty());
    let prior = changed.clone();
    changed.map.tiles.get_mut(&pos).unwrap().flooded = true;
    history.observe(&prior, &changed, 0, 3);
    assert!(changed.clone().apply(0, &produce).is_err());
    assert_eq!(
        links(&produce, game, &changed, &empty, &history, 0),
        BTreeMap::from([("site", Some(3))])
    );

    // Only the first replacement releases the requested queue front.
    let mut requeued = game.clone();
    let mut history = Lineage::default();
    for (step, kind) in [(4, "builder"), (5, "scout")] {
        let prior = requeued.clone();
        requeued
            .apply(
                0,
                &Action::Produce {
                    city,
                    item: Item::Unit {
                        unit: Name::new(kind),
                    },
                },
            )
            .unwrap();
        history.observe(&prior, &requeued, 0, step);
        if step == 5 {
            assert!(links(&produce, &prior, &requeued, &empty, &history, 0).is_empty());
        }
    }
    assert_eq!(
        links(&produce, game, &requeued, &empty, &history, 0),
        BTreeMap::from([("queue", Some(4))])
    );
    // The opening Warrior cannot contribute to either front.
    let contribution = Action::ContributeDistrict { city, unit };
    assert!(links(&contribution, game, &requeued, &empty, &history, 0).is_empty());

    // The submitted plot cost is stale. Only the real connected-plot price
    // gates funding, and buying the plot removes it from subsequent offers.
    let ring = rich.wring(rich.cities[&city].pos, 2);
    rich.players[0].explored.extend(ring);
    let (pos, cost) = rich
        .map
        .tiles
        .values()
        .find_map(|tile| {
            rich.plot_purchase_cost(0, city, tile.pos)
                .map(|cost| (tile.pos, cost))
        })
        .unwrap();
    let plot = Action::BuyPlot {
        city,
        pos,
        cost: 0.,
    };
    let mut poor = rich.clone();
    poor.players[0].gold = cost - 1.;
    let mut spent = Lineage::default();
    spent.observe(&rich, &poor, 0, 6);
    assert!(poor.clone().apply(0, &plot).is_err());
    assert_eq!(
        links(&plot, &rich, &poor, &empty, &spent, 0),
        BTreeMap::from([("gold", Some(6))])
    );
    let mut owned = rich.clone();
    owned.apply(0, &plot).unwrap();
    let mut annexed = Lineage::default();
    annexed.observe(&rich, &owned, 0, 7);
    assert_eq!(
        links(&plot, &rich, &owned, &empty, &annexed, 0),
        BTreeMap::from([("site", Some(7))])
    );
}
