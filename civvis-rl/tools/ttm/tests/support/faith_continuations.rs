//! Same public start and scripted proposal in every cell. Only the table
//! knows which offer is removed or whether to inject the one refusal.
//! These are counterfactuals on a staged fixture, never learner samples.
use super::{
    apply, config, teacher, Feedback, Frame, Offer, Result, Script, Selection, Table, View,
};
use civvis::game::{Action, Game};
use civvis::name::Name;
use civvis::Pos;
use civvis_env::plugin::{DecisionCtx, MenuOutcome, TurnState};
use civvis_ttm::lab::executor::legacy_control;
use civvis_ttm::lab::supplements::Offers;

#[derive(Clone, Copy, PartialEq, Debug)]
enum Faith {
    Offered,
    Omitted,
    Refused,
}

struct Market {
    script: Script,
    turn: TurnState,
    faith: Faith,
    allow_gold: bool,
    city: u32,
    decisions: Vec<(String, Vec<Action>, Vec<Action>)>,
}

fn buy(city: u32, currency: &str) -> Action {
    Action::Buy {
        city,
        unit: Name::new("pikeman"),
        formation: 0,
        currency: currency.into(),
    }
}

fn adoption() -> Action {
    Action::Government {
        government: Name::new("theocracy"),
    }
}

impl Market {
    fn new(initial: &Game, city: u32, faith: Faith, allow_gold: bool) -> Self {
        let mut script = Script::new(initial.clone(), vec![]);
        if faith == Faith::Refused {
            script.update = |g, a| {
                matches!(a, Action::Buy { currency, .. } if currency == "faith") || apply(g, a)
            };
        }
        let mut market = Self {
            script,
            faith,
            allow_gold,
            city,
            turn: TurnState {
                turn: initial.turn,
                ..Default::default()
            },
            decisions: Vec::new(),
        };
        market.refresh();
        market
    }

    fn refresh(&mut self) {
        let Some(pending) = self.script.pending.as_mut() else {
            return;
        };
        let observed = pending.view.game();
        let ctx = DecisionCtx {
            game: observed,
            view: Some(observed),
            turn: &self.turn,
            seat: 0,
            cfg: &config(),
        };
        let mut menu = Vec::new();
        assert_eq!(
            Offers::F.profile().menu.candidates(&ctx, &mut menu),
            MenuOutcome::Ready
        );
        let faith = buy(self.city, "faith");
        let gold = buy(self.city, "gold");
        if self.turn.orders == 1 {
            assert!(menu.contains(&gold) && menu.contains(&faith));
        }
        // Keep the entire first decision identical, including alternatives.
        if self.turn.orders > 0 {
            menu.retain(|a| {
                (self.faith != Faith::Omitted || *a != faith) && (self.allow_gold || *a != gold)
            });
        }
        pending.menu = menu;
        pending.refused = self.turn.refused.clone();
    }
}

impl Table for Market {
    fn offer(&self) -> Option<&Offer> {
        self.script.offer()
    }
    fn step(&mut self, choice: &Selection) -> Result<Feedback> {
        let before = self.offer().unwrap();
        let action = before.menu[choice.index].clone();
        let quote = before.view.game().purchase_quote(0, &action);
        let player = &before.view.game().players[0];
        let (gold, faith) = (player.gold, player.faith);
        let digest = before.view.digest();
        let decision = (digest.clone(), before.menu.clone(), before.refused.clone());
        self.decisions.push(decision);
        let feedback = self.script.step(choice)?;
        self.turn.orders += 1;
        if feedback.refused {
            assert_eq!(action, buy(self.city, "faith"));
            assert_eq!(digest, feedback.after.digest());
            self.turn.refused.push(action.clone());
        } else if let Action::Buy { currency, .. } = &action {
            let paid = quote.filter(|q| *q > 0.).expect("public quote");
            let player = &feedback.after.game().players[0];
            assert_eq!(
                (gold - player.gold, faith - player.faith),
                if currency == "gold" {
                    (paid, 0.)
                } else {
                    (0., paid)
                }
            );
        }
        self.refresh();
        if feedback.refused {
            assert!(!self.offer().unwrap().menu.contains(&action));
        }
        Ok(feedback)
    }
}

// This script sees only the current decision view and a public objective.
// If the adoption already happened but no unit appeared, try gold instead.
fn plan(view: &View, city: u32, hill: Pos) -> Frame {
    let mut projected = view.game().clone();
    let mut actions = Vec::new();
    if projected.players[0].government.as_deref() == Some("oligarchy") {
        actions.push(adoption());
        actions.push(buy(city, "faith"));
    } else {
        assert_eq!(
            projected.players[0].government.as_deref(),
            Some("theocracy")
        );
        actions.push(buy(city, "gold"));
    }
    for action in &actions {
        apply(&mut projected, action);
    }
    let ids: Vec<_> = projected
        .player_unit_ids(0)
        .into_iter()
        .filter(|id| !view.game().units.contains_key(id))
        .collect();
    assert_eq!(ids.len(), 1);
    actions.push(Action::Move {
        unit: ids[0],
        to: hill,
    });
    actions.push(Action::EndTurn);
    Frame::ordinary(actions)
}

