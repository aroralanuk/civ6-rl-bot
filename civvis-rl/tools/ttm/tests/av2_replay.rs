//! Guarded engineering fixture for the lab-only Task 29 U executor.
#![cfg(feature = "v2-lab")]

#[path = "support/av2_endpoint.rs"]
mod av2_endpoint;
#[path = "support/av2_founding.rs"]
mod av2_founding;

use civvis::ai::{AdvancedAi, Ai, BasicAi};
use civvis::game::{Action, Game};
use civvis::name::Name;
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::hash;
use civvis_ttm::lab::interventions::batch::Proposal;
use civvis_ttm::lab::interventions::episode::on_fixture;
use civvis_ttm::lab::interventions::replay::ReplayFilter;
use civvis_ttm::lab::interventions::teacher::ReplayTeacher;
use civvis_ttm::lab::native::{finish_seat, replay_turn, Fingerprint};
use civvis_ttm::lab::protocol::{CaseKey, Study};
use serde_json::Value;

fn control(name: &str) -> ReplayFilter {
    let plan: Value = serde_json::from_str(include_str!("fixtures/av2_screen1.json")).unwrap();
    serde_json::from_value(plan["variants"][name].clone()).unwrap()
}

fn select(game: &Game, test: impl Fn(&Action) -> bool) -> Action {
    game.legal_actions(0).into_iter().find(test).unwrap()
}

