//! Interventions on the successful proposal log. A skip never discards the tail.
use civvis::game::{Action, Game, Item};

#[derive(Clone, Copy, PartialEq)]
pub enum Factor {
    Control,
    WithoutPurchases,
    MenuProduction,
    SitesOnly,
    QueueOnly,
    Substitute,
}

impl Factor {
    pub fn parse(arm: &str) -> Option<Self> {
        Some(match arm {
            "control" => Self::Control,
            "without_purchases" => Self::WithoutPurchases,
            "menu_production" => Self::MenuProduction,
            "sites_only" => Self::SitesOnly,
            "queue_only" => Self::QueueOnly,
            "substitute" => Self::Substitute,
            _ => return None,
        })
    }

    pub fn select(
        self,
        game: &Game,
        seat: usize,
        produced: &[u32],
        request: &Action,
    ) -> Option<Action> {
        if self == Self::WithoutPurchases
            && matches!(request, Action::Buy { .. } | Action::BuyBuilding { .. })
        {
            return None;
        }
        let Action::Produce { city, item } = request else {
            return Some(request.clone());
        };
        if matches!(self, Self::Control | Self::WithoutPurchases) {
            return Some(request.clone());
        }
        let source = game.cities.get(city).filter(|c| c.owner == seat)?;
        let front = source.queue.first();
        if self != Self::SitesOnly && (produced.contains(city) || front == Some(item)) {
            return None;
        }
        if self == Self::QueueOnly {
            return Some(request.clone());
        }
        // Despite its name, sites_only checks exact membership for every item.
        let offers = game
            .player_decision_view(seat)
            .producible_items(seat, *city);
        if offers.contains(item) {
            return Some(request.clone());
        }
        if self != Self::Substitute {
            return None;
        }
        let alternative = offers.into_iter().find(|other| match (item, other) {
            (Item::District { district: a, .. }, Item::District { district: b, .. }) => a == b,
            (Item::Wonder { wonder: a, .. }, Item::Wonder { wonder: b, .. }) => a == b,
            _ => false,
        })?;
        // Check only the first same-item offer, even if it is already queued.
        (front != Some(&alternative)).then_some(Action::Produce {
            city: *city,
            item: alternative,
        })
    }
}
