//! Compare each flat output directly with independent, unbatched games. Do not
//! use split_rows to read the result: a stride bug could then cancel itself out.

use civvis::action_space::kind_index;
use civvis::rng::Rng;
use civvis_domination::menu::domination_profile;
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::env::{Env, Status};
use civvis_env::layout::{BatchBuffers as Buffers, BatchSpec};
use civvis_env::plugin::ObsRowMut;
use civvis_env::seed::{episode_seed, SeedPolicy};
use civvis_env::vec::VecEnv;

const N: usize = 8;
const K: usize = 16;

#[test]
fn c5_batch_equals_independent_envs() {
    let cfg = EnvConfig {
        // Frequent, staggered episode boundaries and both full and short menus.
        max_turns: 5,
        order_cap: 4,
        k_max: K,
        seats: vec![SeatKind::Learner, SeatKind::Random, SeatKind::Basic],
        ..EnvConfig::micro_duel()
    };
    let profile = domination_profile(Default::default(), Default::default());
    let shape = profile.encoder.spec(&cfg);
    assert_eq!((shape.planes, shape.global, shape.feat_dim), (41, 48, 144));
    let seed_policy = || SeedPolicy::from_splits(100_600, false);
    let mut batches = [1, 4].map(|threads| {
        let batch = VecEnv::new(
            cfg.clone(),
            profile.clone(),
            N,
            Some(threads),
            seed_policy(),
            None,
        )
        .unwrap();
        let out = Buffers::new(batch.spec());
        (threads, batch, out)
    });
    let mut singles: Vec<_> = (0..N)
        .map(|_| Env::new(cfg.clone(), profile.clone()))
        .collect();
    // Allocate once for the independent encoder. The terminal reference
    // has zero features and no candidates, including in the padded columns.
    let mut terminal = Buffers::new(&BatchSpec {
        num_envs: 1,
        players: cfg.seats.len(),
        k_max: K,
        obs: shape,
    });
    terminal.cand_id.fill(-1);
    terminal.cand_tiles.fill(-1);
    let mut encoded = terminal.clone();
    let seeds = seed_policy();
    let mut episodes = [0; N];
    let mut rng = Rng::new(100_601);
    let mut saw_overflow = false;

    for step in 0..=300 {
        let actions: [i64; N] = std::array::from_fn(|i| {
            let env = &singles[i];
            if step == 0 || env.candidates().is_empty() {
                -1 // Ignored on NEXT_STEP.
            } else {
                rng.below(env.candidates().len().min(K)) as i64
            }
        });
        for (_, batch, out) in &mut batches {
            if step == 0 {
                batch.reset(None, None, out.as_mut()).unwrap();
            } else {
                batch.step(&actions, out.as_mut()).unwrap();
            }
        }
        for (i, env) in singles.iter_mut().enumerate() {
            let auto = step > 0 && actions[i] == -1;
            episodes[i] += u64::from(auto);
            let status = if step == 0 || auto {
                env.reset(episode_seed(&seeds, i, episodes[i]))
            } else {
                env.step(actions[i] as usize).unwrap()
            };
            saw_overflow |= env.candidates().len() > K;
            let expected = if let Some(ctx) = env.decision() {
                let count = env.candidates().len().min(K);
                profile.encoder.encode(
                    &ctx,
                    &env.candidates()[..count],
                    ObsRowMut {
                        spatial: &mut encoded.spatial,
                        global: &mut encoded.global,
                        cand_feats: &mut encoded.cand_feats,
                        cand_id: &mut encoded.cand_id,
                        cand_tiles: &mut encoded.cand_tiles,
                    },
                );
                &encoded
            } else {
                assert!(status.terminated);
                &terminal
            };
            for (threads, batch, out) in &batches {
                let at = format!(
                    "{threads} threads, step {step}, env {i}, seed {}",
                    env.seed()
                );
                assert_eq!(batch.env(i).seed(), env.seed(), "{at}");
                assert_eq!(out.episode[i], episodes[i], "{at}");
                assert_eq!(out.autoreset[i], auto, "{at}");
                assert_row(out, i, env, &status, &at);
                assert_observation(out, i, expected, &at);
            }
        }
    }
    assert!(saw_overflow && episodes.iter().all(|&episode| episode > 0));
}

fn assert_row(out: &Buffers, i: usize, env: &Env, status: &Status, at: &str) {
    let turn = env.game().turn as i32;
    let seat = status.seat.map_or(-1, |s| s as i8);
    let count = env.candidates().len().min(K);
    assert_eq!(out.turn[i], turn, "{at}");
    assert_eq!(out.seat[i], seat, "{at}");
    assert_eq!(out.terminated[i], status.terminated, "{at}");
    assert_eq!(out.truncated[i], status.truncated, "{at}");
    assert_eq!(out.refused[i], status.refused, "{at}");
    assert_eq!(out.cand_count[i], count as i32, "{at}");
    assert_eq!(
        out.overflow[i],
        (env.candidates().len() - count) as i32,
        "{at}"
    );
    for (p, reward) in status.rewards.iter().enumerate() {
        let col = i * status.rewards.len() + p;
        let verdict = status.outcomes.as_ref().map_or(-1, |v| v[p].code);
        assert_eq!(
            out.reward[col].to_bits(),
            reward.to_bits(),
            "{at}, player {p}"
        );
        assert_eq!(out.verdict[col], verdict, "{at}, player {p}");
    }
    for j in 0..K {
        let col = i * K + j;
        let kind = env.candidates().get(j).map_or(-1, |a| kind_index(a) as i16);
        assert_eq!(out.cand_kind[col], kind, "{at}, candidate {j}");
        assert_eq!(out.cand_mask[col], j < count, "{at}, candidate {j}");
    }
}

fn assert_observation(out: &Buffers, i: usize, expected: &Buffers, at: &str) {
    for (name, actual, single) in [
        ("spatial", &out.spatial, &expected.spatial),
        ("global", &out.global, &expected.global),
        ("cand_feats", &out.cand_feats, &expected.cand_feats),
    ] {
        let start = i * single.len();
        let row = &actual[start..start + single.len()];
        if let Some(j) = row
            .iter()
            .zip(single)
            .position(|(a, b)| a.to_bits() != b.to_bits())
        {
            panic!("{at}, {name}[{j}] was {}, expected {}", row[j], single[j]);
        }
    }
    assert_eq!(
        &out.cand_id[i * K..(i + 1) * K],
        expected.cand_id,
        "{at}, cand_id"
    );
    assert_eq!(
        &out.cand_tiles[i * K * 4..(i + 1) * K * 4],
        expected.cand_tiles,
        "{at}, cand_tiles"
    );
}