// Independently fork the stock teacher over three seat-turns. Compare
// every request and actual board with the previously verified U replay.
fn teacher_round_trip(initial: &Game, seat: usize) -> Value {
    let mut actual = initial.clone();
    let mut expected = initial.clone();
    let mut teacher = ReplayTeacher::new(seat, control("U")).unwrap();
    let mut original: Box<dyn Ai + Send> = Box::new(AdvancedAi::new());
    original.set_fog_honest(true);
    let mut opponents = [BasicAi::new(), BasicAi::new()];
    let mut opponent = |actual: &mut Game, expected: &mut Game| {
        for (ai, game) in opponents.iter_mut().zip([&mut *actual, &mut *expected]) {
            assert_eq!(game.current, 1 - seat);
            ai.take_turn(game, 1 - seat);
            finish_seat(game, 1 - seat).unwrap();
        }
        assert_eq!(
            Fingerprint::of(actual, seat),
            Fingerprint::of(expected, seat)
        );
    };
    let mut requests = 0;
    let mut progress = 0;
    for turn in 1..=3 {
        if seat == 1 {
            opponent(&mut actual, &mut expected);
        }
        assert_eq!((actual.turn, actual.current), (turn, seat));
        let mut next = original.fork().unwrap();
        let mut proposal = expected.clone();
        next.take_turn(&mut proposal, seat);
        original = next;
        let orders = replay_turn(&mut expected, &proposal, seat).unwrap();
        requests += orders.len() as u64;
        progress += orders.iter().filter(|o| o.move_to_advanced).count() as u64;
        let result = teacher.play(&mut actual).unwrap();
        assert_eq!(result.proposal, Fingerprint::of(&proposal, seat));
        assert_eq!(result.after_ai, Fingerprint::of(&expected, seat));
        assert_eq!(result.fallback, finish_seat(&mut expected, seat).unwrap());
        assert_eq!(result.batch.end_turn_alive, Some([true, true, false]));
        assert!(result
            .batch
            .requests
            .iter()
            .map(|r| &r.requested)
            .eq(orders.iter().map(|o| &o.action)));
        let end = Fingerprint::of(&expected, seat);
        assert!(teacher.play(&mut actual).is_err());
        assert_eq!(Fingerprint::of(&actual, seat), end);
        assert_eq!(teacher.totals.coverage.turns, u64::from(turn));
        assert_eq!(teacher.totals.coverage.decisions, requests);
        assert_eq!(teacher.totals.coverage.move_to_progress, progress);
        assert_eq!(teacher.totals.counters["replay_applied"], requests);
        assert_eq!(teacher.totals.counters["replay_requested"], requests);
        assert_eq!(teacher.totals.counters["replay_refusals"], 0);
        assert_eq!(teacher.totals.counters["replay_skips"], 0);
        assert_eq!(
            teacher.totals.coverage.requested,
            teacher.totals.coverage.covered
        );
        if seat == 0 {
            opponent(&mut actual, &mut expected);
        }
    }
    assert!(requests > 3);
    assert!(teacher.play(&mut actual).is_err());
    let end = Fingerprint::of(&actual, seat);
    let key = CaseKey {
        study: Study::Engineering,
        seed: 100123,
        seat,
        fog_honest: true,
        replicate: 0,
        opponent_seed_salt: 0,
        opp: SeatKind::Basic,
        free_cities: SeatKind::Basic,
        max_turns: 3,
    };
    let origin = Fingerprint::of(initial, seat);
    let mut seen = 0;
    let result = on_fixture(
        &key,
        initial,
        &origin,
        control("U"),
        |before, turn, after| {
            seen += 1;
            assert_eq!(turn.batch.history.turn, seen);
            assert_eq!(turn.batch.history.seat, seat);
            assert_eq!(
                turn.proposal.log_len - before.log_len,
                turn.batch.requests.len()
            );
            assert_eq!(
                after.log_len - turn.after_ai.log_len,
                usize::from(turn.fallback)
            );
            let receipt = turn.receipt(before, after);
            assert!(receipt.get("end_turn_alive").is_none());
            assert_eq!(receipt["history"], serde_json::json!(turn.batch.history));
            Ok(())
        },
    )
    .unwrap();
    assert_eq!(seen, 3);
    assert_eq!(result.before_finalization, end);
    hash::finish_turn_cap(&mut actual, true);
    assert_eq!(result.terminal, Fingerprint::of(&actual, seat));
    assert_eq!(result.terminal.log, end.log);
    assert_eq!(
        (
            result.summary.turn,
            result.summary.winner,
            result.summary.verdict
        ),
        (4, None, 2)
    );
    assert_eq!(result.detail.turns, 3);
    assert_eq!(result.detail.end_cause, "turn_cap");
    assert_eq!(result.detail.counters["ai_turns"], 6);
    assert_eq!(result.detail.counters["judge_batches"], 6);
    assert_eq!(
        result.detail.counters["successful_orders"],
        end.log_len as u64
    );
    assert_eq!(result.detail.counters["replay_requested"], requests);
    assert_eq!(result.coverage.move_to_progress, progress);
    assert_eq!(result.coverage.requested, teacher.totals.coverage.requested);
    for s in &result.detail.snapshots {
        assert!(s.terminal && !s.at_risk);
        assert_eq!(s.cities, result.summary.cities);
        assert_eq!(s.power, result.summary.power);
        assert_eq!(s.score, result.summary.score);
        assert_eq!(s.spend, result.detail.spend);
    }
    let mut missing = 0;
    let filtered = on_fixture(
        &key,
        initial,
        &origin,
        control("U-without-Q"),
        |_, turn, _| {
            for request in &turn.batch.requests {
                if matches!(request.requested, Action::Produce { .. }) {
                    assert!(request.attempts.is_empty());
                    assert_eq!(request.reason, "family");
                    missing += 1;
                }
            }
            Ok(())
        },
    )
    .unwrap();
    assert!(missing > 0);
    assert_eq!(filtered.detail.counters["replay_skips"], missing);
    assert_eq!(filtered.coverage.requested["produce"], missing);
    assert!(!filtered.coverage.covered.contains_key("produce"));
    assert_ne!(filtered.terminal.log, result.terminal.log);
    assert_eq!(
        filtered.detail.counters["successful_orders"],
        filtered.terminal.log_len as u64
    );
    assert_eq!(Fingerprint::of(initial, seat), origin);
    let reject = |key: &CaseKey, fp: &Fingerprint| {
        assert!(on_fixture(key, initial, fp, control("U"), |_, _, _| panic!(
            "invalid fixture was run"
        ))
        .is_err());
    };
    reject(&key, &end);
    reject(
        &CaseKey {
            fog_honest: false,
            ..key.clone()
        },
        &origin,
    );
    reject(
        &CaseKey {
            study: Study::C,
            ..key.clone()
        },
        &origin,
    );
    reject(
        &CaseKey {
            seed: 100139,
            ..key
        },
        &origin,
    );
    eprintln!(
        "av2_replay verdict {}",
        serde_json::json!({"seat":seat,"summary":result.summary,
        "game":format!("{:016x}", result.terminal.game),"turns":result.detail.turns,
        "judge_batches":result.detail.counters["judge_batches"],"spend":result.detail.spend})
    );
    serde_json::json!({"seat":seat, "requests":requests, "progress":progress,
        "turns":teacher.totals.coverage.turns, "log_len":end.log_len,
        "log":format!("{:016x}",end.log),"game":format!("{:016x}",end.game)})
}

