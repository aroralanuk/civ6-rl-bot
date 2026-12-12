//! The generic `raw` profile: CIVVIS's own legal menu, no observation, and
//! win/loss outcomes.

use std::sync::Arc;

use civvis::game::{Action, Game};

use crate::config::EnvConfig;
use crate::plugin::{
    DecisionCtx, Encoder, EndCause, Judge, JudgeState, MenuOutcome, MenuSource, ObsRowMut, ObsSpec,
    Outcome, Profile,
};

pub fn raw_profile() -> Profile {
    Profile {
        menu: Arc::new(RawMenu),
        encoder: Arc::new(NoObs),
        judge: Arc::new(WinLossJudge),
    }
}

/// `legal_actions` in native order with EndTurn moved to index 0, minus this
/// seat-turn's refusals, or EndTurn alone once the order cap is reached.
struct RawMenu;

impl MenuSource for RawMenu {
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        out.extend(ctx.game.legal_actions(ctx.seat));
        // EndTurn comes last (`src/game/actions/legal.rs:954`) unless a capture
        // menu is pending; that menu is mandatory and kept whole (:812-815).
        if out.pop_if(|action| *action == Action::EndTurn).is_some() {
            if ctx.turn.orders >= ctx.cfg.order_cap {
                out.clear();
            } else {
                out.retain(|action| !ctx.turn.refused.contains(action));
            }
            out.insert(0, Action::EndTurn);
        }
        MenuOutcome::Ready
    }
}

/// Every observation axis has size 0.
struct NoObs;

impl Encoder for NoObs {
    fn spec(&self, _cfg: &EnvConfig) -> ObsSpec {
        ObsSpec::default()
    }

    fn encode(&self, _ctx: &DecisionCtx<'_>, _cands: &[Action], _row: ObsRowMut<'_>) {}
}

/// +1 for the winner, -1 for every other major and for an eliminated one, 0
/// for minors and for majors alive at a draw. Stateless, so it is its own
/// per-episode state.
#[derive(Clone, Copy)]
struct WinLossJudge;

impl Judge for WinLossJudge {
    fn start(&self, _g: &Game, _cfg: &EnvConfig) -> Box<dyn JudgeState> {
        Box::new(*self)
    }
}

impl JudgeState for WinLossJudge {
    fn observe(&mut self, _g: &Game, _applied: &[(usize, Action)]) {}

    fn end(&mut self, g: &Game, cause: EndCause) -> Option<Vec<Outcome>> {
        (cause != EndCause::Continuing).then(|| {
            g.players
                .iter()
                .enumerate()
                .map(|(seat, player)| {
                    // CIVVIS's majors (`src/game/victory.rs:692-697`).
                    let major = !player.is_minor && !player.is_barbarian;
                    let lost = major && (g.winner.is_some() || !player.alive);
                    let reward = if g.winner == Some(seat) {
                        1.0
                    } else if lost {
                        -1.0
                    } else {
                        0.0
                    };
                    Outcome { code: -1, reward }
                })
                .collect()
        })
    }

    fn box_clone(&self) -> Box<dyn JudgeState> {
        Box::new(*self)
    }
}
