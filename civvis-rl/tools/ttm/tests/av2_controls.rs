#![cfg(feature = "v2-lab")]

use civvis::ai::{run_game_observed, AdvancedAi, Ai, BasicAi, RandomAi};
use civvis::game::{Action, Game};
use civvis_domination::verdict::{DominationJudge, TerminalVerdict};
use civvis_env::config::SeatKind::{Advanced, Basic, Random};
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::hash;
use civvis_env::plugin::{EndCause, JudgeState};
use civvis_env::seed::splitmix64;
use civvis_ttm::lab::controls::{self, same_summary};
use civvis_ttm::lab::handler;
use civvis_ttm::lab::native::{
    self, finish_seat, independent, native, replay_turn, unrestricted, Fingerprint,
};
use civvis_ttm::lab::protocol::*;
use civvis_ttm::lab::runner::{fixture, publish_map, resume_map, Inputs, Protocol};
use serde_json::json;
use std::fs;

// No game, files, or real campaign data. The protocol test harness also
// permits synthetic stamps for a dirty test build, never for the worker.
#[test]
fn controls_plan_is_exact_and_pure() {
    let mut build = BuildStamp::current().unwrap();
    build.clean = true;
    let (mut split, _) = fixture(build.clone()).unwrap();
    split.roles.dev = (10000..10050).collect();
    let mut input = Inputs {
        root: Default::default(),
        command: "controls".into(),
        workers: 1,
        split,
        protocol: Protocol::new(build.clone()),
    };
    let factory = handler("controls").unwrap().require().unwrap();
    let mut plans = factory(&input).unwrap();
    assert_eq!(plans.len(), 1);
    let spec = input.resolve(build, plans.pop().unwrap()).unwrap();
    assert_eq!(spec.command, "controls");
    assert_eq!(spec.seeds, input.split.roles.dev);
    assert_eq!(spec.design.study, Study::C);
    assert_eq!(spec.design.arms, ["N", "U"]);
    assert_eq!(spec.design.modes, [true]);
    let mut count = 0;
    for &seed in &spec.seeds {
        for (seat, key) in spec.keys(&input.split, seed).unwrap().iter().enumerate() {
            let cfg = key.config(&spec.design).unwrap();
            assert_eq!(key.seat, seat);
            assert_eq!(cfg.seats[seat], Advanced);
            assert_eq!(cfg.seats[1 - seat], Basic);
            assert_eq!(cfg.seats[2], Basic);
            assert!(cfg.opponents_fog_honest);
            assert_eq!((cfg.max_turns, cfg.opponent_seed_salt), (250, 0));
            count += 1;
        }
    }
    assert_eq!(count, 100);
    input.command = "reference".into();
    assert!(factory(&input).is_err());
    input.command = "controls".into();
    input.split.roles.dev.pop();
    assert!(factory(&input).is_err());
}

const A: u64 = 100_123;
const B: u64 = 100_139;

fn key(seed: u64, seat: usize, opp: SeatKind) -> CaseKey {
    let mut case = CaseKey {
        study: Study::Engineering,
        seed,
        seat,
        fog_honest: true,
        replicate: 0,
        opponent_seed_salt: 0,
        opp,
        free_cities: Basic,
        max_turns: 3,
    };
    if opp == Random {
        case.replicate = 2;
        case.opponent_seed_salt =
            (0xb1_u64 << 56 | seed << 8 | (seat as u64) << 4 | 2) ^ seed ^ (1 - seat as u64);
    }
    case
}

fn board(seed: u64) -> Game {
    assert!(matches!(seed, A | B));
    let cfg = EnvConfig {
        seats: vec![Advanced, Basic, Basic],
        ..EnvConfig::micro_duel()
    };
    eprintln!("av2_controls start {seed} fixture");
    let mut game = cfg.build(seed).unwrap();
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    game
}

fn found(game: &mut Game, seat: usize) {
    let unit = game
        .units
        .values()
        .find(|u| u.owner == seat && u.kind == "settler")
        .unwrap()
        .id;
    game.apply(seat, &Action::FoundCity { unit }).unwrap();
}

