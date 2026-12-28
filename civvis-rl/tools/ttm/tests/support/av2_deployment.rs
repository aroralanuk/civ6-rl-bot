//! Cross one visible purchase, verified actor binding and one fresh proposal.
//! All forks stop before EndTurn. No planning call receives the audit stamps.
use super::{matched, order, purchase_alias, Action, Env, Fingerprint};
use civvis::Pos;
use civvis_ttm::lab::{interventions::deployment::Plan, observed::View};
use serde_json::{json, Value};

fn observed(env: &Env) -> View {
    View::observe(env.game(), env.decision().unwrap().seat)
}

fn stamp(env: &Env) -> Value {
    let ctx = env.decision().unwrap();
    let seat = ctx.seat;
    let game = ctx.game;
    let f = Fingerprint::of(game, seat);
    let public = observed(env);
    let player = &public.game().players[seat];
    assert_eq!(player.gold, game.players[seat].gold);
    assert_eq!(player.faith, game.players[seat].faith);
    let ids = public.game().player_unit_ids(seat);
    assert_eq!(ids, game.player_unit_ids(seat));
    let units: Vec<_> = ids
        .iter()
        .map(|id| {
            let u = &public.game().units[id];
            let live = &game.units[id];
            assert_eq!(
                (u.id, u.owner, u.kind, u.formation, u.pos, u.moves_left),
                (
                    live.id,
                    live.owner,
                    live.kind,
                    live.formation,
                    live.pos,
                    live.moves_left
                )
            );
            json!({"id":id,"owner":u.owner,"kind":u.kind,"formation":u.formation,
               "pos":u.pos,"moves":u.moves_left})
        })
        .collect();
    json!({"game":format!("{:016x}", f.game), "log":format!("{:016x}", f.log),
           "length":f.log_len,"view":public.digest(),"turn":ctx.turn,
           "gold":player.gold,"faith":player.faith,"units":units})
}

// Route only an exact current action. A missing projected handle is a
// failed match, never a request to the game or an observed engine refusal.
fn select(env: &mut Env, action: &Action, attempts: &mut Vec<(usize, Action)>) -> bool {
    if !env.candidates().contains(action) {
        return false;
    }
    let at = order(env, action);
    attempts.push((at, action.clone()));
    true
}

fn trial(source: &Env, buy: &Action, target: Pos, setting: u8) -> Value {
    let mut env = source.fork();
    let before = observed(&env);
    let plan = Plan::project(&before, buy, target).unwrap();
    let projected = plan.proposed();
    let mut attempts = Vec::new();
    let purchased = select(&mut env, buy, &mut attempts);
    let mut paid = None;
    let mut request = None;
    let mut binding_error = None;
    let mut retry_error = None;
    let mut deployed = false;
    if purchased {
        paid = Some(json!({"state":stamp(&env), "menu":env.candidates()}));
        request = if setting & 2 != 0 {
            match plan.bound(&before, &observed(&env)) {
                Ok(action) => Some(action),
                Err(e) => {
                    binding_error = Some(e.to_string());
                    None
                }
            }
        } else {
            Some(projected.clone())
        };
        // A literal match must never accidentally select an unrelated unit.
        assert!(!env.candidates().contains(&projected));
        if let Some(action) = &request {
            deployed = select(&mut env, action, &mut attempts);
        }
    }
    let mut retry = None;
    if !deployed && setting & 1 != 0 {
        match plan.replan(&before, &observed(&env), env.candidates()) {
            Ok(proposal) => {
                if proposal != Action::EndTurn {
                    assert!(select(&mut env, &proposal, &mut attempts));
                } else {
                    assert_eq!(env.candidates().first(), Some(&Action::EndTurn));
                }
                retry = Some(proposal);
            }
            Err(error) => retry_error = Some(error.to_string()),
        }
    }
    // A proposed EndTurn marks the stopping point for this local comparison.
    // No automatic or opponent step may intervene between the indexed orders.
    let after = stamp(&env);
    assert_eq!(
        env.game().log.len(),
        source.game().log.len() + attempts.len()
    );
    assert_eq!(env.game().turn, source.game().turn);
    if let [(_, payment), (_, Action::Move { unit, to })] = &attempts[..] {
        assert_eq!(payment, buy);
        assert!(!before.game().units.contains_key(unit));
        let u = &env.game().units[unit];
        assert_eq!((*to, u.pos, u.owner), (target, target, before.seat()));
        assert_eq!(u.kind, "warrior");
    } else {
        assert!(attempts.len() <= 1);
    }
    json!({"bits":format!("{setting:03b}"),"proposed":projected,
           "binding_error":binding_error, "retry_error":retry_error,
           "paid":paid,"request":request,"retry":retry,"attempts":attempts,"after":after})
}

pub(super) fn measure(stock: &Env, restored: &Env, buy: &Action, target: Pos) -> Value {
    matched(stock, restored);
    let before = stamp(stock);
    assert_eq!(before, stamp(restored));
    let public = observed(stock);
    // Neither a visible offer nor the old guard is evidence of a birth.
    let plan = Plan::project(&public, buy, target).unwrap();
    assert!(plan.bound(&public, &public).is_err());
    assert_eq!(
        plan.replan(&public, &public, restored.candidates())
            .unwrap(),
        Action::EndTurn
    );
    let quote = public.game().purchase_quote(public.seat(), buy).unwrap();
    let inputs = purchase_alias::appended_inputs(stock, restored);
    let cells: Vec<_> = (0..8)
        .map(|bits| {
            trial(
                if bits & 4 == 0 { stock } else { restored },
                buy,
                target,
                bits,
            )
        })
        .collect();
    assert_eq!(stamp(stock), before);
    assert_eq!(stamp(restored), before);
    json!({"before":before,"stock":stock.candidates(),"restored":restored.candidates(),
           "inputs":inputs,"target":target,"buy":buy,"quote":quote,"cells":cells})
}