/// Hold funding, city, prefix length and purchase tuple fixed. A guard
/// leaving is necessary here but insufficient with a military queue front.
/// Re-query the decision view on every copy before attempting the same buy.
fn slot_controls(game: &Game, city: u32, buy: &Action, leave: &Action, quote: f64) {
    use civvis::game::Item;
    let initial = game.player_decision_view(0);
    let research = select(&initial, |a| matches!(a, Action::Research { .. }));
    // Rome starts with the Monument. This opening has no building
    // alternative. A Builder is a production order in the civilian layer.
    assert!(initial.cities[&city]
        .buildings
        .iter()
        .any(|n| *n == "monument"));
    assert!(!initial.legal_actions(0).iter().any(
        |a| matches!(a, Action::Produce { city: id, item: Item::Building { .. } } if *id == city)
    ));
    let production = |kind: &str| {
        let order = Action::Produce {
            city,
            item: Item::Unit {
                unit: Name::new(kind),
            },
        };
        assert!(
            initial.legal_actions(0).contains(&order),
            "missing {kind} production"
        );
        order
    };
    let build = production("builder");
    let train = production("warrior");
    let start = Fingerprint::of(game, 0);
    for (blocked_by_queue, production) in [(false, &build), (true, &train)] {
        for (cleared, second) in [(false, &research), (true, leave)] {
            let mut branch = game.clone();
            for order in [production, second] {
                assert!(branch
                    .player_decision_view(0)
                    .legal_actions(0)
                    .contains(order));
                branch.apply(0, order).unwrap();
            }
            let view = branch.player_decision_view(0);
            assert_eq!(branch.log.len(), game.log.len() + 2);
            assert_eq!((view.turn, view.current), (game.turn, 0));
            assert_eq!(view.players[0].gold, initial.players[0].gold);
            let Action::Produce { item, .. } = production else {
                unreachable!()
            };
            assert_eq!(view.cities[&city].queue.first(), Some(item));
            assert_eq!(view.unit_ids_at(view.cities[&city].pos).is_empty(), cleared);
            let eligible = cleared && !blocked_by_queue;
            assert_eq!(view.legal_actions(0).contains(buy), eligible);
            assert_eq!(view.purchase_quote(0, buy), eligible.then_some(quote));
            let before = Fingerprint::of(&branch, 0);
            let actual = branch.apply(0, buy);
            assert_eq!(actual.is_ok(), eligible);
            if eligible {
                assert_eq!(branch.players[0].gold, view.players[0].gold - quote);
                assert_eq!(
                    branch.player_unit_ids(0).len(),
                    view.player_unit_ids(0).len() + 1
                );
            } else {
                assert_eq!(Fingerprint::of(&branch, 0), before);
            }
        }
    }
    assert_eq!(Fingerprint::of(game, 0), start);
}

