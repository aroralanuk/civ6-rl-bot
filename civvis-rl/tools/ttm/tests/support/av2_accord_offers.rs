//! Extra offers for the matched opening fixture. Only the acting seat's
//! redacted decision board enters either the menu or its controls.
use civvis::game::{Action, ActionFamilies, DiplomaticDeal, Game};
use std::sync::Arc;

/// Keep the public order within each family, before the caller's refusal
/// mask and menu cap. The three bits can be enabled independently.
pub(super) fn additions(view: &Game, seat: usize, mask: u8) -> Vec<Action> {
    let mut offers = vec![];
    for (bit, family) in [
        (1, ActionFamilies::DEALS),
        (2, ActionFamilies::DIPLOMACY),
        (4, ActionFamilies::EMPIRE),
    ] {
        if mask & bit == 0 {
            continue;
        }
        for action in view.legal_actions_within(seat, family) {
            let offer = match (bit, action) {
                (1, a @ Action::ChooseDedication { .. }) => a,
                // MakePeace supplies public eligibility only. The view omits
                // war dates, so the simulator can still refuse this proposal.
                (2, Action::MakePeace { player }) if can_propose(view, seat, player) => {
                    Action::ProposeDeal {
                        player,
                        give_gold: 0.0,
                        request_gold: 0.0,
                        open_borders: false,
                        friendship: false,
                        peace: true,
                        alliance: None,
                    }
                }
                (4, a @ Action::ChoosePantheon { belief })
                    if !view.blocked_pantheons.contains(&belief) =>
                {
                    a
                }
                _ => continue,
            };
            if !offers.contains(&offer) {
                offers.push(offer);
            }
        }
    }
    offers
}

fn can_propose(view: &Game, seat: usize, player: usize) -> bool {
    // DIPLOMACY already requires a distinct, met, living non-barbarian.
    // A direct war with a city-state can also enumerate MakePeace.
    let rival = &view.players[player];
    !rival.is_minor
        && !rival.is_free_city
        && !view.pending_deals.iter().any(|d| {
            d.peace
                && d.expires >= view.turn
                && ((d.from == seat && d.to == player) || (d.from == player && d.to == seat))
        })
}

/// Check all assignments against one full public enumeration. At this pin the
/// diplomacy block visits rivals in seat order and omits bilateral peace.
pub(super) fn check(view: &Game, seat: usize) {
    let legal = view.legal_actions(seat);
    let dedications: Vec<_> = legal
        .iter()
        .filter(|a| matches!(a, Action::ChooseDedication { .. }))
        .cloned()
        .collect();
    let pantheons: Vec<_> = legal
        .iter()
        .filter(|a| {
            matches!(
                a,
                Action::ChoosePantheon { belief } if !view.blocked_pantheons.contains(belief)
            )
        })
        .cloned()
        .collect();
    let mut proposals = vec![];
    for rival in view.players.iter() {
        let player = rival.id;
        if player == seat
            || !rival.alive
            || rival.is_minor
            || rival.is_barbarian
            || rival.is_free_city
            || !view.has_met(seat, player)
            || !legal.contains(&Action::MakePeace { player })
        {
            continue;
        }
        let directions = [(seat, player), (player, seat)];
        if view
            .pending_deals
            .iter()
            .any(|d| d.peace && d.expires >= view.turn && directions.contains(&(d.from, d.to)))
        {
            continue;
        }
        proposals.push(Action::ProposeDeal {
            player,
            give_gold: 0.0,
            request_gold: 0.0,
            open_borders: false,
            friendship: false,
            peace: true,
            alliance: None,
        });
    }

    for mask in 0..8 {
        let mut expected = vec![];
        for (bit, group) in [(1, &dedications), (2, &proposals), (4, &pantheons)] {
            if mask & bit != 0 {
                expected.extend_from_slice(group);
            }
        }
        assert_eq!(additions(view, seat, mask), expected, "mask {mask}");
    }

    if !dedications.is_empty() {
        let mut spent = view.clone();
        spent.players[seat].dedication_choices = 0;
        assert!(additions(&spent, seat, 1).is_empty());
    }
    if let Some(Action::ChoosePantheon { belief }) = pantheons.first() {
        let mut blocked = view.clone();
        assert!(Arc::make_mut(&mut blocked.blocked_pantheons).insert(*belief));
        assert_eq!(additions(&blocked, seat, 4), &pantheons[1..]);
    }
    check_pending(view, seat, &proposals);
}

fn check_pending(view: &Game, seat: usize, proposals: &[Action]) {
    let with_deal = |deal| {
        let mut copy = view.clone();
        copy.pending_deals.push(deal);
        additions(&copy, seat, 2)
    };
    for (index, proposal) in proposals.iter().enumerate() {
        let Action::ProposeDeal { player, .. } = *proposal else {
            unreachable!()
        };
        let mut remaining = proposals.to_vec();
        remaining.remove(index);
        for (from, to) in [(seat, player), (player, seat)] {
            let mut deal = DiplomaticDeal {
                id: view.next_deal_id,
                from,
                to,
                give_gold: 0.0,
                request_gold: 0.0,
                open_borders: false,
                friendship: false,
                peace: true,
                alliance: None,
                defensive_pact: false,
                joint_war_target: None,
                promise: None,
                demand: false,
                expires: view.turn.saturating_add(1),
            };
            assert_eq!(with_deal(deal.clone()), remaining);
            // Even a peace clause bundled with gold blocks another proposal
            // through the expiry turn. A gift alone leaves it available.
            deal.expires = view.turn;
            deal.give_gold = 1.0;
            assert_eq!(with_deal(deal.clone()), remaining);
            deal.peace = false;
            assert_eq!(with_deal(deal.clone()), proposals);
            if let Some(expired) = view.turn.checked_sub(1) {
                deal.peace = true;
                deal.expires = expired;
                assert_eq!(with_deal(deal), proposals);
            }
        }
    }
}
