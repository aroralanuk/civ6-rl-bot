//! One-turn engineering comparison. No setting, CLI or registered treatment
//! enables this. Only the exact public observations below qualify.
use super::{Action, Env, Feedback, Offer, Pos, Result, Settings, Status, Teacher, View};
use super::{Attempt, Bindings, Game};
use civvis::game::{Item, Unit};
use serde_json::{json, Value};

const TWO_BIRTHS: &str = "65507f7c5412be091c131fae7a37d9b3cb974f9274729a2f04da5d0e3368cfa1";

const OPEN: &str = "1715bc312ee9d5da99c9fe28bd9258f656df6189f51d8d8d11914dfda7e8a792";
const BLOCKED: &str = "2462f9e91a66efe32fe61f55ec2d742a7d8a25a414fedbcc830dc359bc454180";

const BLOCKED_PLOT: &str = "fcca121ddf2ba0c3b63711e733ecaa101a3ad6d88b4f8ce2802e638fff69a738";
const OPEN_PLOT: &str = "c80bf3cb7e04e28d8b05eec9f4ffb33030721f07b6b15c8b80226a78d5c029bf";
const BLOCKED_BUILDER: &str = "447a33f3dd4d4cee54ebd6dc34d533ba1438ed9a245a9ffcc5019c8614a4b51f";

/// First-plan controls for the paired opening fixture only.
#[doc(hidden)]
#[derive(Clone, Copy, PartialEq)]
pub enum RetryPrefix {
    Stop,
    Scout,
    Full,
}

#[derive(Clone, Copy, Default, PartialEq)]
pub(super) enum Arm {
    #[default]
    Settler,
    Scout,
    Purchase,
    Retry(RetryPrefix),
}

impl Teacher {
    #[doc(hidden)]
    pub fn continuation_fixture(mut self, env: &Env, status: &Status) -> Result<Self> {
        self.arm_fixture(env, status, Arm::Settler)?;
        Ok(self)
    }

    #[doc(hidden)]
    pub fn purchase_fixture(mut self, env: &Env, status: &Status, allow_buy: bool) -> Result<Self> {
        self.arm_fixture(
            env,
            status,
            if allow_buy { Arm::Purchase } else { Arm::Scout },
        )?;
        Ok(self)
    }

    #[doc(hidden)]
    pub fn retry_fixture(
        mut self,
        env: &Env,
        status: &Status,
        prefix: RetryPrefix,
    ) -> Result<Self> {
        self.arm_fixture(env, status, Arm::Retry(prefix))?;
        Ok(self)
    }

    fn arm_fixture(&mut self, env: &Env, status: &Status, arm: Arm) -> Result<()> {
        let start = Offer::read(env, status).ok_or("no continuation decision")?;
        let digest = start.view.digest();
        let registered = match arm {
            Arm::Settler => matches!(
                (
                    self.seat,
                    start.view.game().turn,
                    digest.as_str(),
                    self.settings.extra
                ),
                (1, 51, OPEN, _) | (1, 56, BLOCKED, _) | (0, 51, TWO_BIRTHS, 1)
            ),
            Arm::Retry(_) if self.settings.extra != 1 => false,
            Arm::Scout | Arm::Purchase | Arm::Retry(_) => matches!(
                (self.seat, start.view.game().turn, digest.as_str()),
                (0, 57, BLOCKED_PLOT | OPEN_PLOT) | (0, 58, BLOCKED_BUILDER)
            ),
        };
        if !registered
            || self.continuation.is_some()
            || self.seat != start.view.seat()
            || !self.fog
            || self.coverage.turns != 0
            || self.settings.extra > 1
            || self.settings != Settings::observed(self.settings.extra)
        {
            return Err("unregistered continuation fixture".into());
        }
        self.continuation = Some((digest, arm));
        Ok(())
    }
}

#[derive(Default)]
pub(super) struct Trial {
    arm: Arm,
    builder: Option<Unit>,
    paid: Option<Birth>,
    births: Vec<Value>,
    pub(super) step: Option<Value>,
    used: bool,
    refused_peace: Option<Action>,
    frames: Vec<Value>,
}

