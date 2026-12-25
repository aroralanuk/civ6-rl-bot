//! C5 and C7 on the same batched rows that reach the learner.

use civvis::action_space::kind_index;
use civvis_domination::menu::domination_profile;
use civvis_env::config::EnvConfig;
use civvis_env::hash::gameplay_hash;
use civvis_env::layout::BatchBuffers;
use civvis_env::seed::SeedPolicy;
use civvis_env::vec::VecEnv;
use proptest::prelude::*;

// PartialEq on the whole row checks every column but treats -0.0 as +0.0.
fn float_bits(row: &BatchBuffers) -> impl Iterator<Item = u32> + '_ {
    row.spatial
        .iter()
        .chain(&row.global)
        .chain(&row.cand_feats)
        .chain(&row.reward)
        .map(|x| x.to_bits())
}

proptest! {
    #![proptest_config(ProptestConfig {
        cases: 64,
        rng_seed: proptest::test_runner::RngSeed::Fixed(100_515),
        failure_persistence: None,
        ..ProptestConfig::default()
    })]

    #[test]
    fn c7_mask_tracks_the_menu_and_reset_replays_the_first_row(
        seed in 750_000u64..=759_999,
        choices in prop::collection::vec(any::<u16>(), 1..=32),
        k_max in prop_oneof![Just(512usize), 1usize..=32],
    ) {
        let cfg = EnvConfig {
            k_max,
            max_decisions: choices.len() as u32,
            ..EnvConfig::micro_duel()
        };
        let profile = domination_profile(Default::default(), Default::default());
        // VecEnv probes a map before the first explicit reset.
        let policy = SeedPolicy {
            train: (seed, seed),
            ..SeedPolicy::from_splits(0, false)
        };
        let mut batch = VecEnv::new(cfg, profile, 1, Some(1), policy, None).unwrap();
        let mut row = BatchBuffers::new(batch.spec());
        batch.reset(Some(&[seed]), None, row.as_mut()).unwrap();
        let mut first = row.clone();
        let initial_hash = gameplay_hash(batch.env(0).game());

        for choice in choices {
            let menu = batch.env(0).candidates();
            let count = row.cand_count[0] as usize;
            prop_assert!(count > 0);
            prop_assert_eq!(count, menu.len().min(k_max));
            prop_assert_eq!(row.overflow[0] as usize, menu.len() - count);
            for (i, &valid) in row.cand_mask.iter().enumerate() {
                prop_assert_eq!(valid, i < count);
            }
            let index = usize::from(choice) % count;
            prop_assert_eq!(row.cand_kind[index], kind_index(&menu[index]) as i16);
            batch.step(&[index as i64], row.as_mut()).unwrap();
            if row.terminated[0] || row.truncated[0] {
                break;
            }
        }
        prop_assert!(row.terminated[0] || row.truncated[0]);
        prop_assert_eq!(row.cand_count[0], 0);
        prop_assert!(row.cand_mask.iter().all(|&valid| !valid));

        batch.reset(Some(&[seed]), None, row.as_mut()).unwrap();
        prop_assert_eq!(gameplay_hash(batch.env(0).game()), initial_hash);
        // C4 advances only the episode id across identical explicit resets.
        first.episode[0] += 1;
        prop_assert!(row == first);
        prop_assert!(float_bits(&row).eq(float_bits(&first)));
    }
}
