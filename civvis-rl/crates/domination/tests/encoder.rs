//! C6 under a real Domination profile. Prefill every buffer with poison so
//! uninitialised features and stale padding fail independently of the caller.

use std::collections::BTreeSet;

use civvis::action_space::{
    features_with_context, kind_index, kind_name, FeatureContext, FEATURE_WIDTH,
};
use civvis::game::{Action, Game, Item};
use civvis::hex::{axial_to_offset, canon};
use civvis::name::Name;
use civvis::obs_tensor::obs_tensor;
use civvis::Pos;
use civvis_domination::menu::domination_profile;
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::env::Env;
use civvis_env::plugin::{DecisionCtx, ObsRowMut, Profile, TurnState};
use civvis_env::seed::splitmix64;

const SEED: u64 = 100_001;

fn profile() -> Profile {
    domination_profile(Default::default(), Default::default())
}

fn opening(seed: u64) -> Game {
    let mut g = EnvConfig::micro_duel().build(seed).unwrap();
    g.set_fog_memory(true);
    g.set_war_ledger(false);
    g
}

fn unit_id(game: &Game, owner: usize, kind: &str) -> u32 {
    game.units
        .values()
        .find(|u| u.owner == owner && u.kind == kind)
        .unwrap()
        .id
}

fn rome() -> Game {
    let mut game = opening(SEED);
    let unit = unit_id(&game, 0, "settler");
    game.apply(0, &Action::FoundCity { unit }).unwrap();
    game
}

fn add_unit(g: &mut Game, owner: usize, kind: &str, pos: Pos) -> u32 {
    let id = g.next_id;
    g.next_id += 1;
    let mut unit = g.units[&unit_id(g, owner, "warrior")].clone();
    unit.id = id;
    unit.kind = Name::new(kind);
    unit.pos = pos;
    unit.moves_left = g.rules.units[kind].moves;
    unit.charges = g.rules.units[kind].charges;
    g.units.insert(id, unit);
    id
}

fn coords(width: i32, pos: Pos) -> [i32; 2] {
    let (q, r) = canon(pos, width);
    let (col, row) = axial_to_offset(q, r);
    [row, col]
}

struct Row {
    width: usize,
    area: usize,
    spatial: Vec<f32>,
    global: Vec<f32>,
    feats: Vec<f32>,
    ids: Vec<i32>,
    tiles: Vec<i32>,
}

impl Row {
    fn features(&self, i: usize) -> &[f32] {
        &self.feats[i * 144..(i + 1) * 144]
    }

    fn at(&self, plane: usize, pos: Pos) -> f32 {
        let [row, col] = coords(self.width as i32, pos);
        self.spatial[plane * self.area + row as usize * self.width + col as usize]
    }
}

fn encode_ctx(ctx: &DecisionCtx<'_>, cands: &[Action]) -> Row {
    let width = ctx.cfg.width as usize;
    let area = width * ctx.cfg.height as usize;
    let k = cands.len() + 2;
    let mut row = Row {
        width,
        area,
        spatial: vec![f32::NAN; 41 * area],
        global: vec![f32::NAN; 48],
        feats: vec![f32::NAN; k * 144],
        ids: vec![-99; k],
        tiles: vec![-99; k * 4],
    };
    profile().encoder.encode(
        ctx,
        cands,
        ObsRowMut {
            spatial: &mut row.spatial,
            global: &mut row.global,
            cand_feats: &mut row.feats,
            cand_id: &mut row.ids,
            cand_tiles: &mut row.tiles,
        },
    );
    row
}

fn encode(game: &Game, cands: &[Action]) -> Row {
    let seat = game.current;
    let view = game.player_decision_view(seat);
    let cfg = EnvConfig {
        width: game.map.width,
        height: game.map.height,
        ..EnvConfig::micro_duel()
    };
    let ctx = DecisionCtx {
        game,
        view: Some(&view),
        seat,
        cfg: &cfg,
        turn: &TurnState::default(),
    };
    encode_ctx(&ctx, cands)
}

