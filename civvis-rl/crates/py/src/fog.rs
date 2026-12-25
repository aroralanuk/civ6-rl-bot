//! Private bridge for the frozen-actor regression test. Generate one pair
//! at a time and let Python consume it before asking for the next one.

use civvis_domination::testing::{fog_pairs, Sample};
use numpy::{IntoPyArray, PyArrayMethods};
use pyo3::prelude::*;
use pyo3::types::PyDict;

#[pyfunction]
pub(crate) fn _visit_fog_pairs(visit: &Bound<'_, PyAny>) -> PyResult<usize> {
    let py = visit.py();
    let mut pairs = py.detach(fog_pairs);
    while let Some(pair) = py.detach(|| pairs.next()) {
        let met = pair.before.game.has_met(0, 1);
        visit.call1((met, arrays(py, pair.before)?, arrays(py, pair.after)?))?;
    }
    Ok(pairs.panics())
}

fn arrays(py: Python<'_>, sample: Sample) -> PyResult<Bound<'_, PyDict>> {
    let out = PyDict::new(py);
    let k = sample.cand_mask.len();
    let (h, w) = (sample.stock.height as usize, sample.stock.width as usize);
    let planes = sample.spatial.len() / (h * w);
    let global = sample.global.len();
    let features = sample.cand_feats.len() / k;
    let stock_global = sample.stock.global.len();
    let stock_planes = sample.stock.planes.len();
    out.set_item(
        "spatial",
        sample.spatial.into_pyarray(py).reshape([1, planes, h, w])?,
    )?;
    out.set_item(
        "global",
        sample.global.into_pyarray(py).reshape([1, global])?,
    )?;
    out.set_item(
        "cand_feats",
        sample
            .cand_feats
            .into_pyarray(py)
            .reshape([1, k, features])?,
    )?;
    out.set_item(
        "cand_tiles",
        sample.cand_tiles.into_pyarray(py).reshape([1, k, 4])?,
    )?;
    out.set_item("cand_id", sample.cand_id.into_pyarray(py).reshape([1, k])?)?;
    out.set_item(
        "cand_mask",
        sample.cand_mask.into_pyarray(py).reshape([1, k])?,
    )?;
    out.set_item(
        "cand_kind",
        sample.cand_kind.into_pyarray(py).reshape([1, k])?,
    )?;
    out.set_item(
        "stock_spatial",
        sample
            .stock
            .data
            .into_pyarray(py)
            .reshape([1, stock_planes, h, w])?,
    )?;
    out.set_item(
        "stock_global",
        sample
            .stock
            .global
            .into_pyarray(py)
            .reshape([1, stock_global])?,
    )?;
    Ok(out)
}
