#![cfg(feature = "v2-lab")]

use civvis::game::{Action, Game, Item};
use civvis::name::Name;
use civvis_env::config::EnvConfig;
use civvis_env::config::SeatKind::{Basic, Learner};
use civvis_env::env::Env;
use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource, TurnState};
use civvis_ttm::lab::handler;
use civvis_ttm::lab::protocol::*;
use civvis_ttm::lab::runner::{fixture, validate_shard, Inputs, Protocol, TraceSink};
use civvis_ttm::lab::supplements::Offers::{self, EPlus, FPlus, E, F};
use civvis_ttm::lab::{controls::same_summary, native, reference, Result};
use serde_json::{json, Value};

fn input() -> Inputs {
    // As in the protocol tests, a synthetic clean stamp for pure plan checks.
    let mut build = BuildStamp::current().unwrap();
    build.clean = true;
    let (mut split, _) = fixture(build.clone()).unwrap();
    split.roles.dev = (10000..10050).collect();
    split.roles.engineering = vec![100123, 100139];
    Inputs {
        root: Default::default(),
        command: "reference".into(),
        workers: 1,
        split,
        protocol: Protocol::new(build),
    }
}

const VARIANTS: [&str; 9] = [
    "E0",
    "E-exact",
    "E-expanded",
    "E+-exact",
    "E+-expanded",
    "F-exact",
    "F-expanded",
    "F+-exact",
    "F+-expanded",
];

#[test]
fn nine_distinct_plans_are_pure_and_complete() {
    let mut input = input();
    let factory = handler("reference").unwrap().require().unwrap();
    let plans = factory(&input).unwrap();
    assert_eq!(plans.len(), VARIANTS.len());
    for (variant, plan) in VARIANTS.into_iter().zip(plans) {
        let spec = input
            .resolve(input.protocol.initializer.clone(), plan)
            .unwrap();
        eprintln!(
            "av2_reference template {}",
            serde_json::to_string(&spec).unwrap()
        );
        let design = &spec.design;
        assert_eq!(design.variant, variant);
        assert_eq!(
            design.arms,
            [if variant == "E0" { "U" } else { "N" }, variant]
        );
        assert_eq!(design.modes, [false, true]);
        assert_eq!(design.study, Study::C);
        assert_eq!(spec.seeds, input.split.roles.dev);
        assert_eq!(design.config.order_cap, u32::MAX);
        assert_eq!(design.config.max_decisions, 0);
        assert_eq!(design.settings["starts"], serde_json::json!(design.arms));
        assert_eq!(design.settings["reference_diagnostics"], 2);
        let mut counts = [0, 0];
        for &seed in &spec.seeds {
            for key in spec.keys(&input.split, seed).unwrap() {
                let cfg = key.config(design).unwrap();
                assert_eq!(cfg.seats[key.seat], Learner);
                assert_eq!(cfg.seats[1 - key.seat], Basic);
                assert_eq!(cfg.seats[2], Basic);
                assert_eq!((cfg.max_turns, cfg.opponent_seed_salt), (250, 0));
                counts[key.fog_honest as usize] += 1;
            }
        }
        assert_eq!(counts, [100, 100]);
    }
    input.command = "controls".into();
    assert!(factory(&input).is_err());
    input.command = "reference".into();
    input.split.roles.dev.pop();
    assert!(factory(&input).is_err());
}

const A: u64 = 100_123;
const B: u64 = 100_139;

fn case(seed: u64, seat: usize, fog_honest: bool) -> CaseKey {
    CaseKey {
        study: Study::Engineering,
        seed,
        seat,
        fog_honest,
        replicate: 0,
        opponent_seed_salt: 0,
        opp: Basic,
        free_cities: Basic,
        max_turns: 3,
    }
}

fn cfg() -> EnvConfig {
    EnvConfig {
        seats: vec![Learner, Basic, Basic],
        max_turns: 3,
        order_cap: u32::MAX,
        ..EnvConfig::micro_duel()
    }
}

