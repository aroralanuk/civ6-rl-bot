//! Feasibility only, on the two engineering maps in both seats. F exposes
//! player-view orders to this script. It has no learner encoder. Keep the
//! evidence separate from 35A, which uses a frozen menu and disjoint maps.
#![cfg(feature = "v2-lab")]

use civvis::game::{Action, Game, Item};
use civvis::name::Name;
use civvis::Pos;
use civvis_domination::menu::DominationMenu;
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::env::Env;
use civvis_env::plugin::{MenuOutcome, MenuSource};
use civvis_ttm::lab::native::Fingerprint;
use civvis_ttm::lab::protocol::digest;
use civvis_ttm::lab::supplements::Offers;
use serde_json::{json, Value};

#[path = "support/av2_narrow.rs"]
mod narrow;

fn config(seat: usize) -> EnvConfig {
    let mut cfg = EnvConfig {
        seats: vec![SeatKind::Learner, SeatKind::Basic, SeatKind::Basic],
        max_turns: 250,
        opponents_fog_honest: true,
        ..EnvConfig::micro_duel()
    };
    cfg.seats.swap(0, seat);
    cfg
}

#[test]
fn earned_gold_can_support_both_center_controls() {
    // Fix the entire engineering panel before looking for a witness. Every
    // fork below starts at a pending decision and performs no fresh reset.
    let mut cases = vec![];
    for seed in [100123, 100139] {
        for seat in 0..2 {
            let cfg = config(seat);
            let mut env = Env::try_new(cfg, Offers::F.profile()).unwrap();
            eprintln!("av2_opening start {seed} seat={seat}");
            assert_eq!(env.try_reset(seed).unwrap().seat, Some(seat));
            cases.push((seed, seat, env));
        }
    }
    let mut panel = vec![];
    for (seed, seat, mut env) in cases {
        let start = Fingerprint::of(env.game(), seat);
        let mut replay = env.fork();
        let evidence = discover(&mut env, seat);
        assert_eq!(Fingerprint::of(replay.game(), seat), start);
        assert_eq!(discover(&mut replay, seat), evidence);
        let row = json!({"seed":seed,"seat":seat,"evidence":evidence});
        eprintln!("av2_opening case {row}");
        panel.push(row);
    }
    // Preserve all three deployed pairs and the no-flat result, including
    // the exact visible choices, gold, actor bindings and terminal move logs.
    assert_eq!(
        digest(&panel).unwrap(),
        "6c53637cf09cf6e8fdc1a7ff0d1e126b18ee68453b608243e4452db2f557b2b5"
    );
}

// Choice code sees only the current fog view and the exposed candidate prefix.
// Numeric handles only join an action in this menu to its public actor.
struct Frame<'a> {
    board: &'a Game,
    seat: usize,
    menu: &'a [Action],
    orders: u32,
}

impl<'a> Frame<'a> {
    fn read(env: &'a Env) -> Self {
        let ctx = env.decision().unwrap();
        let all = env.candidates();
        assert!(
            all.len() <= ctx.cfg.k_max,
            "unexpected engineering menu overflow"
        );
        let menu = all;
        assert_eq!(menu.first(), Some(&Action::EndTurn));
        Self {
            board: ctx.view.unwrap(),
            seat: ctx.seat,
            menu,
            orders: ctx.turn.orders,
        }
    }

    fn safe(&self, to: Pos) -> bool {
        let g = self.board;
        g.player_can_see(self.seat, to)
            && g.unit_ids_at(to).is_empty()
            && g.city_at(to).is_none()
            && !g.barb_camps.contains_key(&to)
            && g.map.get(to).is_some_and(|t| {
                g.rules.is_passable(t)
                    && !g.rules.is_water(t)
                    && !matches!(
                        t.improvement.as_deref(),
                        Some("goody_hut" | "meteor_goody" | "barbarian_camp")
                    )
            })
    }

