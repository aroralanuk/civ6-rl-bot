//! The C4–C16 batch boundary, including callers that reuse dirty buffers.
#[path = "vec/differential.rs"]
mod differential;

use std::sync::Arc;
use std::{fs, process::Command};

use civvis::game::{Action, Game};
use civvis_env::config::{ConfigError, EnvConfig, SeatKind};
use civvis_env::env::Env;
use civvis_env::hash::gameplay_hash;
use civvis_env::layout::{BatchBuffers as Buffers, LayoutError};
use civvis_env::manifest::NamedProfile;
use civvis_env::plugin::{
    DecisionCtx, EndCause, Judge, JudgeState, MenuOutcome, MenuSource, ObsSpec, Outcome, Profile,
};
use civvis_env::raw::raw_profile;
use civvis_env::seed::{episode_seed, SeedPolicy};
use civvis_env::vec::{BatchError, VecEnv};

fn batch(cfg: EnvConfig, profile: Profile, n: usize) -> Result<VecEnv, BatchError> {
    VecEnv::new(
        cfg,
        profile,
        n,
        Some(2),
        SeedPolicy::from_splits(42, false),
        None,
    )
}

fn hashes(v: &VecEnv) -> Vec<u64> {
    (0..v.spec().num_envs)
        .map(|i| gameplay_hash(v.env(i).game()))
        .collect()
}

#[test]
fn c8_invalid_action_rejected_before_dispatch() {
    let cfg = EnvConfig {
        k_max: 2,
        ..EnvConfig::micro_duel()
    };
    let mut v = batch(cfg, raw_profile(), 2).unwrap();
    let mut buf = Buffers::new(v.spec());
    assert!(matches!(
        v.step(&[0, 0], buf.as_mut()),
        Err(BatchError::NotReset { env: 0 })
    ));
    v.reset(None, None, buf.as_mut()).unwrap();
    assert_eq!(buf.cand_count, [2, 2]);
    assert_eq!(buf.overflow[1] as usize, v.env(1).candidates().len() - 2);
    assert!(buf.overflow[1] > 0);
    let before = hashes(&v);
    let initial = buf.clone();
    for index in [-1, 2, i64::MAX] {
        assert!(matches!(v.step(&[0,index], buf.as_mut()),
            Err(BatchError::InvalidAction { env:1, index:bad, count:2 }) if bad == index));
    }
    assert!(v.step(&[0], buf.as_mut()).is_err());
    assert!(v.step(&[0, 0, 0], buf.as_mut()).is_err());
    assert_eq!(buf, initial);
    buf.reward.pop();
    assert!(matches!(
        v.step(&[0, 0], buf.as_mut()),
        Err(BatchError::Layout(LayoutError::Length {
            field: "reward",
            expected: 6,
            actual: 5
        }))
    ));
    assert_eq!(before, hashes(&v));
}

#[test]
fn c5_seeds_reproducible_and_blind_refused() {
    let policy = SeedPolicy::from_splits(42, false);
    assert_eq!(episode_seed(&policy, 0, 0), 975_413);
    assert_eq!(episode_seed(&policy, 3, 1), 687_070);
    assert_eq!(episode_seed(&policy, 5, 50), 967_240);
    let mut v = batch(EnvConfig::micro_duel(), raw_profile(), 2).unwrap();
    let mut buf = Buffers::new(v.spec());
    v.reset(None, None, buf.as_mut()).unwrap();
    assert_eq!(v.env(0).seed(), 975_413);
    let before = hashes(&v);
    for seed in [20100, 20199] {
        assert!(
            matches!(v.reset(Some(&[100_002,seed]), Some(&[1,0]), buf.as_mut()),
            Err(BatchError::BlindSeed{env:0, seed:bad}) if bad == seed)
        );
    }
    assert!(v.reset(Some(&[100_001]), None, buf.as_mut()).is_err());
    assert!(v.reset(None, Some(&[1, 1]), buf.as_mut()).is_err());
    assert!(v.reset(None, Some(&[0, 2]), buf.as_mut()).is_err());
    assert_eq!(before, hashes(&v));
    v.reset(Some(&[100_002, 100_001]), Some(&[1, 0]), buf.as_mut())
        .unwrap();
    assert_eq!([v.env(0).seed(), v.env(1).seed()], [100_001, 100_002]);
    let repeated = hashes(&v);
    v.step(&[0, 0], buf.as_mut()).unwrap();
    v.reset(Some(&[100_001, 100_002]), None, buf.as_mut())
        .unwrap();
    assert_eq!(repeated, hashes(&v));
    assert_eq!(buf.episode, [2, 2]);
}

