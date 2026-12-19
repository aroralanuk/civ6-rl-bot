//! Deterministic seed derivation (C5).

/// Vigna's SplitMix64: the first output of a generator seeded with `x`, the
/// same mixer CIVVIS's `Rng::new` runs privately (`src/rng.rs:10-21`).
pub fn splitmix64(x: u64) -> u64 {
    let mut z = x.wrapping_add(0x9e37_79b9_7f4a_7c15);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    z ^ (z >> 31)
}

/// Inclusive seed ranges. Explicit evaluation seeds are allowed outside train,
/// except for the locked blind split.
#[derive(Clone, Copy, Debug, serde::Serialize)]
pub struct SeedPolicy {
    pub base: u64,
    pub train: (u64, u64),
    pub dev: (u64, u64),
    pub blind: (u64, u64),
    pub allow_blind: bool,
}

impl SeedPolicy {
    pub fn from_splits(base: u64, allow_blind: bool) -> Self {
        #[derive(serde::Deserialize)]
        struct Splits {
            train: (u64, u64),
            dev: (u64, u64),
            blind: (u64, u64),
        }
        static SPLITS: std::sync::LazyLock<Splits> = std::sync::LazyLock::new(|| {
            serde_json::from_str(include_str!("../../../../manifests/splits.json"))
                .expect("invalid embedded seed manifest")
        });
        Self {
            base,
            train: SPLITS.train,
            dev: SPLITS.dev,
            blind: SPLITS.blind,
            allow_blind,
        }
    }

    pub(crate) fn permits(&self, seed: u64) -> bool {
        self.allow_blind || !(self.blind.0..=self.blind.1).contains(&seed)
    }
}

/// Episode zero is the first reset, including when that reset has an explicit seed.
pub fn episode_seed(p: &SeedPolicy, env_id: usize, episode: u64) -> u64 {
    let (lo, hi) = p.train;
    let mixed = splitmix64(p.base ^ ((env_id as u64) << 32) ^ episode);
    // A policy spanning the entire u64 domain needs no reduction.
    match (hi - lo).checked_add(1) {
        Some(width) => lo + mixed % width,
        None => mixed,
    }
}
