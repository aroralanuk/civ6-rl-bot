//! A real melee survivor and matched changes to its observed support.
use super::{home, teacher, Edit, Frame, Script, View, ECONOMY};
use civvis::game::{damage, edge_bin, Action, Game};

pub(super) fn stage(initial: &Game, unit: u32, target: u32) -> Game {
    // The pin resets each view to the turn's public stream. Its fourth
    // draw here is lower than the first. Vary only the fixture clone's
    // stream and choose a common starting HP between the two blows.
    let mut live = initial.clone();
    let public = View::observe(&live, 0);
    live.rng = public.game().rng.clone();
    for _ in 0..3 {
        live.rng.next_u64();
    }
    (1..=100)
        .find(|&hp| {
            live.units.get_mut(&target).unwrap().hp = hp;
            let (a, d) = live.melee_exchange_strengths(unit, target).unwrap();
            damage(a, d, &mut live.rng.clone()) < hp
                && damage(a, d, &mut public.game().rng.clone()) >= hp
        })
        .expect("a projected kill and a live wound");
    live
}

pub(super) fn verify(
    initial: &Game,
    target: u32,
    attack: &Action,
    backup: &Action,
    ordinary: &Action,
    volley: impl Fn() -> Frame,
) {
    let Action::Attack { unit, target: pos } = *attack else {
        unreachable!()
    };
    let live = stage(initial, unit, target);
    let hp = live.units[&target].hp;
    let mut predicted = View::observe(&live, 0).game().clone();
    assert!(predicted.legal_actions(0).contains(attack));
    predicted.apply(0, attack).unwrap();
    assert!(!predicted.units.contains_key(&target));

    // Independently witness both HP losses and their credit to the acting
    // major. A real attack must change the ledger and accrue weariness.
    let mut struck = live.clone();
    assert!(struck.legal_actions(0).contains(attack));
    assert!(struck.combat_ledger(0).is_empty());
    assert_eq!(struck.players[0].war_weariness, 0.);
    struck.apply(0, attack).unwrap();
    let seen = View::observe(&struck, 0);
    let after = seen.game();
    let defender = &after.units[&target];
    assert_eq!((defender.owner, defender.pos), (1, pos));
    assert!((1..hp).contains(&defender.hp));
    assert!(after.player_can_see(0, pos));
    let dealt = hp - defender.hp;
    let taken = live.units[&unit].hp - after.units[&unit].hp;
    assert!(taken > 0);
    assert_eq!(after.units[&unit].attacks_left, 0);
    assert_eq!(
        after.units[&unit].damage_dealt,
        live.units[&unit].damage_dealt + dealt as u64
    );
    let ledger = after.combat_ledger(0);
    assert_eq!(ledger.units_killed, 0);
    let blow = ledger.edge.struck_base[0][edge_bin(0.)];
    assert_eq!(blow.blows, 1);
    assert_eq!(blow.damage_to_defender, dealt as u32);
    assert_eq!(blow.damage_to_attacker, taken as u32);
    assert!(after.players[0].war_weariness > live.players[0].war_weariness);
    assert_eq!(after.players[0].gold, live.players[0].gold);

    let drift: [(&str, Option<Edit>); 8] = [
        ("weariness", Some(|g| g.players[0].war_weariness += 1.)),
        (
            "unearned kill",
            Some(|g| g.players[0].combat_ledger.units_killed += 1),
        ),
        (
            "blow",
            Some(|g| {
                let edge = &mut g.players[0].combat_ledger.edge;
                edge.struck_base[0][edge_bin(0.)].damage_to_defender += 1;
            }),
        ),
        (
            "missing record",
            Some(|g| {
                g.players[0].combat_ledger = Default::default();
                g.players[0].war_weariness = 0.;
            }),
        ),
        (
            "damage credit",
            Some(|g| {
                let attacker = g
                    .units
                    .values_mut()
                    .find(|u| u.owner == 0 && u.damage_dealt > 0)
                    .unwrap();
                attacker.damage_dealt += 1;
            }),
        ),
        (
            "defending hill",
            Some(|g| {
                let position = g.units[&super::warrior(g, 1)].pos;
                let tile = g.map.tiles.get_mut(&position).unwrap();
                tile.hills = !tile.hills;
            }),
        ),
        ("district", Some(|g| home(g).encampment_wall_hp -= 1)),
        ("reserve", Some(|g| g.units.get_mut(&995).unwrap().hp -= 1)),
    ];
    for (name, edit) in ECONOMY.into_iter().chain(drift) {
        let mut s = Script::new(
            live.clone(),
            vec![
                vec![attack.clone(), Action::EndTurn],
                vec![backup.clone(), Action::EndTurn],
                vec![ordinary.clone(), Action::EndTurn],
            ],
        );
        // Script applies the selected orders through Game::apply. Even in
        // the negative cases the backup must remain legal and offered.
        s.edit_first_success = edit;
        s.extend = |game, menu| {
            if let Some(a @ Action::Attack { .. }) = menu.first() {
                assert!(game.legal_actions(0).contains(a));
                assert!(View::observe(game, 0).game().legal_actions(0).contains(a));
            }
        };
        let report = teacher(0).observed_turn(&mut s, |_, _| volley()).unwrap();
        assert_eq!(
            report.ledger[0].status, "roster_changed",
            "{name}: {report:?}"
        );
        assert_eq!((report.plans, report.commits, report.rollbacks), (1, 0, 1));
        let mut expected = vec![attack.clone()];
        if edit.is_none() {
            expected.push(backup.clone());
        }
        expected.push(Action::EndTurn);
        assert_eq!(s.taken, expected, "{name}: {report:?}");
        assert_eq!(s.game.units.contains_key(&target), edit.is_some(), "{name}");
        assert_eq!(report.cancelled, 1 + u64::from(edit.is_some()), "{name}");
    }
}
