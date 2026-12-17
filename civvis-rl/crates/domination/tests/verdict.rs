//! Terminal rewards checked against ownership changes made by native CIVVIS.

use std::sync::{Arc, OnceLock};

use civvis::game::{Action, Game};
use civvis::Pos;
use civvis_domination::verdict::{
    classify, CapitalChange, DominationJudge, DominationState, EpisodeFacts,
    TerminalVerdict::{self, *},
};
use civvis_env::config::{
    EnvConfig,
    SeatKind::{Advanced, Basic, Learner, Random},
};
use civvis_env::env::{Env, Status};
use civvis_env::plugin::{
    DecisionCtx, EndCause, Judge, JudgeState, MenuOutcome, MenuSource, Outcome, Profile,
};
use civvis_env::raw::raw_profile;

const SEED: u64 = 100_200;

fn self_play() -> EnvConfig {
    EnvConfig {
        seats: vec![Learner, Learner, Basic],
        ..EnvConfig::micro_duel()
    }
}

// Inspect the exact evidence used by the judge without exposing a generic
// downcast or any mutable game state on Env.
#[derive(Default, Clone)]
struct Report(Arc<OnceLock<EpisodeFacts>>);

impl Judge for Report {
    fn start(&self, g: &Game, _: &EnvConfig) -> Box<dyn JudgeState> {
        Box::new(Recording {
            state: DominationJudge::default().start_episode(g),
            report: self.clone(),
        })
    }
}

#[derive(Clone)]
struct Recording {
    state: DominationState,
    report: Report,
}

impl JudgeState for Recording {
    fn observe(&mut self, g: &Game, applied: &[(usize, Action)]) {
        self.state.observe(g, applied);
    }

    fn end(&mut self, g: &Game, cause: EndCause) -> Option<Vec<Outcome>> {
        let result = self.state.end(g, cause)?;
        self.report
            .0
            .set(self.state.terminal_facts().unwrap().clone())
            .unwrap();
        Some(result)
    }

    fn box_clone(&self) -> Box<dyn JudgeState> {
        Box::new(self.clone())
    }
}

fn fixture(cfg: EnvConfig) -> (Env, Report) {
    let report = Report::default();
    let profile = Profile {
        judge: Arc::new(report.clone()),
        ..raw_profile()
    };
    (Env::new(cfg, profile), report)
}

impl Report {
    fn check(&self, g: &Game) -> &EpisodeFacts {
        let facts = self.0.get().unwrap();
        let mut expected = vec![None; g.players.len()];
        for city in g.cities.values().filter(|c| c.is_capital) {
            expected[city.original_owner] = Some(city.id);
        }
        assert_eq!(facts.original_capital_id, expected);
        assert_eq!(facts.winner, g.winner);
        assert_eq!(facts.victory_type, g.victory_type);
        facts
    }
}

fn step(env: &mut Env, action: Action) -> Status {
    let index = env
        .candidates()
        .iter()
        .position(|a| *a == action)
        .unwrap_or_else(|| {
            panic!(
                "{action:?} unavailable for seat {} turn {}",
                env.game().current,
                env.game().turn
            )
        });
    let status = env.step(index).unwrap();
    assert!(!status.refused, "refused {action:?}");
    status
}

fn unit(game: &Game, seat: usize, kind: &str) -> u32 {
    game.units
        .values()
        .find(|u| u.owner == seat && u.kind == kind)
        .unwrap()
        .id
}

fn found_capitals(game: &mut Game) {
    for seat in [0, 1] {
        let unit = unit(game, seat, "settler");
        game.apply(seat, &Action::FoundCity { unit }).unwrap();
        game.apply(seat, &Action::EndTurn).unwrap();
    }
}

fn prepare_attack(game: &mut Game, target: Pos) {
    game.players[0].met.insert(1);
    game.players[1].met.insert(0);
    let warrior = unit(game, 0, "warrior");
    let from = game
        .nbrs(target)
        .into_iter()
        .find(|&p| game.unit_ids_at(p).is_empty() && game.unit_can_traverse(warrior, p))
        .unwrap();
    game.units.get_mut(&warrior).unwrap().pos = from;
    // CIVVIS's occupancy index is private. Deserializing rebuilds it after
    // fixture placement, so combat observes the actual units on each tile.
    *game = serde_json::from_slice(&serde_json::to_vec(game).unwrap()).unwrap();
    assert!(game.unit_ids_at(from).contains(&warrior));
}

