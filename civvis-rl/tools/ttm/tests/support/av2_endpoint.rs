//! Hold the public F menu prefix fixed. Add only F+'s reachable MoveTo
//! orders, then let V choose in both conditions from the same opening.
//! These are first-turn, disposable clones, not independent episodes.
use civvis::ai::{Ai, BasicAi};
use civvis::game::{Action, Game, Item};
use civvis::name::Name;
use civvis_env::{
    config::EnvConfig,
    plugin::{DecisionCtx, MenuOutcome, TurnState},
};
use civvis_ttm::lab::{
    executor::{Feedback, Offer, Report, Selection, Settings, Table, Teacher},
    native::Fingerprint,
    observed::{self, View},
    protocol::digest,
    supplements::Offers,
    Result,
};

struct Opening<'a> {
    board: Game,
    cfg: &'a EnvConfig,
    turn: TurnState,
    endpoints: bool,
    pending: Option<Offer>,
    // Store the common ordered prefix and the exact physical state. The
    // teacher only sees pending. This evidence is for assertions after play.
    prefixes: Vec<Vec<Action>>,
    states: Vec<(Fingerprint, String)>,
}

impl Opening<'_> {
    fn refresh(&mut self) {
        let seat = self.turn.seat;
        let view = View::observe(&self.board, seat);
        self.states
            .push((Fingerprint::of(&self.board, seat), view.digest()));
        if self.board.current != seat || self.board.turn != self.turn.turn {
            self.pending = None;
            return;
        }
        let board = self.board.player_decision_view(seat);
        let ctx = DecisionCtx {
            game: &board,
            view: Some(&board),
            seat,
            turn: &self.turn,
            cfg: self.cfg,
        };
        let collect = |source: Offers| {
            let mut menu = Vec::new();
            assert_eq!(
                source.profile().menu.candidates(&ctx, &mut menu),
                MenuOutcome::Ready
            );
            menu
        };
        let mut menu = collect(Offers::F);
        let plus = collect(Offers::FPlus);
        assert!(plus.starts_with(&menu));
        assert!(menu.iter().all(|a| !matches!(a, Action::MoveTo { .. })));
        self.prefixes.push(menu.clone());
        if self.endpoints {
            let original = menu.len();
            menu.extend(
                plus.into_iter()
                    .skip(original)
                    .filter(|a| matches!(a, Action::MoveTo { .. })),
            );
        }
        self.pending = Some(Offer {
            view,
            menu,
            refused: vec![],
        });
    }
}

impl Table for Opening<'_> {
    fn offer(&self) -> Option<&Offer> {
        self.pending.as_ref()
    }
    fn step(&mut self, choice: &Selection) -> Result<Feedback> {
        let action = self.offer().unwrap().menu[choice.index].clone();
        assert!(self.turn.orders < self.cfg.order_cap);
        self.board.apply(self.turn.seat, &action).unwrap();
        self.turn.orders += 1;
        if let Action::Produce { city, .. } = action {
            self.turn.produced.push(city);
        }
        self.refresh();
        Ok(Feedback {
            after: View::observe(&self.board, self.turn.seat),
            refused: false,
            automatic_captures: 0,
        })
    }
}

enum Treatment {
    Raw,
    Endpoints,
    Translate,
}

// This narrow control lives entirely in the test. Decide from V's public
// input and its original instructions, before any real move. Do not query
// the authority or the endpoint menu for a destination or a legality check.
fn adjacent_step(view: &View, frame: &observed::Frame) -> Option<(usize, Action)> {
    let seat = view.seat();
    let mut path = view.game().clone();
    for (offset, order) in frame.requests.iter().enumerate() {
        if order.target.is_some() {
            return None;
        }
        match order.action {
            Action::Research { .. } | Action::Civic { .. } => {
                path.apply(seat, &order.action).ok()?
            }
            Action::MoveTo { unit, to } => {
                let actor = path.units.get(&unit)?;
                if actor.owner != seat
                    || actor.kind.as_str() != "settler"
                    || actor.linked_to.is_some()
                    || path.wdist(actor.pos, to) != 1
                    || !path.player_visibility(seat).contains(&to)
                    || path.units.values().any(|u| u.pos == to)
                {
                    return None;
                }
                let action = Action::Move { unit, to };
                let mut step = path.clone();
                step.apply(seat, &action).ok()?;
                path.apply(seat, &order.action).ok()?;
                // CIVVIS excludes the successful order log from the save.
                // Check arrival separately in case both operations stop short.
                return (step.units.get(&unit)?.pos == to
                    && step.current == seat
                    && step.turn == view.game().turn
                    && !step.is_finished()
                    && digest(&step).ok()? == digest(&path).ok()?)
                .then_some((offset, action));
            }
            _ => return None,
        }
    }
    None
}