#[test]
fn stock_planes_equal_obs_tensor_on_view_except_plane18() {
    let mut game = rome();
    for _ in 0..6 {
        let seat = game.current;
        if !game.players[seat].is_minor {
            let row = encode(&game, &[]);
            let stock = obs_tensor(&game.player_decision_view(seat), seat);
            let n = row.area;
            assert_eq!(&row.spatial[..18 * n], &stock.data[..18 * n]);
            assert_eq!(&row.spatial[19 * n..25 * n], &stock.data[19 * n..25 * n]);
            assert_eq!(&row.global[..15], &stock.global[..15]);
            assert!(row.spatial.iter().all(|x| x.is_finite()));
        }
        game.apply(seat, &Action::EndTurn).unwrap();
    }
}

#[test]
fn rival_slots_zero_until_met() {
    let mut game = opening(100_300);
    assert!(!game.has_met(0, 1));
    assert_eq!(
        obs_tensor(&game, 0).global[15],
        1.,
        "stock exposes an unmet rival"
    );
    assert_eq!(encode(&game, &[]).global[15..43], [0.; 28]);

    game.players[0].met.insert(1);
    game.at_war.insert((0, 1));
    let view = game.player_decision_view(0);
    let row = encode(&game, &[]);
    assert_eq!(&row.global[15..43], &obs_tensor(&view, 0).global[15..43]);
    assert_eq!(row.global[15..17], [1., 1.]);
}

#[test]
fn role_planes_cover_own_units() {
    let mut game = opening(SEED);
    let warrior = unit_id(&game, 0, "warrior");
    let settler = unit_id(&game, 0, "settler");
    let from = game.units[&warrior].pos;
    let mut land = game
        .player_visibility(0)
        .into_iter()
        .filter(|p| game.units_at(*p).is_empty() && !game.rules.is_water(&game.map.tiles[p]))
        .collect::<Vec<_>>()
        .into_iter();
    let archer = add_unit(&mut game, 0, "archer", land.next().unwrap());
    let siege = add_unit(&mut game, 0, "catapult", land.next().unwrap());
    let support = add_unit(&mut game, 0, "battering_ram", land.next().unwrap());
    let builder = add_unit(&mut game, 0, "builder", from);
    let enemy = add_unit(&mut game, 1, "legion", land.next().unwrap());
    let enemy_archer = add_unit(&mut game, 1, "archer", land.next().unwrap());
    let enemy_siege = add_unit(&mut game, 1, "catapult", land.next().unwrap());
    let target = game.units[&enemy].pos;
    game.units.get_mut(&warrior).unwrap().moves_left = 1.;
    game.units.get_mut(&settler).unwrap().moves_left = 0.;
    game.units.get_mut(&builder).unwrap().moves_left = 0.;
    assert_eq!(encode(&game, &[]).at(32, target), 0.);
    game.at_war.insert((0, 1));
    let row = encode(
        &game,
        &[
            Action::Attack {
                unit: warrior,
                target,
            },
            Action::Ranged {
                unit: archer,
                target,
            },
        ],
    );
    for (id, plane) in [
        (warrior, 25),
        (archer, 26),
        (siege, 27),
        (support, 27),
        (enemy, 32),
        (enemy_archer, 33),
        (enemy_siege, 34),
    ] {
        let unit = &game.units[&id];
        assert_eq!(
            row.at(plane, unit.pos),
            game.unit_strength(unit, false) as f32 / 100.
        );
    }
    assert_eq!(row.at(28, game.units[&settler].pos), 1.);
    assert_eq!(row.at(29, from), 1.);
    assert_eq!(row.at(30, from), 0.5);
    assert_eq!(row.at(31, from), 1.);
    assert_eq!(row.at(31, game.units[&archer].pos), 1.);
    assert_eq!(row.at(31, target), 0.);
    assert_eq!(encode(&game, &[]).at(31, from), 0.);
}

