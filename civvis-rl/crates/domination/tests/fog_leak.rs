//! A fog test is useful only if the mutations are real and the controls
//! would catch the corresponding leak. Never use a control to select pairs.
#![cfg(feature = "testing")]

use std::collections::BTreeSet;

use civvis::game::{Action, Game};
use civvis_domination::menu::menu_families;
use civvis_domination::testing::{fog_pairs, FogPair, Mutation, Sample};
use civvis_env::config::EnvConfig;
use civvis_env::plugin::{DecisionCtx, MenuOutcome, TurnState};
use civvis_env::raw::raw_profile;

fn same_bits(a: &[f32], b: &[f32]) -> bool {
    a.iter()
        .map(|x| x.to_bits())
        .eq(b.iter().map(|x| x.to_bits()))
}

fn invariant(a: &Sample, b: &Sample) -> bool {
    same_bits(&a.spatial, &b.spatial)
        && same_bits(&a.global, &b.global)
        && same_bits(&a.cand_feats, &b.cand_feats)
        && a.cand_id == b.cand_id
        && a.cand_tiles == b.cand_tiles
        && a.cand_kind == b.cand_kind
        && a.cand_mask == b.cand_mask
        && serde_json::to_vec(&a.candidates).unwrap() == serde_json::to_vec(&b.candidates).unwrap()
}

// This intentionally bypasses the player view, including tile memory.
// Encode the authoritative inputs directly, independently of Game's save
// format and of both observation encoders.
fn omniscient(g: &Game) -> Vec<u8> {
    let tiles: Vec<_> = g
        .map
        .tiles
        .values()
        .map(|t| {
            (
                t.pos,
                t.improvement,
                t.district,
                t.owner_city,
                t.improvement_owner,
            )
        })
        .collect();
    let units: Vec<_> = g.units.values().map(|u| (u.id, u.owner, u.pos)).collect();
    let cities: Vec<_> = g
        .cities
        .values()
        .map(|c| (c.id, c.owner, c.pos, c.hp, c.pop, &c.queue))
        .collect();
    let players: Vec<_> = g
        .players
        .iter()
        .map(|p| (p.id, p.gold, p.faith, &p.techs, &p.research))
        .collect();
    serde_json::to_vec(&(tiles, units, cities, players)).unwrap()
}

fn raw_menu(game: &Game, turn: &TurnState) -> Vec<Action> {
    let ctx = DecisionCtx {
        game,
        view: None,
        seat: 0,
        turn,
        cfg: &EnvConfig::micro_duel(),
    };
    let mut raw = vec![];
    assert_eq!(
        raw_profile().menu.candidates(&ctx, &mut raw),
        MenuOutcome::Ready
    );
    raw
}

fn found_city_control(pair: &FogPair) -> bool {
    let (a, b) = (&pair.before, &pair.after);
    let (g, h) = (&a.game, &b.game);
    let raw = raw_menu(g, &pair.turn);
    let changed_raw = raw_menu(h, &pair.turn);
    let legal = g.legal_actions_within(0, menu_families());
    let changed_legal = h.legal_actions_within(0, menu_families());
    a.candidates.iter().any(|action| {
        let Action::FoundCity { unit } = *action else {
            return false;
        };
        let from = g.units[&unit].pos;
        let relocated = h.cities.values().any(|c| {
            c.owner == 1
                && g.cities[&c.id].pos != c.pos
                && h.wdist(from, c.pos) == 3
                && c.owned_tiles == [c.pos]
                && h.city_at(c.pos) == Some(c.id)
                && h.map.tiles[&c.pos].owner_city == Some(c.id)
                && !g.players[0].explored.contains(&c.pos)
                && !g.player_visibility(0).contains(&c.pos)
        });
        relocated
            && g.can_found_city(unit)
            && !h.can_found_city(unit)
            && raw.contains(action)
            && !changed_raw.contains(action)
            && legal.contains(action)
            && !changed_legal.contains(action)
            && b.candidates.contains(action)
    })
}

fn public_rates(game: &Game) -> (f64, f64) {
    let mut rates = game.player_yield_extras(1);
    for id in game.player_city_ids(1) {
        rates.add(game.city_yields(id));
    }
    (rates.science, rates.culture)
}

