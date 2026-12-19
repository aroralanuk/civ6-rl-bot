//! Exercise the actual decision loop and compare its menus with native CIVVIS.

use std::sync::OnceLock;

use civvis::action_space::{kind_index, kind_name};
use civvis::game::{Action, ActionFamilies, Game, Item};
use civvis::hex::{axial_to_offset, canon};
use civvis::name::Name;
use civvis_domination::menu::{
    ancient_classical_produce_allowlist, domination_profile, menu_families, CapPolicy,
    DominationMenu, MENU_KINDS,
};
use civvis_domination::verdict::TerminalVerdict;
use civvis_env::config::{EnvConfig, SeatKind::*};
use civvis_env::env::{Env, Status};
use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource, TurnState};
use civvis_env::seed::splitmix64;
use proptest::prelude::*;

const SEED: u64 = 100_001;

fn env_with(menu: DominationMenu) -> Env {
    Env::new(
        EnvConfig::micro_duel(),
        domination_profile(menu, Default::default()),
    )
}

fn choose(env: &mut Env, predicate: impl Fn(&Action) -> bool) -> Status {
    let index = env.candidates().iter().position(predicate).unwrap();
    env.step(index).unwrap()
}

fn found(env: &mut Env) -> Status {
    choose(env, |a| matches!(a, Action::FoundCity { .. }))
}

fn rome() -> Env {
    let mut env = env_with(DominationMenu::default());
    env.reset(SEED);
    assert!(!found(&mut env).refused);
    env
}

fn ready(game: &Game, menu: &DominationMenu, turn: &TurnState) -> Vec<Action> {
    let view = game.player_decision_view(0);
    let ctx = DecisionCtx {
        game,
        view: Some(&view),
        seat: 0,
        turn,
        cfg: &EnvConfig::micro_duel(),
    };
    let mut out = vec![];
    assert_eq!(menu.candidates(&ctx, &mut out), MenuOutcome::Ready);
    out
}

#[test]
fn menu_kinds_are_allowlisted() {
    let mut env = rome();
    let mut random = SEED;
    for _ in 0..64 {
        assert!(env
            .candidates()
            .iter()
            .all(|a| MENU_KINDS.contains(&kind_name(a))));
        random = splitmix64(random);
        let status = env.step(random as usize % env.candidates().len()).unwrap();
        if status.seat.is_none() {
            break;
        }
    }
}

#[test]
fn produce_allowlist_filters_items_when_enabled() {
    let allowed = ancient_classical_produce_allowlist();
    for item in ["legion", "archer", "battering_ram", "builder", "granary"] {
        assert!(allowed.contains(item));
    }
    // Unlock a district outside the military/economic preset.
    let mut game = rome().game().clone();
    game.players[0].techs.insert(Name::new("astrology"));
    let turn = TurnState::default();
    let full = ready(&game, &DominationMenu::default(), &turn);
    let menu = DominationMenu {
        produce_allowlist: Some(allowed.clone()),
        ..Default::default()
    };
    let filtered = ready(&game, &menu, &turn);
    assert!(full.len() > filtered.len());
    assert!(filtered.iter().any(|a| matches!(a, Action::Produce { .. })));
    for action in full {
        let keep = match &action {
            Action::Produce { item, .. } => {
                let name = match item {
                    Item::Unit { unit } => unit,
                    Item::Building { building } => building,
                    Item::District { district, .. } => district,
                    other => panic!("unexpected opening item {other:?}"),
                };
                allowed.contains(name.as_str())
            }
            _ => true,
        };
        assert_eq!(filtered.contains(&action), keep, "{action:?}");
    }
}

#[test]
fn no_reselect_current_production() {
    let mut env = rome();
    let current = env
        .candidates()
        .iter()
        .find(|a| matches!(a, Action::Produce { .. }))
        .unwrap()
        .clone();
    assert!(!choose(&mut env, |a| a == &current).refused);
    let game = env.game();
    assert!(game
        .player_decision_view(0)
        .legal_actions_within(0, menu_families())
        .contains(&current));
    // Isolate queue filtering from the separate per-turn limit.
    let cands = ready(game, &DominationMenu::default(), &TurnState::default());
    assert!(!cands.contains(&current));
    assert!(cands.iter().any(|a| matches!(a, Action::Produce { .. })));
}