#[derive(Clone, Copy)]
pub(super) struct Birth {
    city: u32,
    id: u32,
    origin: Pos,
    builder: Option<u32>,
}

impl Trial {
    pub(super) fn new(arm: Arm) -> Self {
        Self {
            arm,
            ..Self::default()
        }
    }

    // Capture the real birth even when sighting invalidates the first plan.
    // The next plan then has to name the observed actor directly.
    pub(super) fn observe(&mut self, before: &View, action: &Action, feedback: &Feedback) {
        if self.arm != Arm::Settler || feedback.refused || self.used {
            return;
        }
        let seat = before.seat();
        let (old, new) = (before.game(), feedback.after.game());
        let mut births = new
            .units
            .values()
            .filter(|u| u.owner == seat && !old.units.contains_key(&u.id));
        if let Action::ChoosePantheon { belief } = action {
            if seat == 0 && belief == "fertility_rites" {
                self.builder = births
                    .next()
                    .filter(|u| u.kind == "builder" && births.next().is_none())
                    .cloned();
            }
            return;
        }
        let Action::Buy {
            unit,
            formation: 0,
            city,
            currency,
        } = action
        else {
            return;
        };
        self.paid = match (births.next(), births.next()) {
            (Some(u), None)
                if unit.as_str() == "settler"
                    && u.kind == *unit
                    && u.formation == 0
                    && currency == "gold"
                    && old.players[seat].gold > new.players[seat].gold
                    && old.cities.get(city).is_some_and(|c| {
                        c.owner == seat
                            && if seat == 1 {
                                c.pos == u.pos
                            } else {
                                self.builder.as_ref().is_some_and(|b| {
                                    b.pos == c.pos
                                        && old.units.get(&b.id) == Some(b)
                                        && new.units.get(&b.id) == Some(b)
                                        && old.wdist(c.pos, u.pos) == 1
                                })
                            }
                    }) =>
            {
                Some(Birth {
                    city: *city,
                    id: u.id,
                    origin: u.pos,
                    builder: self.builder.as_ref().map(|b| b.id),
                })
            }
            _ => None,
        };
    }

    pub(super) fn record_frame(&mut self, view: &View, frame: &super::Frame) {
        if matches!(self.arm, Arm::Retry(_)) {
            self.frames.push(
                json!({"view": view.digest(), "requests":super::refresh_requests(frame),
                                    "overflow":frame.overflow}),
            );
        }
    }

    pub(super) fn refusal_menu(
        &self,
        plan: u64,
        offset: usize,
        offer: &Offer,
    ) -> Option<Vec<Action>> {
        (matches!(self.arm, Arm::Retry(_)) && (plan, offset) == (1, 3)).then(|| offer.menu.clone())
    }

    pub(super) fn refused(
        &mut self,
        before: &View,
        action: &Action,
        offer: &Offer,
        plan: u64,
        offset: usize,
        previous: Option<Vec<Action>>,
    ) -> Option<Recheck> {
        let peace = Action::ProposeDeal {
            player: 1 - before.seat(),
            give_gold: 0.,
            request_gold: 0.,
            open_borders: false,
            friendship: false,
            peace: true,
            alliance: None,
        };
        if self.used
            || action != &peace
            || before.digest() != offer.view.digest()
            || !offer.view.game().is_at_war(1, 0)
            || (before.seat() == 0 && !offer.view.game().pending_deals.is_empty())
            || !offer.refused.contains(action)
            || offer.menu.contains(action)
            || offer.menu.first() != Some(&Action::EndTurn)
        {
            return None;
        }
        self.used = true;
        match self.arm {
            Arm::Settler => self.paid.map(Recheck::Settler),
            Arm::Retry(prefix) if (plan, offset) == (1, 3) => {
                let mut menu = previous?;
                let index = menu.iter().position(|a| a == action)?;
                menu.remove(index);
                if menu != offer.menu {
                    return None;
                }
                // Only the actual indexed refusal establishes this right.
                // A later prevented request could also follow an absent offer.
                self.refused_peace = Some(action.clone());
                (prefix != RetryPrefix::Stop).then_some(Recheck::Scout {
                    allow_buy: prefix == RetryPrefix::Full,
                })
            }
            Arm::Scout | Arm::Purchase if (plan, offset) == (1, 3) => Some(Recheck::Scout {
                allow_buy: self.arm == Arm::Purchase,
            }),
            _ => None,
        }
    }