pub(super) fn verify(initial: &Game, city: u32, hill: Pos, predicted: u32) {
    // As in L, take the predicted birth from the independent successful
    // order log, even in branches where the purchase will fail. V instead
    // plans with an opaque handle on its own view and binds an actual birth.
    let orders = [
        adoption(),
        buy(city, "faith"),
        Action::Move {
            unit: predicted,
            to: hill,
        },
        Action::EndTurn,
    ];
    let mut invalid = Market::new(initial, city, Faith::Offered, true);
    assert!(legacy_control(&mut invalid, &orders[..3]).is_err());
    assert!(legacy_control(&mut invalid, &[Action::EndTurn, Action::EndTurn]).is_err());
    assert!(invalid.script.taken.is_empty());
    // Compare across the whole matrix. Within-cell prefix equality alone
    // would miss a treatment that changes the initial menu in both arms.
    let start = invalid.offer().unwrap();
    let initial_decision = (
        start.view.digest(),
        start.menu.clone(),
        start.refused.clone(),
    );
    let initial_plan = plan(&start.view, city, hill);
    for faith in [Faith::Offered, Faith::Omitted, Faith::Refused] {
        let (legacy_buy, observed_buy) = match faith {
            Faith::Offered => ("applied", "exact"),
            Faith::Omitted => ("unoffered", "unoffered"),
            Faith::Refused => ("refused", "refused"),
        };
        for allow_gold in [false, true] {
            let mut legacy = Market::new(initial, city, faith, allow_gold);
            let control = legacy_control(&mut legacy, &orders).unwrap();
            assert_eq!(control.plans, 1);
            assert_eq!(legacy.decisions[0], initial_decision);
            assert_eq!(control.ledger[1].status, legacy_buy);
            assert_eq!(control.ledger.len(), orders.len());
            for (record, order) in control.ledger.iter().zip(&orders) {
                assert_eq!(&record.action, order);
            }
            let missing = faith != Faith::Offered;
            let movement = control.ledger[2].status;
            assert_eq!(movement, if missing { "unoffered" } else { "applied" });
            for extra in [0, 1] {
                let mut market = Market::new(initial, city, faith, allow_gold);
                let report = teacher(extra)
                    .observed_turn(&mut market, |_, v| plan(v, city, hill))
                    .unwrap();
                // Compare the entire original proposal modulo the projected ID.
                assert_eq!(report.original_requests, 4);
                assert_eq!(market.decisions[0], initial_decision);
                assert_eq!(report.ledger[1].status, observed_buy);
                for (i, request) in report.ledger[..4].iter().enumerate() {
                    // This includes the projected actor, before birth binding.
                    assert_eq!(request.action, initial_plan.requests[i].action);
                    if i == 2 {
                        assert!(matches!(request.action, Action::Move{unit, to}
                            if unit != predicted && to == hill));
                        if missing {
                            assert_eq!(request.status, "cancelled");
                        }
                    } else {
                        assert_eq!(request.action, orders[i]);
                    }
                }
                let mut expected = vec![adoption()];
                if faith != Faith::Omitted {
                    expected.push(buy(city, "faith"));
                }
                let retry = faith != Faith::Offered && extra == 1;
                let recovered = retry && allow_gold;
                if recovered {
                    expected.push(buy(city, "gold"));
                }
                let deployed = faith == Faith::Offered || recovered;
                let game = &market.script.game;
                let born: Vec<_> = game
                    .player_unit_ids(0)
                    .into_iter()
                    .filter(|id| !initial.units.contains_key(id))
                    .collect();
                assert_eq!(
                    born.len(),
                    usize::from(deployed),
                    "{faith:?} gold={allow_gold} extra={extra} {report:?}"
                );
                if let [unit] = born.as_slice() {
                    let piece = &game.units[unit];
                    assert_eq!((piece.kind.as_str(), piece.pos), ("pikeman", hill));
                    expected.push(Action::Move {
                        unit: *unit,
                        to: hill,
                    });
                }
                expected.push(Action::EndTurn);
                assert_eq!(market.script.taken, expected);
                // Include the decision at which a gold order replaces L's
                // EndTurn. Any earlier offer, refusal or view drift would
                // confound the interpretation of a successful recovery.
                assert!(market.decisions.starts_with(&legacy.decisions));
                if recovered {
                    let split = legacy.decisions.len() - 1;
                    assert_eq!(legacy.script.taken[..split], expected[..split]);
                    assert_eq!(legacy.script.taken[split], Action::EndTurn);
                    assert_eq!(expected[split], buy(city, "gold"));
                } else {
                    assert_eq!(legacy.script.taken, expected);
                    assert_eq!(
                        civvis_env::hash::gameplay_hash(&legacy.script.game),
                        civvis_env::hash::gameplay_hash(game)
                    );
                }
                assert_eq!(report.bindings, u64::from(deployed));
                assert_eq!(report.recovered, u64::from(recovered));
                assert_eq!(report.plans, 1 + u64::from(retry));
                assert_eq!(
                    market.turn.refused.len(),
                    usize::from(faith == Faith::Refused)
                );
                eprintln!("av2_faith_continuation {faith:?} gold={allow_gold} extra={extra} decisions={} recovered={} deployed={deployed}",market.turn.orders,report.recovered);
            }
            eprintln!("av2_faith_legacy {faith:?} gold={allow_gold} decisions={} movement={movement} deployed={}", legacy.turn.orders, !missing);
        }
    }
}
