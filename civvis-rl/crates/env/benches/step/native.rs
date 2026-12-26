//! No wrapper code runs inside the native timing loop. A decision contains
//! the chosen order and any forced learner orders up to the next choice.
use std::hint::black_box;

use civvis::action_space::{features_with_context, FeatureContext};
use civvis::ai::{AdvancedAi, Ai};
use civvis::game::{Action, Game};
use civvis::obs_tensor::obs_tensor;
use rayon::prelude::*;

pub struct Native {
    pub game: Game,
    opponents: [AdvancedAi; 2],
}

impl Native {
    pub fn new(mut game: Game) -> Self {
        game.set_fog_memory(true);
        game.set_war_ledger(false);
        Self {
            game,
            opponents: std::array::from_fn(|_| AdvancedAi::new()),
        }
    }

    fn step(&mut self, orders: &[Action]) {
        let g = &mut self.game;
        for action in orders {
            assert_eq!(g.current, 0);
            g.apply(0, action).expect("pre-recorded action refused");
            while g.current != 0 {
                let seat = g.current;
                self.opponents[seat - 1].take_turn(g, seat);
                if g.winner.is_none() && g.current == seat {
                    g.apply(seat, &Action::EndTurn)
                        .expect("AI failed to finish");
                }
                assert!(!g.is_finished() && g.turn <= g.max_turns);
            }
        }

        // Encoded successor, as in VecEnv::step. Use the native decision
        // view and its entire menu, without Domination pruning or sorting.
        let view = g.player_decision_view(0);
        black_box(obs_tensor(&view, 0));
        let context = FeatureContext::new(&view, 0, &[]);
        for action in view.legal_actions(0) {
            black_box(features_with_context(&view, 0, &action, &context));
        }
    }
}

pub fn replay(pool: &rayon::ThreadPool, games: &mut [Native], schedule: &[Vec<Vec<Action>>]) {
    for batch in schedule {
        pool.install(|| {
            games
                .par_iter_mut()
                .zip_eq(batch)
                .for_each(|(game, orders)| game.step(orders));
        });
    }
}