// Check the intervention independently of both the invariant and its
// positive controls. In particular, a stale occupancy index must fail even
// if the omniscient roster would already differ.
fn check_mutation(pair: &FogPair) {
    let (g, h) = (&pair.before.game, &pair.after.game);
    let met = g.has_met(0, 1);
    assert_eq!(met, h.has_met(0, 1));
    let visible = g.player_visibility(0);
    assert_eq!(
        visible,
        h.player_visibility(0),
        "seed {} turn {} {:?}",
        g.seed,
        g.turn,
        pair.mutation
    );
    assert_eq!(
        serde_json::to_vec(&g.players[0]).unwrap(),
        serde_json::to_vec(&h.players[0]).unwrap()
    );
    assert_eq!(g.military_power(1), h.military_power(1));
    for id in g.player_city_ids(0) {
        assert_eq!(
            g.city_loyalty_per_turn(&g.cities[&id]),
            h.city_loyalty_per_turn(&h.cities[&id])
        );
        assert_eq!(g.city_yields(id), h.city_yields(id));
    }
    if met {
        assert_eq!(public_rates(g), public_rates(h));
    }
    if met || pair.mutation == Mutation::M5 {
        assert_eq!(g.score(1), h.score(1));
        assert_eq!(g.players[1].gold, h.players[1].gold);
        assert_eq!(g.players[1].techs.len(), h.players[1].techs.len());
        assert_eq!(g.player_city_ids(1), h.player_city_ids(1));
        for id in g.player_city_ids(1) {
            assert_eq!(g.cities[&id].pop, h.cities[&id].pop);
        }
    }

    match pair.mutation {
        Mutation::M1 => {
            let unit = g
                .units
                .values()
                .find(|u| u.pos != h.units[&u.id].pos)
                .unwrap();
            let dest = h.units[&unit.id].pos;
            assert_eq!(unit.owner, 1);
            assert!(!visible.contains(&unit.pos) && !visible.contains(&dest));
            assert!(g.unit_can_traverse(unit.id, dest));
            assert!(!h.unit_ids_at(unit.pos).contains(&unit.id));
            assert!(h.unit_ids_at(dest).contains(&unit.id));
        }
        Mutation::M2 => {
            let city = g
                .cities
                .values()
                .find(|c| c.hp != h.cities[&c.id].hp)
                .unwrap();
            let changed = &h.cities[&city.id];
            assert_eq!(city.owner, 1);
            assert!(!visible.contains(&city.pos));
            assert_eq!(changed.hp, city.hp - 30);
            if met {
                assert_ne!(city.queue, changed.queue);
            } else {
                assert_eq!(changed.pop, city.pop + 1);
            }
        }
        Mutation::M3 => {
            let tile = g
                .map
                .tiles
                .values()
                .find(|t| t.improvement.is_some() != h.map.tiles[&t.pos].improvement.is_some())
                .unwrap();
            assert!(!visible.contains(&tile.pos) && g.players[0].explored.contains(&tile.pos));
            assert!(g.players[0].remembered_tiles.contains_key(&tile.pos));
        }
        Mutation::M4 => {
            let (p, q) = (&g.players[1], &h.players[1]);
            assert_eq!(q.faith, p.faith + 500.);
            if met {
                assert!(p.research.is_some() && q.research.is_some());
                assert_ne!(p.research, q.research);
            } else {
                assert_eq!(q.gold, p.gold + 500.);
                assert_eq!(q.techs.len(), p.techs.len() + 1);
            }
        }
        Mutation::M5 => {
            let old = g
                .cities
                .values()
                .find(|c| c.pos != h.cities[&c.id].pos)
                .unwrap();
            assert_eq!(h.city_at(old.pos), None);
            for pos in &old.owned_tiles {
                assert!(!visible.contains(pos));
                assert_eq!(h.map.tiles[pos].owner_city, None);
            }
        }
    }
}

#[derive(Default)]
struct Suite {
    identical: usize,
    counts: [usize; 5],
    stock: [usize; 5],
    omniscient: usize,
    found_city: usize,
}

impl Suite {
    fn record(&mut self, pair: &FogPair) {
        let (a, b) = (&pair.before, &pair.after);
        let (g, h) = (&a.game, &b.game);
        check_mutation(pair);
        let i = pair.mutation as usize;
        self.counts[i] += 1;
        assert!(
            invariant(a, b),
            "fog leak on seed {}, turn {}, order {}, {:?}",
            g.seed,
            g.turn,
            pair.turn.orders,
            pair.mutation
        );
        self.identical += 1;
        if pair.mutation == Mutation::M5 {
            self.found_city += usize::from(found_city_control(pair));
        } else {
            self.omniscient += usize::from(omniscient(g) != omniscient(h));
            self.stock[i] += usize::from(
                !same_bits(&a.stock.data, &b.stock.data)
                    || !same_bits(&a.stock.global, &b.stock.global),
            );
        }
    }

    fn check(&self, name: &str, min_m5: usize, a1: &[Mutation]) {
        let m5 = self.counts[Mutation::M5 as usize];
        let mutations = self.counts.iter().sum::<usize>() - m5;
        let stock: usize = a1.iter().map(|&m| self.stock[m as usize]).sum();
        let eligible: usize = a1.iter().map(|&m| self.counts[m as usize]).sum();
        println!("{name} {}/1000 (M5={m5}), control(a1) {stock}/{eligible}, control(a2) {}/{mutations}, control(b) {}/{m5}", self.identical, self.omniscient, self.found_city);
        assert_eq!(self.counts.iter().sum::<usize>(), 1000);
        assert_eq!(self.identical, 1000);
        assert_eq!(self.counts, [200; 5]);
        assert!(m5 >= min_m5);
        for &mutation in a1 {
            let i = mutation as usize;
            println!("  {mutation:?} stock {}/{}", self.stock[i], self.counts[i]);
            assert!(self.stock[i] * 100 >= self.counts[i] * 95);
        }
        assert_eq!(self.omniscient, mutations);
        assert_eq!(self.found_city, m5);
    }
}

#[test]
fn fog_leak() {
    let mut unmet = Suite::default();
    let mut fogged = Suite::default();
    let mut decisions = BTreeSet::new();
    let mut pairs = fog_pairs();
    for pair in &mut pairs {
        let game = &pair.before.game;
        assert!((300_000..=999_999).contains(&game.seed));
        assert!(decisions.insert((game.seed, game.turn, pair.turn.orders)));
        if game.has_met(0, 1) {
            fogged.record(&pair);
        } else {
            unmet.record(&pair);
        }
    }
    println!(
        "Decisions from seeds {}..={}, skipped {} mutation panics",
        decisions.first().unwrap().0,
        decisions.last().unwrap().0,
        pairs.panics()
    );
    assert_eq!(
        pairs.panics(),
        0,
        "fog sampling skipped a panicking mutation"
    );
    unmet.check("unmet", 100, &[Mutation::M2, Mutation::M3, Mutation::M4]);
    fogged.check("fogged", 50, &[Mutation::M3]);
}
