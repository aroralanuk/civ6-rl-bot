//! Audit only the snapshots bracketing the indexed order, before any advance.
use civvis::game::{Action, City, Game, Unit};
use civvis::Pos;
use civvis_env::trace::{Attempt, Source};
use serde_json::{json, Value};

fn check_spawn(game: &Game, city: &City, unit: &Unit) {
    let spec = &game.rules.units[unit.kind];
    // Training bonuses are recorded separately in bonus_moves.
    assert_eq!(
        unit.moves_left,
        spec.moves + game.civ_effect(city.owner, "unit_movement")
    );
    let active_site = |family: &str| {
        city.districts.iter().find_map(|(&kind, &pos)| {
            ((kind == family || game.rules.districts[kind].replaces.as_deref() == Some(family))
                && !game.map.tiles[&pos].pillaged)
                .then_some(pos)
        })
    };
    if spec.domain.as_deref() == Some("air") {
        // Air capacity is private to CIVVIS. Check the possible base locations.
        assert!(
            unit.pos == city.pos
                || game.nbrs(city.pos).contains(&unit.pos)
                || active_site("aerodrome") == Some(unit.pos)
        );
        return;
    }

    let open = |&pos: &Pos| {
        let Some(tile) = game.map.get(pos) else {
            return false;
        };
        game.rules.is_passable(tile)
            && game.rules.is_water(tile) == (spec.domain.as_deref() == Some("sea"))
            && game
                .city_at(pos)
                .is_none_or(|id| game.cities[&id].owner == city.owner)
            && game.unit_ids_at(pos).iter().all(|id| {
                let other = &game.units[id];
                other.owner == city.owner && game.rules.units[other.kind].class != spec.class
            })
    };
    // Religious purchases prefer an active Holy Site, including replacements.
    let site = (spec.class == "religious")
        .then(|| active_site("holy_site"))
        .flatten();
    let first = site
        .into_iter()
        .chain([city.pos])
        .chain(game.nbrs(city.pos))
        .find(open);
    assert_eq!(first, Some(unit.pos));
}

pub(super) fn payment(a: &Attempt) -> Value {
    let (before, after, seat) = (a.before.as_ref(), a.after.as_ref(), a.seat);
    let (city, currency, price) = match &a.action {
        Action::Buy { city, currency, .. }
        | Action::BuyBuilding { city, currency, .. }
        | Action::BuyDistrict { city, currency, .. } => (
            *city,
            currency.as_str(),
            before.purchase_quote(seat, &a.action),
        ),
        // purchase_quote echoes the submitted cost even when stale.
        Action::BuyPlot { city, pos, .. } => {
            (*city, "gold", before.plot_purchase_cost(seat, *city, *pos))
        }
        _ => return Value::Null,
    };
    assert!(matches!(a.source, Source::Learner { index, menu_len } if index < menu_len));
    let applied = a.error.is_none();
    let (old, new) = (&before.cities[&city], &after.cities[&city]);
    assert_eq!((old.owner, new.owner), (seat, seat));
    let balances = |game: &Game| {
        let p = &game.players[seat];
        match currency {
            "gold" => (p.gold, p.faith),
            "faith" => (p.faith, p.gold),
            _ => panic!("unknown purchase currency"),
        }
    };
    let (cash, other) = balances(before);
    let (remaining, untouched) = balances(after);
    assert_eq!(other, untouched);
    if applied {
        let cost = price.expect("unpriced successful purchase");
        assert!(cost.is_finite() && cost >= 0. && cash + f64::EPSILON >= cost);
        assert_eq!(remaining, cash - cost);
    } else {
        assert_eq!(remaining, cash);
        assert!(before.units.iter().eq(after.units.iter()));
        assert_eq!(old.buildings, new.buildings);
        assert!(old.districts.iter().eq(new.districts.iter()));
        assert_eq!(old.owned_tiles, new.owned_tiles);
    }

    let mut population = old.pop;
    let mut birth = None;
    let mut plot = Value::Null;
    match &a.action {
        Action::Buy {
            unit, formation, ..
        } if applied => {
            let mut fresh = after
                .units
                .iter()
                .filter(|(id, _)| !before.units.contains_key(id));
            let (&id, u) = fresh.next().expect("purchase without a birth");
            assert!(fresh.next().is_none());
            assert_eq!(after.units.len(), before.units.len() + 1);
            assert_eq!(
                (u.id, u.owner, u.kind, u.formation),
                (id, seat, *unit, *formation)
            );
            assert!(after.unit_ids_at(u.pos).contains(&id));
            check_spawn(before, old, u);
            birth = Some(id);
            if u.kind == "settler" {
                assert!(old.pop >= 2);
                population -= i32::from(before.settler_consumes_population(seat, city));
            }
        }
        Action::BuyBuilding { building, .. } if applied => {
            assert!(!old.buildings.contains(building) && new.buildings.contains(building));
        }
        Action::BuyDistrict { district, pos, .. } if applied => {
            assert!(!old.districts.positions(district).contains(pos));
            assert!(new.districts.positions(district).contains(pos));
            assert_eq!(after.map.tiles[pos].district, Some(*district));
        }
        Action::BuyPlot { pos, .. } => {
            let owner = [
                before.map.tiles[pos].owner_city,
                after.map.tiles[pos].owner_city,
            ];
            let owned = [old.owned_tiles.contains(pos), new.owned_tiles.contains(pos)];
            if applied {
                assert_eq!(owner, [None, Some(city)]);
                assert_eq!(owned, [false, true]);
            } else {
                assert_eq!(owner[0], owner[1]);
            }
            plot = json!({"owner_city":owner, "owned_tiles":owned});
        }
        _ => {}
    }
    assert_eq!(new.pop, population);
    json!({"city":city, "price":price, "currency":currency, "debit":cash - remaining,
        "population":[old.pop,new.pop], "birth":birth, "plot":plot})
}
