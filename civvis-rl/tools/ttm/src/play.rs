//! Run one native/TTM pair. Only the teacher seat changes controller.

use std::collections::BTreeMap;

use civvis::action_space::kind_name;
use civvis::ai::{AdvancedAi, Ai};
use civvis::game::Action;
use civvis::Pos;
use civvis_domination::encoder::production_label;
use civvis_domination::menu::domination_profile;
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::env::{Env, Status};
use serde::Serialize;
use serde_json::{json, Value};

#[derive(Default, Serialize)]
struct Coverage {
    requested: BTreeMap<&'static str, u32>,
    covered: BTreeMap<&'static str, u32>,
    produce: BTreeMap<&'static str, u32>,
    move_to_progress: u32,
    refusals: Vec<(u32, Action)>,
    decisions: u32,
    turns: u32,
    capture_fallbacks: u32,
}

fn closer_move(
    menu: &[Action],
    unit: u32,
    from: Pos,
    distance: impl Fn(Pos) -> i32,
) -> Option<usize> {
    let current = distance(from);
    menu.iter()
        .enumerate()
        .filter_map(|(i, action)| match *action {
            Action::Move { unit: id, to } if id == unit => Some((distance(to), i)),
            _ => None,
        })
        .min() // C7 index breaks ties
        .filter(|&(d, _)| d < current)
        .map(|(_, i)| i)
}

struct Replay {
    env: Env,
    status: Status,
    coverage: Coverage,
}

impl Replay {
    // VecEnv exposes only the first K entries of the single-game menu (C7).
    fn menu(&self, turn: u32) -> &[Action] {
        match self.env.decision() {
            Some(ctx) if ctx.turn.turn == turn => {
                let menu = self.env.candidates();
                &menu[..menu.len().min(ctx.cfg.k_max)]
            }
            _ => &[],
        }
    }

    fn step(&mut self, index: usize) -> bool {
        let turn = self.env.game().turn;
        let action = self.env.candidates()[index].clone();
        self.status = self.env.step(index).expect("index from pending menu");
        self.coverage.decisions += 1;
        if self.status.refused {
            self.coverage.refusals.push((turn, action));
        }
        !self.status.refused
    }

    fn expand(&mut self, turn: u32, unit: u32, target: Pos) -> bool {
        let mut moved = false;
        loop {
            let game = self.env.game();
            let Some(piece) = game.units.get(&unit) else {
                break;
            };
            let Some(index) =
                closer_move(self.menu(turn), unit, piece.pos, |p| game.wdist(p, target))
            else {
                break;
            };
            // A refusal masks the action, but did not shrink the distance.
            if !self.step(index) {
                break;
            }
            moved = true;
            if self
                .env
                .game()
                .units
                .get(&unit)
                .is_some_and(|u| u.pos == target)
            {
                self.coverage.move_to_progress += 1;
                return true;
            }
        }
        self.coverage.move_to_progress += u32::from(moved);
        false
    }

    fn replay(&mut self, turn: u32, action: &Action) {
        let kind = kind_name(action);
        *self.coverage.requested.entry(kind).or_default() += 1;
        if let Action::Produce { item, .. } = action {
            *self
                .coverage
                .produce
                .entry(production_label(item))
                .or_default() += 1;
        }
        let covered = if let Some(index) = self.menu(turn).iter().position(|a| a == action) {
            self.step(index)
        } else if let Action::MoveTo { unit, to } = *action {
            self.expand(turn, unit, to)
        } else {
            false
        };
        if covered {
            *self.coverage.covered.entry(kind).or_default() += 1;
        }
    }

    fn teacher_turn(&mut self, teacher: &mut dyn Ai, seat: usize) {
        let mut proposal = self.env.game().clone();
        let turn = proposal.turn;
        let start = proposal.log.len();
        teacher.take_turn(&mut proposal, seat);
        self.coverage.turns += 1;
        let mut requested_end = false;
        for (actor, action) in proposal.log.since(start) {
            if *actor != seat {
                continue;
            }
            if action == &Action::EndTurn {
                requested_end = true;
                break;
            }
            // If Env auto-ended the turn, still count the missed tail. Never
            // replay the remainder against the following turn's menu.
            self.replay(turn, action);
        }
        // A divergent capture can require a decision before EndTurn.
        if let Some(first) = self.menu(turn).first() {
            if *first != Action::EndTurn {
                assert!(matches!(
                    first,
                    Action::KeepCity { .. } | Action::RazeCity { .. }
                ));
                self.coverage.capture_fallbacks += 1;
                assert!(self.step(0), "mandatory capture refused");
            }
        }
        // Count a logged request even after auto-advance. replay() only
        // selects from the original turn, so a missed request cannot spill.
        if requested_end {
            self.replay(turn, &Action::EndTurn);
        } else if !self.menu(turn).is_empty() {
            // The proposal can win while the real game continues. End this
            // turn without attributing a synthetic order to the teacher.
            assert_eq!(self.menu(turn)[0], Action::EndTurn);
            self.step(0);
        }
        assert!(self.menu(turn).is_empty(), "EndTurn did not advance");
    }
}

