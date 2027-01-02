//! Task 29 U controls. Deserialize one entry of the pinned contrast plan into a
//! [`ReplayFilter`]. For each teacher batch start a fresh [`TurnState`] with the
//! original seat and turn. Call [`ReplayFilter::select`] in proposal order on
//! the current replay board. Never pass the speculative end-of-turn board.
//!
//! [`ReplayFilter::apply_batch`] attempts each returned [`Selection::action`] once,
//! records its result, and updates the ledger. Append a city to `produced` only
//! on a successful actual Produce (including a substitute), and a refused
//! action to `refused` only on error. For a Step, consume `next` with
//! [`Continuation::after`] immediately after that attempt and repeat for each
//! further Step. Stop closes just that expansion. Skip consumes one request.
//! Retain the proposal tail on misses, within the original seat-turn only.
//! The caller owns actor checks, native fallback and end-of-batch judging.

use civvis::action_space::kind_name;
use civvis::game::{Action, ActionFamilies, Game, Item};
use civvis::hex::{axial_to_offset, canon};
use civvis::Pos;
use civvis_env::plugin::TurnState;
use serde::de::value::{MapAccessDeserializer, StringDeserializer};
use serde::de::{Error, MapAccess, Visitor};
use serde::{Deserialize, Deserializer, Serialize};

// Exact sorted skip lists from contrast_plan. The last four are the
// independent purchase and government splits. Partial or mixed deletions
// would silently create new contrasts, even if all tags were valid.
#[rustfmt::skip]
const DELETIONS: &[&[&str]] = &[
    &["government", "slot_policy", "unslot_policy"],
    &["buy", "buy_building", "buy_district"],
    &["produce"],
    &["appoint_governor", "assign_governor", "promote_governor", "reassign_governor"],
    &["trade_route"],
    &["buy_plot"],
    &["combine_units", "link_units", "unlink_units"],
    &["accept_deal", "declare_war_with_casus_belli", "demand_gold", "denounce",
      "levy_military", "make_peace", "propose_deal", "propose_defensive_pact",
      "propose_joint_war", "reject_deal", "request_promise", "send_delegation",
      "send_embassy", "send_envoy", "trade"],
    &["aim_mass_driver", "air_patrol", "air_pillage", "air_rebase", "air_strike",
      "assign_spy", "build_railroad", "choose_dedication", "choose_pantheon",
      "choose_secret_society", "coastal_raid", "condemn_heretic", "congress_vote",
      "contribute_district", "contribute_project", "convert_barbarians", "disband_unit",
      "district_strike", "encampment_strike", "evangelize_belief", "found_corporation",
      "found_religion", "heal_religious", "launch_inquisition", "mass_driver_strike",
      "move_product", "patronize_great_person", "perform_concert", "priority_target",
      "promote_spy", "recruit_great_person", "remove_heresy", "repair_improvement",
      "spread", "spy_mission", "swap", "theological_attack", "upgrade", "wmd_strike"],
    &["buy", "buy_building"],
    &["buy_district"],
    &["government"],
    &["slot_policy", "unslot_policy"],
];

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
enum Membership {
    Unrestricted,
    Item,
    Exact,
    FirstOfferedSameItem,
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
enum MoveTo {
    Native,
    OfferedSteps,
}

// JSON unit enums can also be written as {"name":null}. The plan emits
// string values only, so require that representation for each switch.
fn keyword<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<T, D::Error> {
    T::deserialize(StringDeserializer::<D::Error>::new(String::deserialize(d)?))
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Variant {
    profile: String,
    retain_tail: bool,
    skip: Vec<String>,
    #[serde(deserialize_with = "keyword")]
    move_to: MoveTo,
    #[serde(deserialize_with = "keyword")]
    membership: Membership,
    queue: bool,
}

/// A validated U control. All fields are private so selection cannot bypass
/// validation. The enclosing registry binds this value to its name and pin.
#[derive(Clone, Debug, Serialize)]
pub struct ReplayFilter(Variant);

impl<'de> Deserialize<'de> for ReplayFilter {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        // Require an object, including for serde_json::from_value. A derived
        // struct by itself also accepts a positional array.
        struct Object;
        impl<'de> Visitor<'de> for Object {
            type Value = ReplayFilter;

            fn expecting(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                f.write_str("one U contrast object")
            }

            fn visit_map<A: MapAccess<'de>>(self, map: A) -> Result<Self::Value, A::Error> {
                let filter = ReplayFilter(Variant::deserialize(MapAccessDeserializer::new(map))?);
                filter.validate().map_err(A::Error::custom)?;
                Ok(filter)
            }
        }
        deserializer.deserialize_map(Object)
    }
}