#[test]
fn one_produce_per_city_per_turn() {
    let mut env = rome();
    let can_produce = |a: &Action| matches!(a, Action::Produce { .. });
    assert!(!choose(&mut env, can_produce).refused);
    assert_eq!(env.game().turn, 1);
    assert!(!env.candidates().iter().any(can_produce));
    choose(&mut env, |a| *a == Action::EndTurn);
    assert_eq!(env.game().turn, 2);
    assert!(env.candidates().iter().any(can_produce));
}

#[test]
fn c7_end_turn_first_and_order_deterministic() {
    let env = rome();
    let cands = env.candidates();
    let game = env.game();
    assert_eq!(
        cands,
        ready(game, &DominationMenu::default(), &TurnState::default())
    );
    assert_eq!(cands[0], Action::EndTurn);
    assert!(cands[1..].is_sorted_by_key(kind_index));
    let moves: Vec<_> = cands
        .iter()
        .filter_map(|a| match a {
            Action::Move { unit, to } => {
                let (q, r) = canon(*to, game.map.width);
                Some((*unit, axial_to_offset(q, r)))
            }
            _ => None,
        })
        .collect();
    assert!(moves.len() > 1 && moves.is_sorted());
    let units: Vec<_> = cands
        .iter()
        .filter_map(|a| match a {
            Action::Produce {
                item: Item::Unit { unit },
                ..
            } => Some(unit.as_str()),
            _ => None,
        })
        .collect();
    assert!(units.len() > 1 && units.is_sorted());
    let techs: Vec<_> = cands
        .iter()
        .filter_map(|a| match a {
            Action::Research { tech } => Some(tech.as_str()),
            _ => None,
        })
        .collect();
    assert!(techs.len() > 1 && techs.is_sorted());
}

#[test]
fn cap_forces_end_turn() {
    let menu = DominationMenu::default();
    for orders in [64, 65] {
        let turn = TurnState {
            orders,
            ..Default::default()
        };
        assert_eq!(ready(rome().game(), &menu, &turn), [Action::EndTurn]);
    }
    let cfg = EnvConfig {
        order_cap: 1,
        ..EnvConfig::micro_duel()
    };
    let mut env = Env::new(cfg, domination_profile(menu, Default::default()));
    env.reset(SEED);
    assert_eq!(found(&mut env).seat, Some(0));
    assert_eq!(env.game().turn, 2);
    assert_eq!(env.game().log.iter().nth(1), Some(&(0, Action::EndTurn)));
}

#[test]
fn decision_limit_allows_forced_end_turn() {
    for max_turns in [1, 100] {
        let cfg = EnvConfig {
            order_cap: 1,
            max_decisions: 1,
            max_turns,
            ..EnvConfig::micro_duel()
        };
        let mut env = Env::new(
            cfg,
            domination_profile(Default::default(), Default::default()),
        );
        env.reset(SEED);
        let status = found(&mut env);
        assert_eq!(env.game().turn, 2);
        assert_eq!(status.terminated, max_turns == 1);
        assert_eq!(status.truncated, max_turns != 1);
        assert!(env.candidates().is_empty());
    }
}

#[test]
fn cap_stall_ends_with_policy_stall() {
    for max_decisions in [0, 1] {
        let menu = DominationMenu {
            cap_policy: CapPolicy::Stall,
            ..Default::default()
        };
        let cfg = EnvConfig {
            order_cap: 1,
            max_decisions,
            ..EnvConfig::micro_duel()
        };
        let mut env = Env::new(cfg, domination_profile(menu, Default::default()));
        env.reset(SEED);
        let status = found(&mut env);
        assert!(status.terminated && !status.truncated);
        assert_eq!(
            status.outcomes.unwrap()[0].code,
            TerminalVerdict::PolicyStall as i8
        );
        assert_eq!(status.rewards[0], -1.0);
        assert!(env.candidates().is_empty());
    }
}

