//! The C6 row-major memory contract. All lengths are in elements, never bytes.

mod buffers;
#[cfg(test)]
mod tests;

pub use buffers::BatchBuffers;
use serde::{Deserialize, Serialize};
use thiserror::Error;

/// The per-env observation shape an encoder writes (C6).
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct ObsSpec {
    pub planes: usize,
    pub height: usize,
    pub width: usize,
    pub global: usize,
    pub feat_dim: usize,
    pub cand_vocab_size: usize,
}

/// One env's rows of the observation buffers (C6).
pub struct ObsRowMut<'a> {
    pub spatial: &'a mut [f32],
    pub global: &'a mut [f32],
    pub cand_feats: &'a mut [f32],
    pub cand_id: &'a mut [i32],
    pub cand_tiles: &'a mut [i32],
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BatchSpec {
    pub num_envs: usize,
    pub players: usize,
    pub k_max: usize,
    pub obs: ObsSpec,
}

/// Caller-owned flat columns. Exclusive borrows rule out aliases in safe Rust.
pub struct BatchMut<'a> {
    pub spatial: &'a mut [f32],
    pub global: &'a mut [f32],
    pub cand_feats: &'a mut [f32],
    pub cand_id: &'a mut [i32],
    pub cand_tiles: &'a mut [i32],
    pub cand_kind: &'a mut [i16],
    pub cand_mask: &'a mut [bool],
    pub cand_count: &'a mut [i32],
    pub overflow: &'a mut [i32],
    pub turn: &'a mut [i32],
    pub seat: &'a mut [i8],
    pub reward: &'a mut [f32],
    pub verdict: &'a mut [i8],
    pub terminated: &'a mut [bool],
    pub truncated: &'a mut [bool],
    pub refused: &'a mut [bool],
    pub autoreset: &'a mut [bool],
    pub episode: &'a mut [u64],
}

pub struct RowMut<'a> {
    pub obs: ObsRowMut<'a>,
    pub cand_kind: &'a mut [i16],
    pub cand_mask: &'a mut [bool],
    pub cand_count: &'a mut i32,
    pub overflow: &'a mut i32,
    pub turn: &'a mut i32,
    pub seat: &'a mut i8,
    pub reward: &'a mut [f32],
    pub verdict: &'a mut [i8],
    pub terminated: &'a mut bool,
    pub truncated: &'a mut bool,
    pub refused: &'a mut bool,
    pub autoreset: &'a mut bool,
    pub episode: &'a mut u64,
}

#[derive(Debug, Error, PartialEq, Eq)]
pub enum LayoutError {
    #[error("{field} requires {expected} elements, got {actual}")]
    Length {
        field: &'static str,
        expected: usize,
        actual: usize,
    },
    #[error("element count overflows usize for {field}")]
    Overflow { field: &'static str },
}

impl BatchSpec {
    /// Candidate ID and tile rows per environment. Raw profiles have no encoder.
    pub fn payloads(&self) -> usize {
        if self.obs == ObsSpec::default() {
            0
        } else {
            self.k_max
        }
    }

    /// Validate products even before a caller allocates its first batch.
    pub(crate) fn validate(&self) -> Result<(), LayoutError> {
        let n = self.num_envs;
        let k = self.k_max;
        let obs = self.obs;
        for (field, dims) in [
            ("spatial", [obs.planes, obs.height, obs.width, n]),
            ("global", [n, obs.global, 1, 1]),
            ("cand_feats", [k, obs.feat_dim, n, 1]),
            ("cand_tiles", [self.payloads(), 4, n, 1]),
            ("cand_kind", [n, k, 1, 1]),
            ("reward", [n, self.players, 1, 1]),
        ] {
            dims.into_iter()
                .try_fold(1usize, usize::checked_mul)
                .ok_or(LayoutError::Overflow { field })?;
        }
        Ok(())
    }
}

/// Check every column before dispatch. Each cursor consumes its slice from the
/// front, including zero-width rows (which chunks_mut(0) cannot represent).
pub fn split_rows<'a>(b: BatchMut<'a>, spec: &BatchSpec) -> Result<Vec<RowMut<'a>>, LayoutError> {
    spec.validate()?;
    let n = spec.num_envs;
    let k = spec.k_max;
    let obs = spec.obs;
    let mut spatial = column("spatial", b.spatial, n, obs.planes * obs.height * obs.width)?;
    let mut global = column("global", b.global, n, obs.global)?;
    let mut feats = column("cand_feats", b.cand_feats, n, k * obs.feat_dim)?;
    let mut ids = column("cand_id", b.cand_id, n, spec.payloads())?;
    let mut tiles = column("cand_tiles", b.cand_tiles, n, 4 * spec.payloads())?;
    let mut kinds = column("cand_kind", b.cand_kind, n, k)?;
    let mut mask = column("cand_mask", b.cand_mask, n, k)?;
    let mut count = column("cand_count", b.cand_count, n, 1)?;
    let mut overflow = column("overflow", b.overflow, n, 1)?;
    let mut turn = column("turn", b.turn, n, 1)?;
    let mut seat = column("seat", b.seat, n, 1)?;
    let mut reward = column("reward", b.reward, n, spec.players)?;
    let mut verdict = column("verdict", b.verdict, n, spec.players)?;
    let mut terminated = column("terminated", b.terminated, n, 1)?;
    let mut truncated = column("truncated", b.truncated, n, 1)?;
    let mut refused = column("refused", b.refused, n, 1)?;
    let mut autoreset = column("autoreset", b.autoreset, n, 1)?;
    let mut episode = column("episode", b.episode, n, 1)?;

    Ok((0..n)
        .map(|_| RowMut {
            obs: ObsRowMut {
                spatial: spatial(),
                global: global(),
                cand_feats: feats(),
                cand_id: ids(),
                cand_tiles: tiles(),
            },
            cand_kind: kinds(),
            cand_mask: mask(),
            cand_count: &mut count()[0],
            overflow: &mut overflow()[0],
            turn: &mut turn()[0],
            seat: &mut seat()[0],
            reward: reward(),
            verdict: verdict(),
            terminated: &mut terminated()[0],
            truncated: &mut truncated()[0],
            refused: &mut refused()[0],
            autoreset: &mut autoreset()[0],
            episode: &mut episode()[0],
        })
        .collect())
}

fn column<'a, T>(
    field: &'static str,
    mut data: &'a mut [T],
    n: usize,
    width: usize,
) -> Result<impl FnMut() -> &'a mut [T], LayoutError> {
    let expected = n * width;
    if data.len() != expected {
        return Err(LayoutError::Length {
            field,
            expected,
            actual: data.len(),
        });
    }
    Ok(move || data.split_off_mut(..width).expect("validated row count"))
}
