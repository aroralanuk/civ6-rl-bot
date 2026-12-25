//! Python API for the batched simulator.
#![forbid(unsafe_code)]

mod arrays;
mod config;
mod errors;
#[cfg(feature = "test-profiles")]
mod fault;
#[cfg(feature = "test-profiles")]
mod fog;

use std::ops::Range;
use std::path::PathBuf;
use std::process;
use std::sync::Mutex;

use civvis::game::Action;
use civvis_env::env::Env;
use civvis_env::hash::gameplay_hash;
use civvis_env::layout::{BatchMut, BatchSpec};
use civvis_env::seed::SeedPolicy;
use civvis_env::vec::{BatchError, VecEnv as Batch};
use numpy::{IntoPyArray, PyArray1};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyMapping};

/// Batched CIVVIS games with one or more learner seats.
///
/// Config overrides the Micro-Duel defaults. Use seats such as
/// ["Learner", "Basic", "Basic"] (including Free Cities). The domination
/// profile also accepts cap_policy ("ForceEndTurn" or "Stall"), autopilot
/// (ordered government and policy names), produce_allowlist (item names,
/// "ancient_classical" or None) and verdict_rewards (partial reward dict).
/// Use "probe_found_city" or "probe_hills" for the seat-zero PPO tasks.
/// For probes, probe_split selects generated maps for "fixture" (default),
/// "fit" or "eval". Explicit reset seeds still select the requested map.
/// The manifest records resolved settings. Use profile="raw" for the native menu.
#[pyclass(frozen, module = "civvis_rl._core")]
struct VecEnv {
    inner: Mutex<Batch>,
    spec: BatchSpec,
    manifest: String,
    pid: u32,
}

impl VecEnv {
    // The mutex itself might be inherited in a locked state (C13).
    fn check_process(&self) -> PyResult<()> {
        let current = process::id();
        if self.pid != current {
            return Err(errors::convert(BatchError::Forked {
                owner: self.pid,
                current,
            }));
        }
        Ok(())
    }

    // Called only in detach. Drop the lock before reattaching to Python (C12).
    fn locked<T>(&self, f: impl FnOnce(&mut Batch) -> T) -> PyResult<T> {
        let mut batch = self
            .inner
            .lock()
            .map_err(|_| PyRuntimeError::new_err("VecEnv mutex poisoned"))?;
        Ok(f(&mut batch))
    }

    fn access<T: Send>(
        &self,
        py: Python<'_>,
        f: impl FnOnce(&mut Batch) -> PyResult<T> + Send,
    ) -> PyResult<T> {
        self.check_process()?;
        py.detach(|| self.locked(f))?
    }

    fn inspect<T: Send>(
        &self,
        py: Python<'_>,
        env_id: i64,
        f: impl FnOnce(&Env) -> PyResult<T> + Send,
    ) -> PyResult<T> {
        self.access(py, |batch| {
            let env = batch.try_env(env_index(env_id)?).map_err(errors::convert)?;
            f(env)
        })
    }

    fn write<'py>(
        &self,
        py: Python<'py>,
        out: Option<&Bound<'py, PyDict>>,
        inputs: &[Range<usize>],
        op: impl FnOnce(&mut Batch, BatchMut<'_>) -> Result<(), BatchError> + Send,
    ) -> PyResult<Bound<'py, PyDict>> {
        let (result, status) = arrays::run(py, &self.spec, out, inputs, |buffers| {
            self.locked(|batch| op(batch, buffers))
        })?;
        match status? {
            Ok(()) => Ok(result),
            Err(BatchError::Panicked(reports)) => Err(errors::panic_error(result, reports)?),
            Err(e) => Err(errors::convert(e)),
        }
    }
}

#[pymethods]
impl VecEnv {
    #[new]
    #[allow(clippy::too_many_arguments)] // Public Python constructor, with keyword-only options.
    #[pyo3(signature = (config, num_envs, *, profile="domination", num_threads=None, base_seed=0, allow_blind_seeds=false, dump_dir=None))]
    fn new(
        py: Python<'_>,
        config: Option<&Bound<'_, PyMapping>>,
        num_envs: usize,
        profile: &str,
        num_threads: Option<usize>,
        base_seed: u64,
        allow_blind_seeds: bool,
        dump_dir: Option<PathBuf>,
    ) -> PyResult<Self> {
        let mut seeds = SeedPolicy::from_splits(base_seed, allow_blind_seeds);
        let (game, profile) = config::parse(profile, config, &mut seeds)?;
        py.detach(|| {
            let batch = Batch::new_named(game, profile, num_envs, num_threads, seeds, dump_dir)?;
            let mut manifest = batch.manifest();
            manifest["crate_versions"]["civvis-py"] = env!("CARGO_PKG_VERSION").into();
            manifest["crate_versions"]["civvis-domination"] = civvis_domination::VERSION.into();
            Ok(Self {
                spec: *batch.spec(),
                inner: Mutex::new(batch),
                manifest: manifest.to_string(),
                pid: process::id(),
            })
        })
        .map_err(errors::convert)
    }