#[test]
fn c5_stale_blind_range_rejected_before_config_probe() {
    let policy = SeedPolicy {
        blind: (20_000, 20_099),
        ..SeedPolicy::from_splits(42, false)
    };
    // A probe would report the bad speed. Even on regression its seed is in train.
    let cfg = EnvConfig {
        speed: "invalid".into(),
        ..EnvConfig::micro_duel()
    };
    assert!(matches!(
        VecEnv::new(cfg, raw_profile(), 1, Some(1), policy, None),
        Err(BatchError::InvalidBatch(message)) if message.contains("blind")
    ));
}

#[derive(Clone)]
struct DenseReward;
impl Judge for DenseReward {
    fn start(&self, _: &Game, _: &EnvConfig) -> Box<dyn JudgeState> {
        Box::new(Self)
    }
}
impl JudgeState for DenseReward {
    fn observe(&mut self, _: &Game, _: &[(usize, Action)]) {}
    fn reward(&mut self, _: &Game, _: usize) -> f32 {
        0.25
    }
    fn end(&mut self, _: &Game, _: EndCause) -> Option<Vec<Outcome>> {
        None
    }
    fn box_clone(&self) -> Box<dyn JudgeState> {
        Box::new(self.clone())
    }
}

#[test]
fn c4_next_step_autoreset() {
    let cfg = EnvConfig {
        max_turns: 2,
        ..EnvConfig::micro_duel()
    };
    let profile = Profile {
        judge: Arc::new(DenseReward),
        ..raw_profile()
    };
    let mut v = batch(cfg, profile, 1).unwrap();
    let mut buf = Buffers::new(v.spec());
    v.reset(None, None, buf.as_mut()).unwrap();
    assert_eq!(buf.reward, [0.; 3]);
    assert_eq!(buf.episode, [0]);
    v.step(&[0], buf.as_mut()).unwrap();
    assert_eq!(buf.reward, [0.25; 3]);
    v.step(&[0], buf.as_mut()).unwrap();
    assert!(buf.terminated[0] && !buf.truncated[0]);
    assert_eq!(buf.seat, [-1]);
    assert_eq!(buf.cand_count, [0]);
    assert!(buf.cand_mask.iter().all(|&b| !b));
    v.step(&[i64::MIN], buf.as_mut()).unwrap();
    assert_eq!(buf.reward, [0.; 3]);
    assert_eq!(buf.episode, [1]);
    assert_eq!(
        v.env(0).seed(),
        episode_seed(&SeedPolicy::from_splits(42, false), 0, 1)
    );
    assert!(buf.autoreset[0] && !buf.terminated[0] && !buf.truncated[0]);
    assert_eq!(buf.turn, [1]);
    assert!(buf.cand_count[0] > 0);
}

#[test]
fn c4_all_ai_games_are_supported_only_outside_batches() {
    let cfg = EnvConfig {
        seats: vec![SeatKind::Basic; 3],
        max_turns: 1,
        ..EnvConfig::micro_duel()
    };
    assert!(
        Env::new(cfg.clone(), raw_profile())
            .reset(100_001)
            .terminated
    );
    assert!(matches!(
        batch(cfg, raw_profile(), 1),
        Err(BatchError::InvalidBatch(message)) if message.contains("learner")
    ));
}