fn play<'a>(
    start: &Game,
    cfg: &'a EnvConfig,
    treatment: Treatment,
    extra: u8,
) -> (Opening<'a>, Report) {
    let seat = start.current;
    let endpoints = matches!(treatment, Treatment::Endpoints);
    let translate = matches!(treatment, Treatment::Translate);
    let mut table = Opening {
        board: start.clone(),
        endpoints,
        cfg,
        pending: None,
        turn: TurnState {
            seat,
            turn: 1,
            ..TurnState::default()
        },
        states: Vec::new(),
        prefixes: Vec::new(),
    };
    table.refresh();
    let mut teacher = Teacher::new(seat, true, Settings::observed(extra)).unwrap();
    let mut first = true;
    let report = teacher
        .observed_turn(&mut table, |ai, view| {
            let mut frame = observed::plan(ai, view);
            if translate && first {
                let (offset, step) = adjacent_step(view, &frame).expect("no matched step");
                assert_eq!(offset, 2);
                frame.requests[offset].action = step;
            }
            first = false;
            frame
        })
        .unwrap();
    assert_eq!(table.turn.orders as usize, report.attempts.len());
    assert_eq!(report.arrivals, u64::from(!translate));
    assert_eq!(report.expansions, u64::from(!endpoints && !translate));
    assert_eq!(report.partial, 0);
    assert!(matches!(
        report.attempts.last().unwrap().action,
        Action::EndTurn
    ));
    assert!(table.offer().is_none());
    (table, report)
}

