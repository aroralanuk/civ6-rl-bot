//! Deterministic seed derivation (C5).

/// Vigna's SplitMix64: the first output of a generator seeded with `x`, the
/// same mixer CIVVIS's `Rng::new` runs privately (`src/rng.rs:10-21`).
pub fn splitmix64(x: u64) -> u64 {
    let mut z = x.wrapping_add(0x9e37_79b9_7f4a_7c15);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    z ^ (z >> 31)
}