// Replay the AI log to stop *inside* a take_turn call, before KeepCity.
fn advanced_until(stop: impl Fn(&Game, &Action) -> bool) -> Game {
    const SEED: u64 = 100_201;
    static LOG: OnceLock<Vec<(usize, Action)>> = OnceLock::new();
    let cfg = EnvConfig {
        seats: vec![Advanced, Random, Basic],
        ..EnvConfig::micro_duel()
    };
    let log = LOG.get_or_init(|| {
        let mut env = Env::new(
            cfg.clone(),
            domination_profile(Default::default(), Default::default()),
        );
        env.reset(SEED);
        env.game().log.iter().cloned().collect()
    });
    let mut game = cfg.build(SEED).unwrap();
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    for (seat, action) in log {
        if *seat == 0 && stop(&game, action) {
            return game;
        }
        game.apply(*seat, action).unwrap();
    }
    panic!("fixture never reached the expected decision");
}

#[test]
fn capture_menu_survives_cap() {
    let mut game = advanced_until(|_, a| matches!(a, Action::KeepCity { .. }));
    let city = game
        .cities
        .values()
        .find(|c| c.captured_from.is_some())
        .unwrap()
        .id;
    let mut turn = TurnState {
        orders: 64,
        ..Default::default()
    };
    for cap_policy in [CapPolicy::ForceEndTurn, CapPolicy::Stall] {
        let menu = DominationMenu {
            cap_policy,
            ..Default::default()
        };
        assert_eq!(ready(&game, &menu, &turn), [Action::KeepCity { city }]);
        game.cities.get_mut(&city).unwrap().is_capital = false;
        assert_eq!(
            ready(&game, &menu, &turn),
            [Action::KeepCity { city }, Action::RazeCity { city }]
        );
        game.cities.get_mut(&city).unwrap().is_capital = true;
    }
    // Third-party occupation also permits liberation. If KeepCity has been
    // refused, the mandatory fallback may offer only the remaining choice.
    game.cities.get_mut(&city).unwrap().captured_from = Some(2);
    turn.refused.push(Action::KeepCity { city });
    assert_eq!(
        ready(&game, &DominationMenu::default(), &turn),
        [Action::LiberateCity { city }]
    );
}

proptest! {
    #![proptest_config(ProptestConfig {
        cases: 64,
        rng_seed: proptest::test_runner::RngSeed::Fixed(100_321),
        failure_persistence: None,
        ..ProptestConfig::default()
    })]
    #[test]
    fn menu_never_empty_when_legal_nonempty(
        seed in 100_000u64..=999_999, choices in prop::collection::vec(any::<u16>(), 1..33)
    ) {
        let mut env = env_with(DominationMenu::default());
        let mut status = env.reset(seed);
        for choice in choices {
            let Some(seat) = status.seat else { break };
            let legal = env.game().player_decision_view(seat).legal_actions_within(seat, menu_families());
            let menu = env.candidates();
            prop_assert!(!legal.is_empty() && !menu.is_empty());
            prop_assert!(menu.iter().all(|a| legal.contains(a)));
            status = env.step(choice as usize % menu.len()).unwrap();
        }
    }
}

