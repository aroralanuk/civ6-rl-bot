//! One-turn engineering comparison. No setting, CLI or registered treatment
//! enables this. Only three published public decisions qualify.
use super::{Action, Env, Feedback, Offer, Pos, Result, Settings, Status, Teacher, View};
use super::{Attempt, Bindings, Game};
use civvis::game::{Item, Unit};
use serde_json::{json, Value};

const TWO_BIRTHS: &str = "65507f7c5412be091c131fae7a37d9b3cb974f9274729a2f04da5d0e3368cfa1";

const OPEN: &str = "1715bc312ee9d5da99c9fe28bd9258f656df6189f51d8d8d11914dfda7e8a792";
const BLOCKED: &str = "2462f9e91a66efe32fe61f55ec2d742a7d8a25a414fedbcc830dc359bc454180";

impl Teacher {
    #[doc(hidden)]
    pub fn continuation_fixture(mut self, env: &Env, status: &Status) -> Result<Self> {
        let start = Offer::read(env, status).ok_or("no continuation decision")?;
        let digest = start.view.digest();
        if self.seat != start.view.seat()
            || !self.fog
            || self.coverage.turns != 0
            || self.settings.extra > 1
            || self.settings != Settings::observed(self.settings.extra)
            || !matches!(
                (
                    self.seat,
                    start.view.game().turn,
                    digest.as_str(),
                    self.settings.extra
                ),
                (1, 51, OPEN, _) | (1, 56, BLOCKED, _) | (0, 51, TWO_BIRTHS, 1)
            )
        {
            return Err("unregistered continuation fixture".into());
        }
        self.continuation = Some(digest);
        Ok(self)
    }
}

#[derive(Default)]
pub(super) struct Trial {
    builder: Option<Unit>,
    paid: Option<Birth>,
    births: Vec<Value>,
    pub(super) step: Option<Value>,
    used: bool,
}

#[derive(Clone, Copy)]
pub(super) struct Birth {
    city: u32,
    id: u32,
    origin: Pos,
    builder: Option<u32>,
}

impl Trial {
    // Capture the real birth even when sighting invalidates the first plan.
    // The next plan then has to name the observed actor directly.
    pub(super) fn observe(&mut self, before: &View, action: &Action, feedback: &Feedback) {
        if feedback.refused || self.used {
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

    pub(super) fn refused(
        &mut self,
        before: &View,
        action: &Action,
        offer: &Offer,
    ) -> Option<Birth> {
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
        self.paid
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
        if !matches!(
            attempt.action,
            Action::Buy { .. } | Action::ChoosePantheon { .. }
        ) {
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

    pub(super) fn audit(self) -> Value {
        json!({"births":self.births,"step":self.step})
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