#[test]
fn c4_autoreset_preserves_immediate_judge_outcomes() {
    #[derive(Clone)]
    struct EndOnSeed(u64);
    impl Judge for EndOnSeed {
        fn start(&self, _: &Game, _: &EnvConfig) -> Box<dyn JudgeState> {
            Box::new(self.clone())
        }
    }
    impl JudgeState for EndOnSeed {
        fn observe(&mut self, _: &Game, _: &[(usize, Action)]) {}
        fn end(&mut self, game: &Game, _: EndCause) -> Option<Vec<Outcome>> {
            let outcome = Outcome {
                code: 12,
                reward: 1.,
            };
            (game.seed == self.0).then(|| vec![outcome; game.players.len()])
        }
        fn box_clone(&self) -> Box<dyn JudgeState> {
            Box::new(self.clone())
        }
    }

    // Trigger the same immediate verdict on both explicit reset and NEXT_STEP.
    let seed = episode_seed(&SeedPolicy::from_splits(42, false), 0, 1);
    let profile = Profile {
        judge: Arc::new(EndOnSeed(seed)),
        ..raw_profile()
    };
    let mut v = batch(EnvConfig::micro_duel(), profile, 1).unwrap();
    let mut buf = Buffers::new(v.spec());
    v.reset(Some(&[seed]), None, buf.as_mut()).unwrap();
    for episode in [0, 1] {
        assert_eq!(buf.episode, [episode]);
        assert_eq!(buf.autoreset, [episode == 1]);
        assert!(buf.terminated[0] && !buf.truncated[0]);
        assert_eq!(buf.verdict, [12; 3]);
        assert_eq!(buf.reward, [0.; 3]);
        assert_eq!(buf.seat, [-1]);
        assert_eq!(buf.cand_count, [0]);
        v.step(&[-1], buf.as_mut()).unwrap();
    }
    assert_eq!(buf.episode, [2]);
    assert!(buf.autoreset[0] && !buf.terminated[0] && !buf.truncated[0]);
    assert_eq!(buf.verdict, [-1; 3]);
    assert!(buf.cand_count[0] > 0);
}

#[test]
fn c11_dumps_require_a_named_profile() {
    let seeds = SeedPolicy::from_splits(42, false);
    let cfg = EnvConfig::micro_duel();
    let dir = Some(std::env::temp_dir());
    let anonymous = VecEnv::new(cfg.clone(), raw_profile(), 1, Some(1), seeds, dir.clone());
    assert!(matches!(anonymous, Err(BatchError::InvalidBatch(msg)) if msg.contains("new_named")));

    let blank = NamedProfile {
        name: "  ",
        plugins: raw_profile(),
        settings: Default::default(),
    };
    assert!(matches!(
        VecEnv::new_named(cfg, blank, 1, Some(1), seeds, dir),
        Err(BatchError::InvalidBatch(msg)) if msg.contains("profile")
    ));
}

struct Fault {
    menu: Arc<dyn MenuSource>,
    turn: u32,
}
impl MenuSource for Fault {
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        if ctx.game.seed == 100_303 && ctx.game.turn == self.turn {
            panic!("injected menu fault");
        }
        self.menu.candidates(ctx, out)
    }
}

fn fault_profile(turn: u32) -> NamedProfile<'static> {
    let raw = raw_profile();
    NamedProfile {
        name: "fault",
        plugins: Profile {
            menu: Arc::new(Fault {
                menu: raw.menu,
                turn,
            }),
            ..raw
        },
        settings: [("fault_turn".into(), turn.into())].into_iter().collect(),
    }
}

