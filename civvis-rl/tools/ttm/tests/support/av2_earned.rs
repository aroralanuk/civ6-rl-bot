//! Search only on passive continuations. A trial never supplies the next
//! passive state, and the menu extension never reads a proposal.
use super::{
    accord, initial, observe, run, state, Action, Env, Fingerprint, Restore, Settings, Status,
    Study, View,
};
use serde_json::{json, Value};

const HORIZON: usize = 80;

fn compare(stock: &Env, expanded: &Env, a: &Status, b: &Status, frame: &Value) -> Vec<Value> {
    let seat = a.seat.unwrap();
    let pending = state(stock.game(), seat);
    let requests: Vec<_> = frame["requests"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| &r["action"])
        .collect();
    // Check the treatment against all public actions, independently of
    // which families Restore enumerates. Purchases span two families.
    let ctx = expanded.decision().unwrap();
    let mut expected = stock.candidates().to_vec();
    if expected.first() == Some(&Action::EndTurn) && ctx.turn.orders < ctx.cfg.order_cap {
        for action in ctx.view.unwrap().legal_actions(seat) {
            if matches!(
                action,
                Action::Buy { .. }
                    | Action::BuyPlot { .. }
                    | Action::BuyBuilding { .. }
                    | Action::BuyDistrict { .. }
            ) && !expected.contains(&action)
                && !ctx.turn.refused.contains(&action)
                && expected.len() < ctx.cfg.k_max
            {
                expected.push(action);
            }
        }
    }
    assert_eq!(expanded.candidates(), expected);
    let mut trials = vec![];
    for (name, env, status) in [("stock", stock, a), ("expanded", expanded, b)] {
        assert_eq!(&observe(&View::observe(env.game(), seat)), frame);
        for (variant, extra) in [("V0", 0), ("V1", 1)] {
            let mut result = run(
                env,
                status,
                variant,
                Settings::observed(extra),
                Study::Earned,
            );
            assert_eq!(initial(&result), requests);
            assert_eq!(result["steps"][0]["before"], pending);
            assert_eq!(result["steps"][0]["menu"], json!(env.candidates()));
            result["phase"] = json!(name);
            trials.push(result);
        }
        assert_eq!(state(env.game(), seat), pending);
    }
    trials
}

// Record only public observations on the passive path, before any treatment.
fn timing(view: &View) -> Value {
    let game = view.game();
    let seat = view.seat();
    json!({"turn":game.turn, "view":view.digest(),
        "alive":[game.players[0].alive, game.players[1].alive],
        "at_war":game.is_at_war(seat,1-seat), "minimum":game.standard_duration(10),
        "received_dow":game.players[seat].counters.get("received_dow").copied().unwrap_or_default()})
}

pub(super) fn search(
    stock: &Env,
    expanded: &Env,
    profile: &Restore,
    purchases: &mut Vec<Value>,
) -> (Value, Vec<Value>, Value, Vec<Value>) {
    let mut decisions = vec![];
    let seat = stock.decision().unwrap().seat;
    let origin = state(stock.game(), seat);
    let mut timing_path = vec![timing(&View::observe(stock.game(), seat))];
    let mut continuations = vec![];
    let mut checks = vec![];
    let (mut stock, mut expanded) = (stock.fork(), expanded.fork());
    let mut observations = vec![];
    let mut seen_purchase = false;
    let mut stop = "limit";
    let mut exception = Value::Null;
    for _ in 0..HORIZON {
        if [stock.candidates(), expanded.candidates()]
            .iter()
            .any(|m| m.first() != Some(&Action::EndTurn))
        {
            stop = "no_end";
            exception = json!({"stock":stock.candidates(), "expanded":expanded.candidates()});
            break;
        }
        let start = stock.game().log.len();
        let a = stock.step(0).unwrap();
        let b = expanded.step(0).unwrap();
        let game = stock.game();
        // Preserve the typed serde order for independent C14 recomputation.
        let tail = game.log.since(start).collect::<Vec<_>>();
        let history = serde_json::to_string(&tail).unwrap();
        let board = state(game, seat);
        if a != b
            || a.refused
            || Fingerprint::of(game, seat) != Fingerprint::of(expanded.game(), seat)
            || stock.decision().map(|d| d.turn) != expanded.decision().map(|d| d.turn)
        {
            stop = "diverged";
            exception = json!({"stock":board, "expanded":state(expanded.game(),seat),
                               "status":[format!("{a:?}"),format!("{b:?}")]});
            break;
        }
        assert_eq!(
            tail.first().map(|(id, action)| (*id, action)),
            Some((seat, &Action::EndTurn))
        );
        if a.seat.is_none() {
            stop = "terminal";
            exception = json!({"history":history,"state":board,"terminated":a.terminated,"truncated":a.truncated});
            break;
        }
        assert_eq!(a.seat, Some(seat));
        let menu = stock.candidates();
        let added = expanded
            .candidates()
            .strip_prefix(menu)
            .expect("stock order changed");
        assert!(expanded.candidates().len() <= stock.decision().unwrap().cfg.k_max);
        assert!(added.iter().all(|action| matches!(
            action,
            Action::Buy { .. }
                | Action::BuyBuilding { .. }
                | Action::BuyDistrict { .. }
                | Action::BuyPlot { .. }
        )));
        let view = View::observe(game, seat);
        timing_path.push(timing(&view));
        let mut frame = Value::Null;
        let mut trials = vec![];
        let mut unit = false;
        if game.turn >= 18 {
            frame = observe(&view);
            let orders = frame["requests"].as_array().unwrap();
            unit = orders.iter().any(|r| r["action"]["type"] == "buy");
            let any = unit
                || orders.iter().any(|r| {
                    matches!(
                        r["action"]["type"].as_str(),
                        Some("buy_plot" | "buy_building" | "buy_district")
                    )
                });
            if unit || (any && !seen_purchase) {
                trials = compare(&stock, &expanded, &a, &b, &frame);
                decisions.push(accord::compare(&expanded, &b, profile, &trials[2..]));
                purchases.extend(accord::purchases(
                    &expanded,
                    &b,
                    profile,
                    decisions.last().unwrap(),
                ));
                if (seat == 1 && matches!(game.turn, 51 | 56))
                    || (seat == 0 && game.turn == 51 && unit)
                {
                    assert!(checks.is_empty());
                    (continuations, checks) =
                        accord::continuation(&expanded, &b, profile, decisions.last().unwrap());
                }
                seen_purchase = true;
            }
        }
        observations.push(json!({"history":history,"state":board,"frame":frame,"trials":trials}));
        if unit {
            stop = "unit";
            break;
        }
    }
    (
        json!({"origin":origin,"observations":observations,"stop":stop,"exception":exception}),
        decisions,
        json!({"observations":timing_path, "trials":continuations}),
        checks,
    )
}
