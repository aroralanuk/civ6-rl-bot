#![cfg(feature = "v2-lab")]

#[path = "support/av2_backup.rs"]
mod av2_backup;
#[path = "support/av2_reserve.rs"]
mod av2_reserve;
#[path = "support/faith_continuations.rs"]
mod faith_continuations;
#[path = "support/menu_controls.rs"]
mod menu_controls;

use std::collections::VecDeque;
use std::io;

use civvis::ai::AdvancedAi;
use civvis::game::{Action, Game};
use civvis::name::Name;
use civvis_domination::menu::domination_profile;
use civvis_env::config::{EnvConfig, SeatKind::*};
use civvis_env::env::Env;
use civvis_ttm::lab::executor::{Feedback, Offer, Selection, Settings, Table, Teacher};
use civvis_ttm::lab::observed::{self, Frame, View};
use civvis_ttm::lab::protocol::{BuildStamp, CaseKey, DecisionSample, Event, Source, Study};
use civvis_ttm::lab::runner::{fixture, Inputs, Protocol, TraceSink};
use civvis_ttm::lab::{executor, handler, Result};
use civvis_ttm::play;

const A: u64 = 100_123;
const B: u64 = 100_139;

#[test]
fn engineering_schedule_is_pure_and_requires_both_permissions() {
    let factory = handler("executor").unwrap().require().unwrap();
    let mut build = BuildStamp::current().unwrap();
    build.clean = true; // synthetic schema only
    let (mut split, _) = fixture(build.clone()).unwrap();
    split.roles.engineering = vec![A];
    let mut input = Inputs {
        command: "executor".into(),
        root: Default::default(),
        workers: 1,
        protocol: Protocol::new(build.clone()),
        split,
    };
    assert!(factory(&input).is_err());
    input.split.roles.engineering = vec![A, B, 778_000];
    let plans = factory(&input).unwrap();
    assert_eq!(plans.len(), 9);
    for p in plans {
        // Direct invocation must also reject unauthorized cases before reset.
        assert!((p.run)(&key(778_000, 0), &p.design, &mut io::sink()).is_err());
        let spec = input.resolve(build.clone(), p).unwrap();
        assert_eq!(spec.seeds, [A, B]);
        assert_eq!(spec.design.study, Study::Engineering);
        assert_eq!(spec.design.modes, [true]);
        assert_eq!(spec.design.arms[0], "N");
        assert_eq!(spec.design.config.max_turns, 3);
        assert_eq!(spec.design.settings["executor_diagnostics"], 3);
        for seed in [A, B] {
            let keys: Vec<CaseKey> = spec.keys(&input.split, seed).unwrap();
            assert_eq!(keys.len(), 2);
            assert_eq!([keys[0].seat, keys[1].seat], [0, 1]);
            for mut k in keys {
                assert_eq!(
                    executor::founding_case(&k, &spec.design),
                    spec.design.variant == "M-V-0-checkpoint"
                );
                k.max_turns = 250;
                assert!(!executor::founding_case(&k, &spec.design));
                k.max_turns = 3;
                k.study = Study::Screen1;
                assert!(!executor::founding_case(&k, &spec.design));
            }
        }
    }
}

fn config() -> EnvConfig {
    EnvConfig {
        seats: vec![Learner, Basic, Basic],
        max_turns: 3,
        opponents_fog_honest: true,
        ..EnvConfig::micro_duel()
    }
}

fn start(seed: u64, arm: &str) {
    assert!(matches!(seed, A | B));
    eprintln!("av2_executor start {seed} {arm}");
}

fn board(seed: u64) -> Game {
    start(seed, "fixture");
    config().build(seed).unwrap()
}

fn key(seed: u64, seat: usize) -> CaseKey {
    CaseKey {
        seed,
        seat,
        study: Study::Engineering,
        max_turns: 3,
        fog_honest: true,
        replicate: 0,
        opponent_seed_salt: 0,
        opp: Basic,
        free_cities: Basic,
    }
}

fn inputs() -> Inputs {
    let mut build = BuildStamp::current().unwrap();
    build.clean = true;
    let (mut split, _) = fixture(build.clone()).unwrap();
    split.roles.engineering = vec![A, B];
    Inputs {
        command: "executor".into(),
        root: Default::default(),
        workers: 1,
        protocol: Protocol::new(build),
        split,
    }
}

struct Witness {
    key: CaseKey,
    mode: &'static str,
    terminal: [bool; 2],
    last_batch: Option<serde_json::Value>,
    next: [u64; 2],
    decisions: u64,
    reports: u64,
}

impl Witness {
    fn new(key: CaseKey, mode: &'static str) -> Self {
        Self {
            key,
            mode,
            terminal: [false; 2],
            last_batch: None,
            next: [0; 2],
            decisions: 0,
            reports: 0,
        }
    }
}

impl TraceSink for Witness {
    fn event(&mut self, e: &Event) -> Result<()> {
        assert_eq!(e.key, self.key);
        let arm = match e.arm.as_str() {
            "N" => 0,
            arm if arm == self.mode => 1,
            _ => panic!("unexpected event arm"),
        };
        assert_eq!(e.sequence, self.next[arm]);
        self.next[arm] += 1;
        assert_eq!(e.status == "terminal", e.end_cause.is_some());
        if arm == 0 {
            assert!(!self.terminal[0]);
            if e.status == "terminal" {
                assert!(matches!(e.source, Source::Boundary));
                assert_eq!(e.turn, self.key.max_turns + 1);
                assert_eq!(e.end_cause.as_deref(), Some("turn_cap"));
                assert_eq!(
                    self.last_batch.take().unwrap(),
                    serde_json::to_value(&e.before).unwrap()
                );
                assert_ne!(e.before.game, e.after.game);
                assert_eq!(e.before.log, e.after.log);
                // Independent T3 Task 26 terminal witnesses. The native
                // control for B/0 is the unrestricted, exact E0 source.
                let (game, log) = match (self.key.seed, self.key.seat) {
                    (A, 1) => ("fnv1a64:d983e1958234b605", "fnv1a64:a705e3b7a2276c21"),
                    (B, 0) => ("fnv1a64:beb76150c62df91f", "fnv1a64:caa85cf69a975ba1"),
                    _ => panic!("missing terminal control"),
                };
                assert_eq!((e.after.game.as_str(), e.after.log.as_str()), (game, log));
            } else {
                assert!(matches!(e.source, Source::AiLog));
                assert_eq!(e.status, "ai_batch");
                self.last_batch = Some(serde_json::to_value(&e.after).unwrap());
            }
        }
        if e.end_cause.is_some() {
            assert!(!self.terminal[arm]);
            self.terminal[arm] = true;
        }
        let mut menus = e.resources.iter().filter(|r| r.field == "offered_prefix");
        if let Some(index) = e.index {
            let recorded = menus.next().expect("missing pre-choice menu");
            let menu = recorded.before.as_array().unwrap();
            assert_eq!(menu.len(), e.prefix_len);
            assert_eq!(menu[index], serde_json::to_value(&e.action).unwrap());
            assert!(recorded.after.is_null());
            assert_eq!(e.decision, self.decisions);
            self.decisions += 1;
        }
        assert!(menus.next().is_none(), "unexpected or duplicate menu");
        if e.status == "teacher_turn" {
            let data = &e.resources[0].after;
            eprintln!(
                "teacher turn {} {} {} ns",
                self.mode, e.turn, data["wall_ns"]
            );
            let plans = data["plans"].as_u64().unwrap();
            assert!((1..=3).contains(&plans));
            if self.mode == "L" {
                assert_eq!(plans, 1);
            } else {
                assert_eq!(
                    plans,
                    data["rollbacks"].as_u64().unwrap() + data["commits"].as_u64().unwrap()
                );
                assert_eq!(data["ai_clones"], plans);
            }
            self.reports += 1;
        }
        Ok(())
    }
    fn sample(&mut self, _: &DecisionSample) -> Result<()> {
        panic!("no learner samples")
    }
}

#[test]
fn legacy_reproduces_the_pair_including_movement_and_end_coverage() {
    // pair owns two physical resets with no hooks. Mark both at the call,
    // require its complete return and compare it with two independent starts.
    let mut cfg = config();
    cfg.seats.swap(0, 1);
    start(A, "pair-native");
    start(A, "pair-learner");
    let pair = serde_json::to_value(play::pair(cfg, A, 1).unwrap()).unwrap();
    let plan = executor::HANDLER.require().unwrap()(&inputs())
        .unwrap()
        .into_iter()
        .find(|p| p.design.executor == "L")
        .unwrap();
    let mut witness = Witness::new(key(A, 1), "L");
    let actual = (plan.run)(&key(A, 1), &plan.design, &mut witness).unwrap();
    actual.validate(&key(A, 1), &plan.design).unwrap();
    for arm in [&actual.native_detail, &actual.ttm_detail] {
        for observation in &arm.snapshots {
            assert!(observation.terminal && !observation.at_risk);
            assert_eq!(observation.spend, arm.spend);
            assert_eq!(observation.growth, arm.growth);
        }
    }
    assert!(witness.next.iter().all(|n| *n > 0));
    assert_eq!(witness.terminal, [true; 2]);
    assert_eq!(witness.decisions, actual.coverage.decisions);
    assert_eq!(witness.reports, actual.coverage.turns);
    let row = serde_json::to_value(&actual).unwrap();
    for field in ["native", "ttm", "coverage"] {
        assert_eq!(row[field], pair[field], "{field}");
    }
    assert!(actual.coverage.move_to_progress > 0);
    assert_eq!(actual.coverage.requested["end_turn"], 3);
    assert_eq!(actual.coverage.covered["end_turn"], 2);
}