#[test]
fn c11_panic_poisons_only_that_env() {
    let dir = std::env::temp_dir().join(format!("civvis-rl-dump-{}", std::process::id()));
    let cfg = EnvConfig {
        seats: vec![SeatKind::Learner, SeatKind::Basic, SeatKind::Basic],
        ..EnvConfig::micro_duel()
    };
    let seeds = std::array::from_fn::<_, 8, _>(|i| 100_300 + i as u64);
    let mut games = seeds.map(|seed| {
        let mut env = Env::new(cfg.clone(), raw_profile());
        env.reset(seed);
        env
    });
    let mut v = VecEnv::new_named(
        cfg,
        fault_profile(11),
        8,
        Some(4),
        SeedPolicy::from_splits(42, false),
        Some(dir.clone()),
    )
    .unwrap();
    let mut buf = Buffers::new(v.spec());
    v.reset(Some(&seeds), None, buf.as_mut()).unwrap();
    for _ in 0..9 {
        v.step(&[0; 8], buf.as_mut()).unwrap();
    }
    let Err(BatchError::Panicked(reports)) = v.step(&[0; 8], buf.as_mut()) else {
        panic!("expected a contained panic")
    };
    let [report] = reports.as_slice() else {
        panic!("{reports:?}")
    };
    assert_eq!((report.env, report.episode, report.seed), (3, 0, 100_303));
    assert!(report.message.contains("injected menu fault"));
    assert_eq!(report.last_actions.len(), 10);
    let dump: serde_json::Value =
        serde_json::from_slice(&fs::read(report.dump.as_ref().unwrap()).unwrap()).unwrap();
    assert_eq!(dump["contract"], "civvis-rl/2");
    assert_eq!(dump["seed"], 100_303);
    assert_eq!(
        dump["learner_actions"],
        serde_json::json!(vec![Action::EndTurn; 10])
    );
    assert_eq!(dump["config"]["width"], 28);
    assert_eq!(dump["config"]["fault_turn"], 11);
    assert_eq!(dump["config"], v.manifest()["config"]);
    fs::remove_file(report.dump.as_ref().unwrap()).unwrap();
    fs::remove_dir(dir).unwrap();
    replay_fault(&dump, &report.message);
    assert_eq!((buf.seat[3], buf.turn[3], buf.cand_count[3]), (-1, 0, 0));
    assert!(buf.cand_kind[3 * 512..4 * 512].iter().all(|&v| v == 0));
    assert!(buf.cand_mask[3 * 512..4 * 512].iter().all(|&v| !v));
    assert_eq!(buf.verdict[9..12], [0; 3]);
    for (i, game) in games.iter_mut().enumerate().filter(|(i, _)| *i != 3) {
        for _ in 0..10 {
            game.step(0).unwrap();
        }
        assert_eq!(gameplay_hash(v.env(i).game()), gameplay_hash(game.game()));
        let kinds = &buf.cand_kind[i * 512..(i + 1) * 512];
        let masks = &buf.cand_mask[i * 512..(i + 1) * 512];
        for (j, (&kind, &mask)) in kinds.iter().zip(masks).enumerate() {
            let candidate = game.candidates().get(j);
            assert_eq!(
                kind,
                candidate.map_or(-1, |a| civvis::action_space::kind_index(a) as i16)
            );
            assert_eq!(mask, candidate.is_some());
        }
        assert_eq!(buf.turn[i], 11);
        assert_eq!((buf.seat[i], buf.overflow[i], buf.episode[i]), (0, 0, 0));
        assert_eq!(buf.reward[3 * i..3 * i + 3], [0.; 3]);
        assert_eq!(buf.verdict[3 * i..3 * i + 3], [-1; 3]);
        assert!(!buf.refused[i] && !buf.autoreset[i] && !buf.terminated[i] && !buf.truncated[i]);
        assert_eq!(buf.cand_count[i] as usize, game.candidates().len());
    }
    let before = buf.clone();
    let state = hashes(&v);
    assert!(matches!(
        v.step(&[-1; 8], buf.as_mut()),
        Err(BatchError::Poisoned { env: 3 })
    ));
    assert_eq!(before, buf);
    assert_eq!(state, hashes(&v));
    buf.turn.fill(999);
    buf.reward.fill(99.);
    v.reset(None, Some(&[3]), buf.as_mut()).unwrap();
    assert_eq!(buf.turn, [11, 11, 11, 1, 11, 11, 11, 11]);
    assert_eq!(buf.episode, [0, 0, 0, 1, 0, 0, 0, 0]);
    assert_eq!(buf.reward, [0.; 24]);
    assert_eq!(buf.seat, [0; 8]);
    for (i, game) in games.iter().enumerate().filter(|(i, _)| *i != 3) {
        assert_eq!(gameplay_hash(v.env(i).game()), gameplay_hash(game.game()));
    }
    v.step(&[0; 8], buf.as_mut()).unwrap();
}

