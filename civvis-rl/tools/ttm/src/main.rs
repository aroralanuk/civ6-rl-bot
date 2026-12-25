//! One process per map to avoid contending on CIVVIS's Name interner.
//! Complete map shards are reusable only by the same build and study.
#![forbid(unsafe_code)]

mod play;

use std::env;
use std::fs;
use std::hash::{DefaultHasher, Hasher};
use std::io::{self, Write};
use std::ops::Range;
use std::path::PathBuf;
use std::process::{self, Command};
use std::thread;

use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::manifest::{CIVVIS_COMMIT, CONTRACT};
use civvis_env::seed::SeedPolicy;
use rayon::prelude::*;
use serde::{Deserialize, Serialize};
use serde_json::Value;

type Result<T> = std::result::Result<T, Box<dyn std::error::Error + Send + Sync>>;

#[derive(Debug, Deserialize, PartialEq, Serialize)]
struct Key<'a> {
    build: &'a str,
    contract: &'a str,
    civvis_commit: &'a str,
    opp: SeatKind,
    max_turns: u32,
    seed: u64,
    seat: usize,
    replicate: u64,
    fog_honest: bool,
}

#[derive(Serialize)]
struct Row<'a> {
    #[serde(flatten)]
    key: Key<'a>,
    #[serde(flatten)]
    pair: play::Pair,
}

struct Study {
    opponent: SeatKind,
    turns: u32,
    seeds: Range<u64>,
    orders: usize,
    replicates: u64,
    workers: usize,
    shards: Option<PathBuf>,
    worker_seed: Option<u64>,
    build: String,
}

impl Study {
    fn parse() -> Result<Self> {
        let mut args = env::args().skip(1);
        let (mut opp, mut turns, mut seeds) = (None, None, None);
        let (mut orders, mut replicates) = (1, 1);
        let mut workers = env::var("RAYON_NUM_THREADS").ok();
        let (mut shards, mut worker_seed) = (None, None);
        while let Some(arg) = args.next() {
            let mut value = || {
                args.next()
                    .ok_or_else(|| format!("missing value after {arg}"))
            };
            match arg.as_str() {
                "--opp" => {
                    opp = Some(match value()?.as_str() {
                        "random" => SeatKind::Random,
                        "basic" => SeatKind::Basic,
                        _ => return Err("expected --opp random|basic".into()),
                    })
                }
                "--max-turns" => turns = Some(value()?.parse()?),
                "--seeds" => {
                    let range = value()?;
                    let (low, high) = range
                        .split_once("..")
                        .ok_or("expected --seeds START..END")?;
                    seeds = Some(low.parse()?..high.parse()?);
                }
                "--both-orders" => orders = 2,
                "--replicates" => replicates = value()?.parse()?,
                "--workers" => workers = Some(value()?),
                "--shards" => shards = Some(PathBuf::from(value()?)),
                "--worker-seed" => worker_seed = Some(value()?.parse()?),
                _ => return Err(format!("unknown argument {arg}").into()),
            }
        }
        let seeds = seeds.ok_or("missing --seeds")?;
        let policy = SeedPolicy::from_splits(0, false);
        let splits: Value =
            serde_json::from_str(include_str!("../../../../manifests/splits.json"))?;
        let dev: [u64; 2] = serde_json::from_value(splits["dev"].clone())?;
        if seeds.is_empty()
            || !(seeds.start >= policy.train.0 && seeds.end <= policy.train.1 + 1
                || seeds.start >= dev[0] && seeds.end <= dev[1] + 1)
        {
            return Err("seed range must be nonempty and entirely within train or dev".into());
        }
        let opponent = opp.ok_or("missing --opp")?;
        let turns = turns.ok_or("missing --max-turns")?;
        let workers = match workers {
            Some(n) => n.parse()?,
            None => thread::available_parallelism()?.get(),
        };
        if turns == 0 || workers == 0 || replicates == 0 {
            return Err("turns, workers and replicates must be positive".into());
        }
        if opponent == SeatKind::Basic && replicates != 1 {
            return Err("BasicAi is deterministic, use a single replicate".into());
        }
        let mut hash = DefaultHasher::new();
        hash.write(&fs::read(env::current_exe()?)?);
        let build = format!("{:016x}", hash.finish());
        if let Some(dir) = &mut shards {
            dir.push(format!(
                "{build}-{opponent:?}-t{turns}-o{orders}-r{replicates}"
            ));
        }
        Ok(Self {
            opponent,
            turns,
            orders,
            replicates,
            seeds,
            workers,
            shards,
            worker_seed,
            build,
        })
    }

