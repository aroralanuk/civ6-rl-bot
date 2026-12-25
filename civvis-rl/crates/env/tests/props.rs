//! C1 and C10 against native apply and the authoritative action log.

use std::sync::Arc;

use civvis::game::Action;
use civvis_env::config::EnvConfig;
use civvis_env::env::Env;
use civvis_env::hash::gameplay_hash;
use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource};
use civvis_env::raw::raw_profile;
use proptest::prelude::*;

// Natural refusals are rare early on. Guarantee one real rejection in each
// trace by opening with a stale unit id, then use the normal raw menu.
struct StaleOpening(Arc<dyn MenuSource>);

impl MenuSource for StaleOpening {
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        if ctx.turn.turn == 1 && ctx.turn.orders == 0 {
            out.push(Action::FoundCity { unit: u32::MAX });
            return MenuOutcome::Ready;
        }
        self.0.candidates(ctx, out)
    }
}

proptest! {
    #![proptest_config(ProptestConfig {
        cases: 64,
        rng_seed: proptest::test_runner::RngSeed::Fixed(100_415),
        failure_persistence: None,
        ..ProptestConfig::default()
    })]

    #[test]
    fn c10_each_selection_is_applied_or_refused(
        seed in 100_000u64..=999_999,
        choices in prop::collection::vec(any::<u16>(), 2..=32),
    ) {
        let mut profile = raw_profile();
        profile.menu = Arc::new(StaleOpening(profile.menu));
        let mut env = Env::new(EnvConfig::micro_duel(), profile);
        let mut status = env.reset(seed);
        for choice in choices {
            if status.terminated || status.truncated {
                break;
            }
            let seat = status.seat.unwrap();
            let menu = env.candidates();
            prop_assert!(!menu.is_empty());
            let index = usize::from(choice) % menu.len();
            let chosen = menu[index].clone();
            let mark = env.game().log.len();
            let rejected = env.game().clone().apply(seat, &chosen).is_err();
            let before = rejected.then(|| gameplay_hash(env.game()));

            status = env.step(index).unwrap();
            prop_assert_eq!(status.refused, rejected);
            if let Some(hash) = before {
                prop_assert_eq!(gameplay_hash(env.game()), hash);
                prop_assert_eq!(env.game().log.len(), mark);
                prop_assert_eq!(env.decision().unwrap().turn.refused.last(), Some(&chosen));
            } else {
                // Opponent orders may follow the learner's action in the same step.
                prop_assert_eq!(env.game().log.since(mark).next(), Some(&(seat, chosen)));
            }
        }
    }
}