fn replay_fault(dump: &serde_json::Value, message: &str) {
    assert_eq!(dump["profile"], "fault");
    let cfg = serde_json::from_value(dump["config"].clone()).unwrap();
    let turn = serde_json::from_value(dump["config"]["fault_turn"].clone()).unwrap();
    let mut replay = batch(cfg, fault_profile(turn).plugins, 1).unwrap();
    let mut buf = Buffers::new(replay.spec());
    replay
        .reset(Some(&[dump["seed"].as_u64().unwrap()]), None, buf.as_mut())
        .unwrap();
    let actions: Vec<Action> = serde_json::from_value(dump["learner_actions"].clone()).unwrap();
    let (last, prefix) = actions.split_last().unwrap();
    let mut play = |action: &Action| {
        let menu = replay.env(0).candidates();
        let index = menu.iter().position(|a| a == action).unwrap();
        replay.step(&[index as i64], buf.as_mut())
    };
    for action in prefix {
        play(action).unwrap();
    }
    let Err(BatchError::Panicked(reports)) = play(last) else {
        panic!("the final recorded action did not reproduce the fault")
    };
    assert_eq!(reports[0].message, message);
    assert!(reports[0].dump.is_none());
}

#[test]
fn c14_civvis_env_var_refused() {
    const FLAG: &str = "CIVVIS_ENVELOPE_AUDIT";
    if std::env::var_os(FLAG).is_some() {
        assert!(matches!(batch(EnvConfig::micro_duel(),raw_profile(),1),
            Err(BatchError::CivvisEnvVar(name)) if name == FLAG));
        assert!(
            matches!(Env::try_new(EnvConfig::micro_duel(),raw_profile()),
            Err(ConfigError::CivvisEnvVar(name)) if name == FLAG)
        );
        return;
    }
    assert!(Command::new(std::env::current_exe().unwrap())
        .args(["--exact", "c14_civvis_env_var_refused"])
        .env(FLAG, "1")
        .status()
        .unwrap()
        .success());
}

#[test]
fn c5_single_env_refuses_blind_seeds_before_world_generation() {
    let cfg = EnvConfig {
        speed: "invalid".into(),
        ..EnvConfig::micro_duel()
    };
    let mut env = Env::new(cfg, raw_profile());
    assert!(matches!(
        env.try_reset(20100),
        Err(ConfigError::BlindSeed(20100))
    ));
    assert!(matches!(env.try_reset(100_000), Err(ConfigError::Speed(_))));
}

#[test]
fn invalid_config_is_reported_before_reset() {
    let cfg = EnvConfig {
        speed: "unknown".into(),
        ..EnvConfig::micro_duel()
    };
    assert!(matches!(
        batch(cfg, raw_profile(), 1),
        Err(BatchError::Config(ConfigError::Speed(_)))
    ));
    assert!(batch(EnvConfig::micro_duel(), raw_profile(), 0).is_err());
    let cfg = EnvConfig {
        k_max: 0,
        ..EnvConfig::micro_duel()
    };
    assert!(batch(cfg, raw_profile(), 1).is_err());
}

#[test]
fn c16_manifest_records_the_build_and_simulation() {
    let v = batch(EnvConfig::micro_duel(), raw_profile(), 1).unwrap();
    let m = v.manifest();
    assert_eq!(m["contract"], "civvis-rl/2");
    assert_eq!(
        m["civvis_commit"],
        include_str!("../../../../manifests/civvis_pin.txt").trim()
    );
    assert_eq!(m["rules_fingerprint"], "fnv1a64:193d6179c1b5efb3");
    assert_eq!(m["readback"]["width"], 28);
    assert_eq!(m["seats"][0], "Learner");
    assert_eq!(m["num_threads"], 2);
    assert_eq!(m["crate_versions"]["civvis"], "0.6.0");
    assert_eq!(m["crate_versions"]["civvis-env"], env!("CARGO_PKG_VERSION"));
    assert!(m["rustc"].as_str().unwrap().starts_with("rustc "));
    assert_eq!(m["arch"], std::env::consts::ARCH);
    assert_eq!(m["os"], std::env::consts::OS);
    assert!(!m["cpu"].as_str().unwrap().is_empty());
    assert_eq!(m["cand_vocab"], serde_json::json!([]));
}