#[test]
fn garrison_and_wall_hp_are_separate() {
    let mut game = rome();
    let city = game.player_city_ids(0)[0];
    let c = game.cities.get_mut(&city).unwrap();
    c.buildings.push(Name::new("walls"));
    c.hp = 150;
    c.wall_hp = 50;
    let pos = c.pos;
    assert_eq!(obs_tensor(&game, 0).at(18, pos), 1.);
    let row = encode(&game, &[Action::CityStrike { city, target: pos }]);
    assert_eq!(row.at(18, pos), 0.75);
    assert_eq!(row.at(31, pos), 1.);
    assert_eq!(row.at(35, pos), 0.5);
    assert_eq!(row.at(36, pos), 1.);
    assert_eq!(row.global[43..], [0., 0., 0., 1., 0.]);
}

#[test]
fn fog_memory_planes_reflect_remembered_state() {
    let mut game = rome();
    let site = game.units[&unit_id(&game, 1, "settler")].pos;
    assert!(!game.player_visibility(0).contains(&site));
    let city = game.place_city(1, site, None);
    let c = game.cities.get_mut(&city).unwrap();
    c.hp = 160;
    c.buildings.push(Name::new("walls"));
    c.wall_hp = 25;
    let enemy = unit_id(&game, 1, "warrior");
    game.units.get_mut(&enemy).unwrap().pos = site;
    game.at_war.insert((0, 1));
    // A real visibility refresh while the scout sees the rival, then another
    // away from the city. Check both live sight and the same turn's memory.
    let scout_pos = game
        .wdisk(site, 2)
        .into_iter()
        .find(|&p| {
            game.wdist(p, site) == 2
                && game.line_of_sight_from(p, site)
                && game.rules.is_passable(&game.map.tiles[&p])
                && !game.rules.is_water(&game.map.tiles[&p])
        })
        .unwrap();
    let scout = add_unit(&mut game, 0, "scout", scout_pos);
    game.apply(
        0,
        &Action::Research {
            tech: Name::new("mining"),
        },
    )
    .unwrap();
    let live = encode(&game, &[]);
    assert_eq!(live.at(0, site), 1.);
    assert!(live.at(32, site) > 0.);
    for plane in 37..=40 {
        assert_eq!(live.at(plane, site), 0.);
    }
    let to = game
        .nbrs(scout_pos)
        .into_iter()
        .find(|&p| game.wdist(p, site) > game.unit_sight(scout) && game.can_move(scout, p))
        .unwrap();
    game.apply(0, &Action::Move { unit: scout, to }).unwrap();
    assert!(!game.player_visibility(0).contains(&site));
    assert!(game.players[0].turn_visible.contains(&site));
    assert!(game.players[0].turn_units.contains_key(&enemy));
    // Today's hidden world disagrees with the remembered city and unit.
    let c = game.cities.get_mut(&city).unwrap();
    c.hp = 50;
    c.wall_hp = 0;
    game.units.get_mut(&enemy).unwrap().kind = Name::new("legion");
    let row = encode(&game, &[]);
    assert_eq!(row.at(18, site), 0.8);
    assert_eq!(row.at(35, site), 0.25);
    assert_eq!(row.at(36, site), 1.);
    assert_eq!(row.at(32, site), 0.);
    assert_eq!(row.at(38, site), 1.);
    assert_eq!(row.at(40, site), live.at(32, site));
    assert_eq!(row.at(37, site), 0.);
    assert_eq!(row.at(39, site), 0.);

    // Distinct timestamps prevent one memory channel from standing in for the other.
    game.turn += 8;
    game.players[0].turn_visible.clear();
    game.players[0].turn_units.clear();
    game.players[0]
        .remembered_tiles
        .mark_seen(site, game.turn - 3);
    let aged = encode(&game, &[]);
    assert_eq!(aged.at(37, site), 3. / 20.);
    assert_eq!(aged.at(38, site), 0.);
    assert_eq!(aged.at(39, site), 8. / 20.);
    assert_eq!(aged.at(40, site), 0.);
    game.turn += 20;
    let old = encode(&game, &[]);
    assert_eq!(old.at(37, site), 1.);
    assert_eq!(old.at(39, site), 1.);
}