#[test]
fn fallback_and_elimination_are_native_seat_boundaries() {
    let mut game = board(B);
    assert!(finish_seat(&mut game, 0).unwrap());
    assert_eq!(game.log.last(), Some(&(0, Action::EndTurn)));
    assert!(!finish_seat(&mut game, 0).unwrap());
    game.players[1].alive = false;
    assert!(finish_seat(&mut game, 1).unwrap());
    assert_eq!(game.log.last(), Some(&(1, Action::EndTurn)));
    let seat = game.current;
    game.winner = Some(seat);
    assert!(!finish_seat(&mut game, seat).unwrap());
    game.winner = None;
    game.turn = game.max_turns + 1;
    hash::finish_turn_cap(&mut game, true);
    let mut judge = DominationJudge::default().start_episode(&game);
    judge.observe(&game, &[]);
    judge.end(&game, EndCause::TurnCap).unwrap();
    let facts = judge.terminal_facts().unwrap();
    assert_eq!(
        native::summary(&game, 1, facts).verdict,
        TerminalVerdict::MilitaryCapitalLoss as u32
    );
    assert_eq!(
        native::summary(&game, 0, facts).verdict,
        TerminalVerdict::DrawTurnCap as u32
    );
}

#[test]
fn capture_requires_matching_batch_not_just_a_winner() {
    let mut game = board(A);
    for seat in 0..2 {
        found(&mut game, seat);
        game.apply(seat, &Action::EndTurn).unwrap();
    }
    let city = game.player_city_ids(1)[0];
    let mut start = DominationJudge::default().start_episode(&game);
    start.observe(&game, &[]);
    game.cities.get_mut(&city).unwrap().owner = 0;
    game.winner = Some(0);
    for (actor, expected) in [
        (0, TerminalVerdict::MilitaryCapitalWin),
        (1, TerminalVerdict::PeacefulTransferEnd),
    ] {
        let mut state = start.clone();
        state.observe(&game, &[(actor, Action::KeepCity { city })]);
        state.end(&game, EndCause::Finished).unwrap();
        let facts = state.terminal_facts().unwrap();
        assert_eq!(native::summary(&game, 0, facts).verdict, expected as u32);
        let evidence: serde_json::Value = serde_json::from_str(&native::provenance(facts)).unwrap();
        assert_eq!(
            evidence["capital_changes"],
            json!([{"city":city, "from":1, "to":0,"military":actor==0}])
        );
    }
}

#[test]
fn non_log_write_is_witnessed_and_bad_or_omitted_orders_cannot_pass() {
    let start = board(A);
    let mut proposal = start.clone();
    found(&mut proposal, 0);
    proposal.players[0].gold += 19.;
    let mut real = start.clone();
    let orders = replay_turn(&mut real, &proposal, 0).unwrap();
    assert_eq!(orders.len(), 1);
    assert_eq!(real.log, proposal.log);
    assert_ne!(real.players[0].gold, proposal.players[0].gold);
    assert_ne!(orders[0].after.game, Fingerprint::of(&proposal, 0).game);
    native::check_replay(&real, &proposal, 0).unwrap();
    assert!(native::check_replay(&start, &proposal, 0).is_err());
    let mut notes = real.clone();
    notes.players[0].counters.insert("raid_wars".into(), 1);
    assert_eq!(hash::gameplay_hash(&notes), hash::gameplay_hash(&real));
    let with_notes = Fingerprint::of(&notes, 0);
    assert_ne!(with_notes.notes, orders[0].after.notes);
    assert_ne!(with_notes.visible, orders[0].after.visible);
    assert_eq!(
        with_notes.view_without_notes,
        orders[0].after.view_without_notes
    );
    let mut bad = start.clone();
    bad.log.push(1, Action::EndTurn);
    assert!(replay_turn(&mut start.clone(), &bad, 0).is_err());
    bad = start.clone();
    bad.log.push(0, Action::FoundCity { unit: u32::MAX });
    let failure = replay_turn(&mut start.clone(), &bad, 0).unwrap_err();
    let refusal = failure.downcast_ref::<native::ReplayFailure>().unwrap();
    assert!(refusal.attempted);
    assert_eq!(refusal.offset, 0);
    assert_eq!(refusal.before, refusal.after);
    assert_eq!(refusal.action, Action::FoundCity { unit: u32::MAX });
    bad = start.clone();
    bad.log.push(0, Action::EndTurn);
    bad.log.push(0, Action::EndTurn);
    assert!(replay_turn(&mut start.clone(), &bad, 0).is_err());
}

#[test]
fn every_summary_field_is_exact() {
    let expected = Outcome::example().native;
    for field in ["winner", "turn", "verdict", "score", "cities", "power"] {
        let mut value = serde_json::to_value(&expected).unwrap();
        match field {
            "score" | "cities" => value[field][1] = json!(77),
            "power" => value[field][0] = json!(expected.power[0].next_up()),
            _ => value[field] = json!(0),
        }
        let changed = serde_json::from_value(value).unwrap();
        assert!(!same_summary(&expected, &changed), "{field}");
    }
    assert!(same_summary(&expected, &expected));
}

