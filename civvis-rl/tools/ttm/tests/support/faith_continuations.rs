//! Same public start and scripted V proposal in every cell. Only the table
//! knows which offer is removed or whether to inject the one refusal.
//! These are counterfactuals on a staged fixture, never learner samples.
use super::{
    apply, config, teacher, Feedback, Frame, Offer, Result, Script, Selection, Table, View,
};
use civvis::game::{Action, Game};
use civvis::name::Name;
use civvis::Pos;
use civvis_env::plugin::{DecisionCtx, MenuOutcome, TurnState};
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

pub(super) fn verify(initial: &Game, city: u32, hill: Pos) {
    for faith in [Faith::Offered, Faith::Omitted, Faith::Refused] {
        for allow_gold in [false, true] {
            for extra in [0, 1] {
                let mut script = Script::new(initial.clone(), vec![]);
                if faith == Faith::Refused {
                    script.update = |g, a| {
                        matches!(a, Action::Buy { currency, .. } if currency == "faith")
                            || apply(g, a)
                    };
                }
                let mut market = Market {
                    script,
                    faith,
                    allow_gold,
                    city,
                    turn: TurnState {
                        turn: initial.turn,
                        ..Default::default()
                    },
                };
                market.refresh();
                let report = teacher(extra)
                    .observed_turn(&mut market, |_, v| plan(v, city, hill))
                    .unwrap();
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
                assert_eq!(report.bindings, u64::from(deployed));
                assert_eq!(report.recovered, u64::from(recovered));
                assert_eq!(report.plans, 1 + u64::from(retry));
                assert_eq!(
                    market.turn.refused.len(),
                    usize::from(faith == Faith::Refused)
                );
                eprintln!("av2_faith_continuation {faith:?} gold={allow_gold} extra={extra} decisions={} recovered={} deployed={deployed}",market.turn.orders,report.recovered);
            }
        }
    }
}