// Engineering-only intervention with staged gold. All menu queries for this
// chain use the current player view. Birth and debit are evaluator checks.
fn purchase_deployment(game: &Game, city: u32, buy: &Action) {
    let center = game.cities[&city].pos;
    let initial = game.player_decision_view(0);
    let mut blocked = game.clone();
    assert!(initial.purchase_quote(0, buy).is_none());
    assert!(!initial.legal_actions(0).contains(buy));
    assert!(blocked.apply(0, buy).is_err());
    assert_eq!(Fingerprint::of(&blocked, 0), Fingerprint::of(game, 0));

    let leave = select(&initial, |a| {
        matches!(a, Action::Move {unit, ..}
        if initial.units[unit].pos == center && initial.units[unit].kind == "warrior")
    });
    let mut proposal = Proposal::fork(game).unwrap();
    proposal.apply(0, &leave).unwrap();
    let open = proposal.board().player_decision_view(0);
    assert!(open.legal_actions(0).contains(buy));
    let cost = open.purchase_quote(0, buy).unwrap();
    assert!(cost > 0. && cost <= open.players[0].gold);
    slot_controls(game, city, buy, &leave, cost);
    let funds = proposal.board().players[0].gold;
    proposal.apply(0, buy).unwrap();
    let fresh = proposal.board().player_decision_view(0);
    let ids: Vec<_> = fresh
        .player_unit_ids(0)
        .into_iter()
        .filter(|id| !open.units.contains_key(id))
        .collect();
    let [unit] = ids[..] else {
        panic!("expected one visible birth")
    };
    assert_eq!(fresh.units[&unit].pos, center);
    assert_eq!(fresh.units[&unit].kind, "warrior");
    let deploy = select(&fresh, |a| {
        matches!(a, Action::Move { unit: id, to }
        if *id == unit && initial.player_can_see(0, *to) && fresh.wdist(center,*to) == 1
            && fresh.unit_ids_at(*to).is_empty())
    });
    let Action::Move { to, .. } = deploy else {
        unreachable!()
    };
    proposal.apply(0, &deploy).unwrap();

    let mut actual = game.clone();
    let result = control("U").apply_batch(&mut actual, &proposal, 0).unwrap();
    assert_eq!(result.history.orders, 3);
    assert!(result.history.refused.is_empty());
    assert_eq!(actual.units[&unit].owner, 0);
    assert_eq!(actual.units[&unit].pos, to);
    assert_eq!(actual.players[0].gold, funds - cost);
    assert_eq!(
        Fingerprint::of(&actual, 0),
        Fingerprint::of(proposal.board(), 0)
    );

    let mut omitted = game.clone();
    let failed = control("U-without-P")
        .apply_batch(&mut omitted, &proposal, 0)
        .unwrap();
    assert_eq!(failed.history.orders, 2);
    assert_eq!(failed.requests[1].reason, "family");
    assert_eq!(failed.history.refused, std::slice::from_ref(&deploy));
    assert!(!omitted.units.contains_key(&unit));
    assert_eq!(omitted.players[0].gold, funds);
    assert_eq!(omitted.log.len(), game.log.len() + 1);

    // Put the last Free Cities settler on the deployment tile. Only the
    // purchased warrior can take it. Both replays close the same proposal.
    let mut stage = game.clone();
    stage.players[2].alive = true;
    let settler = stage
        .units
        .values_mut()
        .find(|u| u.owner == 1 && u.kind == "settler")
        .unwrap();
    settler.owner = 2;
    settler.pos = to;
    let stage = stage.player_decision_view(0); // rebuild occupancy
    assert!(stage.players[2].alive && stage.player_city_ids(2).is_empty());
    let mut capture = Proposal::fork(&stage).unwrap();
    for action in [&leave, buy, &deploy, &Action::EndTurn] {
        capture.apply(0, action).unwrap();
    }
    assert!(!capture.board().players[2].alive);
    for (variant, eligible) in [("U", false), ("U-without-P", true)] {
        let mut replay = stage.clone();
        let batch = control(variant)
            .apply_batch(&mut replay, &capture, 0)
            .unwrap();
        assert_eq!(replay.log.last(), Some(&(0, Action::EndTurn)));
        assert_eq!(batch.end_turn_alive, Some([true, true, eligible]));
    }
    eprintln!(
        "av2_replay deployment {}",
        serde_json::json!({
            "staged_gold":true, "leave":leave, "purchase":buy, "gold_before":funds,
            "quote":cost, "gold_after":actual.players[0].gold, "deploy":deploy,
            "birth":unit, "origin":center, "arrival":actual.units[&unit].pos,
            "skipped_purchase_refusal":failed.requests[2].attempts[0].error,
        })
    );
}