fn assert_terminal(status: &Status, expected: &[(TerminalVerdict, f32)]) {
    assert!(status.terminated && !status.truncated);
    let outcomes = status.outcomes.as_ref().unwrap();
    for (seat, &(verdict, reward)) in expected.iter().enumerate() {
        let outcome = outcomes[seat];
        assert_eq!(
            (outcome.code, outcome.reward),
            (verdict as i8, reward),
            "seat {seat}"
        );
        assert_eq!(status.rewards[seat], reward, "seat {seat}");
    }
}

#[test]
fn military_capital_capture_emits_exact_win_and_loss() {
    let (mut env, report) = fixture(self_play());
    env.reset_with(SEED, |g| {
        found_capitals(g);
        let id = g.player_city_ids(1)[0];
        let capital = g.cities.get_mut(&id).unwrap();
        capital.hp = 1;
        capital.wall_hp = 0;
        let target = capital.pos;
        prepare_attack(g, target);
    });
    let city = env.game().player_city_ids(1)[0];
    let target = env.game().cities[&city].pos;
    let unit = unit(env.game(), 0, "warrior");
    step(&mut env, Action::DeclareWar { player: 1 });
    step(&mut env, Action::Attack { unit, target });
    let status = step(&mut env, Action::KeepCity { city });
    assert_eq!(env.game().winner, Some(0));
    assert_eq!(
        report.check(env.game()).capital_changes,
        [CapitalChange {
            city,
            from: 1,
            to: 0,
            military: true
        }]
    );
    assert_terminal(
        &status,
        &[(MilitaryCapitalWin, 1.0), (MilitaryCapitalLoss, -1.0)],
    );
}

#[test]
fn verdict_precedence() {
    let capture = CapitalChange {
        city: 6,
        from: 1,
        to: 0,
        military: true,
    };
    let peaceful = CapitalChange {
        military: false,
        ..capture
    };
    let ours = CapitalChange { city: 5, ..capture };
    let base = EpisodeFacts {
        winner: Some(0),
        victory_type: Some("domination".into()),
        cause: EndCause::Finished,
        stalled: None,
        original_capital_id: vec![Some(5), Some(6), None],
        capital_changes: vec![capture],
        alive: vec![true, true, false],
        major: vec![true, true, false],
    };
    let with_changes = |capital_changes| EpisodeFacts {
        capital_changes,
        ..base.clone()
    };
    let draw = EpisodeFacts {
        winner: None,
        cause: EndCause::TurnCap,
        victory_type: Some("draw".into()),
        ..base.clone()
    };
    let stall = EpisodeFacts {
        cause: EndCause::Stall(0),
        stalled: Some(0),
        ..base.clone()
    };
    let mut unfounded = base.clone();
    unfounded.original_capital_id[1] = None;
    unfounded.alive[1] = false;
    let mut eliminated = draw.clone();
    eliminated.alive[1] = false;
    let mut peer_stalled = stall.clone();
    peer_stalled.alive[1] = false;
    let mixed = with_changes(vec![capture, peaceful]);
    let recapture = with_changes(vec![ours]);
    let no_changes = with_changes(vec![]);
    for (case, seat, facts, expected) in [
        ("conquest", 0, &base, MilitaryCapitalWin),
        ("winner elsewhere", 1, &base, MilitaryCapitalLoss),
        ("cap", 1, &draw, DrawTurnCap),
        ("no rival capital", 0, &unfounded, UnfoundedCapitalEnd),
        (
            "unfounded before elimination",
            1,
            &unfounded,
            UnfoundedCapitalEnd,
        ),
        ("mixed", 0, &mixed, PeacefulTransferEnd),
        ("recapture alone", 0, &recapture, PeacefulTransferEnd),
        ("no changes", 0, &no_changes, PeacefulTransferEnd),
        ("stall before victory", 0, &stall, PolicyStall),
        ("peer stall", 1, &stall, OpponentStall),
        ("dormant minor", 2, &stall, OpponentStall),
        ("eliminated at cap", 1, &eliminated, MilitaryCapitalLoss),
        ("dead before stall", 1, &peer_stalled, MilitaryCapitalLoss),
    ] {
        assert_eq!(classify(seat, facts), expected, "{case}");
    }
}

