//! V's input boundary. No Env, decision context, authoritative log, hidden
//! legality callback or native controller is available to the planner.
use std::collections::BTreeSet;

use civvis::ai::{player, AdvancedAi};
use civvis::game::{Action, Game};
use civvis::Pos;

use super::protocol;

pub const MAX_REQUESTS: usize = 256;

pub(super) use civvis_domination::encoder::redact_rival;

#[derive(Clone)]
pub struct View {
    game: Game,
    visible: BTreeSet<Pos>,
    pub(super) seat: usize,
}

impl View {
    /// The only public constructor always redacts. In particular a caller
    /// cannot pass off a clone of an authoritative Game as a planning board.
    pub fn observe(board: &Game, seat: usize) -> Self {
        // Capture the same public sight mask used by player_decision_view.
        // Computing it later on old remembered terrain can change sightlines.
        let visible = board.player_visibility(seat);
        let mut game = board.player_decision_view(seat);
        // record_turn_visibility caches full clones, even for contacts now
        // under fog. Keep each last sighting independent of the live roster.
        for unit in game.players[seat].turn_units.values_mut() {
            if unit.owner != seat {
                redact_rival(unit);
            }
        }
        // The pin retains the world's allocator and observer chronicle in a
        // decision view. Use opaque projection-local handles, never read the
        // allocator and never use a numeric prediction as an execution ID.
        game.chronicle = Default::default();
        game.next_id = (1 << 20).max(
            game.units
                .keys()
                .chain(game.cities.keys())
                .chain(game.spies.keys())
                .copied()
                .max()
                .unwrap_or(0)
                .saturating_add(1),
        );
        Self {
            game,
            visible,
            seat,
        }
    }

    pub fn seat(&self) -> usize {
        self.seat
    }

    pub fn game(&self) -> &Game {
        &self.game
    }

    pub(super) fn sees(&self, pos: Pos) -> bool {
        self.visible.contains(&pos)
    }

    pub fn digest(&self) -> String {
        protocol::digest(&(&self.game, &self.visible)).expect("serializable player view")
    }

    pub(super) fn active(&self, seat: usize, turn: u32) -> bool {
        self.seat == seat
            && self.game.current == seat
            && self.game.turn == turn
            && !self.game.is_finished()
            && self.game.players[seat].alive
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Request {
    /// Each action of a finishing line, including approach steps, is
    /// conditional on the same observed defender still being alive.
    pub target: Option<u32>,
    pub action: Action,
}

pub struct Frame {
    pub requests: Vec<Request>,
    pub overflow: bool,
}

impl Frame {
    pub fn ordinary(orders: impl IntoIterator<Item = Action>) -> Self {
        Self::conditional(Vec::new(), orders)
    }

    pub fn conditional(
        execution: Vec<(u32, Vec<Action>)>,
        orders: impl IntoIterator<Item = Action>,
    ) -> Self {
        let lines = execution.into_iter().flat_map(|(target, actions)| {
            actions.into_iter().map(move |action| Request {
                target: Some(target),
                action,
            })
        });
        let ordinary = orders.into_iter().map(|action| Request {
            target: None,
            action,
        });
        let mut all = lines.chain(ordinary);
        let requests: Vec<_> = all.by_ref().take(MAX_REQUESTS).collect();
        // Do not pull a 257th order, even just to check for overflow.
        let overflow = requests.len() == MAX_REQUESTS && all.size_hint().1 != Some(0);
        Self { requests, overflow }
    }
}

/// One outer proposal. Unlike native take_turn this never runs the native
/// pre-pass or publishes governor preferences to the executing board.
pub fn plan(ai: &mut AdvancedAi, view: &View) -> Frame {
    let mut disposable = view.game.clone();
    let seat = view.seat;
    let mapped = disposable
        .player_unit_ids(seat)
        .into_iter()
        .map(|id| (id, i64::from(id)))
        .collect();
    let (volley, ordinary_begin) = player::plan_frame(ai, &mut disposable, seat, &mapped);
    let orders = disposable
        .log
        .since(ordinary_begin)
        .take_while(|(actor, _)| *actor == seat)
        .map(|(_, a)| a.clone());
    Frame::conditional(volley.execution, orders)
}