#[test]
fn c3_truncation_preserves_the_post_action_view_for_bootstrapping() {
    use civvis_env::plugin::{Encoder, ObsRowMut};
    struct CityCount;
    impl Encoder for CityCount {
        fn wants_view(&self) -> bool {
            true
        }
        fn spec(&self, _: &EnvConfig) -> ObsSpec {
            ObsSpec {
                global: 3,
                ..ObsSpec::default()
            }
        }
        fn encode(&self, ctx: &DecisionCtx<'_>, candidates: &[Action], row: ObsRowMut<'_>) {
            let view = ctx.view.unwrap();
            row.global.copy_from_slice(&[
                view.turn as f32,
                view.player_city_ids(ctx.seat).len() as f32,
                candidates.len() as f32,
            ]);
            row.cand_id.fill(1);
            row.cand_tiles.fill(-1);
        }
    }
    let mut runs = [0, 1].map(|max_decisions| {
        let cfg = EnvConfig {
            max_decisions,
            ..EnvConfig::micro_duel()
        };
        let profile = Profile {
            encoder: Arc::new(CityCount),
            ..raw_profile()
        };
        let mut v = batch(cfg, profile, 1).unwrap();
        let mut buf = Buffers::new(v.spec());
        v.reset(Some(&[100_001]), None, buf.as_mut()).unwrap();
        let found = v
            .env(0)
            .candidates()
            .iter()
            .position(|a| matches!(a, Action::FoundCity { .. }))
            .unwrap();
        v.step(&[found as i64], buf.as_mut()).unwrap();
        (v, buf)
    });
    assert_eq!(runs[0].1.global[..2], [1., 1.]);
    assert!(runs[0].1.global[2] > 0.);
    assert_eq!(runs[1].1.global, runs[0].1.global);
    let (v, buf) = &mut runs[1];
    assert_eq!(buf.seat, [-1]);
    assert!(buf.cand_id.iter().all(|&id| id == -1));
    assert!(buf.truncated[0] && !buf.terminated[0]);
    assert!(buf.cand_mask.iter().all(|&m| !m));
    v.step(&[-1], buf.as_mut()).unwrap();
    assert!(buf.autoreset[0] && !buf.truncated[0]);
    assert_eq!(buf.global[..2], [1., 0.]);
}

#[test]
fn c15_batch_fork_and_restore_are_atomic() {
    let mut v = batch(EnvConfig::micro_duel(), raw_profile(), 2).unwrap();
    assert!(matches!(
        v.snapshot(0),
        Err(BatchError::NotReset { env: 0 })
    ));
    let mut buf = Buffers::new(v.spec());
    v.reset(Some(&[100_120, 100_121]), None, buf.as_mut())
        .unwrap();
    let original = hashes(&v);
    assert_ne!(original[0], original[1]);
    let snapshot = v.snapshot(1).unwrap();
    assert!(matches!(
        v.fork_env(1, 2),
        Err(BatchError::EnvId { env: 2, .. })
    ));
    assert!(matches!(
        v.restore(0, b"{"),
        Err(BatchError::Snapshot { env: 0, .. })
    ));
    assert_eq!(hashes(&v), original);
    v.fork_env(0, 1).unwrap();
    assert_eq!(hashes(&v), [original[0]; 2]);
    v.step(&[0, 0], buf.as_mut()).unwrap();
    let advanced = hashes(&v);
    assert_eq!(advanced[0], advanced[1]);
    assert_ne!(advanced[0], original[0]);
    v.restore(0, &snapshot).unwrap();
    assert_eq!(hashes(&v), [original[1], advanced[1]]);
}