/// One decision for the coordinator. A Step is a selected Move, never credit
/// for arrival. Stop reports the result of an expansion with prior attempts.
#[derive(Debug, PartialEq)]
#[must_use]
pub enum Selection {
    Apply(Action),
    Skip(&'static str),
    Substitute(Action),
    Step { action: Action, next: Continuation },
    Stop(&'static str),
}

impl Selection {
    pub fn action(&self) -> Option<&Action> {
        match self {
            Self::Apply(a) | Self::Substitute(a) | Self::Step { action: a, .. } => Some(a),
            Self::Skip(_) | Self::Stop(_) => None,
        }
    }

    pub fn reason(&self) -> &'static str {
        match self {
            Self::Apply(_) => "exact",
            Self::Substitute(_) => "first_offered_same_item",
            Self::Step { .. } => "offered_step",
            Self::Skip(reason) | Self::Stop(reason) => reason,
        }
    }
}

fn active(game: &Game, turn: &TurnState) -> bool {
    game.current == turn.seat && game.turn == turn.turn && !game.is_finished()
}

impl ReplayFilter {
    pub(super) fn is_unrestricted(&self) -> bool {
        self.0.skip.is_empty()
            && self.0.move_to == MoveTo::Native
            && self.0.membership == Membership::Unrestricted
            && !self.0.queue
    }

    pub fn validate(&self) -> Result<(), &'static str> {
        let v = &self.0;
        if v.profile != "U" || !v.retain_tail {
            return Err("U must retain the proposal tail");
        }
        if !v.skip.is_empty()
            && !DELETIONS
                .iter()
                .any(|tags| v.skip.iter().map(String::as_str).eq(tags.iter().copied()))
        {
            return Err("unregistered U deletion");
        }
        match (v.skip.is_empty(), v.move_to, v.membership, v.queue) {
            (_, MoveTo::Native, Membership::Unrestricted, false)
            | (true, MoveTo::OfferedSteps, Membership::Unrestricted, false)
            | (true, MoveTo::Native, Membership::Item, false)
            | (true, MoveTo::Native, Membership::Exact, _)
            | (
                true,
                MoveTo::Native,
                Membership::Unrestricted | Membership::FirstOfferedSameItem,
                true,
            ) => Ok(()),
            _ => Err("unregistered combination of U controls"),
        }
    }

    fn deleted(&self, request: &Action) -> bool {
        let tag = kind_name(request);
        self.0
            .skip
            .binary_search_by(|name| name.as_str().cmp(tag))
            .is_ok()
    }

    /// Select once from the current replay state. Unrestricted U requests
    /// receive no preflight, correction, queue gate, refusal mask, K limit or
    /// order cap. Each contrast changes only its designated requests.
    pub fn select(&self, game: &Game, turn: &TurnState, request: &Action) -> Selection {
        if !active(game, turn) {
            return Selection::Skip("advanced");
        }
        if self.deleted(request) {
            return Selection::Skip("family");
        }
        match request {
            Action::Produce { city, item }
                if self.0.queue || self.0.membership != Membership::Unrestricted =>
            {
                let source = game.cities.get(city).map(|c| (c.owner, c.queue.first()));
                self.production(turn, *city, item, source, || {
                    game.player_decision_view(turn.seat)
                        .producible_items(turn.seat, *city)
                })
            }
            Action::MoveTo { unit, to } if self.0.move_to == MoveTo::OfferedSteps => {
                Continuation::new(turn, *unit, *to).next(game, turn)
            }
            _ => Selection::Apply(request.clone()),
        }
    }

