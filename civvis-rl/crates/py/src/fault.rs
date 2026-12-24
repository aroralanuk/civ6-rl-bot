//! Same deterministic fault as the Rust C11 test. Absent from release wheels.

use std::sync::Arc;

use civvis::game::Action;
use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource, Profile};
use civvis_env::raw::raw_profile;

struct Fault(Arc<dyn MenuSource>);

impl MenuSource for Fault {
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        if ctx.game.seed == 100_303 && ctx.game.turn == 11 {
            panic!("injected menu fault");
        }
        self.0.candidates(ctx, out)
    }
}

pub(crate) fn profile() -> Profile {
    let mut raw = raw_profile();
    raw.menu = Arc::new(Fault(raw.menu));
    raw
}
