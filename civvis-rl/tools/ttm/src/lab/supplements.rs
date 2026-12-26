//! Lab-only scalar menus. Select one board *before* enumerating anything.
//! Neither the teacher nor an offline apply result is an input to a menu.
use std::sync::Arc;

use civvis::game::{Action, Game, Item};
use civvis_domination::verdict::DominationJudge;
use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource, Profile, TurnState};
use civvis_env::raw::raw_profile;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Offers {
    E,
    EPlus,
    F,
    FPlus,
}

impl Offers {
    pub fn profile(self) -> Profile {
        let mut profile = raw_profile();
        profile.judge = Arc::new(DominationJudge::default());
        if self != Self::E {
            profile.menu = Arc::new(Enumerate {
                source: self,
                raw: profile.menu,
            });
        }
        profile
    }

    pub fn from_view(self) -> bool {
        matches!(self, Self::F | Self::FPlus)
    }

    /// Also used by the L expansion pass. Never fall back to the real board.
    pub fn board<'a>(self, ctx: &DecisionCtx<'a>) -> &'a Game {
        if self.from_view() {
            ctx.view.expect("F requires the pending player view")
        } else {
            ctx.game
        }
    }
}

struct Enumerate {
    source: Offers,
    raw: Arc<dyn MenuSource>,
}

impl MenuSource for Enumerate {
    fn wants_view(&self) -> bool {
        self.source.from_view()
    }

    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        let game = self.source.board(ctx);
        // Reuse the pinned raw ordering, C10 exclusions and mandatory capture
        // rule, including on the disposable board. No original ctx is passed.
        let local = DecisionCtx {
            game,
            view: None,
            seat: ctx.seat,
            turn: ctx.turn,
            cfg: ctx.cfg,
        };
        let outcome = self.raw.candidates(&local, out);
        if matches!(self.source, Offers::EPlus | Offers::FPlus)
            && outcome == MenuOutcome::Ready
            && ctx.turn.orders < ctx.cfg.order_cap
            && out.first() == Some(&Action::EndTurn)
        {
            append(game, ctx.seat, ctx.turn, out);
        }
        outcome
    }
}

// The pinned raw list has no MoveTo. reachable returns distinct stops and
// drops the start. Adjacent paths have an additional can_move gate. The
// private path finder and linked-unit effects can still disagree at apply.
fn append(game: &Game, seat: usize, turn: &TurnState, out: &mut Vec<Action>) {
    for unit in game.player_unit_ids(seat) {
        let piece = &game.units[&unit];
        if piece.moves_left <= 0.0 {
            continue;
        }
        for to in game.reachable(unit) {
            let action = Action::MoveTo { unit, to };
            if (game.wdist(piece.pos, to) != 1 || game.can_move(unit, to))
                && !turn.refused.contains(&action)
            {
                out.push(action);
            }
        }
    }
    // Ask the public placement readers about the whole ruleset, including
    // foundations. Never infer a location from a teacher's chosen item.
    let player = &game.players[seat];
    for city in game.player_city_ids(seat) {
        let mut offer = |item: Item| {
            let action = Action::Produce {
                city,
                item: item.clone(),
            };
            if !out.contains(&action)
                && !turn.refused.contains(&action)
                && game.can_produce(seat, city, &item)
            {
                out.push(action);
            }
        };
        for (&district, spec) in &game.rules.districts {
            if !spec.buildable
                || spec.tech.is_some_and(|t| !player.techs.contains(&t))
                || spec.civic.is_some_and(|c| !player.civics.contains(&c))
            {
                continue;
            }
            for pos in game.district_sites(city, district) {
                offer(Item::District { district, pos });
            }
        }
        for &wonder in game.rules.wonders.keys() {
            for pos in game.wonder_sites(city, &wonder) {
                offer(Item::Wonder { wonder, pos });
            }
        }
    }
}