fn result(env: &Env, status: &Status, seat: usize) -> Value {
    assert!(status.terminated && !status.truncated);
    let game = env.game();
    let players = [seat, 1 - seat];
    json!({
        "winner": game.winner, "turn": game.turn,
        "verdict": status.outcomes.as_ref().expect("DominationJudge verdict")[seat].code,
        "score": players.map(|id| game.score(id)),
        "cities": players.map(|id| game.player_city_ids(id).len()),
        "power": players.map(|id| game.military_power(id)),
    })
}

#[derive(Serialize)]
pub struct Pair {
    native: Value,
    ttm: Value,
    coverage: Coverage,
}

pub fn pair(mut cfg: EnvConfig, seed: u64, seat: usize) -> Result<Pair, String> {
    let profile = domination_profile(Default::default(), Default::default());
    let mut teacher: Box<dyn Ai + Send> = Box::new(AdvancedAi::new());
    teacher.set_fog_honest(cfg.opponents_fog_honest);
    assert_eq!(teacher.uses_player_observation(), cfg.opponents_fog_honest);

    // With no learner Env runs native Ai::take_turn to completion on reset.
    // This shares the exact C5 salt, seat setup and judge between the arms.
    cfg.seats[seat] = SeatKind::Advanced;
    let mut native = Env::try_new(cfg.clone(), profile.clone()).map_err(|e| e.to_string())?;
    let status = native.try_reset(seed).map_err(|e| e.to_string())?;
    let baseline = result(&native, &status, seat);

    cfg.seats[seat] = SeatKind::Learner;
    let mut env = Env::try_new(cfg, profile).map_err(|e| e.to_string())?;
    let status = env.try_reset(seed).map_err(|e| e.to_string())?;
    let mut replay = Replay {
        env,
        status,
        coverage: Coverage::default(),
    };
    while replay.status.seat == Some(seat) {
        let mut fork = teacher.fork().expect("AdvancedAi supports fork");
        replay.teacher_turn(fork.as_mut(), seat);
        teacher = fork;
    }
    Ok(Pair {
        native: baseline,
        ttm: result(&replay.env, &replay.status, seat),
        coverage: replay.coverage,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use civvis::game::Action::Move;

    #[test]
    fn auto_end_does_not_spill_a_plan_into_the_next_turn() {
        let mut cfg = EnvConfig::micro_duel();
        cfg.seats = vec![SeatKind::Learner, SeatKind::Basic, SeatKind::Basic];
        cfg.order_cap = 1;
        let mut env = Env::new(
            cfg,
            domination_profile(Default::default(), Default::default()),
        );
        let status = env.reset(100_123);
        let turn = env.game().turn;
        let mut replay = Replay {
            env,
            status,
            coverage: Coverage::default(),
        };
        replay.teacher_turn(&mut AdvancedAi::new(), 0);
        assert_eq!(replay.env.game().turn, turn + 1);
        assert_eq!(replay.coverage.decisions, 1);
        assert_eq!(replay.coverage.requested["end_turn"], 1);
        assert!(!replay.coverage.covered.contains_key("end_turn"));
    }

    #[test]
    fn short_fog_pair_runs_both_arms_to_the_cap_in_seat_one() {
        let mut cfg = EnvConfig::micro_duel();
        cfg.seats = vec![SeatKind::Basic, SeatKind::Learner, SeatKind::Basic];
        cfg.opponents_fog_honest = true;
        cfg.max_turns = 3;
        let result = pair(cfg, 100_123, 1).unwrap();
        for arm in [&result.native, &result.ttm] {
            assert_eq!(arm["turn"], 4);
            assert_eq!(arm["verdict"], 2); // DrawTurnCap
            assert_eq!(arm["winner"], Value::Null);
            assert_eq!(arm["score"], json!([10, 7])); // Teacher first
        }
        let cov = result.coverage;
        assert_eq!(cov.turns, 3);
        assert_eq!(cov.requested["end_turn"], 3);
        assert_eq!(cov.covered["end_turn"], 2);
        assert_eq!(cov.covered["found_city"], 1);
        assert_eq!(cov.decisions, 10);
    }

    #[test]
    fn movement_requires_progress_and_breaks_ties_by_menu_index() {
        let moves = [
            Move {
                unit: 2,
                to: (3, 0),
            },
            Move {
                unit: 1,
                to: (2, 0),
            },
            Move {
                unit: 1,
                to: (2, 1),
            },
        ];
        let distance = |pos| civvis::hex::distance(pos, (3, 0));
        assert_eq!(closer_move(&moves, 1, (1, 0), distance), Some(1));
        assert_eq!(closer_move(&moves, 1, (2, 0), distance), None);
    }
}
