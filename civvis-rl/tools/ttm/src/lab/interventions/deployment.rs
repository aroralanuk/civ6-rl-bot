//! Scripted comparison at the earned-gold opening. Only the binding arm
//! carries a projected actor across the purchase.
use civvis::game::{Action, Game};
use civvis::Pos;

use crate::lab::{memory::Bindings, observed::View, Result};

pub struct Plan {
    prefix: String,
    buy: Action,
    center: Pos,
    target: Pos,
    predicted: Game,
    projected_unit: u32,
}

impl Plan {
    /// Fix the destination before the purchase. Apply only the buy on a
    /// disposable observation so the binding still sees the unit at birth.
    pub fn project(before: &View, buy: &Action, target: Pos) -> Result<Self> {
        let center = deployment_center(before, buy, target)?;
        if !before.active(before.seat(), before.game().turn)
            || !before.game().unit_ids_at(center).is_empty()
        {
            return Err("deployment requires an active decision with a cleared center".into());
        }
        let mut predicted = before.game().clone();
        predicted.apply(before.seat(), buy)?;
        let projected_unit = paid_warrior(before, &predicted, buy, center, target)?
            .ok_or("purchase produced no Warrior")?;
        Ok(Self {
            prefix: before.digest(),
            buy: buy.clone(),
            center,
            target,
            predicted,
            projected_unit,
        })
    }

    /// This handle is local to the projection. Never submit it to the Env.
    pub fn proposed(&self) -> Action {
        Action::Move {
            unit: self.projected_unit,
            to: self.target,
        }
    }

    /// Call on the immediate feedback from the successful matching Buy.
    pub fn bound(&self, before: &View, after: &View) -> Result<Action> {
        self.check_views(before, after)?;
        let mut ids = Bindings::new(before);
        if !ids.bind(&self.buy, &self.predicted, before, after)? {
            return Err("purchase did not bind a Warrior".into());
        }
        ids.check(&self.predicted, after)?;
        Ok(ids.resolve(&self.proposed(), after)?)
    }

    /// Make one fresh choice using the public roster delta and exposed menu.
    /// Neither the projection nor its bindings supply the actor here.
    pub fn replan(&self, before: &View, current: &View, offers: &[Action]) -> Result<Action> {
        self.check_views(before, current)?;
        let birth = paid_warrior(before, current.game(), &self.buy, self.center, self.target)?;
        let choice = match birth {
            Some(unit) => Action::Move {
                unit,
                to: self.target,
            },
            None if offers.contains(&self.buy) => self.buy.clone(),
            None => Action::EndTurn,
        };
        let mut exact = offers.iter().filter(|a| **a == choice);
        match (exact.next(), exact.next()) {
            (Some(action), None) => Ok(action.clone()),
            _ => Err("deployment choice missing or ambiguous in exposed menu".into()),
        }
    }

    fn check_views(&self, before: &View, current: &View) -> Result<()> {
        if before.seat() != before.game().current
            || before.digest() != self.prefix
            || !current.active(before.seat(), before.game().turn)
            || deployment_center(current, &self.buy, self.target)? != self.center
        {
            return Err("deployment prefix, seat, turn or city changed".into());
        }
        Ok(())
    }
}

fn deployment_center(view: &View, buy: &Action, target: Pos) -> Result<Pos> {
    let city = match buy {
        Action::Buy {
            city,
            unit,
            formation: 0,
            currency,
        } if unit.as_str() == "warrior" && currency == "gold" => *city,
        _ => return Err("expected a single Warrior bought with gold".into()),
    };
    let g = view.game();
    if g.player_city_ids(view.seat()) != [city] {
        return Err("expected the player's only city".into());
    }
    let center = g.cities[&city].pos;
    if !view.sees(target)
        || g.wdist(center, target) != 1
        || !g.unit_ids_at(target).is_empty()
        || g.city_at(target).is_some()
        || g.barb_camps.contains_key(&target)
        || !g.map.get(target).is_some_and(|tile| {
            tile.hills
                && g.rules.is_passable(tile)
                && !g.rules.is_water(tile)
                && !matches!(
                    tile.improvement.as_deref(),
                    Some("goody_hut" | "meteor_goody" | "barbarian_camp")
                )
        })
    {
        return Err("expected a visible, empty, safe adjacent hill".into());
    }
    Ok(center)
}

fn paid_warrior(
    before: &View,
    now: &Game,
    buy: &Action,
    center: Pos,
    target: Pos,
) -> Result<Option<u32>> {
    let seat = before.seat();
    let prior = before.game();
    let mut births = now
        .units
        .values()
        .filter(|u| u.owner == seat && !prior.units.contains_key(&u.id));
    let Some(unit) = births.next() else {
        if !now.unit_ids_at(center).is_empty() || now.players[seat].gold != prior.players[seat].gold
        {
            return Err("center or gold changed without an owned birth".into());
        }
        return Ok(None);
    };
    let quote = prior
        .purchase_quote(seat, buy)
        .ok_or("missing gold quote")?;
    if births.next().is_some()
        || unit.kind != "warrior"
        || unit.formation != 0
        || unit.pos != center
        || now.unit_ids_at(center) != [unit.id]
        || !now.can_move(unit.id, target)
        || quote <= 0.0
        || now.players[seat].gold != prior.players[seat].gold - quote
    {
        return Err("expected one mobile Warrior at the center and the quoted debit".into());
    }
    Ok(Some(unit.id))
}