#[test]
fn cand_rows_equal_features_with_context_prefix() {
    let mut env = Env::new(EnvConfig::micro_duel(), profile());
    env.reset(SEED);
    for _ in 0..2 {
        let cands = env.candidates();
        let ctx = env.decision().unwrap();
        let view = ctx.view.unwrap();
        let context = FeatureContext::new(view, 0, &[]);
        let row = encode_ctx(&ctx, cands);
        for (i, action) in cands.iter().enumerate() {
            let stock = features_with_context(view, 0, action, &context);
            assert!(
                stock
                    .iter()
                    .zip(&row.features(i)[..FEATURE_WIDTH])
                    .all(|(x, y)| x.to_bits() == y.to_bits()),
                "{action:?}"
            );
        }
        if let Some(i) = cands
            .iter()
            .position(|a| matches!(a, Action::FoundCity { .. }))
        {
            env.step(i).unwrap();
        }
    }
}

#[test]
fn cand_tiles_point_at_targets_and_district_sites() {
    let game = rome();
    let city = game.player_city_ids(0)[0];
    let unit = unit_id(&game, 0, "warrior");
    let to = game.reachable(unit)[0];
    let pos = (to.0 + game.map.width, to.1);
    let mut cands = vec![Action::EndTurn, Action::Move { unit, to }];
    for item in [
        Item::District {
            district: Name::new("campus"),
            pos,
        },
        Item::Wonder {
            wonder: Name::new("pyramids"),
            pos,
        },
        Item::Repair {
            repair: Name::new("district"),
            pos,
        },
    ] {
        cands.push(Action::Produce { city, item });
    }
    let row = encode(&game, &cands);
    let tile = |p| coords(game.map.width, p);
    assert_eq!(&row.tiles[..4], &[-1; 4]);
    assert_eq!(row.tiles[4..6], tile(game.units[&unit].pos));
    assert_eq!(row.tiles[6..8], tile(to));
    for i in 2..cands.len() {
        assert_eq!(row.tiles[4 * i..4 * i + 2], tile(game.cities[&city].pos));
        assert_eq!(row.tiles[4 * i + 2..4 * i + 4], tile(pos));
    }
}