#[test]
fn automatic_end_truncation_and_terminal_stop_immediately() {
    // Construct both before assertions, so negative results preserve custody.
    let reset = |cap, decisions, turns, tag| {
        let cfg = EnvConfig {
            order_cap: cap,
            max_decisions: decisions,
            max_turns: turns,
            ..config()
        };
        let mut env = Env::new(
            cfg,
            domination_profile(Default::default(), Default::default()),
        );
        env.set_trace(true);
        start(B, tag);
        let status = env.reset(B);
        env.drain_trace();
        (env, status)
    };
    let fixtures = [
        reset(1, 0, 3, "auto"),
        reset(64, 1, 3, "truncate"),
        reset(1, 0, 1, "terminal"),
    ];
    for (i, (mut env, mut status)) in fixtures.into_iter().enumerate() {
        let mut teacher = Teacher::new(0, true, Settings::observed(2)).unwrap();
        let mut indices = vec![];
        let report = teacher
            .play_turn(&mut env, &mut status, |selection, _| {
                indices.push(selection.index);
                Ok(())
            })
            .unwrap();
        assert_eq!(indices.len(), 1);
        assert_eq!(report.plans, 1);
        assert_eq!(status.truncated, i == 1);
        assert_eq!(status.terminated, i == 2);
        if i == 0 {
            assert_eq!((status.seat, env.game().turn), (Some(0), 2));
        } else {
            assert!(env.decision().is_none());
        }
        assert_eq!(teacher.coverage.decisions, 1);
    }
}

// A scripted sequence of *observations*. The harness may change the next
// observation but the chooser only receives an offer and the selected result.
struct Script {
    game: Game,
    pending: Option<Offer>,
    menus: VecDeque<Vec<Action>>,
    taken: Vec<Action>,
    update: fn(&mut Game, &Action) -> bool,
    edit_first_success: Option<fn(&mut Game)>,
    extend: fn(&Game, &mut Vec<Action>),
}

fn apply(game: &mut Game, action: &Action) -> bool {
    game.apply(0, action).unwrap();
    false
}

impl Script {
    fn new(game: Game, menus: Vec<Vec<Action>>) -> Self {
        let mut s = Self {
            game,
            pending: None,
            menus: menus.into(),
            taken: vec![],
            update: apply,
            edit_first_success: None,
            extend: |_, _| {},
        };
        s.refresh();
        s
    }
    fn refresh(&mut self) {
        let mut menu = self
            .menus
            .pop_front()
            .unwrap_or_else(|| vec![Action::EndTurn]);
        (self.extend)(&self.game, &mut menu);
        self.pending = Some(Offer {
            view: View::observe(&self.game, 0),
            menu,
            refused: vec![],
        });
    }
}

impl Table for Script {
    fn offer(&self) -> Option<&Offer> {
        self.pending.as_ref()
    }
    fn step(&mut self, selection: &Selection) -> Result<Feedback> {
        let action = self.offer().unwrap().menu[selection.index].clone();
        self.taken.push(action.clone());
        let refused = (self.update)(&mut self.game, &action);
        if !refused {
            if let Some(edit) = self.edit_first_success.take() {
                edit(&mut self.game);
            }
        }
        let after = View::observe(&self.game, 0);
        if self.game.current == 0 && !self.game.is_finished() {
            self.refresh();
        } else {
            self.pending = None;
        }
        Ok(Feedback {
            after,
            refused,
            automatic_captures: 0,
        })
    }
}

fn teacher(extra: u8) -> Teacher {
    Teacher::new(0, true, Settings::observed(extra)).unwrap()
}

fn settle(game: &mut Game) -> u32 {
    let unit = game
        .units
        .values()
        .find(|u| u.owner == 0 && u.kind.as_str() == "settler")
        .unwrap()
        .id;
    apply(game, &Action::FoundCity { unit });
    game.player_city_ids(0)[0]
}

fn warrior(game: &Game, seat: usize) -> u32 {
    game.units
        .values()
        .find(|u| u.owner == seat && u.kind.as_str() == "warrior")
        .unwrap()
        .id
}

fn war(mut g: Game) -> (Game, u32, u32) {
    let city = settle(&mut g);
    g.players[0].gold = 5000.;
    g.players[0]
        .civics
        .insert(Name::new("political_philosophy"));
    let pos = g.cities[&city].pos;
    let enemy = warrior(&g, 1);
    let our = warrior(&g, 0);
    let tiles: Vec<_> = g
        .map
        .tiles
        .values()
        .filter(|t| g.wdist(t.pos, pos) == 1 && g.rules.is_passable(t) && !g.rules.is_water(t))
        .map(|t| t.pos)
        .collect();
    let (p, q) = tiles
        .iter()
        .flat_map(|p| tiles.iter().map(move |q| (*p, *q)))
        .find(|(p, q)| g.wdist(*p, *q) == 1)
        .unwrap();
    g.units.get_mut(&our).unwrap().pos = p;
    g.units.get_mut(&enemy).unwrap().pos = q;
    g.units.get_mut(&enemy).unwrap().hp = 1;
    // Keep the opponent alive after the predicted kill so the ordinary
    // phase can actually run on this deliberately small public board.
    let settler = g
        .units
        .values()
        .find(|u| u.owner == 1 && u.kind.as_str() == "settler")
        .unwrap()
        .id;
    g.units.get_mut(&settler).unwrap().pos = *tiles.iter().find(|t| **t != p && **t != q).unwrap();
    g.at_war.insert((0, 1));
    // Rebuild occupancy for the staged positions using the public view.
    let mut g = g.player_decision_view(0);
    g.next_id = 777;
    (g, city, enemy)
}

// The exact same visible perturbations must block both carrying a planner
// across EndTurn and spending a conditional reserve on a surviving enemy.
type Edit = fn(&mut Game);
const ECONOMY: [(&str, Option<Edit>); 10] = [
    ("unchanged", None),
    ("gold", Some(|g| g.players[0].gold -= 1.0)),
    ("research", Some(|g| g.players[0].research_progress += 1.0)),
    ("civic", Some(|g| g.players[0].civic_progress += 1.0)),
    ("food", Some(|g| home(g).food += 1.0)),
    (
        "city yield",
        Some(|g| {
            let id = g.player_city_ids(0)[0];
            std::sync::Arc::make_mut(&mut g.observed_city_yield_adjustments)
                .entry(id)
                .or_default()
                .gold -= 1.0;
        }),
    ),
    (
        "strategic income",
        Some(|g| {
            *std::sync::Arc::make_mut(&mut g.observed_strategic_income_adjustments)
                .entry(0)
                .or_default()
                .entry("iron".into())
                .or_default() += 1.0;
        }),
    ),
    (
        "owned route",
        Some(|g| {
            // Isolate the visible itinerary, even with a destination outside
            // the current view and no change in the city's balance.
            let origin = g.player_city_ids(0)[0];
            g.routes.push(civvis::game::TradeRoute {
                origin,
                dest: origin + 1000,
                owner: 0,
                ends: g.turn + 30,
            });
        }),
    ),
    (
        "paused build",
        Some(|g| {
            *home(g)
                .production_progress
                .entry("unit:scout".into())
                .or_default() += 1.0;
        }),
    ),
    (
        "strategic commitment",
        Some(|g| {
            *home(g)
                .strategic_resource_commitments
                .entry("unit:swordsman".into())
                .or_default() += 1.0;
        }),
    ),
];

fn home(g: &mut Game) -> &mut civvis::game::City {
    let city = g.player_city_ids(0)[0];
    g.cities.get_mut(&city).unwrap()
}

fn check_reserve_after_purchase(prediction: &Game, purchased: u32, existing: u32, enemy: u32) {
    // Begin a fresh frame on the post-purchase board, so both attackers
    // already have observed handles. A surviving defender can justify the
    // reserve only when the rest of the economy is unchanged.
    let target = prediction.units[&enemy].pos;
    let attack = Action::Attack {
        unit: purchased,
        target,
    };
    let backup = Action::Attack {
        unit: existing,
        target,
    };
    let live = av2_reserve::stage(prediction, purchased, enemy);
    let mut unexpected = Vec::new();
    for (name, edit) in ECONOMY {
        let mut drift = Script::new(
            live.clone(),
            vec![vec![attack.clone()], vec![backup.clone(), Action::EndTurn]],
        );
        drift.edit_first_success = edit;
        let report = teacher(0)
            .observed_turn(&mut drift, |_, _| {
                Frame::conditional(
                    vec![(enemy, vec![attack.clone()]), (enemy, vec![backup.clone()])],
                    [],
                )
            })
            .unwrap();
        let mut expected = vec![attack.clone()];
        if edit.is_none() {
            expected.push(backup.clone());
        }
        expected.push(Action::EndTurn);
        assert_eq!(report.rollbacks, 1, "{name}");
        if drift.taken != expected || report.cancelled != u64::from(edit.is_some()) {
            unexpected.push((name, drift.taken, report.cancelled));
        }
    }
    assert!(
        unexpected.is_empty(),
        "unexpected reserve decisions: {unexpected:?}"
    );

    // Approach the victim before the strike. A drift during this move
    // persists in *both* observations around the strike. Survival alone
    // must not allow the reserve to inherit an unverified economy.
    let center = prediction.units[&purchased].pos;
    let mut approach = live.clone();
    let start = approach
        .map
        .tiles
        .values()
        .find(|t| {
            approach.wdist(t.pos, center) == 1
                && approach.wdist(t.pos, target) > 1
                && approach.rules.is_passable(t)
                && !approach.rules.is_water(t)
                && approach.units.values().all(|u| u.pos != t.pos)
        })
        .unwrap()
        .pos;
    let attacker = approach.units.get_mut(&purchased).unwrap();
    attacker.pos = start;
    attacker.moves_left = 10.;
    let mut approach = approach.player_decision_view(0);
    approach.rng = live.rng.clone();
    let step = Action::Move {
        unit: purchased,
        to: center,
    };
    let mut projection = View::observe(&approach, 0).game().clone();
    let mut actual = approach.clone();
    apply(&mut actual, &step);
    apply(&mut actual, &attack);
    assert!((1..live.units[&enemy].hp).contains(&actual.units[&enemy].hp));
    apply(&mut projection, &step);
    apply(&mut projection, &attack);
    assert!(!projection.units.contains_key(&enemy));
    for (name, edit) in ECONOMY {
        let mut drift = Script::new(
            approach.clone(),
            vec![
                vec![step.clone()],
                vec![attack.clone(), Action::EndTurn],
                vec![backup.clone(), Action::EndTurn],
            ],
        );
        drift.edit_first_success = edit;
        let report = teacher(0)
            .observed_turn(&mut drift, |_, _| {
                Frame::conditional(
                    vec![
                        (enemy, vec![step.clone(), attack.clone()]),
                        (enemy, vec![backup.clone()]),
                    ],
                    [],
                )
            })
            .unwrap();
        assert_eq!(report.rollbacks, 1, "{name}");
        assert_eq!(drift.taken.first(), Some(&step));
        assert_eq!(drift.taken.last(), Some(&Action::EndTurn));
        if edit.is_none() {
            assert_eq!(
                drift.taken,
                [
                    step.clone(),
                    attack.clone(),
                    backup.clone(),
                    Action::EndTurn
                ]
            );
        } else if drift.taken.contains(&backup) {
            unexpected.push((name, drift.taken, report.cancelled));
        }
    }
    assert!(
        unexpected.is_empty(),
        "unexpected post-approach reserves: {unexpected:?}"
    );
}

