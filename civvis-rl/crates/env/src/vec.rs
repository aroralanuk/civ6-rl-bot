//! A fixed set of games on a private Rayon pool. Both entry points build a
//! validated operation per slot before lending out any game or output row.

mod report;
mod slot;

use std::panic::{catch_unwind, AssertUnwindSafe};
use std::path::PathBuf;
use std::{env, process, thread};

use rayon::prelude::*;
use rayon::{ThreadPool, ThreadPoolBuilder};
use serde_json::Value;
use thiserror::Error;

use crate::config::{ConfigError, EnvConfig, SeatKind};
use crate::env::{panic_message, Env, SnapshotError};
use crate::layout::{split_rows, BatchMut, BatchSpec, LayoutError};
use crate::manifest::{self, NamedProfile};
use crate::plugin::Profile;
use crate::seed::{episode_seed, SeedPolicy};
pub use report::PanicReport;
use slot::{Operation, Slot};

#[derive(Debug, Error)]
pub enum BatchError {
    #[error("invalid game configuration: {0}")]
    Config(#[from] ConfigError),
    #[error("invalid batch configuration: {0}")]
    InvalidBatch(&'static str),
    #[error("CIVVIS_* variables affect determinism, unset {0} before creating environments")]
    CivvisEnvVar(String),
    #[error("RAYON_NUM_THREADS must be a positive integer, got {0:?}")]
    ThreadCount(String),
    #[error("could not create simulation pool: {0}")]
    Pool(#[from] rayon::ThreadPoolBuildError),
    #[error("configuration probe on seed {seed} panicked: {message}")]
    Initialization { seed: u64, message: String },
    #[error("VecEnv belongs to process {owner}, not {current}. Create a new VecEnv in the child")]
    Forked { owner: u32, current: u32 },
    #[error(transparent)]
    Layout(#[from] LayoutError),
    #[error("expected {expected} {field}, got {actual}")]
    Length {
        field: &'static str,
        expected: usize,
        actual: usize,
    },
    #[error("env {env} is out of range for {num_envs} environments")]
    EnvId { env: usize, num_envs: usize },
    #[error("env {env} appears twice in reset")]
    DuplicateEnv { env: usize },
    #[error("env {env} needs an initial reset")]
    NotReset { env: usize },
    #[error("env {env}: {source}")]
    Snapshot { env: usize, source: SnapshotError },
    #[error("env {env}: seed {seed} is in the locked blind split")]
    BlindSeed { env: usize, seed: u64 },
    #[error("env {env}: invalid action {index} for {count} candidates")]
    InvalidAction {
        env: usize,
        index: i64,
        count: usize,
    },
    #[error("env {env} is poisoned, reset it before stepping")]
    Poisoned { env: usize },
    #[error("batch completed with panics: {0:?}")]
    Panicked(Vec<PanicReport>),
}

pub struct VecEnv {
    slots: Vec<Slot>,
    pool: ThreadPool,
    spec: BatchSpec,
    seeds: SeedPolicy,
    dump_dir: Option<PathBuf>,
    pid: u32,
    manifest: Value,
}

impl VecEnv {
    /// Record the profile once for the batch. To replay a panic, supply all
    /// resolved plugin settings, including defaults, in [`NamedProfile`].
    /// They extend the game config and must not replace any of its keys.
    pub fn new_named(
        cfg: EnvConfig,
        profile: NamedProfile<'_>,
        num_envs: usize,
        num_threads: Option<usize>,
        seeds: SeedPolicy,
        dump_dir: Option<PathBuf>,
    ) -> Result<Self, BatchError> {
        if profile.name.trim().is_empty() {
            return Err(BatchError::InvalidBatch("profile name must not be blank"));
        }
        let mut batch = Self::new(cfg, profile.plugins, num_envs, num_threads, seeds, None)?;
        batch.manifest["profile"] = profile.name.into();
        let config = &mut batch.manifest["config"];
        for (key, value) in profile.settings {
            if config.get(&key).is_some() {
                return Err(BatchError::InvalidBatch("profile shadows a game setting"));
            }
            config[key] = value;
        }
        batch.dump_dir = dump_dir;
        Ok(batch)
    }

    /// Run anonymous plugins without writing panic dumps. Pass `None` for
    /// `dump_dir` or use [`Self::new_named`] to record the replay settings.
    pub fn new(
        cfg: EnvConfig,
        profile: Profile,
        num_envs: usize,
        num_threads: Option<usize>,
        seeds: SeedPolicy,
        dump_dir: Option<PathBuf>,
    ) -> Result<Self, BatchError> {
        if dump_dir.is_some() {
            return Err(BatchError::InvalidBatch(
                "use VecEnv::new_named to supply a profile name and settings for panic dumps",
            ));
        }
        if let Some(name) = crate::config::civvis_env_var() {
            return Err(BatchError::CivvisEnvVar(name));
        }
        if num_envs == 0 || num_envs > u32::MAX as usize {
            return Err(BatchError::InvalidBatch(
                "num_envs must fit a positive u32 (C5)",
            ));
        }
        if cfg.k_max == 0 || cfg.k_max > i32::MAX as usize {
            return Err(BatchError::InvalidBatch("k_max must fit a positive i32"));
        }
        if cfg.seats.len() > i8::MAX as usize + 1 || cfg.max_turns >= i32::MAX as u32 {
            return Err(BatchError::InvalidBatch(
                "the seat or terminal turn would not fit C6",
            ));
        }
        if !cfg.seats.contains(&SeatKind::Learner) {
            return Err(BatchError::InvalidBatch(
                "VecEnv requires at least one learner seat",
            ));
        }
        if seeds.train.0 > seeds.train.1 || seeds.blind.0 > seeds.blind.1 {
            return Err(BatchError::InvalidBatch("seed range ends before it starts"));
        }
        if seeds.blind != SeedPolicy::from_splits(seeds.base, seeds.allow_blind).blind {
            return Err(BatchError::InvalidBatch(
                "blind range must match manifests/splits.json",
            ));
        }
        let seed = episode_seed(&seeds, 0, 0);
        if !seeds.permits(seed) {
            return Err(BatchError::BlindSeed { env: 0, seed });
        }

        let pool = ThreadPoolBuilder::new()
            .num_threads(thread_count(num_threads, num_envs)?)
            .stack_size(32 << 20)
            .thread_name(|i| format!("civvis-rl-{i}"))
            .build()?;
        // Validate against the actual generated roster, including Free Cities.
        // World generation itself may panic on an impossible map (CIVVIS).
        let (spec, manifest) = pool
            .install(|| {
                catch_unwind(AssertUnwindSafe(|| {
                    let probe = cfg.build(seed)?;
                    let spec = BatchSpec {
                        num_envs,
                        players: probe.players.len(),
                        k_max: cfg.k_max,
                        obs: profile.encoder.spec(&cfg),
                    };
                    spec.validate()?;
                    let manifest = manifest::manifest(
                        &cfg,
                        &probe,
                        seeds,
                        num_envs,
                        pool.current_num_threads(),
                        profile.encoder.cand_vocab(),
                    );
                    Ok::<_, BatchError>((spec, manifest))
                }))
            })
            .map_err(|p| BatchError::Initialization {
                seed,
                message: panic_message(p),
            })??;
        let slots = (0..num_envs)
            .map(|_| Slot::new(Env::new_validated(cfg.clone(), profile.clone())))
            .collect();
        Ok(Self {
            slots,
            pool,
            spec,
            seeds,
            dump_dir,
            pid: process::id(),
            manifest,
        })
    }

    /// Check before entering the pool. Its threads do not survive a fork.
    pub fn check_process(&self) -> Result<(), BatchError> {
        let current = process::id();
        if current != self.pid {
            return Err(BatchError::Forked {
                owner: self.pid,
                current,
            });
        }
        Ok(())
    }

    pub fn spec(&self) -> &BatchSpec {
        self.check_process()
            .expect("cannot inspect a forked VecEnv");
        &self.spec
    }

    pub fn env(&self, i: usize) -> &Env {
        self.check_process()
            .expect("cannot inspect a forked VecEnv");
        &self.slots[i].env
    }

    fn check_slot(&self, env: usize) -> Result<(), BatchError> {
        self.check_process()?;
        let slot = self.slots.get(env).ok_or(BatchError::EnvId {
            env,
            num_envs: self.slots.len(),
        })?;
        if slot.poisoned {
            return Err(BatchError::Poisoned { env });
        }
        Ok(())
    }

    /// Inspect an initialized slot without exposing a partially failed game.
    pub fn try_env(&self, env: usize) -> Result<&Env, BatchError> {
        self.check_slot(env)?;
        let game = &self.slots[env].env;
        if self.slots[env].next_episode == 0 {
            return Err(BatchError::NotReset { env });
        }
        Ok(game)
    }

    pub fn snapshot(&self, env: usize) -> Result<Vec<u8>, BatchError> {
        Ok(self.try_env(env)?.snapshot())
    }

    /// Replace one slot only after validating and reconstructing its board.
    pub fn restore(&mut self, env: usize, bytes: &[u8]) -> Result<(), BatchError> {
        self.check_slot(env)?;
        let slot = &mut self.slots[env];
        let policy = self.seeds;
        let keep_origin = self.dump_dir.is_some();
        self.pool
            .install(move || slot.restore(bytes, policy, keep_origin))
            .map_err(|source| BatchError::Snapshot { env, source })
    }

    /// Branch within the same batch. The next automatic reset uses the
    /// destination's slot id, so future episodes have independent seeds.
    pub fn fork_env(&mut self, src: usize, dst: usize) -> Result<(), BatchError> {
        self.try_env(src)?;
        self.check_slot(dst)?;
        if src != dst {
            let next = self.slots[dst].next_episode;
            self.slots[dst] = self.slots[src].fork(self.dump_dir.is_some(), next)?;
        }
        Ok(())
    }

    pub fn manifest(&self) -> Value {
        self.check_process()
            .expect("cannot inspect a forked VecEnv");
        self.manifest.clone()
    }

    /// Seeds pair with IDs in caller order. On the first call every slot must
    /// be initialized, since even unselected rows must have an observation.
    pub fn reset(
        &mut self,
        seeds: Option<&[u64]>,
        env_ids: Option<&[usize]>,
        out: BatchMut<'_>,
    ) -> Result<(), BatchError> {
        self.check_process()?;
        let n = self.slots.len();
        let count = env_ids.map_or(n, <[usize]>::len);
        if let Some(seeds) = seeds {
            check_len("seeds", count, seeds.len())?;
        }
        let mut ops = vec![Operation::Refresh; n];
        for i in 0..count {
            let env = env_ids.map_or(i, |ids| ids[i]);
            let op = ops
                .get_mut(env)
                .ok_or(BatchError::EnvId { env, num_envs: n })?;
            if !matches!(op, Operation::Refresh) {
                return Err(BatchError::DuplicateEnv { env });
            }
            *op = self.reset_op(env, seeds.map(|s| s[i]), false)?;
        }
        for (env, op) in ops.iter().enumerate() {
            if matches!(op, Operation::Refresh) && self.slots[env].next_episode == 0 {
                return Err(BatchError::NotReset { env });
            }
        }
        self.dispatch(ops, out)
    }

    pub fn step(&mut self, actions: &[i64], out: BatchMut<'_>) -> Result<(), BatchError> {
        self.check_process()?;
        if let Some(env) = self.slots.iter().position(|slot| slot.poisoned) {
            return Err(BatchError::Poisoned { env });
        }
        check_len("actions", self.slots.len(), actions.len())?;
        let mut ops = Vec::with_capacity(actions.len());
        for (env, &index) in actions.iter().enumerate() {
            let game = &self.slots[env].env;
            if self.slots[env].next_episode == 0 {
                return Err(BatchError::NotReset { env });
            }
            let count = game.candidates().len().min(self.spec.k_max);
            let op = if count == 0 {
                self.reset_op(env, None, true)?
            } else {
                let valid = usize::try_from(index)
                    .ok()
                    .filter(|&i| i < count)
                    .ok_or(BatchError::InvalidAction { env, index, count })?;
                Operation::Act(valid)
            };
            ops.push(op);
        }
        self.dispatch(ops, out)
    }

    fn reset_op(&self, env: usize, seed: Option<u64>, auto: bool) -> Result<Operation, BatchError> {
        let seed =
            seed.unwrap_or_else(|| episode_seed(&self.seeds, env, self.slots[env].next_episode));
        if !self.seeds.permits(seed) {
            return Err(BatchError::BlindSeed { env, seed });
        }
        Ok(Operation::Reset { seed, auto })
    }

    fn dispatch(&mut self, ops: Vec<Operation>, out: BatchMut<'_>) -> Result<(), BatchError> {
        let rows = split_rows(out, &self.spec)?;
        let slots = &mut self.slots;
        let dump = self.dump_dir.as_deref().map(|dir| report::DumpContext {
            dir,
            manifest: &self.manifest,
        });
        let reports: Vec<_> = self.pool.install(|| {
            slots
                .par_iter_mut()
                .zip_eq(ops)
                .zip_eq(rows)
                .enumerate()
                .filter_map(|(id, ((slot, op), row))| slot.run(id, op, row, dump.as_ref()))
                .collect()
        });
        if reports.is_empty() {
            Ok(())
        } else {
            Err(BatchError::Panicked(reports))
        }
    }
}

fn check_len(field: &'static str, expected: usize, actual: usize) -> Result<(), BatchError> {
    if actual != expected {
        return Err(BatchError::Length {
            field,
            expected,
            actual,
        });
    }
    Ok(())
}

fn thread_count(requested: Option<usize>, num_envs: usize) -> Result<usize, BatchError> {
    if let Some(n) = requested {
        return if n == 0 {
            Err(BatchError::InvalidBatch("num_threads must be positive"))
        } else {
            Ok(n)
        };
    }
    if let Some(value) = env::var_os("RAYON_NUM_THREADS") {
        return value
            .to_str()
            .and_then(|s| s.parse::<usize>().ok())
            .filter(|&n| n > 0)
            .ok_or_else(|| BatchError::ThreadCount(value.to_string_lossy().into_owned()));
    }
    #[cfg(target_os = "macos")]
    if let Some(n) = manifest::sysctl("hw.perflevel0.physicalcpu")
        .and_then(|s| s.parse::<usize>().ok())
        .filter(|&n| n > 0)
    {
        return Ok(n.min(num_envs));
    }
    Ok(thread::available_parallelism()
        .map_or(1, usize::from)
        .min(num_envs))
}
