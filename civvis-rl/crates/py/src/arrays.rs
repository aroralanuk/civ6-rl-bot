//! C6 NumPy layout and C9 storage. Only Rust slices cross the detach boundary.

use std::any::TypeId;
use std::ops::Range;

use civvis_env::layout::{BatchBuffers, BatchMut, BatchSpec};
use numpy::{
    dtype, Element, IntoPyArray, PyArrayDescrMethods, PyArrayDyn, PyArrayMethods,
    PyUntypedArrayMethods,
};
use pyo3::conversion::FromPyObjectOwned;
use pyo3::exceptions::PyValueError;
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyTuple};

// One inventory drives spec, reshaping Rust-owned vectors and borrowing out=.
// Field names are checked against both BatchBuffers and BatchMut at compile time.
macro_rules! columns {
    ($spec:expr, $visit:ident) => {{
        let n = $spec.num_envs;
        let p = $spec.players;
        let k = $spec.k_max;
        let payloads = $spec.payloads();
        let obs = $spec.obs;
        $visit! {
            spatial: f32 => [n, obs.planes, obs.height, obs.width],
            global: f32 => [n, obs.global],
            cand_feats: f32 => [n, k, obs.feat_dim],
            cand_id: i32 => [n, payloads],
            cand_tiles: i32 => [n, payloads, 4],
            cand_kind: i16 => [n, k],
            cand_mask: bool => [n, k],
            cand_count: i32 => [n],
            overflow: i32 => [n],
            turn: i32 => [n],
            seat: i8 => [n],
            reward: f32 => [n, p],
            verdict: i8 => [n, p],
            terminated: bool => [n],
            truncated: bool => [n],
            refused: bool => [n],
            autoreset: bool => [n],
            episode: u64 => [n],
        }
    }};
}

pub(crate) fn keys<'py>(py: Python<'py>, spec: &BatchSpec) -> PyResult<Bound<'py, PyDict>> {
    let keys = PyDict::new(py);
    macro_rules! describe {
        ($($name:ident: $ty:ty => $shape:expr,)*) => {
            $(keys.set_item(stringify!($name), (dtype::<$ty>(py), PyTuple::new(py, $shape)?))?;)*
        };
    }
    columns!(spec, describe);
    Ok(keys)
}

/// Allocate independent writable C-order arrays from VecEnv.spec.
#[pyfunction]
pub(crate) fn new_out_buffers<'py>(
    py: Python<'py>,
    spec: &Bound<'py, PyDict>,
) -> PyResult<Bound<'py, PyDict>> {
    let keys = spec
        .get_item("keys")?
        .ok_or_else(|| PyValueError::new_err("missing spec keys"))?;
    let zeros = py.import("numpy")?.getattr("zeros")?;
    let out = PyDict::new(py);
    for (name, desc) in keys.cast::<PyDict>()?.iter() {
        let (dtype, shape) = desc.extract::<(Bound<'_, PyAny>, Bound<'_, PyAny>)>()?;
        out.set_item(name, zeros.call1((shape, dtype))?)?;
    }
    Ok(out)
}

fn array<'a, 'py, T: Element>(
    item: &'a Bound<'py, PyAny>,
    name: &str,
) -> PyResult<&'a Bound<'py, PyArrayDyn<T>>> {
    let arr = item.cast::<PyArrayDyn<T>>().map_err(|_| {
        PyValueError::new_err(format!(
            "{name} must be an ndarray of dtype {}",
            dtype::<T>(item.py())
        ))
    })?;
    if !arr.is_c_contiguous()
        || !arr.is_aligned()
        || arr.dtype().is_native_byteorder() == Some(false)
    {
        return Err(PyValueError::new_err(format!(
            "{name} must be C-contiguous, aligned and native-endian"
        )));
    }
    Ok(arr)
}

fn byte_range<T: Element>(array: &Bound<'_, PyArrayDyn<T>>) -> PyResult<Range<usize>> {
    let start = array.data().addr();
    let end = array
        .len()
        .checked_mul(size_of::<T>())
        .and_then(|n| start.checked_add(n))
        .ok_or_else(|| PyValueError::new_err("array address range overflow"))?;
    Ok(start..end)
}

