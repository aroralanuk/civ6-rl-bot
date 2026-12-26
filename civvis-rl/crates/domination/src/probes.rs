//! Short seat-zero tasks. They use the learner menu and the actual board
//! for scoring, independent of how the encoder represents the destination.

use std::sync::Arc;

use civvis::game::{Action, Game};
use civvis_env::config::EnvConfig;
use civvis_env::plugin::{
    DecisionCtx, EndCause, Judge, JudgeState, MenuSource, Outcome, Profile, TurnState,
};

use crate::encoder::DominationEncoder;
use crate::menu::DominationMenu;

const SUCCESS: Outcome = Outcome {
    code: 10,
    reward: 1.,
};
const FAILURE: Outcome = Outcome {
    code: 11,
    reward: 0.,
};
const INVALID: Outcome = Outcome {
    code: 12,
    reward: 0.,
};

#[derive(Clone, Copy)]
pub enum Probe {
    FoundCity,
    Hills,
}

impl Probe {
    // Do not let an automatic government or policy order answer the probe.
    fn menu() -> DominationMenu {
        DominationMenu {
            autopilot: vec![],
            ..Default::default()
        }
    }

    pub fn profile(self) -> Profile {
        Profile {
            menu: Arc::new(Self::menu()),
            encoder: Arc::new(DominationEncoder),
            judge: Arc::new(self),
        }
    }
}

fn hill_move(game: &Game, action: &Action) -> bool {
    matches!(action, Action::Move { to, .. } if game.map.get(*to).is_some_and(|tile| tile.hills))
}

// Include only moves offered by the actual decision menu, even for a small K.
fn mixed_opening(game: &Game, cfg: &EnvConfig) -> bool {
    let ctx = DecisionCtx {
        game,
        view: Some(&game.player_decision_view(0)),
        seat: 0,
        turn: &TurnState {
            turn: game.turn,
            ..Default::default()
        },
        cfg,
    };
    let mut actions = Vec::new();
    Probe::menu().candidates(&ctx, &mut actions);
    let mut hills = false;
    let mut flat = false;
    for action in actions.iter().take(cfg.k_max) {
        if matches!(action, Action::Move { .. }) {
            let high = hill_move(game, action);
            hills |= high;
            flat |= !high;
        }
    }
    hills && flat
}

impl Judge for Probe {
    fn start(&self, game: &Game, cfg: &EnvConfig) -> Box<dyn JudgeState> {
        let invalid = matches!(self, Probe::Hills) && !mixed_opening(game, cfg);
        Box::new(ProbeState {
            probe: *self,
            founded: false,
            result: invalid.then_some(INVALID),
        })
    }
}

#[derive(Clone)]
struct ProbeState {
    probe: Probe,
    founded: bool,
    result: Option<Outcome>,
}

impl JudgeState for ProbeState {
    fn observe(&mut self, game: &Game, applied: &[(usize, Action)]) {
        for (seat, action) in applied {
            if *seat != 0 || self.result.is_some() {
                continue;
            }
            match self.probe {
                Probe::FoundCity => match action {
                    Action::FoundCity { .. } => self.founded = true,
                    Action::EndTurn => {
                        self.result = Some(if self.founded { SUCCESS } else { FAILURE })
                    }
                    _ => {}
                },
                Probe::Hills => {
                    self.result = Some(if hill_move(game, action) {
                        SUCCESS
                    } else {
                        FAILURE
                    });
                }
            }
        }
    }

    fn end(&mut self, game: &Game, _: EndCause) -> Option<Vec<Outcome>> {
        let result = self.result?;
        let mut outcomes = vec![
            Outcome {
                code: -1,
                reward: 0.
            };
            game.players.len()
        ];
        outcomes[0] = result;
        Some(outcomes)
    }

    fn box_clone(&self) -> Box<dyn JudgeState> {
        Box::new(self.clone())
    }
}

#[cfg(test)]
mod tests {
    use super::Probe;
    use civvis::game::Action;
    use civvis_env::config::EnvConfig;
    use civvis_env::env::Env;

    #[test]
    fn first_turn_success_requires_found_city_and_end_turn() {
        let mut env = Env::new(EnvConfig::micro_duel(), Probe::FoundCity.profile());
        env.reset(100001);
        let index = env
            .candidates()
            .iter()
            .position(|a| matches!(a, Action::FoundCity { .. }))
            .unwrap();
        let after = env.step(index).unwrap();
        assert!(!after.terminated);
        assert_eq!(after.rewards[0], 0.);
        let done = env.step(0).unwrap();
        assert!(done.terminated);
        assert_eq!(done.rewards, [1., 0., 0.]);
        assert_eq!(done.outcomes.unwrap()[0].code, 10);
        assert_eq!(env.game().current, 1);
        env.reset(100001);
        assert_eq!(env.step(0).unwrap().outcomes.unwrap()[0].code, 11);
    }

    #[test]
    fn mixed_openings_only_and_every_order_scored() {
        let mut env = Env::new(EnvConfig::micro_duel(), Probe::Hills.profile());
        for seed in [100001, 100201] {
            let invalid = env.reset(seed);
            assert!(invalid.terminated && env.candidates().is_empty());
            assert_eq!(invalid.outcomes.unwrap()[0].code, 12);
        }
        assert!(!env.reset(100003).terminated);
        let mut wins = 0;
        for index in 0..env.candidates().len() {
            env.reset(100003);
            let hit = matches!(env.candidates()[index], Action::Move { to, .. } if env.game().map.get(to).unwrap().hills);
            let done = env.step(index).unwrap();
            assert!(done.terminated && !done.refused);
            assert_eq!(done.rewards[0], f32::from(hit));
            assert_eq!(done.outcomes.unwrap()[0].code, if hit { 10 } else { 11 });
            wins += usize::from(hit);
        }
        assert_eq!(wins, 4);
    }
}