    fn production(
        &self,
        turn: &TurnState,
        city: u32,
        item: &Item,
        source: Option<(usize, Option<&Item>)>,
        offers: impl FnOnce() -> Vec<Item>,
    ) -> Selection {
        let Some((owner, front)) = source else {
            return Selection::Skip("missing_city");
        };
        if owner != turn.seat {
            return Selection::Skip("wrong_owner");
        }
        if self.0.queue {
            if front == Some(item) {
                return Selection::Skip("same_front");
            }
            if turn.produced.contains(&city) {
                return Selection::Skip("repeat_city");
            }
        }
        let exact = || {
            Selection::Apply(Action::Produce {
                city,
                item: item.clone(),
            })
        };
        if self.0.membership == Membership::Unrestricted {
            return exact();
        }
        let offers = offers();
        if offers.contains(item) {
            return exact();
        }
        // Match production_audit's typed identity. Only these three variants
        // have a site. Everything else required full equality above.
        let alternative = offers.into_iter().find(|other| match (item, other) {
            (Item::District { district: a, .. }, Item::District { district: b, .. })
            | (Item::Wonder { wonder: a, .. }, Item::Wonder { wonder: b, .. })
            | (Item::Repair { repair: a, .. }, Item::Repair { repair: b, .. }) => a == b,
            _ => false,
        });
        let Some(item) = alternative else {
            return Selection::Skip("item_absent");
        };
        match self.0.membership {
            Membership::Item => exact(),
            // The archive only retargets districts and wonders. A queued
            // first alternative cannot be replaced by a later offer.
            Membership::FirstOfferedSameItem if !matches!(item, Item::Repair { .. }) => {
                if front == Some(&item) {
                    Selection::Skip("substitute_same_front")
                } else {
                    Selection::Substitute(Action::Produce { city, item })
                }
            }
            _ => Selection::Skip("site_absent"),
        }
    }
}

/// One-use continuation. Each offered destination and each realized step
/// must strictly decrease the nonnegative wrapped distance. Initial distance
/// d therefore bounds attempts by d, including a final refusal. No R/V cap
/// or limits on unrelated U orders apply.
#[derive(Debug, PartialEq)]
pub struct Continuation {
    seat: usize,
    turn: u32,
    unit: u32,
    target: Pos,
    previous: Option<(i32, Pos)>,
}

impl Continuation {
    fn new(turn: &TurnState, unit: u32, target: Pos) -> Self {
        Self {
            seat: turn.seat,
            turn: turn.turn,
            unit,
            target,
            previous: None,
        }
    }

    /// Pass the result of applying the preceding Step and the immediate
    /// post-attempt state. A refusal closes this request without retrying.
    pub fn after(self, game: &Game, turn: &TurnState, result: &Result<(), String>) -> Selection {
        if result.is_err() {
            return Selection::Stop("refused");
        }
        self.next(game, turn)
    }

    fn next(self, game: &Game, turn: &TurnState) -> Selection {
        if (game.current, game.turn) != (turn.seat, turn.turn) {
            return Selection::Stop("advanced");
        }
        // A winning capture can be the final step. Let choose verify the
        // arrival, but never enumerate or submit a step on a finished board.
        if game.is_finished()
            && !(self.previous.is_some()
                && game
                    .units
                    .get(&self.unit)
                    .is_some_and(|u| u.pos == self.target))
        {
            return Selection::Stop("advanced");
        }
        let actor = game
            .units
            .get(&self.unit)
            .map(|u| (u.owner, u.pos, u.moves_left));
        let target = self.target;
        self.choose(
            turn,
            actor,
            game.map.width,
            |p| game.wdist(p, target),
            || {
                game.player_decision_view(turn.seat)
                    .legal_actions_within(turn.seat, ActionFamilies::UNITS)
            },
        )
    }