    pub(super) fn prevented(
        &mut self,
        action: &Action,
        offer: &Offer,
        plan: u64,
        offset: usize,
    ) -> Option<Recheck> {
        if (plan, offset) != (2, 0)
            || self.refused_peace.take().as_ref() != Some(action)
            || !offer.refused.contains(action)
            || offer.menu.contains(action)
            || !offer.view.game().pending_deals.is_empty()
            || !offer.view.game().is_at_war(1, 0)
        {
            return None;
        }
        Some(Recheck::One)
    }
}

#[derive(Clone, Copy)]
pub(super) enum Recheck {
    Settler(Birth),
    Scout { allow_buy: bool },
    One,
}

impl Recheck {
    pub(super) fn permits(self, offset: usize, action: &Action, offer: &Offer) -> bool {
        let allow_buy = match self {
            Self::Settler(birth) => return birth.permits(offset, action, offer),
            Self::Scout { allow_buy } => allow_buy,
            Self::One => {
                let seat = offer.view.seat();
                let game = offer.view.game();
                // This check knows neither the intended destination nor any
                // fixture ID. The pending prefix is the only offer source.
                return offset == 1
                    && offer.menu.first() == Some(&Action::EndTurn)
                    && !offer.refused.contains(action)
                    && offer.menu.iter().filter(|a| *a == action).count() == 1
                    && match action {
                        Action::Produce { city, .. }
                        | Action::Buy { city, .. }
                        | Action::BuyPlot { city, .. } => {
                            game.cities.get(city).is_some_and(|c| c.owner == seat)
                        }
                        Action::Improve { unit, .. } | Action::Move { unit, .. } => {
                            game.units.get(unit).is_some_and(|u| u.owner == seat)
                        }
                        _ => false,
                    };
            }
        };
        let game = offer.view.game();
        let Some(city) = game.cities.get(&5) else {
            return false;
        };
        if offer.view.seat() != 0
            || city.owner != 0
            || offer.menu.first() != Some(&Action::EndTurn)
            || offer.refused.contains(action)
            || offer.menu.iter().filter(|a| *a == action).count() != 1
        {
            return false;
        }
        let scout = Item::Unit {
            unit: "scout".into(),
        };
        if offset == 1 {
            return city.queue.is_empty()
                && action
                    == &Action::Produce {
                        city: 5,
                        item: scout,
                    };
        }
        if offset != 2 || !allow_buy || city.queue.first() != Some(&scout) {
            return false;
        }
        match (game.turn, action) {
            (57, Action::BuyPlot { city: 5, pos, cost }) => *pos == (18, 4) && *cost == 25.,
            (
                58,
                Action::Buy {
                    city: 5,
                    unit,
                    currency,
                    formation: 0,
                },
            ) => unit == "builder" && currency == "gold",
            _ => false,
        }
    }
}

