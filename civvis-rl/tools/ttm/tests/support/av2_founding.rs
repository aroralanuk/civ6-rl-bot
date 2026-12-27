//! Replay five matched, offered actions from the seat-1 F opening.
//! All probes use disposable clones and independently initialized teachers.
//! The audit can compare the recorded proposal to a fresh observation after
//! the Settler acts. The production menu and controller remain unchanged.
use civvis::ai::{player, AdvancedAi, Ai, BasicAi};
use civvis::game::{Action, Game};
use civvis_env::hash::{gameplay_hash, log_hash};
use civvis_ttm::lab::{
    executor::{Feedback, Offer, Selection, Settings, Table, Teacher},
    observed::{self, Frame, View},
    Result,
};
use serde_json::json;

fn teacher() -> AdvancedAi {
    let mut ai = AdvancedAi::new();
    ai.set_fog_honest(true);
    ai
}

fn native(g: &Game) -> (Vec<Action>, i64) {
    let mut clone = g.clone();
    let begin = clone.log.len();
    teacher().take_turn(&mut clone, 1);
    let replans = |g: &Game| {
        g.players[1]
            .counters
            .get("player:replans")
            .copied()
            .unwrap_or(0)
    };
    let delta = replans(&clone) - replans(g);
    (
        clone
            .log
            .since(begin)
            .map(|(seat, a)| {
                assert_eq!(*seat, 1);
                a.clone()
            })
            .collect(),
        delta,
    )
}

fn visible(view: &View) -> Vec<Action> {
    let plan = observed::plan(&mut teacher(), view);
    assert!(!plan.overflow && plan.requests.iter().all(|r| r.target.is_none()));
    plan.requests.into_iter().map(|r| r.action).collect()
}

// The stock player view is never provided to V. This is a separate
// diagnostic arm so a sanitized identifier cannot explain a common miss.
fn ordinary(g: &Game) -> Vec<Action> {
    let mut board = g.player_decision_view(1);
    let mapped = board.units.keys().map(|id| (*id, i64::from(*id))).collect();
    let (finishing, first) = player::plan_frame(&mut teacher(), &mut board, 1, &mapped);
    assert!(finishing.execution.is_empty());
    board
        .log
        .since(first)
        .map(|(seat, a)| {
            assert_eq!(*seat, 1);
            a.clone()
        })
        .collect()
}

// A minimal visible-menu test double. Each accepted index is still applied
// on a real clone. Do not query authoritative legality to decide an offer.
struct Opening {
    board: Game,
    pending: Option<Offer>,
    allow_production: bool,
}

impl Opening {
    fn refresh(&mut self) {
        self.pending = (self.board.current == 1 && self.board.turn == 1).then(|| {
            let view = View::observe(&self.board, 1);
            let mut menu = view.game().legal_actions(1);
            if !self.allow_production {
                menu.retain(|a| !matches!(a, Action::Produce { .. }));
            }
            Offer {
                view,
                menu,
                refused: vec![],
            }
        });
    }
}

impl Table for Opening {
    fn offer(&self) -> Option<&Offer> {
        self.pending.as_ref()
    }
    fn step(&mut self, choice: &Selection) -> Result<Feedback> {
        let action = self.offer().unwrap().menu[choice.index].clone();
        self.board.apply(1, &action).unwrap();
        self.refresh();
        Ok(Feedback {
            after: View::observe(&self.board, 1),
            refused: false,
            automatic_captures: 0,
        })
    }
}