    fn choose(
        mut self,
        turn: &TurnState,
        actor: Option<(usize, Pos, f64)>,
        width: i32,
        distance: impl Fn(Pos) -> i32,
        offers: impl FnOnce() -> Vec<Action>,
    ) -> Selection {
        let stop = |reason| {
            if self.previous.is_some() {
                Selection::Stop(reason)
            } else {
                Selection::Skip(reason)
            }
        };
        if (self.seat, self.turn) != (turn.seat, turn.turn) {
            return stop("advanced");
        }
        let Some((owner, from, moves)) = actor else {
            return stop("missing_unit");
        };
        if owner != self.seat {
            return stop("wrong_owner");
        }
        let remaining = distance(from);
        if let Some((before, expected)) = self.previous {
            if remaining >= before {
                return stop("no_progress");
            }
            if from != expected {
                return stop("unexpected_step");
            }
        }
        if from == self.target {
            return stop(if self.previous.is_some() {
                "arrived"
            } else {
                "already_there"
            });
        }
        if moves <= 0.0 {
            return stop("out_of_moves");
        }
        let menu = offers();
        if menu.iter().any(|a| {
            matches!(
                a,
                Action::KeepCity { .. } | Action::RazeCity { .. } | Action::LiberateCity { .. }
            )
        }) {
            return stop("mandatory");
        }
        // L minimizes (wrapped distance, offered index). Native enumeration
        // is unsorted. For a single actor's Moves the C7 index order reduces
        // to canonical (col, row), stable on the original index.
        let best = menu
            .iter()
            .enumerate()
            .filter_map(|(index, action)| match *action {
                Action::Move { unit, to }
                    if unit == self.unit && !turn.refused.contains(action) =>
                {
                    let (q, r) = canon(to, width);
                    Some((distance(to), axial_to_offset(q, r), index, to))
                }
                _ => None,
            })
            .min();
        let Some((_, _, index, to)) = best.filter(|(d, ..)| *d < remaining) else {
            return stop("no_closer_move");
        };
        self.previous = Some((remaining, to));
        Selection::Step {
            action: menu[index].clone(),
            next: self,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};

    fn variant(changes: Value) -> Value {
        let mut base = json!({
            "profile": "U", "retain_tail": true, "skip": [], "move_to": "native",
            "membership": "unrestricted", "queue": false
        });
        for (key, value) in changes.as_object().unwrap() {
            base[key] = value.clone();
        }
        base
    }

    fn filter(changes: Value) -> ReplayFilter {
        serde_json::from_value(variant(changes)).unwrap()
    }

    #[test]
    fn only_complete_registered_u_controls() {
        for bad in [
            json!({"profile":"M"}),
            json!({"retain_tail":false}),
            json!({"queue":0}),
            json!({"move_to":"direct"}),
            json!({"move_to":{"native":null}}),
            json!({"membership":{"unrestricted":null}}),
            json!({"membership":"site"}),
            json!({"k":null}),
            json!({"skip":["buy"]}),
            json!({"skip":["buy_building","buy"]}),
            json!({"skip":["produce","produce"]}),
            json!({"skip":["move_to"]}),
            json!({"skip":["missing"]}),
            json!({"skip":["produce"],"queue":true}),
            json!({"membership":"first_offered_same_item"}),
            json!({"membership":"item","queue":true}),
            json!({"move_to":"offered_steps","queue":true}),
        ] {
            assert!(
                serde_json::from_value::<ReplayFilter>(variant(bad.clone())).is_err(),
                "{bad}"
            );
        }
        let mut missing = variant(json!({}));
        missing.as_object_mut().unwrap().remove("queue");
        assert!(serde_json::from_value::<ReplayFilter>(missing).is_err());
        assert!(serde_json::from_str::<ReplayFilter>(
            r#"{"profile":"U","retain_tail":true,"skip":[],"move_to":"native","membership":"exact","queue":true,"queue":false}"#
        ).is_err());
        assert!(serde_json::from_value::<ReplayFilter>(json!([
            "U",
            true,
            [],
            "native",
            "unrestricted",
            false
        ]))
        .is_err());
        filter(json!({}));
        filter(json!({"move_to":"offered_steps"}));
        filter(json!({"membership":"exact","queue":true}));
    }

    #[test]
    fn deletions_keep_fixed_actions_and_distinguish_districts() {
        let fixed = [
            Action::EndTurn,
            Action::KeepCity { city: 2 },
            Action::LiberateCity { city: 2 },
            Action::RazeCity { city: 2 },
            Action::DeclareWar { player: 1 },
            Action::Attack {
                unit: 4,
                target: (0, 0),
            },
            Action::Move {
                unit: 4,
                to: (0, 0),
            },
            Action::MoveTo {
                unit: 4,
                to: (0, 0),
            },
        ];
        for tags in DELETIONS {
            let f = filter(json!({"skip":tags}));
            assert!(fixed.iter().all(|a| !f.deleted(a)));
        }
        let purchases = [
            Action::Buy {
                city: 3,
                unit: "warrior".into(),
                formation: 2,
                currency: "faith".into(),
            },
            Action::BuyBuilding {
                city: 3,
                building: "granary".into(),
                currency: "gold".into(),
            },
            Action::BuyDistrict {
                city: 3,
                district: "campus".into(),
                pos: (1, 1),
                currency: "gold".into(),
            },
            Action::BuyPlot {
                city: 3,
                pos: (1, 1),
                cost: 55.0,
            },
        ];
        for (skip, expected) in [
            (json!(["buy", "buy_building"]), [true, true, false, false]),
            (json!(["buy_district"]), [false, false, true, false]),
            (
                json!(["buy", "buy_building", "buy_district"]),
                [true, true, true, false],
            ),
        ] {
            let f = filter(json!({"skip":skip}));
            assert_eq!(purchases.each_ref().map(|a| f.deleted(a)), expected);
        }
    }

    fn district(x: i32) -> Item {
        Item::District {
            district: "campus".into(),
            pos: (x, 2),
        }
    }

    fn produce(item: Item) -> Action {
        Action::Produce { city: 7, item }
    }

    #[test]
    fn membership_ignores_only_site_and_keeps_the_requested_action() {
        let item = filter(json!({"membership":"item"}));
        let exact = filter(json!({"membership":"exact"}));
        let turn = TurnState::default();
        let source = Some((0, None));
        let repair = |x| Item::Repair {
            repair: "district".into(),
            pos: (x, 2),
        };
        let wonder = |x| Item::Wonder {
            wonder: "pyramids".into(),
            pos: (x, 2),
        };
        for (a, b) in [
            (district(1), district(2)),
            (wonder(1), wonder(2)),
            (repair(1), repair(2)),
        ] {
            assert_eq!(
                item.production(&turn, 7, &a, source, || vec![b.clone()]),
                Selection::Apply(produce(a.clone()))
            );
            assert_eq!(
                exact.production(&turn, 7, &a, source, || vec![b]),
                Selection::Skip("site_absent")
            );
        }
        let formation = |formation| Item::Formation {
            unit: "warrior".into(),
            formation,
        };
        for (a, b) in [
            (formation(1), formation(2)),
            (
                formation(1),
                Item::Unit {
                    unit: "warrior".into(),
                },
            ),
            (
                district(1),
                Item::Wonder {
                    wonder: "campus".into(),
                    pos: (1, 2),
                },
            ),
            (
                district(1),
                Item::District {
                    district: "harbor".into(),
                    pos: (1, 2),
                },
            ),
            (
                Item::Project {
                    project: "x".into(),
                },
                Item::Product {
                    product: "x".into(),
                },
            ),
        ] {
            assert_eq!(
                item.production(&turn, 7, &a, source, || vec![b]),
                Selection::Skip("item_absent")
            );
        }
    }

    #[test]
    fn current_owner_and_queue_precede_view_enumeration() {
        let queue = filter(json!({"queue":true}));
        let mut turn = TurnState {
            seat: 1,
            produced: vec![9],
            ..Default::default()
        };
        let a = district(1);
        let unused = || -> Vec<Item> { panic!("queue-only must not enumerate offers") };
        assert_eq!(
            queue.production(&turn, 7, &a, None, unused),
            Selection::Skip("missing_city")
        );
        assert_eq!(
            queue.production(&turn, 7, &a, Some((0, None)), unused),
            Selection::Skip("wrong_owner")
        );
        assert_eq!(
            queue.production(&turn, 7, &a, Some((1, Some(&a))), unused),
            Selection::Skip("same_front")
        );
        let b = district(2);
        let source = Some((1, Some(&b)));
        assert_eq!(
            queue.production(&turn, 7, &a, source, unused),
            Selection::Apply(produce(a.clone()))
        );
        turn.produced.push(7);
        assert_eq!(
            queue.production(&turn, 7, &a, source, unused),
            Selection::Skip("repeat_city")
        );
        let site = filter(json!({"membership":"exact"}));
        assert_eq!(
            site.production(&turn, 7, &b, source, || vec![b.clone()]),
            Selection::Apply(produce(b.clone()))
        );
    }

    #[test]
    fn exact_beats_substitution_and_the_first_alternative_is_final() {
        let f = filter(json!({"membership":"first_offered_same_item","queue":true}));
        let turn = TurnState::default();
        let a = district(1);
        let b = district(3);
        let offers = || {
            vec![
                Item::Building {
                    building: "campus".into(),
                },
                b.clone(),
                district(2),
            ]
        };
        let choose = |front, list| f.production(&turn, 7, &a, Some((0, front)), || list);
        assert_eq!(
            choose(None, offers()),
            Selection::Substitute(produce(b.clone()))
        );
        assert_eq!(
            choose(Some(&b), offers()),
            Selection::Skip("substitute_same_front")
        );
        assert_eq!(
            choose(Some(&b), vec![b.clone(), a.clone()]),
            Selection::Apply(produce(a.clone()))
        );
        let repair = |x| Item::Repair {
            repair: "district".into(),
            pos: (x, 2),
        };
        assert_eq!(
            f.production(&turn, 7, &repair(1), Some((0, None)), || vec![repair(2)]),
            Selection::Skip("site_absent")
        );
    }

    fn step(to: Pos) -> Action {
        Action::Move { unit: 8, to }
    }

    #[test]
    fn fresh_steps_use_wrapped_distance_and_c7_order_and_end_on_arrival() {
        let turn = TurnState::default();
        let goal = (0, 0);
        let distance = |pos| civvis::hex::wdistance(pos, goal, 10);
        let menu = vec![
            Action::Move { unit: 9, to: goal },
            Action::MoveTo { unit: 8, to: goal },
            step((1, 0)),
            step((0, 1)),
            step((2, 0)),
        ];
        let first = Continuation::new(&turn, 8, goal).choose(
            &turn,
            Some((0, (1, 1), 2.)),
            10,
            distance,
            || menu,
        );
        assert_eq!(first.action(), Some(&step((0, 1))));
        let Selection::Step { next, .. } = first else {
            panic!()
        };
        let second = next.choose(&turn, Some((0, (0, 1), 1.)), 10, distance, || {
            vec![step(goal)]
        });
        assert_eq!(second.action(), Some(&step(goal)));
        let Selection::Step { next, .. } = second else {
            panic!()
        };
        assert_eq!(
            next.choose(&turn, Some((0, goal, 0.)), 10, distance, || panic!()),
            Selection::Stop("arrived")
        );
        let wrapped = Continuation::new(&turn, 8, goal).choose(
            &turn,
            Some((0, (8, 0), 1.)),
            10,
            distance,
            || vec![step((7, 0)), step((9, 0))],
        );
        assert_eq!(wrapped.action(), Some(&step((9, 0))));
    }

    #[test]
    fn movement_stops_on_stale_or_blocked_steps() {
        let turn = TurnState {
            refused: vec![step((1, 0))],
            ..Default::default()
        };
        let distance = |p| civvis::hex::distance(p, (0, 0));
        let actor = Some((0, (1, 1), 3.));
        let start = || Continuation::new(&turn, 8, (0, 0));
        assert_eq!(
            start().choose(&turn, actor, 10, distance, || vec![
                step((1, 0)),
                step((1, 1)),
                step((3, 0))
            ]),
            Selection::Skip("no_closer_move")
        );
        let next = || {
            let Selection::Step { next, .. } = start().choose(&turn, actor, 10, distance, || {
                vec![step((1, 0)), step((0, 1))]
            }) else {
                panic!()
            };
            next
        };
        let unused = || -> Vec<Action> { panic!("must not reuse a stale offer") };
        assert_eq!(
            start().choose(&turn, Some((0, (0, 0), 2.)), 10, distance, unused),
            Selection::Skip("already_there")
        );
        assert_eq!(
            next().choose(&turn, Some((0, (0, 1), 1.)), 10, distance, || vec![
                Action::KeepCity { city: 3 }
            ]),
            Selection::Stop("mandatory")
        );
        assert_eq!(
            next().choose(&turn, Some((0, (1, 0), 1.)), 10, distance, unused),
            Selection::Stop("unexpected_step")
        );
        assert_eq!(
            next().choose(&turn, actor, 10, distance, unused),
            Selection::Stop("no_progress")
        );
        assert_eq!(
            next().choose(&turn, None, 10, distance, unused),
            Selection::Stop("missing_unit")
        );
        assert_eq!(
            next().choose(&turn, Some((1, (0, 1), 1.)), 10, distance, unused),
            Selection::Stop("wrong_owner")
        );
        assert_eq!(
            next().choose(&turn, Some((0, (0, 1), 0.)), 10, distance, unused),
            Selection::Stop("out_of_moves")
        );
        let stale = TurnState {
            turn: 1,
            ..Default::default()
        };
        assert_eq!(
            next().choose(&stale, actor, 10, distance, unused),
            Selection::Stop("advanced")
        );
    }

    #[test]
    fn u_expansion_is_bounded_by_distance_even_beyond_sixteen_steps() {
        let turn = TurnState::default();
        let mut path = Continuation::new(&turn, 8, (0, 0));
        let distance = |p| civvis::hex::wdistance(p, (0, 0), 64);
        for x in (1..=17).rev() {
            let actor = Some((0, (x, 0), f64::from(x)));
            let offered = step((x - 1, 0));
            let choice = path.choose(&turn, actor, 64, distance, || vec![offered.clone()]);
            assert_eq!(choice.action(), Some(&offered));
            assert_eq!(choice.reason(), "offered_step");
            let Selection::Step { next, .. } = choice else {
                panic!()
            };
            path = next;
        }
        assert_eq!(
            path.choose(&turn, Some((0, (0, 0), 0.)), 64, distance, || panic!()),
            Selection::Stop("arrived")
        );
    }
}