#[test]
fn swapped_random_stream_and_successful_prefix() {
    let case = key(B, 1, Random);
    let mut wrong = case.clone();
    wrong.seat = 0;
    assert!(native(&wrong).is_err());
    assert!(unrestricted(&wrong).is_err());
    let n0 = independent(&case).unwrap();
    let n = native(&case).unwrap();
    let u = unrestricted(&case).unwrap();
    // Independently exercise the pinned native entry point, with the
    // Random seat in slot zero and the teacher in slot one.
    let cfg = EnvConfig {
        seats: vec![Random, Advanced, Basic],
        max_turns: case.max_turns,
        ..EnvConfig::micro_duel()
    };
    let mut ais: [Box<dyn Ai + Send>; 3] = [
        Box::new(RandomAi::new(splitmix64(B ^ case.opponent_seed_salt))),
        Box::new(AdvancedAi::new()),
        Box::new(BasicAi::new()),
    ];
    ais[1].set_fog_honest(true);
    assert!(ais[1].uses_player_observation());
    eprintln!("av2_controls start {B} pinned");
    let mut direct = cfg.build(B).unwrap();
    let mut visited = vec![];
    run_game_observed(&mut direct, &mut ais, |g| visited.push(g.turn));
    assert_eq!(visited, [1, 2, 3]);
    assert_eq!(n0.terminal, Fingerprint::of(&direct, 1));
    assert!(direct.log.iter().eq(&n0.log));
    assert_eq!(n0.log, n.log);
    assert_eq!(n.log, u.log);
    assert_eq!(
        n.detail.counters["teacher_probe_uses_player_observation"],
        1
    );
    assert_eq!(n.turns.len(), n0.turns.len());
    for (actual, reference) in n.turns.iter().zip(&n0.turns) {
        assert_eq!(actual.before, reference.before);
        assert_eq!(actual.after_ai, reference.after_ai);
        assert_eq!(actual.after, reference.after);
    }
    assert!(same_summary(&n0.summary, &n.summary));
    assert!(same_summary(&n.summary, &u.summary));
    assert_eq!(u.teacher_turns().count(), 3);
    assert_eq!(u.detail.counters["teacher_uses_player_observation"], 1);
    let mut at = 0;
    for turn in &u.turns {
        assert_eq!(turn.before.log_len, at);
        if turn.seat == case.seat {
            let mut prior = &turn.before;
            for (i, order) in turn.orders.iter().enumerate() {
                assert_eq!(order.before, *prior);
                assert_eq!(u.log[at + i], (turn.seat, order.action.clone()));
                assert_eq!(order.after.log_len, at + i + 1);
                prior = &order.after;
            }
            assert_eq!(*prior, turn.after_ai);
            assert_eq!(turn.orders.last().unwrap().action, Action::EndTurn);
        } else {
            assert!(turn.orders.is_empty());
        }
        at = turn.after.log_len;
    }
    assert_eq!(at, u.log.len());
}