fn check_faith_intervention(game: &Game, city: u32) {
    use civvis_ttm::lab::faith::probe;
    let mut staged = game.clone();
    // war() put two warriors on adjacent land tiles within city sight.
    // Clear both locations on this fork only. Give the buyer a unique
    // hill and at least one equally visible flat alternative.
    let hill = staged.units[&warrior(&staged, 0)].pos;
    let flat = staged.units[&warrior(&staged, 1)].pos;
    let center = staged.cities[&city].pos;
    staged.units.retain(|_, u| u.kind.as_str() != "warrior");
    for pos in staged.nbrs(center) {
        let tile = staged.map.tiles.get_mut(&pos).unwrap();
        tile.hills = pos == hill;
        if pos == hill || pos == flat {
            tile.feature = None;
        }
    }
    let mut staged = staged.player_decision_view(0);
    let buy = Action::Buy {
        city,
        unit: Name::new("pikeman"),
        currency: "faith".into(),
        formation: 0,
    };
    staged.players[0]
        .techs
        .insert(Name::new("military_tactics"));
    staged.players[0]
        .civics
        .insert(Name::new("reformed_church"));
    staged.players[0].faith = 5_000.;
    apply(
        &mut staged,
        &Action::Government {
            government: Name::new("oligarchy"),
        },
    );
    let origin = civvis_env::hash::gameplay_hash(&staged);
    let record = probe(&staged, 0, &buy).unwrap();
    assert_eq!(civvis_env::hash::gameplay_hash(&staged), origin);
    assert_eq!(
        record["control"]["error"],
        "faith cannot purchase that unit"
    );
    assert_eq!(record["adoption"]["first"], true);
    assert_eq!(record["enabled"]["government"], "theocracy");
    assert_eq!(record["enabled"]["anarchy"], 0);
    assert_eq!(record["enabled"]["error"], serde_json::Value::Null);
    assert_eq!(record["enabled"]["births"].as_array().unwrap().len(), 1);
    assert_eq!(record["enabled"]["births"][0]["kind"], "pikeman");
    assert!(record["enabled"]["quote"].as_f64().unwrap() > 0.);
    assert!(record["enabled"]["paid"].as_f64().unwrap() > 0.);
    let deployment = &record["deploy"];
    let birth = &record["enabled"]["births"][0];
    assert_eq!(birth["pos"], serde_json::json!(center));
    assert_eq!(deployment["actor"], birth["id"]);
    assert_eq!(deployment["hills"], serde_json::json!([hill]));
    assert!(deployment["flat"]
        .as_array()
        .unwrap()
        .contains(&serde_json::json!(flat)));
    for group in ["hills", "flat"] {
        for position in deployment[group].as_array().unwrap() {
            let pos: civvis::Pos = serde_json::from_value(position.clone()).unwrap();
            assert!(staged.nbrs(center).contains(&pos));
        }
    }
    let movement = &deployment["attempt"];
    assert_eq!(movement["action"]["unit"], birth["id"]);
    assert_eq!(movement["initially_empty"], true);
    assert!(movement["error"].is_null());
    assert_eq!(movement["position"], serde_json::json!(hill));
    assert_ne!(movement["after"]["log"], deployment["before"]["log"]);
    faith_continuations::verify(
        &staged,
        city,
        hill,
        serde_json::from_value(birth["id"].clone()).unwrap(),
    );
    let mut prior = staged.clone();
    prior.players[0].past_governments.insert("theocracy".into());
    let repeat = probe(&prior, 0, &buy).unwrap();
    assert_eq!(repeat["adoption"]["first"], false);
    assert!(repeat["enabled"]["anarchy"].as_u64().unwrap() > 0);
    assert!(repeat["enabled"]["government"].is_null());
    assert_eq!(repeat["enabled"]["error"], record["control"]["error"]);
    assert!(repeat["enabled"]["quote"].is_null());
    assert_eq!(repeat["control"]["faith"], record["control"]["faith"]);
    staged.players[0].faith = 0.;
    let poor = probe(&staged, 0, &buy).unwrap();
    assert_eq!(poor["control"]["faith"], 0.0);
    assert_eq!(poor["adoption"]["first"], true);
    assert_eq!(poor["enabled"]["anarchy"], 0);
    assert_eq!(poor["enabled"]["government"], "theocracy");
    assert_eq!(poor["enabled"]["error"], "cannot afford");
    assert_eq!(poor["enabled"]["quote"], record["enabled"]["quote"]);
    for negative in [&repeat, &poor] {
        let control = &negative["control"];
        let adoption = &negative["adoption"];
        let purchase = &negative["enabled"];
        assert_eq!(control["government"], "oligarchy");
        assert_eq!(control["anarchy"], 0);
        assert_eq!(control["error"], record["control"]["error"]);
        assert_eq!(control["before"], control["after"]);
        assert_eq!(control["before"], adoption["before"]);
        assert!(adoption["error"].is_null());
        assert_eq!(adoption["visible_offer"], true);
        for field in ["game", "log"] {
            assert_ne!(adoption["before"][field], adoption["after"][field]);
        }
        assert_eq!(adoption["after"], purchase["before"]);
        for field in ["tech", "civic", "trainable", "center", "queue"] {
            assert_eq!(control[field], record["control"][field]);
            assert_eq!(control[field], purchase[field]);
        }
        assert_eq!(control["faith"], purchase["faith"]);
        assert_eq!(purchase["before"], purchase["after"]);
        assert_eq!(purchase["paid"], 0.0);
        assert!(purchase["births"].as_array().unwrap().is_empty());
        assert!(negative["deploy"].is_null());
    }
    assert!(probe(&staged, 0, &Action::EndTurn).is_none());
    // The guarded --nocapture run saves this test-only record. Exercise
    // the real Rust/Python wire format before reserving a development run.
    eprintln!(
        "av2_faith fixture {}",
        serde_json::json!([record, repeat, poor])
    );
}

#[test]
fn government_buy_attack_rebinds_only_a_verified_birth() {
    let (g, city, enemy) = war(board(A));
    menu_controls::verify(&g, city);
    check_faith_intervention(&g, city);
    let gov = Action::Government {
        government: Name::new("oligarchy"),
    };
    let buy = Action::Buy {
        city,
        unit: Name::new("warrior"),
        formation: 0,
        currency: "gold".into(),
    };
    let target = g.units[&enemy].pos;
    let mut prediction = View::observe(&g, 0).game().clone();
    apply(&mut prediction, &gov);
    apply(&mut prediction, &buy);
    let predicted = prediction
        .player_unit_ids(0)
        .into_iter()
        .find(|id| !g.units.contains_key(id))
        .unwrap();
    assert_ne!(predicted, 777);
    let attack = Action::Attack {
        unit: predicted,
        target,
    };
    check_reserve_after_purchase(&prediction, predicted, warrior(&g, 0), enemy);

    fn offer_born(g: &Game, menu: &mut Vec<Action>) {
        if let Action::Attack { target, .. } = menu[0] {
            menu.extend(
                g.units
                    .values()
                    .filter(|u| u.owner == 0)
                    .map(|u| Action::Attack { unit: u.id, target }),
            );
        }
    }
    let frame = || Frame::ordinary([gov.clone(), buy.clone(), attack.clone()]);
    let menus = || {
        vec![
            vec![gov.clone()],
            vec![buy.clone()],
            vec![attack.clone(), Action::EndTurn],
        ]
    };
    let mut s = Script::new(g.clone(), menus());
    s.extend = offer_born;
    let mut t = teacher(0);
    let report = t.observed_turn(&mut s, |_, _| frame()).unwrap();
    let born = s
        .game
        .player_unit_ids(0)
        .into_iter()
        .find(|id| !g.units.contains_key(id))
        .unwrap();
    assert_ne!(predicted, born);
    assert_eq!(
        s.taken,
        [
            gov.clone(),
            buy.clone(),
            Action::Attack { unit: born, target },
            Action::EndTurn
        ],
        "{report:?}"
    );
    assert_eq!(report.bindings, 1);
    // Internal handles in this speculative AI cannot be relabelled.
    assert_eq!(report.rollbacks, 1);
    for update in [
        (|game: &mut Game, a: &Action| matches!(a, Action::Buy { .. }) || apply(game, a))
            as fn(&mut Game, &Action) -> bool,
        |game, a| {
            apply(game, a);
            if matches!(a, Action::Buy { .. }) {
                let mut other = game
                    .units
                    .values()
                    .find(|u| u.owner == 0 && game.city_at(u.pos).is_some())
                    .unwrap()
                    .clone();
                other.id = 998;
                game.units.insert(other.id, other);
            }
            false
        },
        |game, a| {
            apply(game, a);
            if matches!(a, Action::Buy { .. }) {
                let id = game
                    .units
                    .values()
                    .find(|u| u.owner == 0 && game.city_at(u.pos).is_some())
                    .unwrap()
                    .id;
                game.units.get_mut(&id).unwrap().owner = 1;
            }
            false
        },
    ] {
        let mut s = Script::new(g.clone(), menus());
        s.update = update;
        s.extend = offer_born;
        let report = teacher(0).observed_turn(&mut s, |_, _| frame()).unwrap();
        assert_eq!(s.taken, [gov.clone(), buy.clone(), Action::EndTurn]);
        assert_eq!(report.bindings, 0);
        assert!(report.cancelled > 0);
    }
    let mut s = Script::new(g, menus());
    s.pending.as_mut().unwrap().menu = vec![buy.clone(), Action::EndTurn];
    teacher(0).observed_turn(&mut s, |_, _| frame()).unwrap();
    assert_eq!(s.taken, [Action::EndTurn]);
}

