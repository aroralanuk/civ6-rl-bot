//! Reusable flat storage for one validated batch, including zero-sized raw observations.

use super::{BatchMut, BatchSpec};

#[derive(Debug, Clone, PartialEq, Default)]
pub struct BatchBuffers {
    pub spatial: Vec<f32>,
    pub global: Vec<f32>,
    pub cand_feats: Vec<f32>,
    pub cand_id: Vec<i32>,
    pub cand_tiles: Vec<i32>,
    pub cand_kind: Vec<i16>,
    pub cand_mask: Vec<bool>,
    pub cand_count: Vec<i32>,
    pub overflow: Vec<i32>,
    pub turn: Vec<i32>,
    pub seat: Vec<i8>,
    pub reward: Vec<f32>,
    pub verdict: Vec<i8>,
    pub terminated: Vec<bool>,
    pub truncated: Vec<bool>,
    pub refused: Vec<bool>,
    pub autoreset: Vec<bool>,
    pub episode: Vec<u64>,
}

impl BatchBuffers {
    /// Use the shape from `VecEnv::spec()`, validated at construction.
    pub fn new(spec: &BatchSpec) -> Self {
        let n = spec.num_envs;
        let players = n * spec.players;
        let k = n * spec.k_max;
        let obs = spec.obs;
        let payloads = n * spec.payloads();
        Self {
            spatial: vec![0.; n * obs.planes * obs.height * obs.width],
            global: vec![0.; n * obs.global],
            cand_feats: vec![0.; k * obs.feat_dim],
            cand_id: vec![0; payloads],
            cand_tiles: vec![0; payloads * 4],
            cand_kind: vec![0; k],
            cand_mask: vec![false; k],
            cand_count: vec![0; n],
            overflow: vec![0; n],
            turn: vec![0; n],
            seat: vec![0; n],
            reward: vec![0.; players],
            verdict: vec![0; players],
            terminated: vec![false; n],
            truncated: vec![false; n],
            refused: vec![false; n],
            autoreset: vec![false; n],
            episode: vec![0; n],
        }
    }

    pub fn as_mut(&mut self) -> BatchMut<'_> {
        BatchMut {
            spatial: &mut self.spatial,
            global: &mut self.global,
            cand_feats: &mut self.cand_feats,
            cand_id: &mut self.cand_id,
            cand_tiles: &mut self.cand_tiles,
            cand_kind: &mut self.cand_kind,
            cand_mask: &mut self.cand_mask,
            cand_count: &mut self.cand_count,
            overflow: &mut self.overflow,
            turn: &mut self.turn,
            seat: &mut self.seat,
            reward: &mut self.reward,
            verdict: &mut self.verdict,
            terminated: &mut self.terminated,
            truncated: &mut self.truncated,
            refused: &mut self.refused,
            autoreset: &mut self.autoreset,
            episode: &mut self.episode,
        }
    }
}
