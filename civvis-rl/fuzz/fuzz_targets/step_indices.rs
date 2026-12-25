#![no_main]

use civvis_domination::menu::domination_profile;
use civvis_env::config::EnvConfig;
use civvis_env::env::Env;
use civvis_env::seed::SeedPolicy;
use libfuzzer_sys::fuzz_target;

fuzz_target!(|data: &[u8]| {
    let Some((seed, indices)) = data.split_first_chunk::<4>() else {
        return;
    };
    let (lo, hi) = SeedPolicy::from_splits(0, false).train;
    let seed = lo + u64::from(u32::from_le_bytes(*seed)) % (hi - lo + 1);
    let profile = domination_profile(Default::default(), Default::default());
    // Exercise the single env directly so libFuzzer sees any panic.
    let mut env = Env::new(EnvConfig::micro_duel(), profile);
    let mut status = env.reset(seed);
    for &bytes in indices.as_chunks::<2>().0 {
        if status.terminated || status.truncated {
            break;
        }
        let count = env.candidates().len();
        assert!(count > 0);
        status = env
            .step(usize::from(u16::from_le_bytes(bytes)) % count)
            .unwrap();
    }
});