// A real observed plan can close cleanly without binding a new city or
// guessing a path. Retain the planner only for the unaltered feedback.
// Both branches use public offers recomputed at every submission.
fn observed_checkpoint(g: &Game) {
    fn update_menu(game: &Game, menu: &mut Vec<Action>) {
        *menu = View::observe(game, 0).game().legal_actions(0);
    }
    let mut ready = g.clone();
    settle(&mut ready);
    let unit = warrior(&ready, 0);
    apply(&mut ready, &Action::Fortify { unit });
    let mut issued = Vec::new();
    for changed in [false, true] {
        let mut menu = vec![];
        update_menu(&ready, &mut menu);
        let mut table = Script::new(ready.clone(), vec![menu]);
        table.extend = update_menu;
        if changed {
            table.update = |g, action| {
                apply(g, action);
                if *action == Action::EndTurn {
                    g.players[0].gold -= 1.;
                }
                false
            };
        }
        let report = teacher(0)
            .observed_turn(&mut table, observed::plan)
            .unwrap();
        assert_eq!(report.commits, u64::from(!changed), "{report:?}");
        assert_eq!(report.rollbacks, u64::from(changed));
        assert_eq!((report.plans, report.bindings, report.synthetic), (1, 0, 0));
        assert_eq!(table.taken.last(), Some(&Action::EndTurn));
        assert!(table.taken.len() > 1);
        if changed {
            assert_eq!(issued, table.taken);
            assert_eq!(
                report.ledger.last().unwrap().status,
                "closing_player_changed"
            );
        } else {
            assert!(report.ledger.iter().all(|r| r.status == "exact"));
            issued = table.taken;
        }
        eprintln!(
            "observed_checkpoint changed={changed} requests={} commits={} rollbacks={}",
            report.ledger.len(),
            report.commits,
            report.rollbacks
        );
    }
}

// Distinguish private planner notes from genuine replay drift on a
// matched board. Only the disposable comparison loses its note fields.
// No change to the native commit rule follows from this experiment.
fn fork_notes(g: &Game) {
    use civvis::ai::Ai;
    use civvis_ttm::lab::native::Fingerprint;

    let mut planner = AdvancedAi::new();
    planner.set_fog_honest(true);
    let mut planned = g.clone();
    planner.take_turn(&mut planned, 0);
    let mut replay = g.clone();
    for (issuer, order) in planned.log.since(g.log.len()) {
        assert_eq!(*issuer, 0);
        replay.apply(*issuer, order).unwrap();
    }
    let actual = View::observe(&replay, 0);
    let (p, r) = (Fingerprint::of(&planned, 0), Fingerprint::of(&replay, 0));
    assert!(p.log_len > g.log.len());
    assert_eq!((p.log_len, p.log, p.game), (r.log_len, r.log, r.game));
    assert_eq!(p.fog_memory, r.fog_memory);
    assert_eq!(p.view_without_notes, r.view_without_notes);
    assert_ne!(p.notes, r.notes);
    assert!(!executor::native_checkpoint_matches(&planned, &replay, &actual).unwrap());
    let mut comparison = planned.clone();
    for player in comparison.players.iter_mut() {
        let notes = player.counters.notes().keys().cloned().collect::<Vec<_>>();
        for note in notes {
            player.counters.remove(&note);
        }
    }
    assert!(executor::native_checkpoint_matches(&comparison, &replay, &actual).unwrap());
    comparison.players[0].gold -= 1.;
    assert!(!executor::native_checkpoint_matches(&comparison, &replay, &actual).unwrap());
    eprintln!("native_checkpoint orders={} log=equal gameplay=equal fog=equal notes=different strict=reject without_notes=match debit=reject", p.log_len - g.log.len());
}

fn verify_close(g: &Game) {
    use civvis::ai::Ai;

    // All submissions succeed and leave the old seat-turn. Only the
    // unaltered one may carry a speculative AI into the next proposal.
    for change in 0..4 {
        let mut t = teacher(2);
        let close = || Script::new(g.clone(), vec![vec![Action::EndTurn]]);
        let mut s = close();
        s.update = match change {
            0 => apply,
            1 => |g, a| {
                apply(g, a);
                g.players[0].gold += 1.0;
                false
            },
            2 => |g, a| {
                apply(g, a);
                g.turn += 1;
                false
            },
            _ => |g, a| {
                apply(g, a);
                g.players[0].research_progress += 1.0;
                false
            },
        };
        let report = t
            .observed_turn(&mut s, |ai, _| {
                ai.set_fog_honest(false);
                Frame::ordinary([Action::EndTurn])
            })
            .unwrap();
        assert_eq!(s.taken, [Action::EndTurn]);
        assert_eq!((report.plans, report.synthetic), (1, 0));
        assert_eq!(report.commits, u64::from(change == 0));
        assert_eq!(report.rollbacks, u64::from(change != 0));
        assert_eq!(report.ledger[0].status == "exact", change == 0);
        t.observed_turn(&mut close(), |ai, _| {
            assert_eq!(ai.uses_player_observation(), change != 0);
            Frame::ordinary([Action::EndTurn])
        })
        .unwrap();
    }

    // Keep an owned city in view. These changes do not alter the successful
    // order, current player, turn number or server acknowledgement.
    let mut settled = g.clone();
    settle(&mut settled);
    let mut unexpected = Vec::new();
    for (name, edit) in ECONOMY {
        let mut script = Script::new(settled.clone(), vec![vec![Action::EndTurn]]);
        script.edit_first_success = edit;
        let report = teacher(0)
            .observed_turn(&mut script, |_, _| Frame::ordinary([Action::EndTurn]))
            .unwrap();
        assert_eq!(script.taken, [Action::EndTurn]);
        assert_eq!((report.plans, report.synthetic), (1, 0));
        if report.commits != u64::from(edit.is_none())
            || report.rollbacks != u64::from(edit.is_some())
            || (report.ledger[0].status == "exact") != edit.is_none()
        {
            unexpected.push((name, report.ledger[0].status, report.commits));
        }
    }
    assert!(
        unexpected.is_empty(),
        "unexpected closing decisions: {unexpected:?}"
    );

    // A public script can end its frame without EndTurn. The synthetic
    // close comes after the checkpoint decision, so check the frame itself.
    let fortify = Action::Fortify {
        unit: warrior(&settled, 0),
    };
    for (name, edit) in ECONOMY {
        let mut script = Script::new(settled.clone(), vec![vec![fortify.clone()]]);
        script.edit_first_success = edit;
        let report = teacher(0)
            .observed_turn(&mut script, |_, _| Frame::ordinary([fortify.clone()]))
            .unwrap();
        assert_eq!(script.taken, [fortify.clone(), Action::EndTurn]);
        assert_eq!((report.plans, report.synthetic), (1, 1));
        if report.commits != u64::from(edit.is_none())
            || report.rollbacks != u64::from(edit.is_some())
        {
            unexpected.push((name, report.ledger[0].status, report.commits));
        }
    }
    assert!(
        unexpected.is_empty(),
        "unexpected short frame commits: {unexpected:?}"
    );

    // The same successful log can conceal unlogged writes by take_turn.
    let mut replay = g.clone();
    apply(&mut replay, &Action::EndTurn);
    let actual = View::observe(&replay, 0);
    let mut planned = replay.clone();
    assert!(executor::native_checkpoint_matches(&planned, &replay, &actual).unwrap());
    planned.players[0].citizen_food_bias += 1.0;
    assert!(!executor::native_checkpoint_matches(&planned, &replay, &actual).unwrap());
    assert!(
        !executor::native_checkpoint_matches(&replay, &replay, &View::observe(&planned, 0))
            .unwrap()
    );
    planned = replay.clone();
    planned.exploration_replans_need_a_sighting = !replay.exploration_replans_need_a_sighting;
    assert!(!executor::native_checkpoint_matches(&planned, &replay, &actual).unwrap());
}

#[test]
fn empty_duplicate_refused_and_masked_requests_are_bounded() {
    let g = board(B);
    verify_close(&g);
    observed_checkpoint(&g);
    fork_notes(&g);
    let unit = warrior(&g, 0);
    let a = Action::Fortify { unit };
    let menu = vec![a.clone(), Action::EndTurn];
    assert!(Teacher::new(0, true, Settings::observed(3)).is_err());
    assert!(Teacher::new(0, false, Settings::observed(1)).is_err());
    for extra in 0..=2 {
        let mut s = Script::new(g.clone(), vec![menu.clone()]);
        let mut calls = 0;
        let report = teacher(extra)
            .observed_turn(&mut s, |_, _| {
                calls += 1;
                Frame::ordinary([])
            })
            .unwrap();
        assert_eq!(calls, (1 + extra).min(2));
        assert_eq!(report.plans, u64::from(calls));
        assert_eq!(report.rollbacks, report.plans);
        assert_eq!(s.taken, [Action::EndTurn]);
    }
    for masked in [false, true] {
        let mut s = Script::new(g.clone(), vec![menu.clone(), menu.clone()]);
        if masked {
            s.pending.as_mut().unwrap().refused.push(a.clone());
        }
        s.update = |g, a| matches!(a, Action::Fortify { .. }) || apply(g, a);
        let report = teacher(2)
            .observed_turn(&mut s, |_, _| Frame::ordinary([a.clone(), a.clone()]))
            .unwrap();
        assert_eq!(report.plans, 2);
        assert_eq!(report.prevented, 1 + u64::from(masked));
        assert_eq!(
            s.taken.iter().filter(|x| **x == a).count(),
            usize::from(!masked)
        );
        assert_eq!(s.taken.last(), Some(&Action::EndTurn));
    }
    let long = Frame::ordinary(std::iter::repeat_n(a.clone(), 500));
    assert_eq!(long.requests.len(), 256);
    assert!(long.overflow);
    // A refused pair is not replayed even by a malformed menu that keeps
    // offering it. A missed (unoffered) request has no C10 entry to help.
    let mut s = Script::new(g.clone(), vec![vec![Action::EndTurn]]);
    let report = teacher(2)
        .observed_turn(&mut s, |_, _| Frame::ordinary([a.clone()]))
        .unwrap();
    assert_eq!((report.plans, report.prevented), (2, 1));
    let mut s = Script::new(g, vec![menu]);
    let mut calls = 0;
    let r = teacher(2)
        .observed_turn(&mut s, |ai, _| {
            use civvis::ai::Ai;
            // Mutating the disposable fork must not contaminate a retry.
            assert!(ai.uses_player_observation());
            ai.set_fog_honest(false);
            calls += 1;
            Frame::ordinary([])
        })
        .unwrap();
    assert_eq!((r.rollbacks, calls), (2, 2));
}

