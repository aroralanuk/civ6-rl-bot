//! Guarded engineering fixture for the lab-only Task 29 U executor.
#![cfg(feature = "v2-lab")]

use civvis::game::{Action, Game};
use civvis::name::Name;
use civvis_env::config::EnvConfig;
use civvis_ttm::lab::interventions::replay::ReplayFilter;
use civvis_ttm::lab::native::{finish_seat, replay_turn, Fingerprint};
use serde_json::Value;

fn control(name: &str) -> ReplayFilter {
    let plan: Value = serde_json::from_str(include_str!("fixtures/av2_screen1.json")).unwrap();
    serde_json::from_value(plan["variants"][name].clone()).unwrap()
}

fn select(game: &Game, test: impl Fn(&Action) -> bool) -> Action {
    game.legal_actions(0).into_iter().find(test).unwrap()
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
    let mut proposal = game.clone();
    proposal.apply(0, &leave).unwrap();
    let open = proposal.player_decision_view(0);
    assert!(open.legal_actions(0).contains(buy));
    let cost = open.purchase_quote(0, buy).unwrap();
    assert!(cost > 0. && cost <= open.players[0].gold);
    let funds = proposal.players[0].gold;
    proposal.apply(0, buy).unwrap();
    let fresh = proposal.player_decision_view(0);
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
    assert_eq!(Fingerprint::of(&actual, 0), Fingerprint::of(&proposal, 0));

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
    let mut plan = game.clone();
    let endpoint = Action::MoveTo { unit, to };
    plan.apply(0, &endpoint).unwrap();
    assert_eq!(plan.units[&unit].pos, to);
    plan.apply(0, &buy).unwrap();
    let newborn = *plan
        .units
        .keys()
        .find(|id| !game.units.contains_key(id))
        .unwrap();
    let fortify = Action::Fortify { unit: newborn };
    plan.apply(0, &fortify).unwrap();
    let first = select(&plan, |a| matches!(a, Action::Produce { .. }));
    plan.apply(0, &first).unwrap();
    let second = select(&plan, |a| {
        matches!(a, Action::Produce { .. }) && *a != first
    });
    plan.apply(0, &second).unwrap();
    let end = Action::EndTurn;
    plan.apply(0, &end).unwrap();
    let prefix = game.log.len();

    // Unmodified U must retain the older independent replay down to the
    // log and full diagnostic fingerprints. Never count fallback as a request.
    let mut expected = game.clone();
    replay_turn(&mut expected, &plan, 0).unwrap();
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

    // Reject a proposal from the wrong seat or one that includes a
    // successful opponent order before changing any actual state.
    let mut invalid = game.clone();
    let before = Fingerprint::of(&invalid, 0);
    assert!(control("U").apply_batch(&mut invalid, &plan, 1).is_err());
    assert!(control("U").apply_batch(&mut invalid, &omitted, 0).is_ok());
    let after = Fingerprint::of(&invalid, 0);
    assert_ne!(after, before);
    assert!(control("U").apply_batch(&mut invalid, &plan, 0).is_err());
    assert_eq!(Fingerprint::of(&invalid, 0), after);
    let mut invalid = game.clone();
    assert_eq!(plan.current, 1);
    plan.apply(1, &end).unwrap();
    assert!(control("U-without-P")
        .apply_batch(&mut invalid, &plan, 0)
        .is_err());
    assert_eq!(Fingerprint::of(&invalid, 0), before);

    // Empty teacher batches keep the outer driver's fallback and judge
    // boundary separate from every counted request and attempt.
    let empty = control("U").apply_batch(&mut invalid, &game, 0).unwrap();
    assert_eq!(empty.history.orders, 0);
    assert!(empty.requests.is_empty());
    assert!(finish_seat(&mut invalid, 0).unwrap());
    assert_eq!(invalid.log.len(), prefix + 1);
}
