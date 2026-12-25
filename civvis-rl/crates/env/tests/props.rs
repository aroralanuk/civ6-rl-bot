//! C1 and C10 against native apply and the authoritative action log.

use std::sync::Arc;

use civvis::game::Action;
use civvis_env::config::EnvConfig;
use civvis_env::env::Env;
use civvis_env::hash::gameplay_hash;
use civvis_env::layout::BatchBuffers;
use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource, Profile};
use civvis_env::raw::raw_profile;
use civvis_env::seed::SeedPolicy;
use civvis_env::vec::VecEnv;
use proptest::prelude::*;

// Offer a legal EndTurn alongside two native rejection paths, then go back
// to the raw menu. CIVVIS adjudicates each order.
struct RefusalOpening(Arc<dyn MenuSource>);

impl MenuSource for RefusalOpening {
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        if ctx.turn.turn == 1 && ctx.turn.orders == 0 {
            out.push(Action::EndTurn);
            out.push(Action::FoundCity { unit: u32::MAX });
            out.push(Action::DemandGold {
                player: 1,
                gold: 0.0,
            });
            return MenuOutcome::Ready;
        }
        self.0.candidates(ctx, out)
    }
}

fn refusal_profile() -> Profile {
    let mut profile = raw_profile();
    profile.menu = Arc::new(RefusalOpening(profile.menu));
    profile
}

#[test]
fn c10_batch_reports_only_the_refusing_row_and_clears_it_on_success() {
    let seeds = [750_001, 750_002];
    let policy = SeedPolicy {
        train: (seeds[0], seeds[1]),
        ..SeedPolicy::from_splits(0, false)
    };
    let mut batch = VecEnv::new(
        EnvConfig::micro_duel(),
        refusal_profile(),
        2,
        Some(2),
        policy,
        None,
    )
    .unwrap();
    let mut rows = BatchBuffers::new(batch.spec());
    batch.reset(Some(&seeds), None, rows.as_mut()).unwrap();

    let before = gameplay_hash(batch.env(1).game());
    batch.step(&[0, 1], rows.as_mut()).unwrap();
    assert_eq!(rows.refused, [false, true]);
    assert_eq!(gameplay_hash(batch.env(1).game()), before);
    assert!(rows.reward[batch.spec().players..]
        .iter()
        .all(|&r| r == 0.0));

    // Both rows now offer the raw menu with EndTurn at index zero.
    batch.step(&[0, 0], rows.as_mut()).unwrap();
    assert_eq!(rows.refused, [false, false]);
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
        seed in 750_000u64..=759_999,
        choices in prop::collection::vec(any::<u16>(), 2..=32),
    ) {
        let mut env = Env::new(EnvConfig::micro_duel(), refusal_profile());
        let mut status = env.reset(seed);
        for (step, choice) in choices.into_iter().enumerate() {
            if status.terminated || status.truncated {
                break;
            }
            let seat = status.seat.unwrap();
            let menu = env.candidates();
            // Skip EndTurn on the opening choice to guarantee a refusal.
            let first = usize::from(step == 0);
            prop_assert!(menu.len() > first);
            let index = first + usize::from(choice) % (menu.len() - first);
            let chosen = menu[index].clone();
            let mark = env.game().log.len();
            let rejected = env.game().clone().apply(seat, &chosen).is_err();
            prop_assert!(step != 0 || rejected);
            let before = rejected.then(|| gameplay_hash(env.game()));

            status = env.step(index).unwrap();
            prop_assert_eq!(status.refused, rejected);
            if let Some(hash) = before {
                prop_assert_eq!(gameplay_hash(env.game()), hash);
                prop_assert_eq!(env.game().log.len(), mark);
                prop_assert!(status.rewards.iter().all(|&r| r == 0.0));
                prop_assert_eq!(env.decision().unwrap().turn.refused.last(), Some(&chosen));
            } else {
                // Opponent orders may follow the learner's action in the same step.
                let mut applied = env.game().log.since(mark);
                prop_assert_eq!(applied.next(), Some(&(seat, chosen)));
                prop_assert!(applied.all(|(actor, _)| *actor != seat));
            }
        }
    }
}