#[test]
fn a_sighting_or_changed_owner_invalidates_the_suffix_and_replans() {
    let g = board(A);
    let unit = warrior(&g, 0);
    check_tile_sightings(g.clone(), unit);
    let a = Action::Fortify { unit };
    let b = Action::Research {
        tech: g.available_techs(0)[0],
    };
    for edit in 0..4 {
        let mut s = Script::new(
            g.clone(),
            vec![vec![a.clone()], vec![b.clone(), Action::EndTurn]],
        );
        s.update = match edit {
            3 => |g, a| {
                apply(g, a);
                if let Action::Fortify { unit } = a {
                    let mut replacement = g.units.remove(unit).unwrap();
                    replacement.id = 991;
                    g.units.insert(replacement.id, replacement);
                }
                false
            },
            0 => |g, a| {
                apply(g, a);
                if let Action::Fortify { unit } = a {
                    let rival = warrior(g, 1);
                    g.units.get_mut(&rival).unwrap().pos = g.units[unit].pos;
                }
                false
            },
            1 => |g, a| {
                apply(g, a);
                if let Action::Fortify { unit } = a {
                    g.units.get_mut(unit).unwrap().owner = 1;
                }
                false
            },
            _ => |g, a| {
                apply(g, a);
                if let Action::Fortify { unit } = a {
                    g.units.get_mut(unit).unwrap().kind = Name::new("scout");
                }
                false
            },
        };
        let mut calls = 0;
        let report = teacher(2)
            .observed_turn(&mut s, |_, v| {
                calls += 1;
                if calls == 1 {
                    return Frame::ordinary([a.clone(), b.clone()]);
                }
                if edit == 0 {
                    assert!(v.game().units.values().any(|u| u.owner == 1));
                }
                Frame::ordinary([Action::EndTurn])
            })
            .unwrap();
        assert_eq!(s.taken, [a.clone(), Action::EndTurn]);
        assert_eq!(
            (report.plans, report.rollbacks, report.cancelled),
            (2, 1, 1)
        );
    }
}

fn check_tile_sightings(mut g: Game, unit: u32) {
    // A road leaves the warrior a move after cresting the hill. The hill
    // hides the next tile, and no other unit or city can reveal it.
    let (from, hill, site) = ((4, 4), (4, 5), (4, 6));
    g.units.retain(|id, _| *id == unit);
    g.units.get_mut(&unit).unwrap().pos = from;
    let mut g = g.player_decision_view(0); // Rebuild occupancy.
    g.players[0].remembered_tiles.forget_all();
    for tile in g.map.tiles.values_mut() {
        *tile = civvis::world::Tile::new(tile.pos);
        tile.terrain = Name::new("plains");
        tile.hills = tile.pos == hill;
        tile.road = u8::from(tile.pos == from || tile.pos == hill);
    }
    g.players[0].explored = g.player_visibility(0).into();
    let initial = View::observe(&g, 0);
    assert!(!initial.game().player_can_see(0, site));
    let climb = Action::Move { unit, to: hill };
    let fortify = Action::Fortify { unit };
    let collect = Action::Move { unit, to: site };
    let script = |trial| {
        Script::new(
            trial,
            vec![
                vec![climb.clone()],
                vec![fortify.clone(), collect.clone(), Action::EndTurn],
            ],
        )
    };
    for kind in [
        None,
        Some("goody_hut"),
        Some("meteor_goody"),
        Some("barbarian_camp"),
    ] {
        let mut trial = g.clone();
        trial.map.tiles.get_mut(&site).unwrap().improvement = kind.map(Name::new);
        if kind == Some("barbarian_camp") {
            trial.barb_camps.insert(site, 0);
        }
        let tile = trial.map.tiles[&site];
        let mut s = script(trial);
        assert_eq!(s.offer().unwrap().view.digest(), initial.digest());
        let report = teacher(1)
            .observed_turn(&mut s, |_, view| {
                let v = view.game();
                if v.units[&unit].pos == from {
                    return Frame::ordinary([climb.clone(), fortify.clone()]);
                }
                assert_eq!(v.units.len(), 1);
                assert!(v.cities.is_empty());
                assert_eq!(v.units[&unit].pos, hill);
                assert!(v.player_can_see(0, site) && v.can_move(unit, site));
                assert!(v.map.tiles[&site].improvement.is_some());
                Frame::ordinary([collect.clone()])
            })
            .unwrap();
        assert!(s.game.players[0].explored.contains(&site));
        if kind.is_some() {
            assert_eq!(report.ledger[0].status, "sighting", "{kind:?} {report:?}");
            assert_eq!(report.ledger[1].status, "cancelled");
            assert_eq!((report.plans, report.cancelled), (2, 1));
            assert_eq!(report.attempts[1].selection.plan, 2);
            assert_eq!(s.taken, [climb.clone(), collect.clone(), Action::EndTurn]);
        } else {
            assert_eq!(
                (report.plans, report.rollbacks, report.cancelled),
                (1, 0, 0)
            );
            assert_eq!(s.taken, [climb.clone(), fortify.clone(), Action::EndTurn]);
        }

        // The same remembered tile can still be there or have been claimed
        // under fog. Isolate the map from the separate live camp listing.
        let mut charted = g.clone();
        charted.players[0].explored.insert(site);
        charted.players[0].remembered_tiles.remember(
            site,
            civvis::world::RememberedTile {
                tile,
                owner: None,
                seen_turn: g.turn,
            },
            g.turn,
        );
        let known = View::observe(&charted, 0);
        assert!(!known.game().player_can_see(0, site));
        assert_eq!(known.game().map.tiles[&site].improvement.as_deref(), kind);
        let digest = known.digest();
        if kind == Some("goody_hut") {
            // A forested hill was tall enough to see over the ridge. The
            // forest and prize are now gone. Recomputing sight on memory
            // falsely says the site is still visible before the climb.
            let mut cleared = charted.clone();
            let actual = cleared.map.tiles.get_mut(&site).unwrap();
            actual.hills = true;
            actual.road = 1;
            let remembered = civvis::world::RememberedTile {
                tile: civvis::world::Tile {
                    feature: Some(Name::new("forest")),
                    improvement: tile.improvement,
                    ..*actual
                },
                owner: None,
                seen_turn: cleared.turn,
            };
            cleared.players[0]
                .remembered_tiles
                .remember(site, remembered, cleared.turn);
            assert!(!cleared.player_can_see(0, site));
            let known = View::observe(&cleared, 0);
            assert!(known.game().player_can_see(0, site));
            for first in [climb.clone(), Action::MoveTo { unit, to: site }] {
                let mut s = script(cleared.clone());
                let r = teacher(1)
                    .observed_turn(&mut s, |_, v| {
                        if v.game().units[&unit].pos == from {
                            return Frame::ordinary([first.clone(), collect.clone()]);
                        }
                        assert!(v.game().can_move(unit, site));
                        Frame::ordinary([fortify.clone()])
                    })
                    .unwrap();
                assert_eq!(r.ledger[0].status, "sighting", "{first:?}");
                assert_eq!(r.ledger[1].status, "cancelled");
                assert_eq!(s.taken, [climb.clone(), fortify.clone(), Action::EndTurn]);
            }

            // A direct endpoint can consume a remembered village before
            // the first feedback. A real collection has its own evidence.
            let endpoint = Action::MoveTo { unit, to: site };
            for present in [true, false] {
                let mut trial = charted.clone();
                if present {
                    *trial.map.tiles.get_mut(&site).unwrap() = tile;
                }
                let mut s = Script::new(trial, vec![vec![endpoint.clone()], vec![Action::EndTurn]]);
                let r = teacher(0)
                    .observed_turn(&mut s, |_, _| Frame::ordinary([endpoint.clone()]))
                    .unwrap();
                assert_eq!(s.game.units[&unit].pos, site);
                assert_eq!(
                    s.game.players[0]
                        .counters
                        .get("goody_huts_claimed")
                        .copied()
                        .unwrap_or_default(),
                    i64::from(present)
                );
                assert_eq!(r.ledger[0].status == "sighting", !present);
            }
        }
        if kind == Some("barbarian_camp") {
            // A counter increment can belong to the first step. The
            // remembered endpoint is empty and must still invalidate.
            let mut intermediate = charted.clone();
            intermediate.map.tiles.get_mut(&hill).unwrap().improvement =
                Some(Name::new("barbarian_camp"));
            intermediate.barb_camps.insert(hill, 0);
            let endpoint = Action::MoveTo { unit, to: site };
            let mut s = Script::new(
                intermediate,
                vec![vec![endpoint.clone()], vec![Action::EndTurn]],
            );
            assert!(s
                .offer()
                .unwrap()
                .view
                .game()
                .barb_camps
                .contains_key(&hill));
            let r = teacher(0)
                .observed_turn(&mut s, |_, _| Frame::ordinary([endpoint.clone()]))
                .unwrap();
            assert_eq!(s.game.units[&unit].pos, site);
            assert_eq!(s.game.players[0].counters["camps"], 1);
            assert!(!s.game.barb_camps.contains_key(&hill));
            assert_eq!(r.ledger[0].status, "sighting", "{r:?}");
        }
        for gone in [false, true] {
            if gone && kind.is_none() {
                continue;
            }
            let mut trial = charted.clone();
            if !gone {
                *trial.map.tiles.get_mut(&site).unwrap() = tile;
                if kind == Some("barbarian_camp") {
                    trial.barb_camps.insert(site, 0);
                }
            }
            let mut s = script(trial);
            assert_eq!(s.offer().unwrap().view.digest(), digest);
            let report = teacher(1)
                .observed_turn(&mut s, |_, view| {
                    let v = view.game();
                    if v.units[&unit].pos == from {
                        return Frame::ordinary([climb.clone(), collect.clone()]);
                    }
                    assert_eq!(v.units[&unit].pos, hill);
                    assert!(v.player_can_see(0, site) && v.can_move(unit, site));
                    assert!(v.map.tiles[&site].improvement.is_none());
                    Frame::ordinary([fortify.clone()])
                })
                .unwrap();
            if gone {
                assert_eq!(report.ledger[0].status, "sighting", "{kind:?} {report:?}");
                assert_eq!(report.ledger[1].action, collect);
                assert_eq!(report.ledger[1].status, "cancelled");
                assert_eq!(
                    (report.plans, report.rollbacks, report.cancelled),
                    (2, 1, 1)
                );
                assert_eq!(report.attempts[1].selection.plan, 2);
                assert_eq!(s.taken, [climb.clone(), fortify.clone(), Action::EndTurn]);
            } else {
                assert_eq!(report.ledger[0].status, "exact", "{kind:?} {report:?}");
                assert_eq!((report.plans, report.cancelled), (1, 0));
                assert_eq!(s.taken, [climb.clone(), collect.clone(), Action::EndTurn]);
                if kind == Some("barbarian_camp") {
                    assert_eq!(report.ledger[1].status, "exact", "{report:?}");
                    assert_eq!(s.game.players[0].counters["camps"], 1);
                }
            }
        }
    }

    // With memory off, climbing hides a camp behind the warrior from both
    // the map and the live list. Losing sight alone should keep the plan.
    let behind = (4, 2);
    g.map.tiles.get_mut(&behind).unwrap().improvement = Some(Name::new("barbarian_camp"));
    g.barb_camps.insert(behind, 0);
    let mut s = script(g);
    let before = s.offer().unwrap().view.game();
    assert!(before.barb_camps.contains_key(&behind));
    assert_eq!(
        before.map.tiles[&behind].improvement.as_deref(),
        Some("barbarian_camp")
    );
    let report = teacher(1)
        .observed_turn(&mut s, |_, _| {
            Frame::ordinary([climb.clone(), fortify.clone()])
        })
        .unwrap();
    let after = View::observe(&s.game, 0);
    assert!(!after.game().player_can_see(0, behind));
    assert!(after.game().map.tiles[&behind].improvement.is_none());
    assert!(!after.game().barb_camps.contains_key(&behind));
    assert_eq!(
        (report.plans, report.rollbacks, report.cancelled),
        (1, 0, 0)
    );
    assert_eq!(s.taken, [climb, fortify, Action::EndTurn]);
}