fn retry(board: &Game, expected: &[Action], budget: u8, offered: bool, earlier: bool) {
    let mut table = Opening {
        board: board.clone(),
        pending: None,
        allow_production: offered,
    };
    table.refresh();
    let mut bot = Teacher::new(1, true, Settings::observed(budget)).unwrap();
    let mut seen = vec![];
    let result = bot
        .observed_turn(&mut table, |ai, view| {
            seen.push(view.digest());
            if earlier {
                // A deliberate decision to end when the city already existed
                // at frame entry must not be overridden.
                Frame::ordinary([Action::EndTurn])
            } else {
                observed::plan(ai, view)
            }
        })
        .unwrap();
    let actual: Vec<_> = result.attempts.iter().map(|a| a.action.clone()).collect();
    assert_eq!(
        actual, expected,
        "extra={budget}, offered={offered}, existing={earlier}"
    );
    let refresh = offered && !earlier && budget > 0;
    assert_eq!(result.plans, 1 + u64::from(refresh));
    assert_eq!(result.ai_clones, result.plans);
    assert_eq!(result.synthetic, 0);
    assert_eq!(seen.len() as u64, result.plans);
    assert_eq!(
        result
            .ledger
            .iter()
            .filter(|d| d.status == "production_opened")
            .count(),
        usize::from(refresh)
    );
    if refresh {
        assert_eq!(result.ledger[2].action, Action::EndTurn);
        assert_eq!(result.ledger[2].status, "production_opened");
        assert_eq!(result.attempts[2].selection.plan, 2);
        assert_eq!(result.rollbacks + result.commits, 2);
        assert!(result.rollbacks > 0 && seen[0] != seen[1]);
        assert_eq!(result.bindings, 1);
        assert_eq!(result.recovered, 1);
        assert_eq!(table.board.cities[&5].queue.len(), 1);
    }
}

pub fn check(initial: &Game) {
    let mut g = initial.clone();
    BasicAi::new().take_turn(&mut g, 0);
    let prefix: Vec<Action> = serde_json::from_value(json!([
        {"type":"research","tech":"mining"},
        {"type":"civic","civic":"code_of_laws"},
        {"type":"move","unit":3,"to":[5,9]},
        {"type":"found_city","unit":3},
        {"type":"move","unit":4,"to":[3,10]}
    ]))
    .unwrap();
    let states = [
        (0x9871408a769c6069, 0x536b581a793cc051),
        (0xcaba522ffe9482c0, 0x948644f1e19244df),
        (0xcf15aed464985b6a, 0xb49e1a1da3e7662e),
        (0x162d988732cf75c7, 0x9ac341d3f6f5c556),
        (0x33823956fa199df7, 0x09c96b94a7643e34),
        (0xc961f45f51319e63, 0xddf8cec19a311c44),
    ];
    let scout: Action =
        serde_json::from_value(json!({"type":"produce","city":5,"item":{"unit":"scout"}})).unwrap();
    let mut start = None;
    for (i, pair) in states.iter().enumerate() {
        assert_eq!((g.current, g.turn), (1, 1));
        assert_eq!((gameplay_hash(&g), log_hash(&g)), *pair);
        let view = View::observe(&g, 1);
        if i >= 3 {
            let v = visible(&view);
            let one = ordinary(&g);
            let (r, refreshes) = native(&g);
            let offered = view.game().legal_actions(1);
            assert_eq!(one, v, "a single stock frame and the V frame disagree");
            assert_eq!(offered.contains(&scout), i >= 4);
            match i {
                3 => {
                    let found = prefix[3].clone();
                    let step = prefix[4].clone();
                    assert_eq!(v, [found.clone(), step.clone(), Action::EndTurn]);
                    assert_eq!(r, [found, step, scout.clone(), Action::EndTurn]);
                    assert!(refreshes > 0);
                    start = Some((g.clone(), v, r));
                }
                4 => {
                    assert_eq!(r, v);
                    assert_eq!(v, [scout.clone(), prefix[4].clone(), Action::EndTurn]);
                }
                _ => {
                    assert_eq!(r, v);
                    assert_eq!(v, [scout.clone(), Action::EndTurn]);
                    retry(&g, &[Action::EndTurn], 2, true, true);
                }
            }
        }
        if let Some(action) = prefix.get(i) {
            assert!(view.game().legal_actions(1).contains(action));
            g.apply(1, action).unwrap();
        }
    }
    let (before, v, r) = start.unwrap();
    retry(&before, &v, 0, true, false);
    retry(&before, &v, 2, false, false);
    retry(&before, &r, 1, true, false);
    retry(&before, &r, 2, true, false);
}