// Reuse the opening. Changing the world label on a disposable board
// isolates provenance without generating another map.
fn batch_boundaries(game: &Game) {
    assert_eq!(game.log.len(), 0);
    let mut foreign = game.clone();
    foreign.seed = 100139;
    assert_ne!(game.seed, foreign.seed);
    let mut proposal = Proposal::fork(&foreign).unwrap();
    proposal.apply(0, &Action::EndTurn).unwrap();
    let refuses_foreign = ["U", "U-no-endpoints"].map(|variant| {
        let mut actual = game.clone();
        let rejected = control(variant)
            .apply_batch(&mut actual, &proposal, 0)
            .is_err();
        rejected && Fingerprint::of(&actual, 0) == Fingerprint::of(game, 0)
    });

    let mut other = game.clone();
    other.players[0].gold += 1.;
    let mut wrong_state = Proposal::fork(&other).unwrap();
    wrong_state.apply(0, &Action::EndTurn).unwrap();
    let mut actual = game.clone();
    assert!(control("U")
        .apply_batch(&mut actual, &wrong_state, 0)
        .is_err());
    assert_eq!(Fingerprint::of(&actual, 0), Fingerprint::of(game, 0));

    // Both paths start with a live warrior adjacent to the rival's last
    // settler. The winning step reaches its target before the game stops.
    let mut stage = game.clone();
    let unit = stage
        .units
        .values()
        .find(|u| u.owner == 0 && u.kind == "warrior")
        .unwrap()
        .id;
    let settler = stage
        .units
        .values()
        .find(|u| u.owner == 1 && u.kind == "settler")
        .unwrap()
        .id;
    let Action::Move { to, .. } = select(
        &stage,
        |a| matches!(a, Action::Move{ unit: id, to } if *id == unit && stage.unit_ids_at(*to).is_empty()),
    ) else {
        unreachable!()
    };
    stage.units.get_mut(&settler).unwrap().pos = to;
    stage.at_war.insert((0, 1));
    // Rebuild occupancy and restrict the fixture to visible information.
    let start = stage.player_decision_view(0);
    assert!(start.unit_ids_at(to).contains(&settler));
    assert!(start.legal_actions(0).contains(&Action::Move { unit, to }));
    let endpoint = Action::MoveTo { unit, to };
    let mut plan = Proposal::fork(&start).unwrap();
    plan.apply(0, &endpoint).unwrap();
    assert_eq!(plan.board().winner, Some(0));
    let mut stop = "";
    let mut arrivals = 0;
    for variant in ["U", "U-no-endpoints"] {
        let mut actual = start.clone();
        let filter = control(variant);
        let batch = filter.apply_batch(&mut actual, &plan, 0).unwrap();
        assert_eq!(actual.winner, Some(0));
        assert_eq!(batch.end_turn_alive, None);
        let [request] = batch.requests.as_slice() else {
            panic!("expected one endpoint")
        };
        assert_eq!(request.attempts.len(), 1);
        assert!(request.attempts[0].error.is_none());
        let effect = request.movement.as_ref().unwrap();
        assert!(effect.moved && effect.advanced && effect.arrived);
        assert_eq!(effect.to, Some(to));
        assert!(filter
            .select(&actual, &batch.history, &Action::EndTurn)
            .action()
            .is_none());
        if variant == "U-no-endpoints" {
            let mut totals = civvis_ttm::lab::interventions::teacher::Totals::default();
            totals.record(&batch);
            arrivals = totals
                .counters
                .get("expanded_arrivals")
                .copied()
                .unwrap_or(0);
            stop = request.reason;
        }
    }

    // A linked settler can afford only one step of the leader's path.
    // Accept the logged direct order but retain its actual short effect.
    let mut short = game.clone();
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
        .find(|&p| short.wdist(short.units[&unit].pos, p) == 2)
        .unwrap();
    let mut plan = Proposal::fork(&short).unwrap();
    plan.apply(0, &Action::MoveTo { unit, to: far }).unwrap();
    let batch = control("U").apply_batch(&mut short, &plan, 0).unwrap();
    let effect = batch.requests[0].movement.as_ref().unwrap();
    assert!(effect.moved && effect.advanced && !effect.arrived);
    let mut totals = civvis_ttm::lab::interventions::teacher::Totals::default();
    totals.record(&batch);
    assert_eq!(totals.counters["direct_short"], 1);
    assert_eq!(totals.coverage.covered["move_to"], 1);
    assert_eq!(
        (refuses_foreign, stop, arrivals),
        ([true, true], "arrived", 1)
    );
}

