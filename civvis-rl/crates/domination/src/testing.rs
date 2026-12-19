//! Deterministic train-only fog pairs for the Rust suite and frozen actor.
//! Consume incrementally: the full collection of padded rows exceeds 1 GiB.

use std::cmp::Reverse;
use std::panic::{catch_unwind, AssertUnwindSafe};

use civvis::action_space::kind_index;
use civvis::game::{Action, Game};
use civvis::obs_tensor::{obs_tensor, ObsTensor};
use civvis::rng::Rng;
use civvis_env::config::EnvConfig;
use civvis_env::env::Env;
use civvis_env::plugin::{DecisionCtx, MenuOutcome, ObsRowMut, Profile, TurnState};
use civvis_env::seed::SeedPolicy;

use crate::menu::domination_profile;

mod mutations;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mutation {
    M1,
    M2,
    M3,
    M4,
    M5,
}

/// All actor inputs (including padding), real board and leaky stock control.
pub struct Sample {
    pub game: Game,
    pub candidates: Vec<Action>,
    pub spatial: Vec<f32>,
    pub global: Vec<f32>,
    pub cand_feats: Vec<f32>,
    pub cand_id: Vec<i32>,
    pub cand_tiles: Vec<i32>,
    pub cand_kind: Vec<i16>,
    pub cand_mask: Vec<bool>,
    pub stock: ObsTensor,
}

impl Sample {
    fn encode(profile: &Profile, decision: &DecisionCtx<'_>, game: Game, view: Game) -> Self {
        let ctx = DecisionCtx {
            game: &game,
            view: Some(&view),
            ..*decision
        };
        let k = ctx.cfg.k_max;
        let mut candidates = vec![];
        let outcome = profile.menu.candidates(&ctx, &mut candidates);
        assert_eq!(outcome, MenuOutcome::Ready);
        candidates.truncate(k);

        let spec = profile.encoder.spec(ctx.cfg);
        let mut spatial = vec![0.; spec.planes * spec.width * spec.height];
        let mut global = vec![0.; spec.global];
        let mut cand_feats = vec![0.; k * spec.feat_dim];
        let mut cand_id = vec![-1; k];
        let mut cand_tiles = vec![-1; k * 4];
        let mut cand_kind = vec![-1; k];
        let mut cand_mask = vec![false; k];
        for (kind, action) in cand_kind.iter_mut().zip(&candidates) {
            *kind = kind_index(action) as i16;
        }
        cand_mask[..candidates.len()].fill(true);
        profile.encoder.encode(
            &ctx,
            &candidates,
            ObsRowMut {
                spatial: &mut spatial,
                global: &mut global,
                cand_feats: &mut cand_feats,
                cand_id: &mut cand_id,
                cand_tiles: &mut cand_tiles,
            },
        );
        Self {
            stock: obs_tensor(&game, 0),
            game,
            candidates,
            spatial,
            global,
            cand_feats,
            cand_id,
            cand_tiles,
            cand_kind,
            cand_mask,
        }
    }
}

pub struct FogPair {
    pub mutation: Mutation,
    pub turn: TurnState,
    pub before: Sample,
    pub after: Sample,
}

pub struct FogPairs {
    profile: Profile,
    env: Env,
    rng: Rng,
    next_seed: u64,
    remaining: [[usize; 5]; 2],
    panics: usize,
}

const FIRST: u64 = 300_000;
const EPISODES: u64 = 256;
const TURNS: u32 = 35;

/// Stream 200 distinct decisions per operator per contact status. Contact
/// is determined on the real game; there are no staged game fixtures.
pub fn fog_pairs() -> FogPairs {
    let (lo, hi) = SeedPolicy::from_splits(0, false).train;
    assert!(lo <= FIRST && FIRST + EPISODES - 1 <= hi);
    let profile = domination_profile(Default::default(), Default::default());
    FogPairs {
        env: Env::new(EnvConfig::micro_duel(), profile.clone()),
        profile,
        rng: Rng::new(FIRST),
        next_seed: FIRST,
        remaining: [[200; 5]; 2],
        panics: 0,
    }
}

impl FogPairs {
    pub fn panics(&self) -> usize {
        self.panics
    }

    fn advance(&mut self) {
        if let Some(ctx) = self.env.decision() {
            let all = self.env.candidates();
            let options = &all[..all.len().min(ctx.cfg.k_max)];
            // On alternating maps defer settlement to retain a live Settler
            // through first contact. Still sample uniformly among the rest.
            let index = if self.env.seed().is_multiple_of(2) {
                let allowed: Vec<_> = (0..options.len())
                    .filter(|&i| !matches!(options[i], Action::FoundCity { .. }))
                    .collect();
                allowed[self.rng.below(allowed.len())]
            } else {
                self.rng.below(options.len())
            };
            self.env.step(index).unwrap();
        }
        while self.env.decision().is_none() || self.env.game().turn > TURNS {
            assert!(
                self.next_seed < FIRST + EPISODES,
                "fog sample exhausted; remaining {:?}, panics {}",
                self.remaining,
                self.panics
            );
            self.env.reset(self.next_seed);
            self.next_seed += 1;
        }
    }
}

impl Iterator for FogPairs {
    type Item = FogPair;

    fn next(&mut self) -> Option<Self::Item> {
        use Mutation::*;
        while self.remaining != [[0; 5]; 2] {
            self.advance();
            let ctx = self.env.decision().unwrap();
            let quota = &mut self.remaining[usize::from(ctx.game.has_met(0, 1))];
            if *quota == [0; 5] {
                continue;
            }
            let visible = ctx.game.player_visibility(0);
            let candidates = self.env.candidates();
            let mut order = [M5, M1, M2, M3, M4];
            order.sort_by_key(|&m| Reverse(quota[m as usize]));
            for mutation in order {
                if quota[mutation as usize] == 0 {
                    continue;
                }
                // Only the edit can be skipped and counted. Reindexing and
                // building the player's view must fail immediately on panic.
                let mut game = ctx.game.clone();
                match catch_unwind(AssertUnwindSafe(|| {
                    mutation.edit(&mut game, candidates, &visible)
                })) {
                    Ok(Some(())) => {}
                    Ok(None) => continue,
                    Err(_) => {
                        eprintln!(
                            "{mutation:?} panicked on seed {}, turn {}, order {}",
                            ctx.game.seed, ctx.game.turn, ctx.turn.orders
                        );
                        self.panics += 1;
                        break;
                    }
                }
                let Some((game, view)) = mutation.prepare_view(game, &ctx, &visible) else {
                    continue;
                };
                let after = Sample::encode(&self.profile, &ctx, game, view);
                let original = mutation.reindex(ctx.game.clone());
                let view = original.player_decision_view(0);
                let before = Sample::encode(&self.profile, &ctx, original, view);
                assert_eq!(
                    before.candidates,
                    candidates[..candidates.len().min(ctx.cfg.k_max)]
                );
                quota[mutation as usize] -= 1;
                return Some(FogPair {
                    mutation,
                    before,
                    after,
                    turn: ctx.turn.clone(),
                });
            }
        }
        None
    }
}