#[test]
fn c15_invalid_utf8_in_an_ignored_field_cannot_publish_a_restore() {
    let mut v = VecEnv::new_named(
        EnvConfig::micro_duel(),
        NamedProfile {
            name: "raw",
            plugins: raw_profile(),
            settings: Default::default(),
        },
        2,
        Some(1),
        SeedPolicy::from_splits(42, false),
        Some(std::env::temp_dir()),
    )
    .unwrap();
    let mut buf = Buffers::new(v.spec());
    v.reset(Some(&[100_303, 100_304]), None, buf.as_mut())
        .unwrap();
    let before = hashes(&v);
    let snapshot = String::from_utf8(v.snapshot(1).unwrap()).unwrap();
    let offset = snapshot.rfind(r#""turn":{"#).unwrap() + r#""turn":{"#.len();
    let mut bytes = snapshot.into_bytes();
    bytes.splice(offset..offset, b"\"unused\":\"\xff\",".iter().copied());
    assert!(matches!(
        v.restore(0, &bytes),
        Err(BatchError::Snapshot { env: 0, .. })
    ));
    assert_eq!(hashes(&v), before);
}

#[test]
fn c11_restored_branches_dump_their_replay_origin() {
    let dir = std::env::temp_dir().join(format!("civvis-rl-restore-{}", std::process::id()));
    let cfg = EnvConfig {
        seats: vec![SeatKind::Learner, SeatKind::Random, SeatKind::Basic],
        ..EnvConfig::micro_duel()
    };
    let mut v = VecEnv::new_named(
        cfg,
        fault_profile(11),
        2,
        Some(2),
        SeedPolicy::from_splits(42, false),
        Some(dir.clone()),
    )
    .unwrap();
    let mut buf = Buffers::new(v.spec());
    v.reset(Some(&[100_303, 100_304]), None, buf.as_mut())
        .unwrap();
    for _ in 0..8 {
        v.step(&[0; 2], buf.as_mut()).unwrap();
    }
    let board = v.snapshot(0).unwrap();
    v.restore(0, &board).unwrap();
    v.step(&[0; 2], buf.as_mut()).unwrap();
    v.fork_env(0, 1).unwrap();
    let Err(BatchError::Panicked(reports)) = v.step(&[0; 2], buf.as_mut()) else {
        panic!("expected both branches to hit the fault");
    };
    assert_eq!(reports.len(), 2);
    for report in reports {
        let path = report.dump.unwrap();
        let dump: serde_json::Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        assert_eq!(dump["profile"], "fault");
        assert_eq!(dump["config"]["fault_turn"], 11);
        assert_eq!(dump["snapshot"].as_str().unwrap().as_bytes(), board);
        // Replaying a fork must restart the RandomAi stream at this action offset.
        let offsets: &[usize] = if report.env == 1 { &[1] } else { &[] };
        assert_eq!(dump["fork_offsets"], serde_json::json!(offsets));
        assert_eq!(
            dump["learner_actions"],
            serde_json::json!([Action::EndTurn, Action::EndTurn])
        );
        fs::remove_file(path).unwrap();
    }
    fs::remove_dir(dir).unwrap();
    assert!(matches!(v.try_env(0), Err(BatchError::Poisoned { env: 0 })));
    assert!(matches!(
        v.restore(0, &board),
        Err(BatchError::Poisoned { env: 0 })
    ));
    v.reset(None, Some(&[1]), buf.as_mut()).unwrap();
    assert!(matches!(
        v.fork_env(1, 0),
        Err(BatchError::Poisoned { env: 0 })
    ));
}

#[test]
fn c5_branching_does_not_rewind_slot_seeds() {
    let mut v = batch(EnvConfig::micro_duel(), raw_profile(), 2).unwrap();
    let mut buf = Buffers::new(v.spec());
    v.reset(None, None, buf.as_mut()).unwrap();
    let save = v.snapshot(1).unwrap();
    let policy = SeedPolicy::from_splits(42, false);
    for episode in 1..=3 {
        v.reset(None, Some(&[1]), buf.as_mut()).unwrap();
        assert_eq!(buf.episode, [0, episode]);
        assert_eq!(v.env(1).seed(), episode_seed(&policy, 1, episode));
        if episode == 1 {
            v.fork_env(0, 1).unwrap();
        } else {
            v.restore(1, &save).unwrap();
        }
    }
}