#[test]
fn peaceful_loyalty_capital_transfer_emits_exact_peaceful() {
    let (mut env, report) = fixture(self_play());
    env.reset_with(SEED, |g| {
        found_capitals(g);
        let rival = g.player_city_ids(1)[0];
        let capital = g.cities.get_mut(&rival).unwrap();
        capital.loyalty = 1.0;
        let target = capital.pos;
        // Keep pressure on the capital after its revolt. A Free City starts
        // at 100 loyalty and has an intrinsic +10 every turn.
        let site = g
            .wdisk(target, 4)
            .into_iter()
            .find(|&p| {
                let tile = &g.map.tiles[&p];
                g.wdist(p, target) == 4
                    && tile.owner_city.is_none()
                    && g.rules.is_passable(tile)
                    && !g.rules.is_water(tile)
            })
            .unwrap();
        let source = g.place_city(0, site, None);
        g.cities.get_mut(&source).unwrap().pop = 30;
    });
    let city = env.game().player_city_ids(1)[0];
    let mut status = step(&mut env, Action::EndTurn);
    assert_eq!(env.game().cities[&city].owner, 2);
    while status.seat.is_some() {
        status = step(&mut env, Action::EndTurn);
    }
    assert_eq!(env.game().winner, Some(0));
    assert_eq!(
        report.check(env.game()).capital_changes,
        [
            CapitalChange {
                city,
                from: 1,
                to: 2,
                military: false
            },
            CapitalChange {
                city,
                from: 2,
                to: 0,
                military: false
            },
        ]
    );
    assert_terminal(
        &status,
        &[(PeacefulTransferEnd, 0.0), (MilitaryCapitalLoss, -1.0)],
    );
}

#[test]
fn unfounded_rival_elimination_emits_exact_unfounded() {
    let (mut env, report) = fixture(self_play());
    env.reset_with(SEED, |g| {
        // A settler alone is taken by Move. Guard it with a wounded warrior
        // so the legal melee attack enters the tile and takes the settler.
        let target = g.units[&unit(g, 1, "settler")].pos;
        let escort = unit(g, 1, "warrior");
        let guard = g.units.get_mut(&escort).unwrap();
        guard.pos = target;
        guard.hp = 1;
        prepare_attack(g, target);
    });
    let target = env.game().units[&unit(env.game(), 1, "settler")].pos;
    let settler = unit(env.game(), 0, "settler");
    let unit = unit(env.game(), 0, "warrior");
    step(&mut env, Action::FoundCity { unit: settler });
    step(&mut env, Action::DeclareWar { player: 1 });
    let status = step(&mut env, Action::Attack { unit, target });
    assert_eq!(env.game().winner, Some(0));
    assert!(!env.game().players[1].alive);
    assert_eq!(report.check(env.game()).original_capital_id[1], None);
    assert_terminal(
        &status,
        &[(UnfoundedCapitalEnd, 0.0), (UnfoundedCapitalEnd, -1.0)],
    );
}

struct StallAtCap;
impl MenuSource for StallAtCap {
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        if ctx.turn.orders >= ctx.cfg.order_cap {
            return MenuOutcome::Stall;
        }
        out.extend(ctx.game.legal_actions(ctx.seat));
        MenuOutcome::Ready
    }
}

#[test]
fn self_play_stall_assigns_outcomes_to_both_learners() {
    let cfg = EnvConfig {
        order_cap: 2,
        ..self_play()
    };
    let report = Report::default();
    let mut env = Env::new(
        cfg,
        Profile {
            menu: Arc::new(StallAtCap),
            judge: Arc::new(report.clone()),
            ..raw_profile()
        },
    );
    env.reset(SEED);
    let settler = unit(env.game(), 0, "settler");
    step(&mut env, Action::FoundCity { unit: settler });
    let research = env
        .candidates()
        .iter()
        .find(|a| matches!(a, Action::Research { .. }))
        .unwrap()
        .clone();
    let status = step(&mut env, research);
    assert_eq!(report.check(env.game()).stalled, Some(0));
    assert_terminal(
        &status,
        &[
            (PolicyStall, -1.0),
            (OpponentStall, 0.0),
            (OpponentStall, 0.0),
        ],
    );
}

#[test]
fn eliminated_major_at_turn_cap_scores_loss_not_draw() {
    let (mut env, report) = fixture(EnvConfig::micro_duel());
    env.reset(100_139);
    let settler = unit(env.game(), 0, "settler");
    let mut status = step(&mut env, Action::FoundCity { unit: settler });
    let mut decisions = 1;
    while status.seat.is_some() {
        status = step(&mut env, Action::EndTurn);
        decisions += 1;
    }
    assert_eq!(decisions, 84);
    let game = env.game();
    assert_eq!(game.turn, 101);
    assert!(!game.players[0].alive);
    assert_eq!(game.winner, None);
    assert_eq!(game.victory_type.as_deref(), Some("draw"));
    assert_eq!(report.check(game).cause, EndCause::TurnCap);
    assert_terminal(
        &status,
        &[(MilitaryCapitalLoss, -1.0), (DrawTurnCap, -0.15)],
    );
}