#[test]
fn short_both_modes_both_seats_bypass_k_and_carry_c3() {
    let mut build = BuildStamp::current().unwrap();
    build.clean = true;
    let (mut split, _) = fixture(build.clone()).unwrap();
    split.roles.engineering = vec![A];
    split.roles.dev = (10000..10050).collect();
    let input = Inputs {
        root: Default::default(),
        command: "controls".into(),
        workers: 1,
        split,
        protocol: Protocol::new(build.clone()),
    };
    let mut plan = controls::HANDLER.require().unwrap()(&input)
        .unwrap()
        .pop()
        .unwrap();
    plan.design.study = Study::Engineering;
    plan.seeds = vec![A];
    plan.design.modes = vec![false, true];
    plan.design.config.max_turns = 3;
    plan.design.config.k_max = 1;
    plan.design.config.order_cap = 1;
    let run = plan.run;
    let spec = input.resolve(build, plan).unwrap();
    let keys = spec.keys(&input.split, A).unwrap();
    let mut learner = spec.design.clone();
    learner.config.seats[0] = SeatKind::Learner;
    assert!(run(&keys[0], &learner, &mut std::io::sink()).is_err());

    // Exercise the real sidecar writer and sequence checks. Resume cannot
    // start a game and must return the exact published bytes.
    let dir = std::env::temp_dir().join(format!("av2-controls-{}", std::process::id()));
    fs::create_dir(&dir).unwrap();
    publish_map(&dir, &spec, &input.split, A, run).unwrap();
    let bytes = resume_map(&dir, &spec, &input.split, A).unwrap();
    let shard = dir.join(A.to_string());
    assert_eq!(bytes, fs::read(shard.join("outcomes.jsonl")).unwrap());
    assert!(fs::read(shard.join("samples.jsonl")).unwrap().is_empty());
    let events: Vec<Event> = fs::read_to_string(shard.join("events.jsonl"))
        .unwrap()
        .lines()
        .map(|line| {
            eprintln!("av2_controls witness {line}");
            serde_json::from_str(line).unwrap()
        })
        .collect();
    fs::remove_dir_all(&dir).unwrap();
    assert_eq!(keys.len(), 4);
    assert!(events.iter().all(|e| e.index.is_none()
        && e.full_rank.is_none()
        && e.prefix_len == 0
        && e.refused.is_none()));
    for line in std::str::from_utf8(&bytes).unwrap().lines() {
        eprintln!("av2_controls outcome {line}");
        let row: OutcomeRow = serde_json::from_str(line).unwrap();
        let case = &row.key;
        let pair = row.outcome;
        assert!(same_summary(&pair.native, &pair.ttm));
        assert_eq!(
            (pair.native.winner, pair.native.turn, pair.native.verdict),
            (None, 4, 2)
        );
        if case.fog_honest && case.seat == 1 {
            assert_eq!(pair.native.score, [10, 7]); // independent Task 16 fixture
        }
        assert_eq!(pair.coverage.turns, 3);
        assert_eq!(pair.coverage.requested["end_turn"], 3);
        assert!(pair.coverage.decisions > 3);
        assert_eq!(pair.coverage.requested, pair.coverage.covered);
        assert!(pair.coverage.refusals.is_empty());
        assert_eq!(pair.native_detail.counters["n0_equal"], 1);
        assert_eq!(pair.native_detail.counters["N0_vs_N_drift_boundaries"], 0);
        for name in [
            "n0_teacher_uses_player_observation",
            "teacher_probe_uses_player_observation",
        ] {
            assert_eq!(pair.native_detail.counters[name], case.fog_honest as u64);
        }
        assert_eq!(pair.ttm_detail.counters["replay_skips"], 0);
        assert_eq!(pair.ttm_detail.counters["replay_refusals"], 0);
        assert_eq!(
            pair.ttm_detail.counters["replay_applied"],
            pair.coverage.decisions
        );
        let drift = events
            .iter()
            .find(|e| &e.key == case && e.status == "proposal_vs_U")
            .unwrap();
        assert_eq!(drift.turn, 1);
        assert_eq!(drift.before.game, drift.after.game);
        assert_eq!(drift.before.log, drift.after.log);
        assert_ne!(drift.before.visible, drift.after.visible);
        let clean = drift
            .resources
            .iter()
            .find(|c| c.field == "view_without_agent_notes")
            .unwrap();
        assert_eq!(clean.before, clean.after);
        assert!(drift
            .resources
            .iter()
            .any(|c| c.field == "agent_notes" && c.before != c.after));
        assert_eq!(
            pair.ttm_detail.counters["teacher_uses_player_observation"],
            case.fog_honest as u64
        );
        for arm in [&pair.native_detail, &pair.ttm_detail] {
            assert_eq!(arm.victory_type, "draw");
            assert_eq!(arm.end_cause, "turn_cap");
            assert_eq!(arm.counters["full_log_replayed"], 1);
            assert_eq!(arm.counters["full_log_game_drift"], 0);
            assert_eq!(arm.counters["full_log_view_without_notes_drift"], 0);
            assert_eq!(arm.counters["ai_turns"], arm.counters["judge_batches"]);
            assert!(arm.growth.iter().all(|&v| v > 0));
            assert!(arm
                .snapshots
                .iter()
                .all(|s| s.terminal && !s.at_risk && s.score == pair.native.score));
            assert!(arm.branching.is_empty());
            assert_eq!((arm.caps, arm.overflows, arm.replans), (0, 0, 0));
            let witness = |status: &str| {
                events
                    .iter()
                    .any(|e| &e.key == case && e.arm == arm.id && e.status == status)
            };
            assert!(witness("ai_turn"));
            assert!(witness("full_log_replay"));
            if arm.id == "N" {
                assert!(witness("N0=N"));
                let proof = events
                    .iter()
                    .find(|e| &e.key == case && e.status == "N0=N")
                    .unwrap();
                let endpoint = proof
                    .resources
                    .iter()
                    .find(|c| c.field == "summary")
                    .unwrap();
                assert_eq!(endpoint.before, json!(pair.native));
                assert_eq!(endpoint.before, endpoint.after);
            }
        }
    }
}

#[test]
fn unallocated_or_learner_cases_fail_before_start() {
    for seed in [100_124, 20_000, 20_100, 760_000, 800_000] {
        let case = key(seed, 0, Basic);
        assert!(independent(&case).is_err());
        assert!(native(&case).is_err());
        assert!(unrestricted(&case).is_err());
    }
    let case = key(A, 1, SeatKind::Learner);
    assert!(unrestricted(&case).is_err());
}
