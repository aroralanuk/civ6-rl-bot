//! Generator-only mirror of the proptest tuples. Drawing *all* arguments,
//! including the unused choices and k_max, preserves the stream across cases.
//! Built in an isolated crate with only the historical proptest dependency.
use proptest::prelude::*;
use proptest::test_runner::RngSeed;

fn config(seed: u64) -> ProptestConfig {
    ProptestConfig {
        cases: 64,
        rng_seed: RngSeed::Fixed(seed),
        failure_persistence: None,
        ..ProptestConfig::default()
    }
}

fn main() {
    for (tag, maps) in [
        ("9015e26", 100_000u64..=999_999),
        ("base", 750_000..=759_999),
    ] {
        proptest!(config(100_415), |(
            seed in maps.clone(),
            _choices in prop::collection::vec(any::<u16>(), 2..=32),
        )| {
            println!("{tag}/env {seed}");
        });
        proptest!(config(100_515), |(
            seed in maps.clone(),
            _choices in prop::collection::vec(any::<u16>(), 1..=32),
            _k_max in prop_oneof![Just(512usize), 1usize..=32],
        )| {
            println!("{tag}/domination {seed}");
        });
    }
    proptest!(config(100_321), |(
        seed in 100_000u64..=999_999,
        _choices in prop::collection::vec(any::<u16>(), 1..33),
    )| {
        println!("base/menu {seed}");
    });
}