/// Snapshot small inputs before detaching. Retain their original byte ranges
/// so an output cannot silently overwrite a caller's action, seed or ID array.
pub(crate) fn input<'py, T>(
    item: &Bound<'py, PyAny>,
    name: &str,
) -> PyResult<(Vec<T>, Range<usize>)>
where
    T: Element + Copy + FromPyObjectOwned<'py>,
{
    if item.is_instance_of::<PyList>() || item.is_instance_of::<PyTuple>() {
        return Ok((item.extract()?, 0..0));
    }
    let arr = array::<T>(item, name)?;
    if arr.ndim() != 1 {
        return Err(PyValueError::new_err(format!(
            "{name} must be one-dimensional"
        )));
    }
    let read = arr
        .try_readonly()
        .map_err(|e| PyValueError::new_err(format!("{name}: {e}")))?;
    Ok((read.as_slice()?.to_vec(), byte_range(arr)?))
}

fn output<'py, T: Element>(
    item: Option<Bound<'py, PyAny>>,
    name: &str,
    shape: &[usize],
    occupied: &mut Vec<Range<usize>>,
) -> PyResult<Bound<'py, PyArrayDyn<T>>> {
    let item = item.ok_or_else(|| PyValueError::new_err(format!("missing out[{name}]")))?;
    let arr = array::<T>(&item, name)?;
    if arr.shape() != shape {
        return Err(PyValueError::new_err(format!(
            "out[{name}] requires shape {shape:?}"
        )));
    }
    // Independent base objects can still overlap. Empty raw columns and
    // adjacent slices have no bytes in common.
    let range = byte_range(arr)?;
    if occupied
        .iter()
        .any(|r| range.start.max(r.start) < range.end.min(r.end))
    {
        return Err(PyValueError::new_err(format!(
            "out[{name}] overlaps another array"
        )));
    }
    occupied.push(range);
    Ok(arr.clone())
}

// NumPy allows any nonzero byte in bool arrays. Normalize through a plain
// uint8 view before forming Rust bool references, even for write-only output.
// The view uses the base ndarray method so subclasses cannot override it.
fn normalize_flags(array: &Bound<'_, PyAny>, name: &str) -> PyResult<()> {
    let py = array.py();
    let ndarray = py.get_type::<PyArrayDyn<bool>>();
    let bytes = ndarray.call_method1(intern!(py, "view"), (array, dtype::<u8>(py), &ndarray))?;
    let mut data = bytes
        .cast::<PyArrayDyn<u8>>()?
        .try_readwrite()
        .map_err(|e| PyValueError::new_err(format!("out[{name}]: {e}")))?;
    for byte in data.as_slice_mut()? {
        *byte = (*byte).min(1);
    }
    Ok(())
}

/// Keep the batch alongside the operation's status, including a C11 panic.
pub(crate) fn run<'py, T: Send>(
    py: Python<'py>,
    spec: &BatchSpec,
    out: Option<&Bound<'py, PyDict>>,
    inputs: &[Range<usize>],
    call: impl FnOnce(BatchMut<'_>) -> T + Send,
) -> PyResult<(Bound<'py, PyDict>, T)> {
    if let Some(out) = out {
        macro_rules! write {
            ($($name:ident: $ty:ty => $shape:expr,)*) => {{
                let count = [$(stringify!($name)),*].len();
                if out.len() != count {
                    return Err(PyValueError::new_err("out keys must match spec"));
                }
                let mut occupied = Vec::with_capacity(count + inputs.len());
                occupied.extend_from_slice(inputs);
                // Reject overlaps before touching any output bytes.
                $(let $name = output::<$ty>(
                    out.get_item(intern!(py, stringify!($name)))?,
                    stringify!($name), &$shape, &mut occupied,
                )?;)*
                $(if TypeId::of::<$ty>() == TypeId::of::<bool>() {
                    normalize_flags($name.as_any(), stringify!($name))?;
                })*
                $(let mut $name = $name.try_readwrite().map_err(|e| {
                    PyValueError::new_err(format!("out[{}]: {e}", stringify!($name)))
                })?;)*
                let batch = BatchMut { $($name: $name.as_slice_mut()?,)* };
                py.detach(move || call(batch))
            }};
        }
        let result = columns!(spec, write);
        return Ok((out.clone(), result));
    }

    let (buffers, result) = py.detach(|| {
        let mut buffers = BatchBuffers::new(spec);
        let result = call(buffers.as_mut());
        (buffers, result)
    });
    let out = PyDict::new(py);
    macro_rules! export {
        ($($name:ident: $ty:ty => $shape:expr,)*) => {
            $(out.set_item(stringify!($name), buffers.$name.into_pyarray(py).reshape($shape)?)?;)*
        };
    }
    columns!(spec, export);
    Ok((out, result))
}