#[test]
fn finishing_lines_are_conditional_and_ordinary_orders_start_at_the_offset() {
    let (g, _, target) = war(board(B));
    let unit = warrior(&g, 0);
    let attack = Action::Attack {
        unit,
        target: g.units[&target].pos,
    };
    let obs = View::observe(&g, 0);
    let f = observed::plan(&mut AdvancedAi::new(), &obs);
    assert!(f
        .requests
        .iter()
        .any(|r| r.target == Some(target) && r.action == attack));
    assert!(!f
        .requests
        .iter()
        .any(|r| r.target.is_none() && r.action == attack));
    let follow = Action::Research {
        tech: g.available_techs(0)[0],
    };
    let volley = || {
        Frame::conditional(
            vec![
                (target, vec![attack.clone()]),
                (target, vec![attack.clone()]),
            ],
            [follow.clone()],
        )
    };
    let mut s = Script::new(
        g.clone(),
        vec![
            vec![attack.clone()],
            vec![attack.clone(), follow.clone(), Action::EndTurn],
        ],
    );
    let report = teacher(0).observed_turn(&mut s, |_, _| volley()).unwrap();
    assert_eq!(
        s.taken,
        [attack.clone(), follow.clone(), Action::EndTurn],
        "{report:?}"
    );
    assert_eq!(report.skipped_conditions, 1);
    // A different visible defender on the same tile is not the target.
    let mut s = Script::new(
        g,
        vec![
            vec![attack.clone()],
            vec![attack.clone(), follow.clone(), Action::EndTurn],
        ],
    );
    s.update = |g, a| {
        let old = if matches!(a, Action::Attack { .. }) {
            Some(g.units[&warrior(g, 1)].clone())
        } else {
            None
        };
        apply(g, a);
        if let Some(mut victim) = old {
            victim.id = 998;
            g.units.insert(victim.id, victim);
        }
        false
    };
    let report = teacher(0).observed_turn(&mut s, |_, _| volley()).unwrap();
    assert_eq!(s.taken, [attack, Action::EndTurn]);
    assert_eq!(report.rollbacks, 1);
    assert!(report.cancelled >= 1);
}

#[test]
fn linked_movement_is_remembered_across_a_rollback_and_expires() {
    let mut g = board(A);
    let unit = warrior(&g, 0);
    let peer = g
        .units
        .values()
        .find(|u| u.owner == 0 && u.id != unit)
        .unwrap()
        .id;
    let from = g.units[&unit].pos;
    g.units.get_mut(&unit).unwrap().linked_to = Some(peer);
    let escort = g.units.get_mut(&peer).unwrap();
    escort.linked_to = Some(unit);
    escort.pos = from;
    let g = g.player_decision_view(0);
    let step = g
        .legal_actions(0)
        .into_iter()
        .find(|a| matches!(a,Action::Move{unit:u,..} if *u == unit))
        .unwrap();
    let Action::Move { to, .. } = step else {
        unreachable!()
    };
    let mut s = Script::new(g, vec![vec![step.clone()]]);
    let mut t = teacher(0);
    let report = t
        .observed_turn(&mut s, |_, _| {
            Frame::ordinary([step.clone(), Action::Fortify { unit }])
        })
        .unwrap();
    assert_eq!(report.rollbacks, 1);
    assert_eq!(report.forgotten_moves, 2);
    let mut next = s.game.clone();
    next.turn = 2;
    next.current = 0;
    for id in [unit, peer] {
        let watch = &t.memory.watches[&id];
        assert_eq!((watch.from, watch.to), (from, to));
        assert!(watch.linked_to.is_some());
        next.units.get_mut(&id).unwrap().moves_left = 2.;
    }
    let back = Action::Move {
        unit: peer,
        to: from,
    };
    let mut s = Script::new(next.clone(), vec![vec![back.clone(), Action::EndTurn]]);
    let report = t
        .observed_turn(&mut s, |_, _| Frame::ordinary([back.clone()]))
        .unwrap();
    assert_eq!(s.taken, [Action::EndTurn]);
    assert_eq!(report.reversals, 1);
    next.turn = 3;
    t.memory.refresh(&View::observe(&next, 0));
    assert!(t.memory.watches.is_empty());
}

#[test]
fn mandatory_choices_require_progress_priority_and_a_hard_stop() {
    let mut g = board(B);
    let city = settle(&mut g);
    let mut prototype = g.cities[&city].clone();
    prototype.captured_from = Some(1);
    prototype.original_owner = 1;
    g.cities.remove(&city);
    for n in [2, 65] {
        let mut g = g.clone();
        let mut menus = vec![];
        for id in 100..100 + n {
            let mut c = prototype.clone();
            c.id = id;
            g.cities.insert(id, c);
            menus.push(vec![
                Action::RazeCity { city: id },
                Action::LiberateCity { city: id },
                Action::KeepCity { city: id },
            ]);
        }
        let mut s = Script::new(g.clone(), menus.clone());
        s.update = |g, a| match a {
            Action::KeepCity { city } => {
                g.cities.get_mut(city).unwrap().captured_from = None;
                false
            }
            Action::EndTurn => {
                g.current = 1;
                false
            }
            _ => panic!("priority"),
        };
        let result = teacher(0).observed_turn(&mut s, |_, _| Frame::ordinary([]));
        assert_eq!(result.is_ok(), n == 2);
        assert_eq!(s.taken.len(), if n == 2 { 3 } else { 64 });
        let mut stuck = Script::new(g, menus);
        stuck.update = |_, _| false;
        assert!(teacher(0)
            .observed_turn(&mut stuck, |_, _| Frame::ordinary([]))
            .is_err());
        assert_eq!(stuck.taken.len(), 1);
    }
}

