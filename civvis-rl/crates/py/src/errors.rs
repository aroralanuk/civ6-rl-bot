//! Map validation failures to Python errors. Attach C11 reports after reattaching.

use civvis_env::vec::{BatchError, PanicReport};
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

pyo3::create_exception!(
    civvis_rl._core,
    EnvPanic,
    PyRuntimeError,
    "Worker panic. See reports for poisoned slots and result for this batch."
);

pub(crate) fn convert(error: BatchError) -> PyErr {
    use BatchError::*;
    match error {
        InvalidAction { env, index, count } => PyValueError::new_err((env, index, count)),
        Pool(_)
        | Forked { .. }
        | NotReset { .. }
        | Poisoned { .. }
        | CivvisEnvVar(_)
        | Panicked(_) => PyRuntimeError::new_err(error.to_string()),
        Config(_)
        | InvalidBatch(_)
        | ThreadCount(_)
        | Initialization { .. }
        | Layout(_)
        | Length { .. }
        | EnvId { .. }
        | DuplicateEnv { .. }
        | Snapshot { .. }
        | BlindSeed { .. } => PyValueError::new_err(error.to_string()),
    }
}

#[cold]
pub(crate) fn panic_error(result: Bound<'_, PyDict>, reports: Vec<PanicReport>) -> PyResult<PyErr> {
    let py = result.py();
    let details = PyList::empty(py);
    for report in reports {
        let entry = PyDict::new(py);
        entry.set_item("env_id", report.env)?;
        entry.set_item("seed", report.seed)?;
        entry.set_item("episode", report.episode)?;
        entry.set_item("message", report.message)?;
        entry.set_item("last_actions", report.last_actions)?;
        entry.set_item("dump_path", report.dump.map(|path| path.into_os_string()))?;
        details.append(entry)?;
    }
    let exc = EnvPanic::new_err(format!("{} environment(s) panicked", details.len()));
    exc.value(py).setattr("reports", details)?;
    exc.value(py).setattr("result", result)?;
    Ok(exc)
}