    fn keys(&self, seed: u64) -> impl Iterator<Item = Key<'_>> {
        [false, true].into_iter().flat_map(move |fog_honest| {
            (0..self.orders).flat_map(move |seat| {
                (0..self.replicates).map(move |replicate| Key {
                    build: &self.build,
                    contract: CONTRACT,
                    civvis_commit: CIVVIS_COMMIT,
                    opp: self.opponent,
                    max_turns: self.turns,
                    seed,
                    seat,
                    replicate,
                    fog_honest,
                })
            })
        })
    }

    fn simulate(&self, seed: u64) -> Result<()> {
        if !self.seeds.contains(&seed) {
            return Err("worker seed must be in the requested range".into());
        }
        for key in self.keys(seed) {
            let mut cfg = EnvConfig::micro_duel();
            cfg.max_turns = key.max_turns;
            cfg.seats = vec![SeatKind::Learner, key.opp, SeatKind::Basic];
            cfg.seats.swap(0, key.seat);
            cfg.opponents_fog_honest = key.fog_honest;
            cfg.opponent_seed_salt = key.replicate;
            let pair = play::pair(cfg, seed, key.seat).map_err(|e| format!("{key:?}: {e}"))?;
            println!("{}", serde_json::to_string(&Row { key, pair })?);
        }
        Ok(())
    }

    fn shard(&self, seed: u64) -> Result<String> {
        let path = self
            .shards
            .as_ref()
            .map(|dir| dir.join(format!("{seed}.jsonl")));
        let cached = path.as_ref().is_some_and(|p| p.exists());
        let text = if let Some(p) = path.as_ref().filter(|_| cached) {
            fs::read_to_string(p)?
        } else {
            let child = Command::new(env::current_exe()?)
                .args(env::args_os().skip(1))
                .arg("--worker-seed")
                .arg(seed.to_string())
                .output()?;
            if !child.status.success() {
                return Err(format!(
                    "seed {seed} exited {}: {}",
                    child.status,
                    String::from_utf8_lossy(&child.stderr)
                )
                .into());
            }
            String::from_utf8(child.stdout)?
        };
        let mut rows = text.lines();
        for key in self.keys(seed) {
            let line = rows
                .next()
                .ok_or_else(|| format!("incomplete shard for {key:?}"))?;
            if serde_json::from_str::<Key>(line)? != key {
                return Err(format!("mismatched shard for {key:?}").into());
            }
        }
        if rows.next().is_some() || !text.ends_with('\n') {
            return Err(format!("invalid shard length for seed {seed}").into());
        }
        if let Some(p) = path.filter(|_| !cached) {
            let temp = p.with_extension(format!("{}.tmp", process::id()));
            fs::write(&temp, &text)?;
            fs::rename(temp, p)?;
        }
        eprintln!(
            "seed {seed} {}",
            if cached { "resumed" } else { "complete" }
        );
        Ok(text)
    }
}

fn main() -> Result<()> {
    let study = Study::parse()?;
    if let Some(seed) = study.worker_seed {
        return thread::Builder::new()
            .stack_size(32 << 20)
            .spawn(move || study.simulate(seed))?
            .join()
            .map_err(|_| "simulation panicked")?;
    }
    if let Some(dir) = &study.shards {
        fs::create_dir_all(dir)?;
    }
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(study.workers)
        .build()?;
    let seeds = study.seeds.clone().collect::<Vec<_>>();
    let shards = pool.install(|| {
        seeds
            .par_iter()
            .map(|&seed| study.shard(seed))
            .collect::<Result<Vec<_>>>()
    })?;
    let mut stdout = io::stdout().lock();
    for shard in shards {
        stdout.write_all(shard.as_bytes())?;
    }
    Ok(())
}