#[test]
fn menu_ignores_hidden_city_blocking_found_city() {
    let mut env = env_with(DominationMenu::default());
    env.reset_with(SEED, |game| {
        let site = game
            .units
            .values()
            .find(|u| u.owner == 1 && u.kind == "settler")
            .unwrap()
            .pos;
        game.place_city(1, site, None);
    });
    let original = env.candidates().to_vec();
    let action = original
        .iter()
        .find(|a| matches!(a, Action::FoundCity { .. }))
        .unwrap();
    let mut game = env.game().clone();
    assert!(game
        .legal_actions_within(0, menu_families())
        .contains(action));
    let visible = game.player_visibility(0);
    let from = game
        .units
        .values()
        .find(|u| u.owner == 0 && u.kind == "settler")
        .unwrap()
        .pos;
    let site = game
        .wdisk(from, 3)
        .into_iter()
        .find(|&p| {
            let tile = &game.map.tiles[&p];
            game.wdist(from, p) == 3
                && !visible.contains(&p)
                && !game.players[0].explored.contains(&p)
                && game.rules.is_passable(tile)
                && !game.rules.is_water(tile)
        })
        .unwrap();
    let id = game.player_city_ids(1)[0];
    let city = game.cities.get_mut(&id).unwrap();
    assert!(!visible.contains(&city.pos));
    for p in city.owned_tiles.drain(..) {
        game.map.tiles.get_mut(&p).unwrap().owner_city = None;
    }
    city.pos = site;
    city.owned_tiles.push(site);
    game.map.tiles.get_mut(&site).unwrap().owner_city = Some(id);
    // Rebuild the private city-by-position index after moving the capital.
    game = serde_json::from_slice(&serde_json::to_vec(&game).unwrap()).unwrap();
    assert_eq!(game.city_at(site), Some(id));
    assert!(!game
        .legal_actions_within(0, menu_families())
        .contains(action));
    env.reset_with(SEED, |g| *g = game);
    assert_eq!(env.candidates(), original);
    assert!(found(&mut env).refused);
    assert!(!env.candidates().contains(action));
    assert_eq!(env.candidates()[0], Action::EndTurn);
}

#[test]
fn autopilot_offers_oligarchy_iff_real_legal() {
    let mut game = advanced_until(|g, _| g.turn == 60);
    let oligarchy = Action::Government {
        government: Name::new("oligarchy"),
    };
    let menu = DominationMenu::default();
    for expected in [false, true] {
        if expected {
            game.players[0].government = Some("chiefdom".into());
        }
        let legal = game.legal_actions_within(0, ActionFamilies::EMPIRE);
        assert_eq!(legal.contains(&oligarchy), expected);
        let auto = menu.auto_actions(&DecisionCtx {
            game: &game,
            view: Some(&game.player_decision_view(0)),
            seat: 0,
            turn: &TurnState::default(),
            cfg: &EnvConfig::micro_duel(),
        });
        assert_eq!(auto.contains(&oligarchy), expected);
        let mut replay = game.clone();
        for action in auto {
            assert!(replay
                .legal_actions_within(0, ActionFamilies::EMPIRE)
                .contains(&action));
            replay.apply(0, &action).unwrap();
        }
    }
}

#[test]
fn autopilot_does_not_compete_for_the_last_military_slot() {
    let mut game = rome().game().clone();
    game.players[0].government = Some("chiefdom".into());
    game.players[0]
        .civics
        .extend(["craftsmanship", "code_of_laws"].map(Name::new));
    let legal = game.legal_actions_within(0, ActionFamilies::EMPIRE);
    let agoge = Action::SlotPolicy {
        policy: Name::new("agoge"),
    };
    assert!(legal.contains(&agoge));
    assert!(legal.contains(&Action::SlotPolicy {
        policy: Name::new("discipline")
    }));
    let ctx = DecisionCtx {
        game: &game,
        view: Some(&game.player_decision_view(0)),
        seat: 0,
        turn: &TurnState::default(),
        cfg: &EnvConfig::micro_duel(),
    };
    assert_eq!(DominationMenu::default().auto_actions(&ctx), [agoge]);
}

#[test]
fn autopilot_logs_legal_government_and_both_cards_once() {
    let expected = [
        (
            0,
            Action::Government {
                government: Name::new("oligarchy"),
            },
        ),
        (
            0,
            Action::SlotPolicy {
                policy: Name::new("agoge"),
            },
        ),
        (
            0,
            Action::SlotPolicy {
                policy: Name::new("discipline"),
            },
        ),
    ];
    // With no government, neither card is legal until Oligarchy opens the slots.
    for initial in [None, Some("chiefdom")] {
        let mut env = env_with(DominationMenu::default());
        env.reset_with(SEED, |g| {
            g.players[0].government = initial.map(str::to_owned);
            g.players[0]
                .civics
                .extend(["political_philosophy", "craftsmanship", "code_of_laws"].map(Name::new));
        });
        assert_eq!(
            env.game().log.iter().cloned().collect::<Vec<_>>(),
            expected,
            "initial government: {initial:?}"
        );
        found(&mut env);
        assert_eq!(env.game().log.len(), expected.len() + 1);
    }
}
