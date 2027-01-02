//! Preserve the action that changed a land-combat purchase slot even
//! when later successful orders also modify the center or active queue.
use civvis::game::{Action, Game, Item};
use civvis::name::Name;
use civvis_ttm::lab::attribution::{links, Lineage};
use std::collections::BTreeMap;

fn apply(board: &mut Game, history: &mut Lineage, step: u64, order: &Action) {
    let before = board.clone();
    board.apply(0, order).unwrap();
    history.observe(&before, board, 0, step);
}

pub fn check(game: &Game, city: u32, unit: u32) {
    let mut start = game.clone();
    start.players[0].gold += 5000.;
    start.players[0].techs.insert(Name::new("pottery"));
    start.cities.get_mut(&city).unwrap().queue.clear();
    let center = start.cities[&city].pos;
    assert_eq!(start.units[&unit].pos, center);
    let to = start
        .reachable(unit)
        .into_iter()
        .find(|&p| {
            start.wdist(center, p) == 1
                && start.unit_ids_at(p).is_empty()
                && start.map.get(p).is_some_and(|t| t.improvement.is_none())
        })
        .unwrap();
    let buy = |kind: &str| Action::Buy {
        city,
        unit: Name::new(kind),
        formation: 0,
        currency: "gold".into(),
    };
    let purchase = buy("warrior");
    let mut open = start.clone();
    let mut cleared = Lineage::default();
    apply(&mut open, &mut cleared, 2, &Action::MoveTo { unit, to });
    assert_eq!(open.units[&unit].pos, to);
    // A Warrior at the center permits purchasing a civilian.
    let civilian = buy("builder");
    assert!(links(&civilian, &open, &start, &cleared, &Lineage::default(), 0).is_empty());
    let mut vacant = open.clone();
    let mut occupied = start;
    let mut retained = Lineage::default();
    for (board, history) in [(&mut vacant, &mut cleared), (&mut occupied, &mut retained)] {
        apply(board, history, 3, &buy("builder"));
        assert!(board
            .unit_ids_at(center)
            .iter()
            .any(|id| board.units[id].kind == "builder"));
    }
    vacant.clone().apply(0, &purchase).unwrap();
    assert!(occupied.clone().apply(0, &purchase).is_err());
    let physical = links(&purchase, &vacant, &occupied, &cleared, &retained, 0);

    // Replacing a Warrior order with a Builder releases the reservation.
    // The following Granary changes the queue but keeps that slot open.
    let mut queue = Lineage::default();
    let produce = |item| Action::Produce { city, item };
    let training = |kind: &str| {
        produce(Item::Unit {
            unit: Name::new(kind),
        })
    };
    // A Builder in the city does not occupy the combat slot.
    assert!(links(&purchase, &open, &vacant, &queue, &cleared, 0).is_empty());
    apply(&mut open, &mut queue, 4, &training("warrior"));
    let reserved = open.clone();
    let original = queue.clone();
    apply(&mut open, &mut queue, 5, &training("builder"));
    let training_builder = open.clone();
    let released = queue.clone();
    apply(
        &mut open,
        &mut queue,
        6,
        &produce(Item::Building {
            building: Name::new("granary"),
        }),
    );
    open.clone().apply(0, &purchase).unwrap();
    assert!(reserved.clone().apply(0, &purchase).is_err());
    assert!(links(&purchase, &open, &training_builder, &queue, &released, 0).is_empty());
    assert_eq!(queue.source(&format!("queue.{city}")), Some(6));
    let scheduled = links(&purchase, &open, &reserved, &queue, &original, 0);
    assert_eq!(
        (physical, scheduled),
        (
            BTreeMap::from([("center", Some(2))]),
            BTreeMap::from([("queue", Some(5))])
        )
    );
}
