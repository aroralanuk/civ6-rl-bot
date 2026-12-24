//! C15. Fork is an identity guarantee. Snapshot is a measurement.

use std::fmt::Write;
use std::path::Path;

use civvis::game::{Action, Game};
use civvis::rng::Rng;
use civvis_domination::menu::domination_profile;
use civvis_domination::verdict::TerminalVerdict;
use civvis_env::config::{
    EnvConfig,
    SeatKind::{self, Advanced, Basic, Learner},
};
use civvis_env::env::{Env, SnapshotError, StepError};
use civvis_env::hash::{gameplay_hash, gameplay_value};
use civvis_env::raw::raw_profile;
use civvis_env::seed::SeedPolicy;
use serde_json::Value;

fn duel(opponent: SeatKind) -> Env {
    Env::new(
        EnvConfig {
            seats: vec![Learner, opponent, Basic],
            ..EnvConfig::micro_duel()
        },
        domination_profile(Default::default(), Default::default()),
    )
}

fn found(env: &mut Env) {
    let index = env
        .candidates()
        .iter()
        .position(|a| matches!(a, Action::FoundCity { .. }))
        .unwrap();
    assert!(!env.step(index).unwrap().refused);
}

#[test]
fn fork_continuation_is_exact() {
    for opponent in [Advanced, Basic] {
        let mut env = duel(opponent);
        env.reset(100_200);
        found(&mut env);
        for _ in 0..5 {
            env.step(0).unwrap();
        }
        let mut rng = Rng::new(100_202);
        let mut branch = env.fork();
        let turn = env.game().turn;
        for i in 0..200 {
            assert_eq!(
                env.decision().unwrap().turn,
                branch.decision().unwrap().turn
            );
            assert_eq!(env.candidates(), branch.candidates());
            let index = rng.below(env.candidates().len());
            assert_eq!(env.step(index).unwrap(), branch.step(index).unwrap());
            assert_eq!(
                gameplay_hash(env.game()),
                gameplay_hash(branch.game()),
                "{opponent:?} step {i}"
            );
        }
        assert!(env.game().turn > turn);
        assert_eq!(env.game().log, branch.game().log);
    }
}

#[test]
fn fork_preserves_judge_history_after_capital_transfer() {
    // A third major makes it possible to stop after conquest. In a duel
    // KeepCity can auto-play the only choice and finish in the same step.
    let cfg = EnvConfig {
        players: 3,
        civs: vec!["Rome".into(); 3],
        seats: vec![Advanced, Learner, Basic, Basic],
        ..EnvConfig::micro_duel()
    };
    let mut env = Env::new(
        cfg,
        domination_profile(Default::default(), Default::default()),
    );
    env.reset(100_215);
    found(&mut env);
    while !env
        .game()
        .cities
        .values()
        .any(|c| c.is_capital && c.original_owner == 2 && c.owner == 0)
    {
        env.step(0).unwrap();
    }
    assert!(env.decision().is_some());
    assert_eq!(
        env.game().cities.values().filter(|c| c.is_capital).count(),
        3
    );
    let mut branch = env.fork();
    loop {
        assert_eq!(env.candidates(), branch.candidates());
        let a = env.step(0).unwrap();
        let b = branch.step(0).unwrap();
        assert_eq!(a, b);
        if a.terminated {
            let outcomes = a.outcomes.unwrap();
            assert_eq!(outcomes.len(), 4);
            assert_eq!(outcomes[0].code, TerminalVerdict::MilitaryCapitalWin as i8);
            assert_eq!(outcomes[0].reward, 1.0);
            break;
        }
    }
}