    fn exits(&self, unit: u32) -> Vec<Pos> {
        let mut tiles: Vec<_> = self
            .menu
            .iter()
            .filter_map(|a| match a {
                Action::Move { unit: id, to }
                    if *id == unit
                        && self.safe(*to)
                        && self.board.wdist(self.board.units[&unit].pos, *to) == 1 =>
                {
                    Some(*to)
                }
                _ => None,
            })
            .collect();
        tiles.sort_unstable();
        tiles
    }

    fn competing(&self) -> Vec<&'a Action> {
        self.menu
            .iter()
            .filter(|a| {
                matches!(
                    a,
                    Action::Research { .. } | Action::Civic { .. } | Action::Produce { .. }
                )
            })
            .collect()
    }
}

fn produce(city: u32, kind: &str) -> Action {
    Action::Produce {
        city,
        item: Item::Unit {
            unit: Name::new(kind),
        },
    }
}

fn order(env: &mut Env, action: &Action) -> usize {
    order_status(env, action).0
}

fn order_status(env: &mut Env, action: &Action) -> (usize, civvis_env::env::Status) {
    let frame = Frame::read(env);
    let at = frame
        .menu
        .iter()
        .position(|a| a == action)
        .expect("order must be offered");
    let seat = frame.seat;
    let turn = frame.board.turn;
    let orders = frame.orders;
    let closing = *action == Action::EndTurn;
    if !closing {
        assert!(frame.menu.len() >= 2 && frame.orders < 64);
    }
    // Evaluate V1 on this exact decision. For the F fixture this alone
    // does not imply a matching history under V1 automation.
    let mut legacy = vec![];
    let ctx = env.decision().unwrap();
    assert_eq!(
        DominationMenu::default().candidates(&ctx, &mut legacy),
        MenuOutcome::Ready
    );
    assert!(legacy.len() <= ctx.cfg.k_max);
    assert_eq!(
        legacy.contains(action),
        !matches!(action, Action::Buy { .. }),
        "changed V1 availability for {action:?} at seat {seat} turn {turn}"
    );
    let status = env.step(at).unwrap();
    assert!(!status.refused && !status.truncated, "rejected {action:?}");
    if let Action::Move { unit, to } = action {
        assert_eq!(env.game().units[unit].pos, *to);
    }
    if !closing {
        let next = Frame::read(env);
        assert_eq!(
            (next.seat, next.board.turn, next.orders),
            (seat, turn, orders + 1)
        );
    }
    (at, status)
}

fn discover(env: &mut Env, seat: usize) -> Value {
    discover_from_reset(env, seat, &mut vec![])
}

fn discover_from_reset(env: &mut Env, seat: usize, prefix: &mut Vec<(usize, Action)>) -> Value {
    let mut trained = false;
    let mut attempts = 0;
    while env.decision().is_some() {
        let f = Frame::read(env);
        let g = f.board;
        assert_eq!(f.seat, seat);
        let cities = g.player_city_ids(seat);
        let action = if cities.is_empty() {
            f.menu
                .iter()
                .find(|a| matches!(a, Action::FoundCity { .. }))
                .unwrap()
                .clone()
        } else {
            let city = cities[0];
            let center = g.cities[&city].pos;
            let unit = |kind: &str| {
                g.player_unit_ids(seat)
                    .into_iter()
                    .find(|u| g.units[u].kind == kind)
            };
            let Some(guard) = unit("warrior") else {
                return json!({"result":"guard_lost","turn":g.turn,"attempts":attempts});
            };
            if !trained && f.menu.contains(&produce(city, "builder")) {
                trained = true;
                produce(city, "builder")
            } else if g.units[&guard].pos != center
                && f.menu.contains(&Action::Move {
                    unit: guard,
                    to: center,
                })
            {
                Action::Move {
                    unit: guard,
                    to: center,
                }
            } else if let Some(builder) = unit("builder") {
                let radius = |to| g.wdist(center, to);
                let from = g.units[&builder].pos;
                let exits = f.exits(builder);
                if radius(from) < 2 {
                    // Train and stage a real civilian outside the city ring.
                    exits
                        .into_iter()
                        .find(|&to| radius(to) > radius(from))
                        .map_or(Action::EndTurn, |to| Action::Move { unit: builder, to })
                } else {
                    let remote = exits.into_iter().find(|&to| radius(to) >= 2);
                    let (hills, flats): (Vec<_>, Vec<_>) = f
                        .exits(guard)
                        .into_iter()
                        .partition(|&p| g.map.get(p).unwrap().hills);
                    if g.units[&guard].pos == center && (flats.len() < 2 || hills.is_empty()) {
                        // This check is only for the fixed founding tile. Never
                        // substitute flat deployment or search another map.
                        return json!({"result":"terrain","turn":g.turn,"flats":flats,"hills":hills,"center":center});
                    }
                    if let Some(to) = remote.filter(|_| {
                        g.units[&guard].pos == center
                            && f.orders <= 60
                            && f.menu.contains(&produce(city, "warrior"))
                    }) {
                        let leave = Action::Move {
                            unit: guard,
                            to: flats[0],
                        };
                        let other = Action::Move { unit: builder, to };
                        attempts += 1;
                        if let Some(witness) = check_pair(env, city, &leave, &other, &hills, &flats)
                        {
                            return json!({"result":"deployed","prefix":prefix,"attempts":attempts,"witness":witness});
                        }
                    }
                    Action::EndTurn
                }
            } else {
                Action::EndTurn
            }
        };
        let index = order(env, &action);
        prefix.push((index, action));
    }
    json!({"result":"terminal","attempts":attempts,"decisions":prefix.len()})
}