#[test]
fn v_is_invariant_to_unseen_board_and_allocator_changes() {
    let g = board(B);
    // The unsliced diagnostic has no finite padding budget. Use two
    // identical entries to check that aliases refer to the exposed prefix.
    let offer = civvis_env::trace::Offer {
        turn: civvis_env::plugin::TurnState {
            turn: g.turn,
            seat: 0,
            ..Default::default()
        },
        menu: vec![Action::EndTurn, Action::EndTurn],
        view: Some(Box::new(g.player_decision_view(0))),
    };
    let check = |k_max| {
        let cfg = EnvConfig { k_max, ..config() };
        executor::menu_aliases(&cfg, &offer).unwrap()
    };
    assert_eq!(check(1), [false]);
    assert_eq!(check(512), [true, true]);
    assert_eq!(check(usize::MAX), check(512));
    let mut altered = g.clone();
    let other = warrior(&g, 1);
    assert!(!g.player_visibility(0).contains(&g.units[&other].pos));
    altered.units.get_mut(&other).unwrap().hp -= 42;
    altered.players[1].gold += 800.;
    altered.next_id += 10_000;
    altered.seed ^= u64::MAX;
    altered.rng = civvis::rng::Rng::new(1);
    let choose = |g: Game| {
        let v = View::observe(&g, 0);
        let f = observed::plan(&mut AdvancedAi::new(), &v);
        let mut s = Script::new(g, vec![v.game().legal_actions(0)]);
        let mut t = teacher(2);
        let report = t.observed_turn(&mut s, observed::plan).unwrap();
        assert!(!s.taken.is_empty() && s.taken[0] != Action::EndTurn);
        (
            v.digest(),
            f.requests,
            f.overflow,
            s.taken,
            report.plans,
            serde_json::to_value(report.attempts).unwrap(),
        )
    };
    assert_eq!(choose(g.clone()), choose(altered));

    // Supply one extra sight tile without moving units or writing the cache.
    let own = warrior(&g, 0);
    let pos = g.units[&other].pos;
    let mut base = g.clone();
    base.set_fog_memory(true);
    base.host_observed = std::sync::Arc::new([pos].into());
    base.units[&own].damage_dealt = 17;
    let mut private = base.clone();
    let rival = &mut private.units[&other];
    rival.damage_dealt = 900;
    rival.production_cost = 700.0;
    rival.xp_bonus_pct = 75.0;
    rival.free_upkeep = true;
    rival.extra_first_promotion = true;
    rival.linked_to = Some(999_999);
    rival.levied_from = Some(2);
    rival.levied_until = 31;
    let mut wounded = base.clone();
    wounded.units[&other].hp -= 23;

    let tech = g.available_techs(0)[0];
    for game in [&mut base, &mut private, &mut wounded] {
        assert!(!game.players[0].turn_units.contains_key(&other));
        apply(game, &Action::Research { tech });
        assert!(game.players[0].turn_units[&other] == game.units[&other]);
    }
    let public = base.player_decision_view(0).units[&other].clone();
    let bytes = |game: &Game| serde_json::to_vec(game).unwrap();
    for visible in [true, false] {
        if !visible {
            // Restore live HP under fog. Only the last sighting should differ.
            for game in [&mut base, &mut private, &mut wounded] {
                game.host_observed = Default::default();
                game.units[&other].hp = public.hp;
                apply(game, &Action::Fortify { unit: own });
            }
        }
        // The pin scrubs the live roster but serializes the full cached clone.
        let raw = base.player_decision_view(0);
        let changed = private.player_decision_view(0);
        assert_eq!(raw.units.contains_key(&other), visible);
        assert!(raw.units.get(&other) == changed.units.get(&other));
        assert!(raw.players[0].turn_units[&other] != changed.players[0].turn_units[&other]);
        assert!(bytes(&raw) != bytes(&changed));

        let a = View::observe(&base, 0);
        let b = View::observe(&private, 0);
        assert_eq!(a.digest(), b.digest());
        assert!(bytes(a.game()) == bytes(b.game()));
        assert!(b.game().units.get(&other) == raw.units.get(&other));
        assert!(b.game().players[0].turn_units[&other] == public);
        assert_eq!(
            b.game().players[0].turn_visible,
            base.players[0].turn_visible
        );
        assert!(b.game().units[&own] == base.units[&own]);
        assert_eq!(choose(base.clone()), choose(private.clone()));

        let control = View::observe(&wounded, 0);
        assert_eq!(
            control.game().players[0].turn_units[&other].hp,
            public.hp - 23
        );
        assert_ne!(a.digest(), control.digest());
    }
}

#[test]
fn third_outer_plan_recovers_but_an_unoffered_suffix_never_runs() {
    let g = board(A);
    let first = Action::Fortify {
        unit: warrior(&g, 0),
    };
    let second = Action::Research {
        tech: g.available_techs(0)[0],
    };
    let missing = Action::DeclareWar { player: 1 };
    let mut s = Script::new(g, vec![vec![first.clone()], vec![second.clone()]]);
    let mut frames = [
        Frame::ordinary([first.clone(), missing.clone(), second.clone()]),
        Frame::ordinary([second.clone(), missing]),
        Frame::ordinary([Action::EndTurn]),
    ]
    .into_iter();
    let report = teacher(2)
        .observed_turn(&mut s, |_, _| frames.next().unwrap())
        .unwrap();
    assert_eq!(
        (report.plans, report.rollbacks, report.cancelled),
        (3, 2, 1)
    );
    assert_eq!(s.taken, [first, second, Action::EndTurn]);
    assert_eq!(report.recovered, 2);
}

#[test]
fn movement_uses_offered_decreasing_steps_only_and_stops_on_partial_progress() {
    let g = board(A);
    let unit = warrior(&g, 0);
    let from = g.units[&unit].pos;
    let (step, goal) = g
        .legal_actions(0)
        .into_iter()
        .find_map(|a| {
            let Action::Move { unit: id, to } = a else {
                return None;
            };
            if id != unit {
                return None;
            }
            let goal = g
                .map
                .tiles
                .values()
                .find(|t| g.wdist(from, t.pos) == 2 && g.wdist(to, t.pos) == 1)?
                .pos;
            Some((a, goal))
        })
        .unwrap();
    let request = Action::MoveTo { unit, to: goal };
    let tail = Action::Research {
        tech: g.available_techs(0)[0],
    };
    let menu = || {
        vec![
            vec![Action::EndTurn, step.clone()],
            vec![tail.clone(), Action::EndTurn],
        ]
    };
    let mut arrived = Script::new(g.clone(), menu());
    let Action::Move { to, .. } = step else {
        unreachable!()
    };
    let report = teacher(0)
        .observed_turn(&mut arrived, |_, _| {
            Frame::ordinary([Action::MoveTo { unit, to }, tail.clone()])
        })
        .unwrap();
    assert_eq!(report.arrivals, 1);
    assert_eq!(report.rollbacks, 1);
    assert_eq!(arrived.taken, [step.clone(), Action::EndTurn]);
    let mut s = Script::new(g, menu());
    let mut t = teacher(0);
    let report = t
        .observed_turn(&mut s, |_, _| {
            Frame::ordinary([request.clone(), tail.clone()])
        })
        .unwrap();
    assert_eq!(s.taken, [step, Action::EndTurn]);
    assert_eq!(report.cancelled, 1);
    assert_eq!(t.coverage.move_to_progress, 1);
    assert_eq!(report.partial, 1);
    assert_eq!(executor::MAX_MOVES, 16);
    assert!(!t.coverage.covered.contains_key("move_to"));
}

#[test]
fn move_expansion_does_not_take_a_seventeenth_offered_step() {
    let mut g = board(B);
    let unit = warrior(&g, 0);
    let terrain = g.map.tiles[&g.units[&unit].pos].terrain;
    // A flat, unobstructed route with enough points for the entire request.
    for row in 0..=17 {
        let pos = (4, row);
        let tile = g.map.tiles.get_mut(&pos).unwrap();
        *tile = civvis::world::Tile::new(pos);
        tile.terrain = terrain;
    }
    g.units.retain(|id, _| *id == unit);
    let u = g.units.get_mut(&unit).unwrap();
    u.pos = (4, 0);
    u.bonus_moves = 100.;
    u.moves_left = 100.;
    let mut g = g.player_decision_view(0);
    for row in 0..=17 {
        g.map.tiles.get_mut(&(4, row)).unwrap().terrain = terrain;
    }
    let menus = (1..=17)
        .map(|row| vec![Action::EndTurn, Action::Move { unit, to: (4, row) }])
        .collect();
    let mut s = Script::new(g, menus);
    s.update = |g, a| {
        if *a == Action::EndTurn {
            g.current = 1;
            false
        } else {
            apply(g, a)
        }
    };
    let report = teacher(0)
        .observed_turn(&mut s, |_, _| {
            Frame::ordinary([Action::MoveTo { unit, to: (4, 17) }])
        })
        .unwrap();
    assert_eq!(report.expansions, 16, "{report:?}");
    assert_eq!(report.partial, 1);
    assert_eq!(s.game.units[&unit].pos, (4, 16));
    assert_eq!(s.taken.last(), Some(&Action::EndTurn));
}

fn assert_melee_suffix(
    game: &Game,
    attack: &Action,
    follow: &Action,
    update: fn(&mut Game, &Action) -> bool,
    status: &str,
) {
    let mut s = Script::new(
        game.clone(),
        vec![
            vec![attack.clone(), Action::EndTurn],
            vec![follow.clone(), Action::EndTurn],
        ],
    );
    s.update = update;
    let report = teacher(0)
        .observed_turn(&mut s, |_, _| {
            Frame::ordinary([attack.clone(), follow.clone()])
        })
        .unwrap();
    assert_eq!(report.ledger[0].status, status, "{report:?}");
    let expected = match status {
        "exact" => vec![attack.clone(), follow.clone(), Action::EndTurn],
        "missing_target" => vec![Action::EndTurn],
        _ => vec![attack.clone(), Action::EndTurn],
    };
    assert_eq!(s.taken, expected, "{report:?}");
    let exact = status == "exact";
    assert_eq!(report.commits, u64::from(exact), "{report:?}");
    assert_eq!(report.cancelled, u64::from(!exact), "{report:?}");
}

fn stage_defending_district(game: &Game, guard: u32, kind: Name) -> Game {
    let mut g = game.clone();
    let pos = g.units[&guard].pos;
    let center = g
        .units
        .values()
        .find(|u| u.owner == 1 && u.kind == "settler")
        .unwrap()
        .pos;
    let home = g.map.tiles[&pos].owner_city.unwrap();
    g.cities
        .get_mut(&home)
        .unwrap()
        .owned_tiles
        .retain(|p| *p != pos && *p != center);
    g.map.tiles.get_mut(&center).unwrap().owner_city = None;
    let cid = g.place_city(1, center, None);
    let tile = g.map.tiles.get_mut(&pos).unwrap();
    tile.owner_city = Some(cid);
    tile.district = Some(kind);
    // Match the pin's public wall capacity without private wall buildings.
    std::sync::Arc::make_mut(&mut g.observed_city_max_wall_hp).insert(cid, 100);
    let c = g.cities.get_mut(&cid).unwrap();
    c.owned_tiles.push(pos);
    c.wall_hp = 100;
    if kind == "encampment" {
        // Legacy observed cities have only the tile and inline combat pools.
        c.encampment_hp = 100;
        c.encampment_wall_hp = 100;
    } else {
        c.districts.insert(kind, pos);
        c.defending_districts.push(civvis::game::DefendingDistrict {
            kind,
            pos,
            hp: 100,
            wall_hp: 100,
            struck: false,
            extra_strikes_used: 0,
            last_attacked: 0,
            pillaged: false,
        });
    }
    g
}