#[test]
fn c15_restore_resumes_pending_orders_but_never_revives_a_done_row() {
    let cfg = EnvConfig {
        max_decisions: 2,
        ..EnvConfig::micro_duel()
    };
    let mut env = Env::new(cfg, raw_profile());
    env.reset(100_200);
    found(&mut env);
    let pending = env.snapshot();
    let turn = env.decision().unwrap().turn.clone();
    assert!(env.step(0).unwrap().truncated);
    let done = env.snapshot();
    env.restore(&pending).unwrap();
    assert_eq!(*env.decision().unwrap().turn, turn);
    assert!(env.step(0).unwrap().truncated);
    env.reset(100_201);
    env.restore(&done).unwrap();
    assert_eq!(env.seed(), 100_200);
    assert!(env.decision().is_none());
    assert_eq!(env.step(0), Err(StepError::NotAwaitingDecision));
}

#[test]
fn c15_invalid_restore_is_atomic() {
    let mut env = duel(Basic);
    env.reset(100_200);
    found(&mut env);
    let before = env.snapshot();
    let mut wrong = duel(Advanced);
    wrong.reset(100_201);
    let mut raw = Env::new(
        EnvConfig {
            seats: vec![Learner, Basic, Basic],
            ..EnvConfig::micro_duel()
        },
        raw_profile(),
    );
    raw.reset(100_201);
    assert!(matches!(
        env.restore(&before[..before.len() / 2]),
        Err(SnapshotError::Decode(_))
    ));
    assert!(matches!(
        env.restore(&wrong.snapshot()),
        Err(SnapshotError::Incompatible("config"))
    ));
    assert!(matches!(
        env.restore(&raw.snapshot()),
        Err(SnapshotError::Incompatible("observation spec"))
    ));
    let mut edited: Value = serde_json::from_slice(&before).unwrap();
    let blind = SeedPolicy::from_splits(0, false).blind.0;
    // Only edit the saved seed. Never generate or run a blind game.
    edited["game"]["seed"] = blind.into();
    let err = env
        .restore(&serde_json::to_vec(&edited).unwrap())
        .unwrap_err();
    assert!(err.to_string().contains("locked blind split"));
    edited["game"]["seed"] = env.seed().into();
    edited["turn"]["seat"] = 1.into();
    let err = env
        .restore(&serde_json::to_vec(&edited).unwrap())
        .unwrap_err();
    assert!(err.to_string().contains("seat-turn"));
    assert!(env.snapshot() == before);
}

#[test]
fn c15_restore_contains_plugin_panics() {
    use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource};
    struct Fault;
    impl MenuSource for Fault {
        fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
            if ctx.game.seed == 100_200 {
                panic!("restore menu fault");
            }
            out.push(Action::EndTurn);
            MenuOutcome::Ready
        }
    }
    let mut profile = raw_profile();
    profile.menu = std::sync::Arc::new(Fault);
    let mut dst = Env::new(EnvConfig::micro_duel(), profile);
    dst.reset(100_201);
    let before = dst.snapshot();
    let mut src = Env::new(EnvConfig::micro_duel(), raw_profile());
    src.reset(100_200);
    let err = dst.restore(&src.snapshot()).unwrap_err();
    assert!(err.to_string().contains("restore menu fault"));
    assert!(dst.snapshot() == before);
}

// CIVVIS exposes setters but no getters. Observe fresh memory and a stale
// mid-turn war ledger on a disposable copy of the restored game.
fn assert_flags(mut game: Game) {
    // The starting warrior must vacate the combat purchase slot.
    let movement = game
        .legal_actions(0)
        .into_iter()
        .find(|a| matches!(a, Action::Move { .. }))
        .unwrap();
    game.apply(0, &movement).unwrap();
    game.players[0].met.insert(1);
    game.players[1].met.insert(0);
    game.apply(0, &Action::DeclareWar { player: 1 }).unwrap();
    let strength = |g: &Game| {
        g.wars[&(0, 1)]
            .participants
            .iter()
            .find(|p| p.player == 0)
            .unwrap()
            .peak_strength
            .unwrap()
    };
    let before = strength(&game);
    game.players[0].remembered_tiles.forget_all();
    game.players[0].gold = 1000.;
    game.apply(
        0,
        &Action::Buy {
            city: game.player_city_ids(0)[0],
            unit: civvis::name!("warrior"),
            currency: "gold".into(),
            formation: 0,
        },
    )
    .unwrap();
    assert!(!game.players[0].remembered_tiles.is_empty());
    assert_eq!(strength(&game), before);
    game.sync_war_log();
    assert!(strength(&game) > before);
}