    #[getter]
    fn spec<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        self.check_process()?;
        let result = PyDict::new(py);
        result.set_item("keys", arrays::keys(py, &self.spec)?)?;
        result.set_item("num_envs", self.spec.num_envs)?;
        result.set_item("players", self.spec.players)?;
        result.set_item("k_max", self.spec.k_max)?;
        result.set_item("cand_vocab_size", self.spec.obs.cand_vocab_size)?;
        Ok(result)
    }

    #[getter]
    fn manifest<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        self.check_process()?;
        py.import("json")?.call_method1("loads", (&self.manifest,))
    }

    /// Reset selected games and write the entire batch. Seeds pair with env_ids
    /// in caller order. Do not access out buffers while this call is running.
    #[pyo3(signature = (seeds=None, env_ids=None, out=None))]
    fn reset<'py>(
        &self,
        py: Python<'py>,
        seeds: Option<&Bound<'py, PyAny>>,
        env_ids: Option<&Bound<'py, PyAny>>,
        out: Option<&Bound<'py, PyDict>>,
    ) -> PyResult<Bound<'py, PyDict>> {
        self.check_process()?;
        let (seeds, seed_range) = match seeds {
            Some(obj) => {
                let (values, range) = arrays::input::<u64>(obj, "seeds")?;
                (Some(values), range)
            }
            None => (None, 0..0),
        };
        let (ids, id_range) = match env_ids {
            Some(obj) => {
                let (values, range) = arrays::input::<i64>(obj, "env_ids")?;
                let ids = values
                    .into_iter()
                    .map(env_index)
                    .collect::<PyResult<Vec<_>>>()?;
                (Some(ids), range)
            }
            None => (None, 0..0),
        };
        self.write(py, out, &[seed_range, id_range], |batch, buffers| {
            batch.reset(seeds.as_deref(), ids.as_deref(), buffers)
        })
    }

    /// Apply one index per game. Completed games reset and ignore their index.
    /// Do not access out buffers while this call is running.
    #[pyo3(signature = (actions, out=None))]
    fn step<'py>(
        &self,
        py: Python<'py>,
        actions: &Bound<'py, PyAny>,
        out: Option<&Bound<'py, PyDict>>,
    ) -> PyResult<Bound<'py, PyDict>> {
        self.check_process()?;
        let (actions, range) = arrays::input::<i64>(actions, "actions")?;
        self.write(py, out, &[range], |batch, buffers| {
            batch.step(&actions, buffers)
        })
    }

    /// Actions in exact step-index order, including the K_max cutoff.
    fn candidates_json(&self, py: Python<'_>, env_id: i64) -> PyResult<Vec<String>> {
        self.inspect(py, env_id, |env| {
            json_actions(env.candidates().iter().take(self.spec.k_max))
        })
    }

    /// Native full-board actions, for diagnostics only. May reveal hidden state.
    fn raw_legal_json(&self, py: Python<'_>, env_id: i64) -> PyResult<Vec<String>> {
        self.inspect(py, env_id, |env| {
            let Some(ctx) = env.decision() else {
                return Ok(Vec::new());
            };
            json_actions(ctx.game.legal_actions(ctx.seat).iter())
        })
    }

    /// On truncation current_player owns the bootstrap observation. Only
    /// the batch seat indicates whether a learner may submit an action.
    fn terminal_info<'py>(&self, py: Python<'py>, env_id: i64) -> PyResult<Bound<'py, PyDict>> {
        let (turn, current, winner, victory) = self.inspect(py, env_id, |env| {
            let game = env.game();
            Ok((
                game.turn,
                game.current,
                game.winner,
                game.victory_type.clone(),
            ))
        })?;
        let info = PyDict::new(py);
        info.set_item("turn", turn)?;
        info.set_item("current_player", current)?;
        info.set_item("winner", winner)?;
        info.set_item("victory_type", victory)?;
        Ok(info)
    }

    fn state_hash<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyArray1<u64>>> {
        let hashes = self.access(py, |batch| {
            (0..self.spec.num_envs)
                .map(|id| Ok(gameplay_hash(batch.try_env(id)?.game())))
                .collect::<Result<Vec<_>, BatchError>>()
                .map_err(errors::convert)
        })?;
        Ok(hashes.into_pyarray(py))
    }

    fn snapshot<'py>(&self, py: Python<'py>, env_id: i64) -> PyResult<Bound<'py, PyBytes>> {
        let data = self.access(py, |batch| {
            batch.snapshot(env_index(env_id)?).map_err(errors::convert)
        })?;
        Ok(PyBytes::new(py, &data))
    }

    /// Restore trusted same-profile bytes. Judge and planner history may be lost.
    fn restore(&self, py: Python<'_>, env_id: i64, data: &[u8]) -> PyResult<()> {
        self.access(py, |batch| {
            batch
                .restore(env_index(env_id)?, data)
                .map_err(errors::convert)
        })
    }

    /// Copy a game and its judge state. Random controllers restart their streams.
    fn fork_env(&self, py: Python<'_>, src: i64, dst: i64) -> PyResult<()> {
        self.access(py, |batch| {
            batch
                .fork_env(env_index(src)?, env_index(dst)?)
                .map_err(errors::convert)
        })
    }
}

fn json_actions<'a>(actions: impl Iterator<Item = &'a Action>) -> PyResult<Vec<String>> {
    actions
        .map(|a| serde_json::to_string(a).map_err(|e| PyRuntimeError::new_err(e.to_string())))
        .collect()
}

fn env_index(id: i64) -> PyResult<usize> {
    usize::try_from(id).map_err(|_| PyValueError::new_err(format!("invalid env_id {id}")))
}

#[pymodule]
fn _core(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<VecEnv>()?;
    // add_function also publishes the name in __all__. Keep the test hook
    // private so both wheel variants expose the same public interface.
    #[cfg(feature = "test-profiles")]
    module.setattr(
        "_visit_fog_pairs",
        wrap_pyfunction!(fog::_visit_fog_pairs, module)?,
    )?;
    module.add("EnvPanic", module.py().get_type::<errors::EnvPanic>())?;
    module.add_function(wrap_pyfunction!(arrays::new_out_buffers, module)?)?;
    Ok(())
}
