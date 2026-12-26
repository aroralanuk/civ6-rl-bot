//! Matched-action throughput. Keep recording, resets, hashing and Python
//! preflight outside the timed loops. A sample spans the whole schedule.
#![forbid(unsafe_code)]

#[path = "step/native.rs"]
mod native;

use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

use civvis::game::Action;
use civvis_domination::menu::domination_profile;
use civvis_env::config::EnvConfig;
use civvis_env::hash::gameplay_hash;
use civvis_env::layout::BatchBuffers;
use civvis_env::raw::raw_profile;
use civvis_env::seed::{splitmix64, SeedPolicy};
use civvis_env::vec::VecEnv;
use criterion::{criterion_group, criterion_main, Criterion, SamplingMode};
use native::Native;
use rayon::prelude::*;
use rayon::{ThreadPool, ThreadPoolBuilder};
use serde::Serialize;

#[derive(Serialize, PartialEq, Debug)]
struct ResultRow {
    decisions: usize,
    hashes: Vec<u64>,
}

struct Run {
    envs: VecEnv,
    out: [BatchBuffers; 2],
    pool: ThreadPool,
    seeds: Vec<u64>,
    indices: Vec<Vec<i64>>,
    orders: Vec<Vec<Vec<Action>>>,
}

impl Run {
    fn record(n: usize, threads: usize, raw: bool) -> Self {
        let profile = if raw {
            raw_profile()
        } else {
            domination_profile(Default::default(), Default::default())
        };
        let mut envs = VecEnv::new(
            EnvConfig::micro_duel(),
            profile,
            n,
            Some(threads),
            SeedPolicy::from_splits(0, false),
            None,
        )
        .unwrap();
        let pool = ThreadPoolBuilder::new()
            .num_threads(threads)
            .stack_size(32 << 20)
            .build()
            .unwrap();
        let mut out = BatchBuffers::new(envs.spec());
        let seeds: Vec<_> = (500_000..).take(n).collect();
        envs.reset(Some(&seeds), None, out.as_mut()).unwrap();
        let mut indices = vec![];
        let mut orders = vec![];
        for t in 0..64_u64 {
            let mut row = Vec::with_capacity(n);
            let mut starts = Vec::with_capacity(n);
            for (i, &seed) in seeds.iter().enumerate() {
                let env = envs.env(i);
                let menu = &env.candidates()[..out.cand_count[i] as usize];
                let draw = splitmix64(seed ^ (t << 32)) as usize;
                // Settle the capital, then sample across the menu with an
                // extra one-in-eight chance of yielding to the opponents.
                let idx = menu
                    .iter()
                    .position(|a| matches!(a, Action::FoundCity { .. }))
                    .unwrap_or_else(|| {
                        if draw.is_multiple_of(8) {
                            0
                        } else {
                            (draw / 8) % menu.len()
                        }
                    });
                row.push(idx as i64);
                starts.push((env.game().log.len(), menu[idx].clone()));
            }
            envs.step(&row, out.as_mut()).unwrap();
            let mut batch = Vec::with_capacity(n);
            for (i, (start, action)) in starts.into_iter().enumerate() {
                assert!(
                    !out.refused[i] && !out.autoreset[i] && out.cand_count[i] > 0,
                    "non-playable schedule at seed {} step {t}",
                    seeds[i]
                );
                let actual: Vec<_> = envs
                    .env(i)
                    .game()
                    .log
                    .since(start)
                    .filter(|(seat, _)| *seat == 0)
                    .map(|(_, a)| a.clone())
                    .collect();
                assert_eq!(actual.first(), Some(&action));
                batch.push(actual);
            }
            indices.push(row);
            orders.push(batch);
        }
        let out = [out, BatchBuffers::new(envs.spec())];
        Self {
            envs,
            out,
            pool,
            seeds,
            indices,
            orders,
        }
    }

    fn native_games(&self) -> Vec<Native> {
        let config = EnvConfig::micro_duel();
        let seeds = &self.seeds;
        self.pool.install(|| {
            seeds
                .par_iter()
                .map(|&seed| Native::new(config.build(seed).unwrap()))
                .collect()
        })
    }

    fn reset(&mut self) {
        self.envs
            .reset(Some(&self.seeds), None, self.out[1].as_mut())
            .unwrap();
    }

    fn replay(&mut self) {
        for (t, row) in self.indices.iter().enumerate() {
            self.envs.step(row, self.out[t % 2].as_mut()).unwrap();
        }
    }

    fn preflight(&mut self, profile: &str) -> serde_json::Value {
        let mut games = self.native_games();
        native::replay(&self.pool, &mut games, &self.orders);
        let raw = ResultRow {
            decisions: self.orders.iter().map(Vec::len).sum(),
            hashes: games.iter().map(|g| gameplay_hash(&g.game)).collect(),
        };
        self.reset();
        for buffer in &mut self.out {
            buffer.cand_count.fill(-1);
        }
        self.replay();
        for buffer in &self.out {
            assert!(
                buffer.cand_count.iter().all(|&count| count > 0),
                "both output buffers must be written during replay"
            );
        }
        let rust = ResultRow {
            decisions: self.indices.iter().map(Vec::len).sum(),
            hashes: (0..self.seeds.len())
                .map(|i| gameplay_hash(self.envs.env(i).game()))
                .collect(),
        };
        assert_eq!(raw, rust, "native and batched replay diverged");
        serde_json::json!({
            "profile": profile, "seeds": self.seeds, "indices": self.indices,
            "threads": self.pool.current_num_threads(), "raw": raw, "rust": rust,
        })
    }
}

fn verify_python(schedule: &serde_json::Value) {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let target = env::var_os("CARGO_TARGET_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| root.join("target"));
    let dir = target.join("step1");
    fs::create_dir_all(&dir).unwrap();
    fs::write(
        dir.join("schedule.json"),
        serde_json::to_vec(schedule).unwrap(),
    )
    .unwrap();
    let venv = env::var_os("VIRTUAL_ENV")
        .map(PathBuf::from)
        .unwrap_or_else(|| root.join(".venv"));
    let status = Command::new(venv.join("bin/python"))
        .arg(root.join("scripts/bench_scaling.py"))
        .arg("--preflight")
        .status()
        .expect("launch Python from the benchmark venv");
    assert!(status.success(), "Python replay diverged, refusing to time");
}

fn benchmark(c: &mut Criterion) {
    let mut matched = Run::record(64, 8, false);
    let mut fixed = Run::record(1, 1, true);
    verify_python(&serde_json::json!({
        "matched": matched.preflight("domination"), "fixed": fixed.preflight("raw"),
    }));
    let mut group = c.benchmark_group("step");
    group
        .sample_size(10)
        .sampling_mode(SamplingMode::Flat)
        .warm_up_time(Duration::from_secs(1))
        .measurement_time(Duration::from_secs(5));
    group.bench_function("raw_civvis", |b| {
        b.iter_custom(|iters| {
            (0..iters)
                .map(|_| {
                    let mut games = matched.native_games();
                    let start = Instant::now();
                    native::replay(&matched.pool, &mut games, &matched.orders);
                    start.elapsed()
                })
                .sum()
        })
    });
    for (name, run) in [("rust_vecenv", matched), ("rust_raw", fixed)] {
        let mut run = run;
        group.bench_function(name, |b| {
            b.iter_custom(|iters| {
                (0..iters)
                    .map(|_| {
                        run.reset();
                        let start = Instant::now();
                        run.replay();
                        start.elapsed()
                    })
                    .sum()
            })
        });
    }
}

criterion_group!(benches, benchmark);
criterion_main!(benches);