#[test]
fn distinct_legal_candidates_have_distinct_numeric_representation() {
    let mut env = Env::new(EnvConfig::micro_duel(), profile());
    env.reset(SEED);
    let i = env
        .candidates()
        .iter()
        .position(|a| matches!(a, Action::FoundCity { .. }))
        .unwrap();
    env.step(i).unwrap();
    let row = encode_ctx(&env.decision().unwrap(), env.candidates());
    let mut units = BTreeSet::new();
    let mut techs = BTreeSet::new();
    for (action, id) in env.candidates().iter().zip(row.ids) {
        match action {
            Action::Research { .. } => {
                techs.insert(id);
            }
            Action::Produce {
                item: Item::Unit { unit },
                ..
            } if ["builder", "scout", "slinger", "warrior"].contains(&unit.as_str()) => {
                units.insert(id);
            }
            _ => {}
        }
    }
    assert_eq!(units.len(), 4);
    assert_eq!(techs.len(), 5);

    let mut cfg = EnvConfig::micro_duel();
    cfg.seats[1] = SeatKind::Learner;
    let mut env = Env::new(cfg, profile());
    let mut kinds = BTreeSet::new();
    for seed in SEED..SEED + 64 {
        let mut random = seed;
        env.reset_with(seed, |game| {
            // Seed some prefixes with the rarer legal choices. The menu
            // itself and every action taken are still the real ones.
            if seed % 2 == 0 {
                return;
            }
            let unit = unit_id(game, 0, "settler");
            if game.apply(0, &Action::FoundCity { unit }).is_err() {
                return;
            }
            game.players[0].met.insert(1);
            game.players[1].met.insert(0);
            game.players[0].techs.insert(Name::new("astrology"));
            game.players[0].techs.insert(Name::new("mining"));
            let site = game
                .player_visibility(0)
                .into_iter()
                .find(|&p| !game.valid_builder_improvements(0, p).is_empty());
            if let Some(pos) = site {
                add_unit(game, 0, "builder", pos);
            }
            let warrior = unit_id(game, 0, "warrior");
            game.units.get_mut(&warrior).unwrap().xp = 15;
        });
        for _ in 0..8 {
            let cands = env.candidates();
            assert!(!cands.is_empty());
            let row = encode_ctx(&env.decision().unwrap(), cands);
            let mut seen = BTreeSet::new();
            for (i, action) in cands.iter().enumerate() {
                kinds.insert(kind_name(action));
                if matches!(
                    action,
                    Action::Produce {
                        item: Item::District { .. },
                        ..
                    }
                ) {
                    kinds.insert("district");
                }
                let signature = (
                    kind_index(action),
                    row.ids[i],
                    &row.tiles[4 * i..4 * i + 4],
                    row.features(i)
                        .iter()
                        .map(|x| x.to_bits())
                        .collect::<Vec<_>>(),
                );
                assert!(seen.insert(signature), "{seed} duplicate {action:?}");
            }
            random = splitmix64(random);
            env.step(random as usize % cands.len()).unwrap();
        }
    }
    for kind in [
        "produce",
        "research",
        "civic",
        "improve",
        "promote",
        "declare_war",
        "district",
    ] {
        assert!(kinds.contains(kind), "{kind}");
    }
}

#[test]
fn shapes_follow_config() {
    let cfg = EnvConfig {
        width: 44,
        height: 26,
        ..EnvConfig::micro_duel()
    };
    let encoder = profile().encoder;
    let spec = encoder.spec(&cfg);
    assert_eq!((spec.planes, spec.height, spec.width), (41, 26, 44));
    assert_eq!((spec.global, spec.feat_dim), (48, 144));
    assert_eq!(spec.cand_vocab_size, encoder.cand_vocab().len());
    assert!(spec.cand_vocab_size > 0);
    assert!(encoder.wants_view());
    let game = cfg.build(SEED).unwrap();
    let row = encode(&game, &[Action::EndTurn]);
    assert_eq!(
        row.at(28, game.units[&unit_id(&game, 0, "settler")].pos),
        1.
    );
}

#[test]
fn c6_padding_and_capture_globals_overwrite_stale_buffers() {
    let mut game = rome();
    let city = game.player_city_ids(0)[0];
    let c = game.cities.get_mut(&city).unwrap();
    c.original_owner = 1;
    c.captured_from = Some(1);
    let view = game.player_decision_view(0);
    let turn = TurnState {
        orders: 9,
        refused: vec![Action::EndTurn],
        ..Default::default()
    };
    let cfg = EnvConfig::micro_duel();
    let ctx = DecisionCtx {
        game: &game,
        view: Some(&view),
        seat: 0,
        cfg: &cfg,
        turn: &turn,
    };
    let row = encode_ctx(&ctx, &[Action::KeepCity { city }]);
    assert_eq!(row.global[43..], [9. / 64., 1. / 16., 1., 0., 1.]);
    assert_eq!(row.ids, [0, -1, -1]);
    assert_eq!(&row.tiles[4..], &[-1; 8]);
    assert!(row.feats[144..].iter().all(|&x| x == 0.));
    let empty = encode_ctx(&ctx, &[]);
    assert_eq!(empty.ids, [-1, -1]);
    assert_eq!(empty.tiles, [-1; 8]);
    assert!(empty.feats.iter().all(|&x| x == 0.));
    assert_eq!(empty.global, row.global);
}

#[path = "encoder/payload.rs"]
mod payload;