pub fn check(game: &Game, cfg: &EnvConfig) {
    let mut matrix = Vec::new();
    for seat in 0..2 {
        let mut start = game.clone();
        if seat == 1 {
            BasicAi::new().take_turn(&mut start, 0);
        }
        assert_eq!((start.current, start.turn), (seat, 1));
        for extra in [0, 2] {
            let (f, expanded) = play(&start, cfg, Treatment::Raw, extra);
            let (plus, direct) = play(&start, cfg, Treatment::Endpoints, extra);
            let (plain, translated) = play(&start, cfg, Treatment::Translate, extra);
            assert_eq!(f.prefixes[..4], plus.prefixes[..4]);
            for i in 0..2 {
                let left = &expanded.attempts[i];
                let right = &direct.attempts[i];
                assert_eq!(left.selection.index, right.selection.index);
                assert_eq!(left.action, right.action);
            }
            assert!(direct.attempts[2].selection.index >= f.prefixes[2].len());
            assert_eq!(f.states[..3], plus.states[..3]);
            let (mut arrived, input) = f.states[3].clone();
            let (expected, observed) = &plus.states[3];
            assert_eq!(input, *observed);
            assert_ne!(arrived.log, expected.log);
            arrived.log = expected.log;
            assert_eq!(arrived, *expected);

            let first = |r: &Report| {
                r.ledger
                    .iter()
                    .filter(|x| x.plan == 1 && x.status != "synthetic")
                    .map(|x| x.action.clone())
                    .collect::<Vec<_>>()
            };
            assert_eq!(first(&expanded), first(&direct));
            let Action::MoveTo { unit, to } = direct.attempts[2].action else {
                panic!("V did not select the offered endpoint");
            };
            if extra == 0 {
                // Verify the narrow eligibility rule separately from the
                // completed histories, on copies of this opening only.
                let view = View::observe(&start, seat);
                let proposal = observed::Frame::ordinary(first(&direct));
                assert_eq!(
                    adjacent_step(&view, &proposal),
                    Some((2, Action::Move { unit, to }))
                );
                let mut conditional = observed::Frame::ordinary(first(&direct));
                conditional.requests[2].target = Some(42);
                assert!(adjacent_step(&view, &conditional).is_none());
                let mut distant = observed::Frame::ordinary(first(&direct));
                let far = *view
                    .game()
                    .map
                    .tiles
                    .keys()
                    .find(|&&p| view.game().wdist(p, view.game().units[&unit].pos) > 1)
                    .unwrap();
                distant.requests[2].action = Action::MoveTo { unit, to: far };
                assert!(adjacent_step(&view, &distant).is_none());
                let escort = start
                    .player_unit_ids(seat)
                    .into_iter()
                    .find(|&id| id != unit)
                    .unwrap();
                let mut linked = start.clone();
                linked.units.get_mut(&unit).unwrap().linked_to = Some(escort);
                linked.units.get_mut(&escort).unwrap().linked_to = Some(unit);
                assert!(adjacent_step(&View::observe(&linked, seat), &proposal).is_none());
                let mut occupied = start.clone();
                occupied.units.get_mut(&escort).unwrap().pos = to;
                assert!(adjacent_step(&View::observe(&occupied, seat), &proposal).is_none());
                let mut exhausted = start.clone();
                exhausted.units.get_mut(&unit).unwrap().moves_left = 0.;
                assert!(adjacent_step(&View::observe(&exhausted, seat), &proposal).is_none());
            }
            assert_eq!(expanded.attempts[2].action, Action::Move { unit, to });
            assert_eq!(expanded.ledger[2].status, "arrival");
            assert_eq!(expanded.ledger[3].status, "cancelled");
            assert_eq!(direct.ledger[2].status, "exact");
            assert_eq!(
                direct.ledger[3].status,
                if seat == 1 {
                    "economy_or_relations_changed"
                } else {
                    "exact"
                }
            );
            assert_eq!(direct.ledger[3].plan, 1);
            assert_eq!(direct.attempts[3].action, direct.ledger[3].action);
            // Same submitted F prefix through the real one-step movement.
            // Thereafter compare all decisions with the endpoint treatment,
            // independently retaining the original MoveTo in its ledger.
            assert_eq!(plain.states[..4], f.states[..4]);
            assert_eq!(plain.prefixes, plus.prefixes);
            assert_eq!(translated.plans, direct.plans);
            assert_eq!(translated.recovered, direct.recovered);
            assert_eq!(translated.commits, direct.commits);
            assert_eq!(translated.rollbacks, direct.rollbacks);
            assert_eq!(translated.ledger.len(), direct.ledger.len());
            for (i, (a, b)) in translated.ledger.iter().zip(&direct.ledger).enumerate() {
                assert_eq!((a.plan, a.offset, a.status), (b.plan, b.offset, b.status));
                if i == 2 {
                    assert_eq!(a.action, Action::Move { unit, to });
                } else {
                    assert_eq!(a.action, b.action);
                }
            }
            assert_eq!(translated.attempts.len(), direct.attempts.len());
            for (i, a) in translated.attempts.iter().enumerate() {
                let other = if i < 3 { &expanded } else { &direct };
                let b = &other.attempts[i];
                assert_eq!(a.action, b.action);
                assert_eq!(a.selection.index, b.selection.index);
                assert_eq!(a.selection.prefix_len, plain.prefixes[i].len());
                assert!(!a.refused && !a.selection.expansion);
            }
            assert_eq!(plain.states.len(), plus.states.len());
            for ((a, v), (b, w)) in plain.states.iter().zip(&plus.states).skip(3) {
                assert_eq!(v, w);
                assert_ne!(a.log, b.log);
                let mut aligned = a.clone();
                aligned.log = b.log;
                assert_eq!(&aligned, b);
            }
            if seat == 1 && extra == 2 {
                // Both plans recover the same actual city and production.
                // Compare at the end of our turn, before Basic gets to act.
                let (mut final_f, visible) = f.states.last().unwrap().clone();
                let (final_plus, final_input) = plus.states.last().unwrap();
                assert_eq!(visible, *final_input);
                assert_ne!(final_f.log, final_plus.log);
                final_f.log = final_plus.log;
                assert_eq!(final_f, *final_plus);
            }
            for (table, r) in [(f, expanded), (plus, direct)] {
                let cities = table.board.player_city_ids(seat);
                let front = cities
                    .first()
                    .and_then(|id| table.board.cities[id].queue.first());
                if seat == 0 {
                    let warrior = 2;
                    let dest = if table.endpoints {
                        (16, 6)
                    } else if extra == 0 {
                        start.units[&warrior].pos
                    } else {
                        (15, 5)
                    };
                    assert_eq!(table.board.units[&warrior].pos, dest);
                } else if let Some(city) = cities.first() {
                    assert_eq!(table.board.cities[city].pos, to);
                    assert!(!table.board.units.contains_key(&unit));
                }
                if let Some(item) = front {
                    assert_eq!(
                        *item,
                        Item::Unit {
                            unit: Name::new("scout")
                        }
                    );
                }
                matrix.push((
                    seat,
                    extra,
                    table.endpoints,
                    r.attempts.len(),
                    r.plans,
                    cities.len(),
                    front.is_some(),
                    r.recovered,
                ));
            }
        }
    }
    assert_eq!(
        matrix,
        vec![
            (0, 0, false, 4, 1, 0, false, 0),
            (0, 0, true, 5, 1, 0, false, 0),
            (0, 2, false, 5, 2, 0, false, 1),
            (0, 2, true, 5, 1, 0, false, 0),
            (1, 0, false, 4, 1, 0, false, 0),
            (1, 0, true, 5, 1, 1, false, 0),
            (1, 2, false, 7, 3, 1, true, 1),
            (1, 2, true, 7, 2, 1, true, 1),
        ]
    );
}