#[test]
fn same_requests_distinguish_omitted_purchase_stale_actor_and_live_tail() {
    let cfg = EnvConfig {
        max_turns: 3,
        ..EnvConfig::micro_duel()
    };
    eprintln!("av2_replay start 100123 fixture");
    let mut game = cfg.build(100123).unwrap();
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    batch_boundaries(&game);
    av2_founding::check(&game);
    av2_endpoint::check(&game, &cfg);
    assert!(ReplayTeacher::new(2, control("U")).is_err());
    let parity = [0, 1].map(|seat| teacher_round_trip(&game, seat));
    eprintln!("av2_replay parity {}", serde_json::json!(parity));
    let found = select(&game, |a| matches!(a, Action::FoundCity { .. }));
    game.apply(0, &found).unwrap();
    game.players[0].gold += 100000.;
    let city = game.player_city_ids(0)[0];
    let buy = Action::Buy {
        city,
        unit: Name::new("warrior"),
        formation: 0,
        currency: "gold".into(),
    };
    purchase_deployment(&game, city, &buy);

    // Free the military slot using an actual offered step. The proposal
    // contains a MoveTo to precisely that destination.
    let Action::Move { unit, to } = select(&game, |a| matches!(a, Action::Move { .. })) else {
        unreachable!()
    };
    let mut plan = Proposal::fork(&game).unwrap();
    let endpoint = Action::MoveTo { unit, to };
    plan.apply(0, &endpoint).unwrap();
    assert_eq!(plan.board().units[&unit].pos, to);
    plan.apply(0, &buy).unwrap();
    let newborn = *plan
        .board()
        .units
        .keys()
        .find(|id| !game.units.contains_key(id))
        .unwrap();
    let fortify = Action::Fortify { unit: newborn };
    plan.apply(0, &fortify).unwrap();
    let first = select(plan.board(), |a| matches!(a, Action::Produce { .. }));
    plan.apply(0, &first).unwrap();
    let second = select(plan.board(), |a| {
        matches!(a, Action::Produce { .. }) && *a != first
    });
    plan.apply(0, &second).unwrap();
    let end = Action::EndTurn;
    plan.apply(0, &end).unwrap();
    let prefix = game.log.len();

    // Unmodified U must retain the older independent replay down to the
    // log and full diagnostic fingerprints. Never count fallback as a request.
    let mut expected = game.clone();
    replay_turn(&mut expected, plan.board(), 0).unwrap();
    let mut actual = game.clone();
    let full = control("U").apply_batch(&mut actual, &plan, 0).unwrap();
    assert_eq!(Fingerprint::of(&actual, 0), Fingerprint::of(&expected, 0));
    assert_eq!(full.requests.len(), 6);
    assert_eq!(full.history.orders, 6);
    assert!(full.history.refused.is_empty());
    assert_eq!(full.history.produced, [city, city]);
    assert!(!finish_seat(&mut actual, 0).unwrap());

    let mut omitted = game.clone();
    let filtered = control("U-without-P")
        .apply_batch(&mut omitted, &plan, 0)
        .unwrap();
    assert_eq!(filtered.requests.len(), 6);
    assert_eq!(filtered.requests[1].requested, buy);
    assert_eq!(filtered.requests[1].reason, "family");
    assert!(filtered.requests[1].attempts.is_empty());
    assert_eq!(filtered.requests[2].attempts[0].action, fortify);
    assert!(filtered.requests[2].attempts[0].error.is_some());
    let mut totals = civvis_ttm::lab::interventions::teacher::Totals::default();
    totals.record(&filtered);
    assert_eq!(totals.counters["replay_requested"], 6);
    assert_eq!(totals.counters["replay_skips"], 1);
    assert_eq!(totals.counters["replay_refusals"], 1);
    assert_eq!(totals.counters["replay_applied"], 4);
    assert_eq!(totals.coverage.refusals, [(1, fortify.clone())]);
    assert_eq!(totals.coverage.decisions, 5);
    assert_eq!(totals.coverage.covered.values().sum::<u64>(), 4);
    assert_eq!(filtered.history.refused, [fortify]);
    assert_eq!(filtered.history.orders, 5);
    assert_eq!(filtered.history.produced, [city, city]);
    assert_eq!(omitted.log.len(), prefix + 4);
    assert_eq!(omitted.log.last(), Some(&(0, Action::EndTurn)));
    assert!(!omitted.units.contains_key(&newborn));
    assert!(!finish_seat(&mut omitted, 0).unwrap());

    let mut queued = game.clone();
    let q = control("U-queue")
        .apply_batch(&mut queued, &plan, 0)
        .unwrap();
    assert_eq!(q.history.produced, [city]);
    assert_eq!(q.requests[4].reason, "repeat_city");
    assert_eq!(queued.log.len(), prefix + 5);

    let mut expanded = game.clone();
    let path = control("U-no-endpoints")
        .apply_batch(&mut expanded, &plan, 0)
        .unwrap();
    assert_eq!(path.requests[0].requested, endpoint);
    assert_eq!(path.requests[0].reason, "arrived");
    assert_eq!(path.requests[0].attempts.len(), 1);
    assert_eq!(
        path.requests[0].attempts[0].action,
        Action::Move { unit, to }
    );
    assert!(path.history.refused.is_empty());
    assert_eq!(path.history.orders, 6);
    let mut totals = civvis_ttm::lab::interventions::teacher::Totals::default();
    totals.record(&path);
    assert_eq!(totals.coverage.covered["move_to"], 1);
    assert_eq!(totals.coverage.move_to_progress, 1);
    assert_eq!(totals.counters["expanded_steps"], 1);
    assert_eq!(totals.counters["expanded_arrivals"], 1);

    // Reject a proposal from the wrong seat or one that includes a
    // successful opponent order before changing any actual state.
    let mut invalid = game.clone();
    let before = Fingerprint::of(&invalid, 0);
    assert!(control("U").apply_batch(&mut invalid, &plan, 1).is_err());
    let mut unlogged = game.clone();
    unlogged.players[0].gold += 1.;
    let prior = Fingerprint::of(&unlogged, 0);
    assert!(control("U").apply_batch(&mut unlogged, &plan, 0).is_err());
    assert_eq!(Fingerprint::of(&unlogged, 0), prior);
    let mut tail = Proposal::fork(&game).unwrap();
    for (actor, order) in omitted.log.since(prefix) {
        tail.apply(*actor, order).unwrap();
    }
    assert_eq!(
        Fingerprint::of(tail.board(), 0),
        Fingerprint::of(&omitted, 0)
    );
    assert!(control("U").apply_batch(&mut invalid, &tail, 0).is_ok());
    let after = Fingerprint::of(&invalid, 0);
    assert_ne!(after, before);
    assert!(control("U").apply_batch(&mut invalid, &plan, 0).is_err());
    assert_eq!(Fingerprint::of(&invalid, 0), after);
    let mut invalid = game.clone();
    assert_eq!(plan.board().current, 1);
    plan.apply(1, &end).unwrap();
    assert!(control("U-without-P")
        .apply_batch(&mut invalid, &plan, 0)
        .is_err());
    assert_eq!(Fingerprint::of(&invalid, 0), before);

    // Empty teacher batches keep the outer driver's fallback and judge
    // boundary separate from every counted request and attempt.
    let empty = control("U")
        .apply_batch(&mut invalid, &Proposal::fork(&game).unwrap(), 0)
        .unwrap();
    assert_eq!(empty.history.orders, 0);
    assert!(empty.requests.is_empty());
    assert_eq!(empty.end_turn_alive, None);
    assert!(finish_seat(&mut invalid, 0).unwrap());
    assert_eq!(invalid.log.len(), prefix + 1);

    // Force a revolt on seat 0's next upkeep. Free Cities becomes active
    // during the wrap, too late to take a turn in the closing round.
    invalid.cities.get_mut(&city).unwrap().loyalty = -100.;
    for fallback in [false, true] {
        let mut replay = invalid.clone();
        let mut proposal = Proposal::fork(&replay).unwrap();
        if !fallback {
            proposal.apply(1, &end).unwrap();
        }
        let mut batch = control("U").apply_batch(&mut replay, &proposal, 1).unwrap();
        assert_eq!(batch.end_turn_alive.is_none(), fallback);
        assert_eq!(batch.finish_seat(&mut replay).unwrap(), fallback);
        assert_eq!(batch.end_turn_alive, Some([true, true, false]));
        assert_eq!(batch.history.orders, u32::from(!fallback));
        assert_eq!((replay.turn, replay.current), (2, 0));
        assert!(replay.players[2].alive);
    }
}