fn opening(seed: u64) -> Game {
    assert!(matches!(seed, A | B));
    let cfg = cfg();
    eprintln!("av2_reference start {seed} fixture");
    let mut game = cfg.build(seed).unwrap();
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    game
}

fn found(mut game: Game) -> Game {
    let found = game
        .legal_actions(0)
        .into_iter()
        .find(|a| matches!(a, Action::FoundCity { .. }))
        .unwrap();
    game.apply(0, &found).unwrap();
    game
}

fn list(source: Offers, game: &Game, view: &Game, turn: &TurnState) -> Vec<Action> {
    let menu = source.profile().menu;
    let ctx = DecisionCtx {
        game,
        view: menu.wants_view().then_some(view),
        seat: 0,
        turn,
        cfg: &cfg(),
    };
    assert!(menu.auto_actions(&ctx).is_empty() && !menu.auto_single());
    let mut out = vec![];
    assert_eq!(menu.candidates(&ctx, &mut out), MenuOutcome::Ready);
    out
}

#[test]
fn missing_move_and_site_apply_offline_and_have_independent_supplements() {
    let mut short = opening(A);
    let mut game = found(short.clone());
    for tech in [
        "writing",
        "mining",
        "astrology",
        "irrigation",
        "bronze_working",
    ] {
        game.players[0].techs.insert(Name::new(tech));
    }
    let turn = TurnState::default();
    let view = game.player_decision_view(0);
    let base = list(E, &game, &view, &turn);
    let plus = list(EPlus, &game, &view, &turn);
    assert!(plus.starts_with(&base));
    assert_eq!(plus, list(EPlus, &game, &view, &turn));
    let movement = plus
        .iter()
        .find(|a| matches!(a, Action::MoveTo { .. }))
        .unwrap();
    let site = plus[base.len()..]
        .iter()
        .find(|a| {
            matches!(
                a,
                Action::Produce {
                    item: Item::District { .. },
                    ..
                }
            )
        })
        .unwrap();
    let before = native::Fingerprint::of(&game, 0);
    for action in [movement, site] {
        assert!(!base.contains(action));
        assert_eq!(plus.iter().filter(|a| *a == action).count(), 1);
        let probe = reference::inspect(&game, 0, action).unwrap();
        assert!(probe.real.raw_rank.is_none() && probe.real.plus_rank.is_some());
        assert_eq!(probe.real.error, None);
        assert_ne!(probe.real.before.game, probe.real.after.game);
        let refused = TurnState {
            refused: vec![action.clone()],
            ..turn.clone()
        };
        assert!(!list(EPlus, &game, &view, &refused).contains(action));
    }
    assert_eq!(before, native::Fingerprint::of(&game, 0));
    let Action::MoveTo { unit, to } = *movement else {
        unreachable!()
    };
    let local = reference::closer_move(&game, &base, unit, to).unwrap();
    assert_eq!(base[local], Action::Move { unit, to });
    assert_eq!(reference::exact_index(&base, movement), None);
    // The leader can plan two one-point steps. The settler can only
    // pay for the first. MoveTo logs Ok even though it stops short.
    let with = short
        .units
        .values()
        .find(|u| u.owner == 0 && u.kind == "settler")
        .unwrap()
        .id;
    short.apply(0, &Action::LinkUnits { unit, with }).unwrap();
    short.units.get_mut(&with).unwrap().moves_left = 1.;
    for tile in short.map.tiles.values_mut() {
        tile.road = 2;
    }
    let far = short
        .reachable(unit)
        .into_iter()
        .find(|&dest| short.wdist(short.units[&unit].pos, dest) == 2)
        .unwrap();
    let partial = reference::inspect(&short, 0, &Action::MoveTo { unit, to: far }).unwrap();
    assert!(partial.real.error.is_none());
    let effect = partial.real.movement.unwrap();
    assert!(effect.moved && effect.advanced && !effect.arrived);
    assert_eq!(partial.real.after.log_len, partial.real.before.log_len + 1);
}