// First changed field of the C14 board, with original and restored values.
fn diff(a: &Value, b: &Value) -> Option<String> {
    match (a, b) {
        _ if a == b => None,
        (Value::Object(x), Value::Object(y)) => x.keys().chain(y.keys()).find_map(|k| {
            if !x.contains_key(k) || !y.contains_key(k) {
                return Some(format!(".{k} missing on one side"));
            }
            diff(&x[k], &y[k]).map(|d| format!(".{k}{d}"))
        }),
        (Value::Array(x), Value::Array(y)) if x.len() == y.len() => x
            .iter()
            .zip(y)
            .enumerate()
            .find_map(|(i, (v, w))| diff(v, w).map(|d| format!("[{i}]{d}"))),
        (Value::Array(x), Value::Array(y)) => Some(format!(".len {} → {}", x.len(), y.len())),
        _ => Some(format!(" {a} → {b}")),
    }
}

fn board_diff(a: &Env, b: &Env) -> Option<String> {
    if gameplay_hash(a.game()) == gameplay_hash(b.game()) {
        return None;
    }
    diff(&gameplay_value(a.game()), &gameplay_value(b.game()))
        .or_else(|| Some("hash mismatch".into()))
}

#[test]
fn snapshot_restore_reports_exactness() {
    let mut rows = String::new();
    let (mut immediate, mut continued) = (0, 0);
    for i in 0..50 {
        let seed = 100_200 + i;
        let opponent = if i % 2 == 0 { Advanced } else { Basic };
        let mut original = duel(opponent);
        original.reset(seed);
        found(&mut original);
        for _ in 0..(i / 2) {
            original.step(0).unwrap();
        }
        let turn = original.game().turn;
        let mut restored = duel(opponent);
        restored.restore(&original.snapshot()).unwrap();
        if i == 0 {
            assert_flags(restored.game().clone());
        }
        let board = board_diff(&original, &restored);
        immediate += usize::from(board.is_none());
        let mut first = None;
        for n in 1..=8 {
            let a = original.step(0).unwrap();
            let b = restored.step(0).unwrap();
            let delta = board_diff(&original, &restored)
                .or_else(|| (a != b).then(|| format!("status {a:?} → {b:?}")))
                .or_else(|| {
                    (original.candidates() != restored.candidates())
                        .then(|| "candidates".to_owned())
                });
            if let Some(d) = delta {
                first = Some(format!("step {n} {d}"));
                break;
            }
            if a.seat.is_none() {
                break;
            }
        }
        continued += usize::from(first.is_none());
        writeln!(
            rows,
            "| {seed} | {opponent:?} | {turn} | {} | {} |",
            board.as_deref().unwrap_or("equal"),
            first.as_deref().unwrap_or("equal")
        )
        .unwrap();
    }
    let report = format!(
        "# Snapshot exactness (C15)

Micro-Duel with the Domination profile and Basic Free Cities. Seat 0 founds
its capital, then chooses index 0. Fifty train seeds, one snapshot each.
The first difference shows original → restored.

| Comparison | Equal | Rate |
|---|---:|---:|
| C14 gameplay hash immediately after restore | {immediate}/50 | {}% |
| Next eight steps or until done, matching hashes, statuses and menus | {continued}/50 | {}% |

Continuation starts with the first step after restore. A match over this
window does not guarantee later equality. Serde omits the action log and
restore restarts the AI and judge. Use fork for exact Advanced or Basic
continuation.

| Seed | Opponent | Turn | Immediate board | First continuation difference |
|---:|---|---:|---|---|
{rows}",
        immediate * 2,
        continued * 2,
    );
    let path = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../results/snapshot_exactness.md");
    std::fs::create_dir_all(path.parent().unwrap()).unwrap();
    std::fs::write(&path, &report).unwrap();
    assert_eq!(std::fs::read_to_string(path).unwrap(), report);
}
