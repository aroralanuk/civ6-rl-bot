//! One-turn engineering comparison. No setting, CLI or registered treatment
//! enables this. Only the two already published public openings qualify.
use super::{Action, Env, Feedback, Offer, Pos, Result, Settings, Status, Teacher, View};
use civvis::game::Item;

const OPEN: &str = "1715bc312ee9d5da99c9fe28bd9258f656df6189f51d8d8d11914dfda7e8a792";
const BLOCKED: &str = "2462f9e91a66efe32fe61f55ec2d742a7d8a25a414fedbcc830dc359bc454180";

impl Teacher {
    #[doc(hidden)]
    pub fn continuation_fixture(mut self, env: &Env, status: &Status) -> Result<Self> {
        let start = Offer::read(env, status).ok_or("no continuation decision")?;
        let digest = start.view.digest();
        if self.seat != 1
            || start.view.seat() != 1
            || !self.fog
            || self.coverage.turns != 0
            || self.settings.extra > 1
            || self.settings != Settings::observed(self.settings.extra)
            || !matches!(
                (start.view.game().turn, digest.as_str()),
                (51, OPEN) | (56, BLOCKED)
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
    paid: Option<Birth>,
    used: bool,
}

#[derive(Clone, Copy)]
pub(super) struct Birth {
    city: u32,
    id: u32,
    origin: Pos,
}

impl Trial {
    // Capture the real birth even when sighting invalidates the first plan.
    // The next plan then has to name the observed actor directly.
    pub(super) fn observe(&mut self, before: &View, action: &Action, feedback: &Feedback) {
        let Action::Buy {
            unit,
            formation: 0,
            city,
            currency,
        } = action
        else {
            return;
        };
        if feedback.refused || self.used {
            return;
        }
        let seat = before.seat();
        let (old, new) = (before.game(), feedback.after.game());
        let mut births = new
            .units
            .values()
            .filter(|u| u.owner == seat && !old.units.contains_key(&u.id));
        self.paid = match (births.next(), births.next()) {
            (Some(u), None)
                if unit.as_str() == "settler"
                    && u.kind == *unit
                    && u.formation == 0
                    && currency == "gold"
                    && old.players[seat].gold > new.players[seat].gold
                    && old
                        .cities
                        .get(city)
                        .is_some_and(|c| c.owner == seat && c.pos == u.pos) =>
            {
                Some(Birth {
                    city: *city,
                    id: u.id,
                    origin: u.pos,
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
            player: 0,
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
        if unit.owner != 1
            || unit.kind != "settler"
            || unit.formation != 0
            || unit.pos != self.origin
            || unit.linked_to.is_some()
            || unit.moves_left <= 0.
            || city.owner != 1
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