#[test]
fn view_hypothesis_and_c10_are_independent_of_authority() {
    let mut poor = found(opening(B));
    poor.players[0].gold = 0.;
    // A second player_decision_view pass would recompute the public count
    // from a redacted opponent. Probe the board actually given to F.
    let mut known = poor.clone();
    known.players[0].met.insert(1);
    known.players[1].met.insert(0);
    known.players[1].techs.insert(Name::new("mining"));
    let once = known.player_decision_view(0);
    let twice = once.player_decision_view(0);
    assert_eq!(
        once.observed_public_empire_stats[&1].techs,
        Some(known.players[1].techs.len())
    );
    assert_ne!(
        once.observed_public_empire_stats[&1].techs,
        twice.observed_public_empire_stats[&1].techs
    );
    let inspection = reference::inspect(&known, 0, &Action::EndTurn).unwrap();
    assert_eq!(inspection.view.before.visible, digest(&once).unwrap());
    assert_eq!(
        inspection.real.before.visible,
        inspection.view.before.visible
    );
    let mut predicted = once.clone();
    predicted.apply(0, &Action::EndTurn).unwrap();
    assert_eq!(inspection.view.after.visible, digest(&predicted).unwrap());

    // An allocator difference alone can change this diagnostic hash without
    // changing either ordered menu. The hash is not an observation contract.
    let mut other = known.clone();
    other.next_id += 10_000;
    let shifted = other.player_decision_view(0);
    assert_ne!(digest(&once).unwrap(), digest(&shifted).unwrap());
    for source in [F, FPlus] {
        let turn = TurnState::default();
        assert_eq!(
            list(source, &known, &once, &turn),
            list(source, &other, &shifted, &turn)
        );
    }

    let mut rich = poor.clone();
    rich.players[0].gold = 10000.;
    let view = rich.player_decision_view(0);
    let mut turn = TurnState::default();
    let menu = list(F, &poor, &view, &turn);
    let buy = menu
        .iter()
        .find(|a| matches!(a, Action::BuyPlot { .. }))
        .unwrap()
        .clone();
    assert!(!list(E, &poor, &view, &turn).contains(&buy));
    let refusal = reference::inspect(&poor, 0, &buy).unwrap();
    assert!(refusal.real.error.is_some());
    assert_eq!(refusal.real.before, refusal.real.after);
    assert!(view.clone().apply(0, &buy).is_ok());
    for source in [F, FPlus] {
        let offers = list(source, &poor, &view, &turn);
        assert_eq!(offers, list(source, &rich, &view, &turn));
        assert!(offers.contains(&buy));
    }
    let movement = list(FPlus, &poor, &view, &turn)
        .into_iter()
        .find(|a| matches!(a, Action::MoveTo { .. }))
        .unwrap();
    turn.refused = vec![buy.clone(), movement.clone()];
    for source in [E, EPlus, F, FPlus] {
        let offers = list(source, &rich, &view, &turn);
        assert_eq!(offers[0], Action::EndTurn);
        assert!(!offers.contains(&buy) && !offers.contains(&movement));
    }
}

#[test]
fn mandatory_capture_preempts_supplements_and_is_never_auto_applied() {
    let mut game = found(opening(A));
    let city = game.player_city_ids(0)[0];
    game.cities.get_mut(&city).unwrap().captured_from = Some(1);
    let turn = TurnState {
        orders: 65,
        ..Default::default()
    };
    let view = game.player_decision_view(0);
    for source in [E, EPlus, F, FPlus] {
        let menu = list(source, &game, &view, &turn);
        assert_eq!(menu, [Action::KeepCity { city }]);
        game.clone().apply(0, &menu[0]).unwrap();
    }
    assert!(game.clone().apply(0, &Action::EndTurn).is_err());
}