impl Birth {
    // Resolve each request with the ordinary frame bindings before asking
    // this question. The second offer is read only after Scout has applied.
    pub(super) fn permits(self, offset: usize, action: &Action, offer: &Offer) -> bool {
        let game = offer.view.game();
        let Some(unit) = game.units.get(&self.id) else {
            return false;
        };
        let Some(city) = game.cities.get(&self.city) else {
            return false;
        };
        let seat = offer.view.seat();
        if unit.owner != seat
            || unit.kind != "settler"
            || unit.formation != 0
            || unit.pos != self.origin
            || unit.linked_to.is_some()
            || unit.moves_left <= 0.
            || city.owner != seat
            || self.builder.is_some_and(|id| {
                !game
                    .units
                    .get(&id)
                    .is_some_and(|b| b.kind == "builder" && b.owner == seat && b.pos == city.pos)
            })
            || offer.menu.first() != Some(&Action::EndTurn)
        {
            return false;
        }
        let scout = Item::Unit {
            unit: "scout".into(),
        };
        match (offset, action) {
            (1, Action::Produce { city: id, item }) => {
                *id == self.city && item == &scout && city.queue.first() != Some(&scout)
            }
            (2, &Action::MoveTo { unit: id, to })
                if id == self.id && city.queue.first() == Some(&scout) =>
            {
                let step = Action::Move { unit: id, to };
                game.wdist(self.origin, to) == 1
                    && !offer.menu.contains(action)
                    && offer.menu.contains(&step)
            }
            _ => false,
        }
    }
}

// Read these records only after the executor has decided whether to stop.
// In these openings each projection begins with real IDs and creates at
// most one unit before the frame is interrupted or rechecked.
impl Trial {
    pub(super) fn record_birth(
        &mut self,
        attempt: &Attempt,
        before: &View,
        projected: &Game,
        after: &View,
        verified: std::result::Result<(), &'static str>,
    ) {
        if self.arm != Arm::Settler
            || !matches!(
                attempt.action,
                Action::Buy { .. } | Action::ChoosePantheon { .. }
            )
        {
            return;
        }
        let created = |game: &Game| {
            game.units
                .values()
                .filter(|u| u.owner == before.seat() && !before.game().units.contains_key(&u.id))
                .map(|u| json!({"id":u.id,"kind":u.kind,"pos":u.pos}))
                .collect::<Vec<_>>()
        };
        self.births.push(json!({"plan":attempt.selection.plan, "offset":attempt.selection.offset,
            "projected":created(projected), "observed":created(after.game()), "failure":verified.err()}));
    }

    pub(super) fn audit(self) -> Option<Value> {
        match self.arm {
            Arm::Settler => Some(json!({"births":self.births,"step":self.step})),
            Arm::Retry(_) => Some(Value::Array(self.frames)),
            _ => None,
        }
    }
}

fn roster(game: &Game) -> Value {
    let units: Vec<_> = game
        .units
        .values()
        .map(|u| {
            json!({"id":u.id, "owner":u.owner,
        "kind":u.kind, "pos":u.pos, "moves":u.moves_left})
        })
        .collect();
    json!({"units":units,"cities":game.cities.keys().collect::<Vec<_>>()})
}

/// A failed immediate check short-circuits the normal pending check. Retain
/// the latter as a separate audit comparison even in that case. The inputs
/// here are the exact submitted action, public clone and public feedback.
pub(super) fn projection_check(
    attempt: &Attempt,
    before: &View,
    projected: &Game,
    error: Option<String>,
    after: &View,
    pending: Option<&View>,
) -> Value {
    let ids = Bindings::new(before);
    let snapshot = |view: &View| {
        let visible: Vec<_> = before
            .game()
            .units
            .values()
            .filter(|u| view.sees(u.pos))
            .map(|u| u.id)
            .collect();
        json!({"view":view.digest(),"roster":roster(view.game()),"visible_origins":visible})
    };
    let compare = |view: &View| {
        let mut row = snapshot(view);
        let failure = error
            .is_none()
            .then(|| ids.check(projected, view).err())
            .flatten();
        row["failure"] = json!(failure);
        row["difference"] = json!(failure.map(|why| ids.step_difference(projected, view, why)));
        row
    };
    let immediate = compare(after);
    let pending = pending.map(compare);
    let first = if error.is_some() {
        Some("apply")
    } else if !immediate["failure"].is_null() {
        Some("immediate")
    } else if pending
        .as_ref()
        .is_some_and(|row| !row["failure"].is_null())
    {
        Some("pending")
    } else {
        None
    };
    json!({"selection":attempt.selection,"action":attempt.action,"before":snapshot(before),
        "apply_error":error, "projected":error.is_none().then(|| roster(projected)),
        "immediate":immediate,"pending":pending,"first_failure":first})
}