// A closed center can suppress the quote itself. Only inspect the actual
// refreshed offer after the guard has left, never project a hidden price.
fn check_pair(
    env: &Env,
    city: u32,
    leave: &Action,
    other: &Action,
    hills: &[Pos],
    flats: &[Pos],
) -> Option<Value> {
    let common = Frame::read(env);
    let seat = common.seat;
    let center = common.board.cities[&city].pos;
    let buy = Action::Buy {
        city,
        unit: Name::new("warrior"),
        formation: 0,
        currency: "gold".into(),
    };
    assert!(!common.menu.contains(&buy));
    let mut untouched = env.game().clone();
    let stamp = Fingerprint::of(&untouched, seat);
    assert!(untouched.apply(seat, &buy).is_err());
    assert_eq!(Fingerprint::of(&untouched, seat), stamp);
    let mut open = env.fork();
    let open_index = order(&mut open, leave);
    let ready = Frame::read(&open);
    if !ready.menu.contains(&buy) {
        assert!(
            !ready
                .board
                .legal_actions_within(seat, civvis::game::ActionFamilies::PURCHASES)
                .contains(&buy),
            "missing visible Warrior purchase at turn {}",
            ready.board.turn
        );
        return None;
    }
    let quote = ready.board.purchase_quote(seat, &buy).unwrap();
    let gold = common.board.players[seat].gold;
    assert!(quote > 0. && quote <= gold);
    let mut blocked = env.fork();
    let blocked_index = order(&mut blocked, other);
    let waiting = Frame::read(&blocked);
    assert_eq!(waiting.orders, ready.orders);
    assert_eq!(waiting.competing(), ready.competing());
    assert_eq!(waiting.competing(), common.competing());
    for branch in [&waiting, &ready] {
        assert_eq!(branch.board.players[seat].gold, gold);
        assert!(branch.menu.contains(&produce(city, "warrior")));
    }
    assert!(ready.board.unit_ids_at(center).is_empty());
    assert_eq!(
        waiting.board.unit_ids_at(center),
        common.board.unit_ids_at(center)
    );
    assert!(!waiting.menu.contains(&buy));
    // Test the skipped prerequisite on a separate authoritative copy.
    // The failed order must leave gameplay, visible state and log intact.
    let mut skipped = blocked.game().clone();
    let stamp = Fingerprint::of(&skipped, seat);
    let refusal = skipped.apply(seat, &buy).unwrap_err();
    assert_eq!(Fingerprint::of(&skipped, seat), stamp);
    let clear_index = order(&mut blocked, leave);
    let cleared = Frame::read(&blocked);
    assert_eq!(cleared.competing(), ready.competing());
    assert_eq!(cleared.board.players[seat].gold, gold);
    assert_eq!(cleared.board.purchase_quote(seat, &buy), Some(quote));
    let buys = |f: &Frame<'_>| {
        f.menu
            .iter()
            .filter(|a| matches!(a, Action::Buy { .. }))
            .cloned()
            .collect::<Vec<_>>()
    };
    assert_eq!(buys(&cleared), buys(&ready));
    // Swap setup order. After both actions the same choices and purchase
    // economics must be reachable despite the different successful logs.
    let mut reversed = open.fork();
    order(&mut reversed, other);
    let reversed_frame = Frame::read(&reversed);
    assert_eq!(reversed_frame.menu, cleared.menu);
    assert_eq!(reversed_frame.orders, cleared.orders);
    assert_eq!(reversed_frame.board.players[seat].gold, gold);
    assert_eq!(reversed_frame.board.purchase_quote(seat, &buy), Some(quote));
    let competing = digest(&ready.competing()).unwrap();
    let deploy = |env: &mut Env| {
        let prior = Frame::read(env).board.player_unit_ids(seat);
        let old = env.game().player_unit_ids(seat);
        let mut no_purchase = env.game().clone();
        let buy_index = order(env, &buy);
        let after = Frame::read(env);
        let fresh: Vec<_> = after
            .board
            .player_unit_ids(seat)
            .into_iter()
            .filter(|id| !prior.contains(id))
            .collect();
        let [newborn] = fresh[..] else {
            panic!("expected exactly one public birth")
        };
        // Require an explicit move of the new actor and a live competing
        // alternative. Initial terrain is fixed before either branch.
        let moves = after.exits(newborn);
        assert!(moves.iter().any(|to| flats.contains(to)));
        let target = *moves.iter().find(|to| hills.contains(to)).unwrap();
        let deploy = Action::Move {
            unit: newborn,
            to: target,
        };
        let after_gold = after.board.players[seat].gold;
        let g = env.game();
        let births: Vec<_> = g
            .player_unit_ids(seat)
            .into_iter()
            .filter(|id| !old.contains(id))
            .collect();
        assert_eq!(births, [newborn]);
        let unit = &g.units[&newborn];
        assert_eq!((unit.owner, unit.pos, unit.formation), (seat, center, 0));
        assert_eq!(unit.kind, "warrior");
        assert!(unit.moves_left > 0.);
        assert_eq!(after_gold, g.players[seat].gold);
        assert!((gold - after_gold - quote).abs() <= 1e-8);
        assert!(common.board.player_can_see(seat, target));
        assert!(env.game().unit_ids_at(target).is_empty());
        assert!(common.board.map.get(target).unwrap().hills);
        assert!(common.board.unit_ids_at(target).is_empty());
        assert!(g.map.get(target).unwrap().hills);
        // The identical deployment must fail without this purchase. The
        // newborn handle is used for this isolated negative control only.
        let before = Fingerprint::of(&no_purchase, seat);
        assert!(no_purchase.apply(seat, &deploy).is_err());
        assert_eq!(Fingerprint::of(&no_purchase, seat), before);
        let index = order(env, &deploy);
        let arrived = &env.game().units[&newborn];
        assert_eq!((arrived.pos, arrived.owner), (target, seat));
        json!({"buy_index":buy_index,"gold_after":after_gold,"newborn":newborn,
            "moves":moves,"deploy_index":index,"deploy":deploy,"arrival":arrived.pos,
            "log":format!("{:016x}",Fingerprint::of(env.game(),seat).log)})
    };
    Some(json!({"turn":common.board.turn,"orders":common.orders+1,
        "center":center,"hills":hills,"flat":flats,"other":other,"leave":leave,
        "setup_indices":[blocked_index,open_index],"blocked_clear_index":clear_index,
        "gold":gold,"buy":buy,"quote":quote,"skipped":refusal,"competing_sha256":competing,
        "blocked":deploy(&mut blocked), "open":deploy(&mut open)}))
}