#[test]
fn rank_beyond_k_and_order_65_are_not_cut_off() {
    // Widen the fixture by repeating an already offered end. The target
    // order and the rest of the menu still come from the actual raw profile.
    struct Wide;
    impl MenuSource for Wide {
        fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
            let result = E.profile().menu.candidates(ctx, out);
            if out.first() == Some(&Action::EndTurn) {
                out.splice(0..0, std::iter::repeat_n(Action::EndTurn, 513));
            }
            result
        }
    }
    let mut profile = E.profile();
    profile.menu = std::sync::Arc::new(Wide);
    let mut env = Env::new(cfg(), profile);
    eprintln!("av2_reference start {B} scalar");
    assert_eq!(env.try_reset(B).unwrap().seat, Some(0));
    let i = env
        .candidates()
        .iter()
        .position(|a| matches!(a, Action::FoundCity { .. }))
        .unwrap();
    env.step(i).unwrap();
    let action = env
        .candidates()
        .iter()
        .find(|a| matches!(a, Action::Produce { .. }))
        .unwrap()
        .clone();
    for offset in 1..=64 {
        assert_eq!(env.decision().unwrap().turn.orders, offset);
        let i = reference::exact_index(env.candidates(), &action).unwrap();
        assert!(i > 512);
        assert!(!env.step(i).unwrap().refused);
    }
    assert_eq!(env.decision().unwrap().turn.orders, 65);
}

#[derive(Default)]
struct Events(Vec<Value>);
impl TraceSink for Events {
    fn event(&mut self, event: &Event) -> Result<()> {
        let row = serde_json::to_value(event)?;
        eprintln!("av2_reference witness {row}");
        self.0.push(row);
        Ok(())
    }
    fn sample(&mut self, _: &DecisionSample) -> Result<()> {
        panic!("diagnostic sample leak")
    }
}

#[test]
fn only_explicit_fallback_can_follow_the_sentinel_and_hash_drift_stops() {
    let key = case(B, 0, true);
    let mut u = native::unrestricted(&key).unwrap();
    reference::check_transcript(&u).unwrap();
    let end = u.turns[0].orders.pop().unwrap();
    assert_eq!(end.action, Action::EndTurn);
    u.turns[0].after_ai = end.before.clone();
    u.turns[0].fallback = true;
    // Relabelling the real teacher end preserves the final board and log,
    // but disagrees with its proposal. Check this without another reset.
    assert!(reference::check_transcript(&u)
        .unwrap_err()
        .to_string()
        .contains("proposal"));
    let old_proposal = u.turns[0].proposal.replace(end.before.clone());
    let old_counts = u.detail.counters.clone();
    let old_coverage = u.coverage.clone();
    *u.detail.counters.get_mut("ai_fallbacks").unwrap() += 1;
    *u.coverage.requested.get_mut("end_turn").unwrap() -= 1;
    *u.coverage.covered.get_mut("end_turn").unwrap() -= 1;
    u.coverage.decisions -= 1;
    for field in ["replay_requested", "replay_applied"] {
        assert!(reference::check_transcript(&u)
            .unwrap_err()
            .to_string()
            .contains(field));
        *u.detail.counters.get_mut(field).unwrap() -= 1;
    }
    reference::check_transcript(&u).unwrap();
    // Even with consistent request accounting, an unmarked end stalls.
    u.turns[0].fallback = false;
    *u.detail.counters.get_mut("ai_fallbacks").unwrap() -= 1;
    let mut missing = Events::default();
    let early = reference::scripted(&u, &mut missing);
    u.turns[0].fallback = true;
    *u.detail.counters.get_mut("ai_fallbacks").unwrap() += 1;
    let valid = reference::scripted(&u, &mut Events::default());
    u.turns[0].proposal = old_proposal;
    u.detail.counters = old_counts;
    u.coverage = old_coverage;
    u.turns[0].fallback = false;
    u.turns[0].after_ai = end.after.clone();
    u.turns[0].orders.push(end);
    u.turns[0].orders[0].before.game ^= 1;
    let mut pre = Events::default();
    let bad_pre = reference::scripted(&u, &mut pre);
    u.turns[0].orders[0].before.game ^= 1;
    u.turns[0].orders[0].after.log ^= 1;
    let mut post = Events::default();
    let bad_post = reference::scripted(&u, &mut post);
    u.turns[0].orders[0].after.log ^= 1;
    let last = u.turns.iter().rposition(|t| t.seat == key.seat).unwrap();
    u.turns[last].orders.last_mut().unwrap().after.game ^= 1;
    let mut final_order = Events::default();
    let bad_final = reference::scripted(&u, &mut final_order);
    u.turns[last].orders.last_mut().unwrap().after.game ^= 1;
    u.turns[0].orders[0].action = Action::EndTurn;
    let mut stale = Events::default();
    let changed = reference::scripted(&u, &mut stale);
    assert!(early.is_err() && bad_pre.is_err() && bad_post.is_err() && changed.is_err());
    assert!(bad_final.is_err());
    assert!(final_order.0.last().unwrap()["error"]
        .as_str()
        .unwrap()
        .contains("post-state"));
    let event = stale.0.last().unwrap();
    assert_eq!(event["decision"], 0);
    assert_eq!(
        event["before"], event["after"],
        "stop before executing a changed request"
    );
    let valid = valid.unwrap();
    assert_eq!(valid.ttm_detail.counters["teacher_fallbacks"], 1);
    assert_eq!(
        valid.ttm_detail.counters["requested"],
        valid.native_detail.counters["replay_requested"]
    );
    for (events, reason) in [(missing, "sentinel"), (pre, "pre"), (post, "post")] {
        let last = events.0.last().unwrap();
        assert!(last["error"].as_str().unwrap().contains(reason), "{last}");
        if reason == "pre" {
            assert_eq!(last["decision"], 0);
        }
    }
}