#[test]
fn verdicts_agree_with_civvis_winner_and_detect_real_conquests() {
    let mut histogram = [0; 7];
    for seed in 100_200..100_240 {
        let cfg = EnvConfig {
            seats: vec![Advanced, Random, Basic],
            ..EnvConfig::micro_duel()
        };
        let (mut env, report) = fixture(cfg);
        let status = env.reset(seed);
        let game = env.game();
        let facts = report.check(game);
        let outcomes = status.outcomes.unwrap();
        let unfounded = facts.original_capital_id[..2].contains(&None);
        let expected = match (game.winner, unfounded) {
            (Some(_), true) => UnfoundedCapitalEnd,
            (Some(0), false) => {
                assert_eq!(outcomes[1].code, MilitaryCapitalLoss as i8, "seed {seed}");
                let rival = facts.original_capital_id[1].unwrap();
                let mut acquired = facts.capital_changes.iter().filter(|c| c.to == 0);
                if acquired.clone().any(|c| c.city == rival) && acquired.all(|c| c.military) {
                    MilitaryCapitalWin
                } else {
                    PeacefulTransferEnd
                }
            }
            (Some(_), false) => MilitaryCapitalLoss,
            (None, _) if !game.players[0].alive => MilitaryCapitalLoss,
            (None, _) => DrawTurnCap,
        };
        assert_eq!(outcomes[0].code, expected as i8, "seed {seed}");
        histogram[expected as usize] += 1;
    }
    println!("seat 0 verdict counts by code (0..=6): {histogram:?}");
    assert!(
        histogram[MilitaryCapitalWin as usize] >= 10,
        "too few conquests: {histogram:?}"
    );
}

#[test]
fn decision_limit_bootstraps_living_seats_and_penalizes_eliminated_majors() {
    let cfg = EnvConfig::micro_duel();
    let mut g = cfg.build(SEED).unwrap();
    g.players[1].alive = false;
    let mut judge = DominationJudge::default().start(&g, &cfg);
    judge.observe(&g, &[]);
    assert_eq!(judge.end(&g, EndCause::Continuing), None);
    let none = Outcome {
        code: -1,
        reward: 0.0,
    };
    assert_eq!(
        judge.end(&g, EndCause::DecisionLimit).unwrap(),
        [
            none,
            Outcome {
                code: MilitaryCapitalLoss as i8,
                reward: -1.0
            },
            none
        ]
    );
}

#[test]
fn only_same_batch_evidence_for_the_new_owner_and_city_is_military() {
    let cfg = self_play();
    let mut game = cfg.build(SEED).unwrap();
    found_capitals(&mut game);
    let city = game.player_city_ids(1)[0];
    let target = game.cities[&city].pos;
    let our_city = game.player_city_ids(0)[0];
    let attack = Action::Attack {
        unit: unit(&game, 0, "warrior"),
        target,
    };
    let mut initial = DominationJudge::default().start_episode(&game);
    initial.observe(&game, &[(0, attack.clone())]);
    assert!(initial.terminal_facts().is_none());
    game.cities.get_mut(&city).unwrap().owner = 0;
    for (seat, action, military) in [
        (1, attack, false),
        (0, Action::Ranged { unit: 1, target }, false),
        (0, Action::KeepCity { city: our_city }, false),
        (0, Action::KeepCity { city }, true),
        (0, Action::RazeCity { city }, true),
    ] {
        let mut state = initial.clone();
        state.observe(&game, &[(seat, action)]);
        state.end(&game, EndCause::DecisionLimit).unwrap();
        assert_eq!(
            state.terminal_facts().unwrap().capital_changes,
            [CapitalChange {
                city,
                from: 1,
                to: 0,
                military
            }]
        );
    }
}

#[test]
fn fork_preserves_provenance_and_custom_rewards() {
    let cfg = self_play();
    let mut game = cfg.build(SEED).unwrap();
    found_capitals(&mut game);
    let judge = DominationJudge {
        rewards: civvis_domination::verdict::VerdictRewards {
            win: 2.5,
            loss: -0.5,
            ..Default::default()
        },
    };
    let mut state = judge.start(&game, &cfg);
    state.observe(&game, &[]);
    let city = game.player_city_ids(1)[0];
    game.cities.get_mut(&city).unwrap().owner = 0;
    state.observe(&game, &[(0, Action::KeepCity { city })]);
    game.winner = Some(0);
    let outcomes = state.box_clone().end(&game, EndCause::Finished).unwrap();
    assert_eq!(
        outcomes[0],
        Outcome {
            code: MilitaryCapitalWin as i8,
            reward: 2.5
        }
    );
    assert_eq!(
        outcomes[1],
        Outcome {
            code: MilitaryCapitalLoss as i8,
            reward: -0.5
        }
    );
}