fn damage_guarded_district(g: &mut Game, a: &Action, hp: i32, walls: i32) -> bool {
    apply(g, a);
    if let Action::Attack { target, .. } = *a {
        assert_eq!(g.units[&warrior(g, 1)].hp, 100);
        let cid = g.map.tiles[&target].owner_city.unwrap();
        let c = g.cities.get_mut(&cid).unwrap();
        let (health, outer) = match c.defending_districts.first_mut() {
            Some(d) => (&mut d.hp, &mut d.wall_hp),
            None => (&mut c.encampment_hp, &mut c.encampment_wall_hp),
        };
        assert!(*health < 100 && *outer < 100);
        *health -= hp;
        *outer -= walls;
    }
    false
}

#[test]
fn surviving_target_releases_only_the_conditional_reserve() {
    let (mut g, city, target) = war(board(B));
    let unit = warrior(&g, 0);
    let mut other = g.units[&unit].clone();
    other.pos = g.cities[&city].pos;
    other.id = 995;
    g.units.insert(other.id, other);
    let g = g.player_decision_view(0);
    let pos = g.units[&target].pos;
    let attack = Action::Attack { unit, target: pos };
    let backup = Action::Attack {
        unit: 995,
        target: pos,
    };
    let ordinary = Action::Research {
        tech: g.available_techs(0)[0],
    };
    // Both warriors survive. The defender earns counter-damage credit on
    // the simulation, but the next observation hides only its private data.
    let mut healthy = g.clone();
    healthy.units.get_mut(&target).unwrap().hp = 100;
    let check = |game: &Game, update: fn(&mut Game, &Action) -> bool, status| {
        assert_melee_suffix(game, &attack, &ordinary, update, status)
    };
    check(
        &healthy,
        |g, a| {
            apply(g, a);
            if matches!(a, Action::Attack { .. }) {
                let rival = &g.units[&warrior(g, 1)];
                assert!(rival.hp > 0 && rival.hp < 100 && rival.damage_dealt > 0);
            }
            false
        },
        "exact",
    );
    check(
        &healthy,
        |g, a| {
            apply(g, a);
            if let Action::Attack { unit, .. } = *a {
                g.units.get_mut(&unit).unwrap().damage_dealt += 1;
            }
            false
        },
        "unit_changed",
    );
    check(
        &healthy,
        |g, a| {
            apply(g, a);
            if matches!(a, Action::Attack { .. }) {
                let guard = warrior(g, 1);
                g.units.get_mut(&guard).unwrap().hp -= 1;
            }
            false
        },
        "unit_changed",
    );
    let mut ready = healthy.clone();
    let pad = ready.units[&unit].pos;
    let encampment = Name::new("encampment");
    ready.map.tiles.get_mut(&pad).unwrap().district = Some(encampment);
    let home = ready.cities.get_mut(&city).unwrap();
    home.districts.insert(encampment, pad);
    home.buildings.push(Name::new("walls"));
    home.wall_hp = 100;
    home.encampment_hp = 100;
    home.encampment_wall_hp = 100;
    check(
        &ready,
        |g, a| {
            apply(g, a);
            if matches!(a, Action::Attack { .. }) {
                let id = g.player_city_ids(0)[0];
                g.cities.get_mut(&id).unwrap().encampment_struck = true;
            }
            false
        },
        "city_changed",
    );

    for kind in ["encampment", "oppidum"] {
        let mut fort = stage_defending_district(&healthy, target, Name::new(kind));
        check(&fort, apply, "exact");
        check(
            &fort,
            |g, a| damage_guarded_district(g, a, 1, 0),
            "city_changed",
        );
        check(
            &fort,
            |g, a| damage_guarded_district(g, a, 0, 1),
            "city_changed",
        );
        if kind == "encampment" {
            // Remove the guard through the engine so occupancy agrees. No
            // unit, city center or roster entry can satisfy the target check.
            fort.current = 1;
            fort.apply(1, &Action::DisbandUnit { unit: target })
                .unwrap();
            fort.current = 0;
            assert!(fort.unit_ids_at(pos).is_empty());
            let parent = fort.map.tiles[&pos].owner_city.unwrap();
            assert!(fort.cities[&parent].districts.is_empty());
            check(&fort, apply, "exact");
            fort.map.tiles.get_mut(&pos).unwrap().pillaged = true;
            check(&fort, apply, "missing_target");
        }
    }

    let volley = || {
        Frame::conditional(
            vec![
                (target, vec![attack.clone()]),
                (target, vec![backup.clone()]),
            ],
            [ordinary.clone()],
        )
    };
    av2_reserve::verify(&ready, target, &attack, &backup, &ordinary, volley);
    av2_backup::check(&ready, unit, target);

    // The missing predicted kill is the first mismatch. A simultaneous
    // change in a city's defenses must still veto the conditional exception.
    ready.units.get_mut(&target).unwrap().hp = 1;
    let mut changed = Script::new(
        ready,
        vec![vec![attack.clone()], vec![backup.clone(), Action::EndTurn]],
    );
    changed.update = |g, a| {
        if let Action::Attack { unit, .. } = *a {
            g.units.get_mut(&unit).unwrap().attacks_left = 0;
            let id = g.player_city_ids(0)[0];
            g.cities.get_mut(&id).unwrap().encampment_wall_hp -= 1;
            return false;
        }
        apply(g, a)
    };
    let report = teacher(0)
        .observed_turn(&mut changed, |_, _| volley())
        .unwrap();
    assert_eq!(
        changed.taken,
        [attack.clone(), Action::EndTurn],
        "{report:?}"
    );
    assert_eq!((report.rollbacks, report.cancelled), (1, 2));

    // Spending the attack token without a blow is insufficient.
    // Neither an apparent credit nor an untouched economy proves combat.
    let changes: [Option<Edit>; 2] = [
        None,
        Some(|game: &mut Game| {
            let attacker = game
                .units
                .values_mut()
                .find(|u| u.owner == 0 && u.attacks_left == 0 && u.kind.as_str() == "warrior")
                .unwrap();
            attacker.damage_dealt += 1;
        }),
    ];
    for change in changes {
        let mut s = Script::new(
            g.clone(),
            vec![vec![attack.clone()], vec![backup.clone(), Action::EndTurn]],
        );
        s.update = |game, a| {
            if let Action::Attack { unit, .. } = a {
                game.units.get_mut(unit).unwrap().attacks_left = 0;
                return false;
            }
            apply(game, a)
        };
        s.edit_first_success = change;
        let report = teacher(0).observed_turn(&mut s, |_, _| volley()).unwrap();
        assert_eq!(s.taken, [attack.clone(), Action::EndTurn], "{report:?}");
        assert_eq!((report.rollbacks, report.cancelled), (1, 2));
    }
}

fn verify_case(seed: u64, seat: usize, mode: &'static str) {
    let plan = executor::HANDLER.require().unwrap()(&inputs())
        .unwrap()
        .into_iter()
        .find(|p| p.design.variant == format!("M-{mode}-2-checkpoint"))
        .unwrap();
    let key = key(seed, seat);
    let mut witness = Witness::new(key.clone(), mode);
    let actual = (plan.run)(&key, &plan.design, &mut witness).unwrap();
    actual.validate(&key, &plan.design).unwrap();
    let counts = &actual.ttm_detail.counters;
    assert_eq!(counts["labels_checked"], actual.coverage.decisions);
    assert!(counts["ambiguous_labels"] <= counts["labels_checked"]);
    assert_eq!(witness.decisions, actual.coverage.decisions);
    assert_eq!(witness.reports, actual.coverage.turns);
    assert_eq!(witness.terminal, [true; 2]);
}

#[test]
fn intermediate_public_state_divergence_cancels_the_suffix() {
    let mut g = board(A);
    let city = settle(&mut g);
    let research = Action::Research {
        tech: g.available_techs(0)[0],
    };
    let civic = Action::Civic {
        civic: g.available_civics(0)[0],
    };
    let cases: [(&str, fn(&mut Game, &Action) -> bool, &str); 4] = [
        (
            "research_progress",
            |game, action| {
                apply(game, action);
                if matches!(action, Action::Research { .. }) {
                    game.players[0].research_progress += 99.0;
                }
                false
            },
            "economy_or_relations_changed",
        ),
        (
            "civic_progress",
            |game, action| {
                apply(game, action);
                if matches!(action, Action::Research { .. }) {
                    game.players[0].civic_progress += 17.0;
                }
                false
            },
            "economy_or_relations_changed",
        ),
        (
            "owned_city_food",
            |game, action| {
                apply(game, action);
                if matches!(action, Action::Research { .. }) {
                    let cid = game.player_city_ids(0)[0];
                    game.cities.get_mut(&cid).unwrap().food += 11.0;
                }
                false
            },
            "city_changed",
        ),
        (
            "world_era",
            |game, action| {
                apply(game, action);
                if matches!(action, Action::Research { .. }) {
                    game.world_era += 1;
                }
                false
            },
            "economy_or_relations_changed",
        ),
    ];
    let _ = city;
    for (label, update, expected_status) in cases {
        let mut s = Script::new(
            g.clone(),
            vec![
                vec![research.clone(), civic.clone(), Action::EndTurn],
                vec![civic.clone(), Action::EndTurn],
                vec![Action::EndTurn],
            ],
        );
        s.update = update;
        let report = teacher(0)
            .observed_turn(&mut s, |_, _| {
                Frame::ordinary([research.clone(), civic.clone(), Action::EndTurn])
            })
            .unwrap();
        assert_eq!(
            s.taken,
            [research.clone(), Action::EndTurn],
            "{label}: civic suffix must not run after intermediate divergence: {report:?}"
        );
        assert_eq!(report.commits, 0, "{label}: {report:?}");
        assert_eq!(report.rollbacks, 1, "{label}: {report:?}");
        assert!(report.cancelled >= 1, "{label}: {report:?}");
        assert_eq!(
            report.ledger[0].status, expected_status,
            "{label}: {report:?}"
        );
    }
}

#[test]
fn corrected_case_reports_both_arms_in_order() {
    verify_case(B, 0, "R");
}

#[test]
fn v_case_reports_both_arms_in_order() {
    verify_case(A, 1, "V");
}