#[test]
fn unallocated_and_changed_designs_fail_before_any_start() {
    let input = input();
    let mut plan = handler("reference").unwrap().require().unwrap()(&input)
        .unwrap()
        .remove(1);
    let mut key = case(A, 0, false);
    plan.design.study = key.study;
    plan.design.config.max_turns = key.max_turns;
    plan.design.config.order_cap = 64;
    assert!((plan.run)(&key, &plan.design, &mut std::io::sink()).is_err());
    key.seed = 100124;
    assert!(reference::evaluate(&key, "E-exact", &mut std::io::sink()).is_err());
    key.seed = A;
    assert!(reference::evaluate(&key, "unregistered", &mut std::io::sink()).is_err());
}

#[test]
fn short_deterministic_both_modes_both_seats_and_all_variants() {
    let input = input();
    let plans = handler("reference").unwrap().require().unwrap()(&input).unwrap();
    let variants = plans
        .into_iter()
        .map(|mut plan| {
            plan.design.study = Study::Engineering;
            plan.design.config.max_turns = 3;
            plan.seeds = vec![A];
            (
                plan.run,
                input
                    .resolve(input.protocol.initializer.clone(), plan)
                    .unwrap(),
            )
        })
        .collect::<Vec<_>>();
    let mut cases = vec![];
    for fog in [false, true] {
        for seat in [0, 1] {
            let key = case(A, seat, fog);
            for (run, spec) in &variants {
                let mut events = Events::default();
                let result = run(&key, &spec.design, &mut events);
                cases.push((key.clone(), spec, result, events));
            }
        }
    }
    let mut shards = std::collections::BTreeMap::<String, Vec<u8>>::new();
    let mut misses = 0;
    let mut controls = vec![];
    for (key, spec, result, events) in cases {
        let design = &spec.design;
        let outcome = result.unwrap();
        eprintln!(
            "av2_reference outcome {}",
            json!({"key":key,"variant":design.variant,"outcome":outcome})
        );
        outcome.validate(&key, design).unwrap();
        let shard = shards.entry(design.variant.clone()).or_default();
        serde_json::to_writer(
            &mut *shard,
            &OutcomeRow {
                schema: OUTCOME.into(),
                key: key.clone(),
                variant: design.variant.clone(),
                executor: design.executor.clone(),
                run_sha256: digest(spec).unwrap(),
                outcome: outcome.clone(),
            },
        )
        .unwrap();
        shard.push(b'\n');
        if key.seat == 1 && key.fog_honest {
            validate_shard(spec, &input.split, A, shard).unwrap();
        }
        let arm = &outcome.ttm_detail;
        assert_eq!((arm.end_cause.as_str(), outcome.ttm.turn), ("turn_cap", 4));
        assert!(arm.snapshots.iter().all(|s| s.terminal && !s.at_risk));
        assert_eq!((arm.caps, arm.overflows), (0, 0));
        assert_eq!(
            arm.branching.iter().map(|(_, count)| count).sum::<u64>(),
            outcome.coverage.decisions
        );
        assert_eq!(outcome.coverage.requested["end_turn"], 3);
        assert_eq!(outcome.coverage.covered["end_turn"], 3);
        assert_eq!(
            outcome.coverage.requested.values().sum::<u64>(),
            arm.counters["requested"]
        );
        if design.variant == "E0" {
            assert!(same_summary(&outcome.native, &outcome.ttm));
            for field in ["replay_requested", "replay_applied"] {
                assert_eq!(
                    arm.counters["requested"],
                    outcome.native_detail.counters[field]
                );
            }
            assert_eq!(arm.counters["sentinels"], 3);
            assert_eq!(
                arm.counters["aligned_orders"],
                arm.counters["successful_orders"]
            );
            assert_eq!(arm.counters["verified_orders"], outcome.coverage.decisions);
            controls.push(outcome.native.clone());
        } else {
            assert!(same_summary(controls.last().unwrap(), &outcome.native));
            let exact = arm.counters["exact_applied"];
            let skipped = arm
                .counters
                .get("skipped_exact")
                .copied()
                .unwrap_or_default();
            assert_eq!(exact + skipped, arm.counters["requested"]);
            if design.variant.contains('+') {
                assert_eq!(arm.counters["log_equal"], 1);
                assert_eq!(arm.counters["move_to_arrived"], 1);
            } else {
                assert_eq!(arm.counters["log_equal"], 0);
                assert_eq!(
                    arm.counters["unlisted"],
                    arm.counters["unlisted_executable"]
                );
                assert_eq!(arm.counters["unlisted"], skipped);
                assert_eq!(
                    arm.counters["aligned_orders"],
                    if key.seat == 0 { 2 } else { 7 }
                );
                if design.variant.ends_with("-expanded") {
                    assert_eq!(arm.counters["expansion_steps"], 1);
                    assert_eq!(arm.counters["expansion_arrivals"], 1);
                    assert_eq!(arm.counters["pre_advance_arrivals"], 1);
                    assert_eq!(outcome.coverage.covered["move_to"], 1);
                    assert_eq!(exact + 1, arm.counters["requested"]);
                    assert!(events
                        .0
                        .iter()
                        .any(|e| e["status"] == "expansion_step" && e["index"].is_number()));
                } else {
                    assert!(!arm.counters.contains_key("expansion_steps"));
                    assert!(!outcome.coverage.covered.contains_key("move_to"));
                }
            }
        }
        assert!(!events.0.is_empty());
        for (sequence, row) in events.0.iter().enumerate() {
            let event: Event = serde_json::from_value(row.clone()).unwrap();
            assert_eq!(event.sequence, sequence as u64);
            assert_eq!(event.arm, design.variant);
            assert_eq!(event.key, key);
            assert!(event.index.is_none_or(|i| i < event.prefix_len));
            if event.status == "first_log_difference"
                && matches!(event.source, Source::LearnerAttempt)
            {
                assert!(event.index.is_some());
                assert_eq!(event.refused, Some(false));
            }
            if event.status == "unlisted" {
                misses += 1;
                assert!(matches!(event.action, Some(Action::MoveTo { .. })));
                assert!(!event.units.is_empty(), "missing replay effect");
                assert!(event.resources.iter().any(|c| c.field == "clone_apply"
                    && c.after["real"]["error"].is_null()
                    && c.after["real"]["raw_rank"].is_null()));
            }
        }
        assert!(events.0.last().unwrap()["end_cause"].is_string());
    }
    assert_eq!(
        misses, 16,
        "E and F have one first MoveTo gap per case in both passes"
    );
}
