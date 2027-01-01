//! Hold the history and ordinary menu fixed until the one-offer decision.
//! The deployment forks retain V1 autopilot, singleton behavior and candidate
//! ordering. The script never sees the diagnostic tensor comparisons.
use super::{
    config, discover_from_reset, order, Action, DominationMenu, Env, Fingerprint, MenuOutcome,
    MenuSource, Offers, Value,
};
use civvis::game::ActionFamilies;
use civvis_env::plugin::{DecisionCtx, Profile};
use serde_json::json;
use std::sync::atomic::{AtomicU8, Ordering};
use std::sync::Arc;

#[path = "av2_accord_offers.rs"]
mod accord_offers;

#[path = "av2_purchase_alias.rs"]
mod purchase_alias;

#[path = "av2_deployment.rs"]
mod deployment;

#[path = "av2_choice.rs"]
mod choice;
#[path = "av2_founding_yields.rs"]
mod founding;

#[test]
fn one_appended_offer_closes_the_scripted_gap() {
    // Constructor order is fixed even if the opening is infeasible.
    let mut cases = vec![];
    for seed in [100123, 100139] {
        for seat in 0..2 {
            let start = |arm: &str, profile: Profile| {
                let mut env = Env::try_new(config(seat), profile).unwrap();
                eprintln!("av2_narrow start {seed} seat={seat} arm={arm}");
                let status = env.try_reset(seed).unwrap();
                assert_eq!(status.seat, Some(seat));
                if arm == "M" {
                    let prior = Fingerprint::of(env.game(), seat);
                    let evidence = founding::audit(&env, status);
                    assert_eq!(Fingerprint::of(env.game(), seat), prior);
                    eprintln!(
                        "av2_founding case {}",
                        json!({"seed":seed,"seat":seat,"evidence":evidence})
                    );
                }
                env
            };
            let mut base = Offers::F.profile();
            base.menu = Arc::new(DominationMenu::default());
            let mut restored = base.clone();
            let profile = Arc::new(Restore::default());
            restored.menu = profile.clone();
            let stock = start("M", base);
            let one = start("one", restored);
            cases.push((seed, seat, stock, one, profile));
        }
    }
    for (seed, seat, mut stock, mut one, profile) in cases {
        let mut prefix = vec![];
        // The treatment chooses its own actions, without F or M labels.
        let result = discover_from_reset(&mut one.fork(), seat, &mut prefix);
        for (index, action) in &prefix {
            matched(&stock, &one);
            assert_eq!(stock.candidates(), one.candidates());
            assert_eq!(order(&mut stock, action), *index);
            assert_eq!(order(&mut one, action), *index);
        }
        matched(&stock, &one);
        assert_eq!(stock.candidates(), one.candidates());
        let mut comparisons = vec![];
        let mut trials = vec![];
        let mut choices = vec![];
        let mut earned = vec![];
        let mut accord = vec![];
        let mut continuation = vec![];
        let mut steps = vec![];
        let mut purchases = vec![];
        if result["result"] == "deployed" {
            let w = &result["witness"];
            for branch in ["blocked", "open"] {
                let (mut original, mut expanded) = (stock.fork(), one.fork());
                let mut setup = vec![];
                if branch == "blocked" {
                    setup.push(shared(&mut original, &mut expanded, &w["other"]));
                    assert_eq!(original.candidates(), expanded.candidates());
                }
                let occupied = original.game().clone();
                let leave: Action = serde_json::from_value(w["leave"].clone()).unwrap();
                let (i, stock_status) = super::order_status(&mut original, &leave);
                let (j, one_status) = super::order_status(&mut expanded, &leave);
                assert_eq!(i, j);
                matched(&original, &expanded);
                setup.push((i, leave));
                let buy: Action = serde_json::from_value(w["buy"].clone()).unwrap();
                let n = original.candidates().len();
                assert!(!original.candidates().contains(&buy));
                assert_eq!(&expanded.candidates()[n..], std::slice::from_ref(&buy));
                assert_eq!(w[branch]["buy_index"], n);
                // Fix the first publicly visible hill before submitting a
                // purchase. The observed continuation cannot choose the goal.
                let target = serde_json::from_value(w["hills"][0].clone()).unwrap();
                let trial = deployment::measure(&original, &expanded, &buy, target);
                assert_eq!(trial["cells"].as_array().unwrap().len(), 8);
                assert_eq!(
                    trial["before"]["game"],
                    format!("{:016x}", Fingerprint::of(original.game(), seat).game)
                );
                assert_eq!(trial["stock"], json!(original.candidates()));
                assert_eq!(trial["restored"], json!(expanded.candidates()));
                trials.push(json!({"branch":branch, "setup":setup, "trial":trial}));
                // The paid command would succeed at this same M boundary.
                // This copy never supplies orders to either Env.
                let mut copy = original.game().clone();
                copy.apply(seat, &buy).unwrap();
                let balances = choice::balances(&original);
                let mut runs = choice::paired(&original, &stock_status, &expanded, &one_status);
                assert_eq!(runs.len(), 14);
                let mut selected = vec![];
                let (search, decisions, mut observed, checks) =
                    choice::search(&original, &expanded, &profile, &mut selected);
                for mut trial in selected {
                    trial["branch"] = json!(branch);
                    purchases.push(trial);
                }
                observed["branch"] = json!(branch);
                let expected = match (seed, seat, branch) {
                    (100123, 1, _) => 2,
                    (100139, 0, "blocked") => 1,
                    _ => 0,
                };
                assert_eq!(checks.len(), expected);
                for mut check in checks {
                    check["branch"] = json!(branch);
                    steps.push(check);
                }
                continuation.push(observed);
                assert_eq!(
                    decisions.len(),
                    search["observations"]
                        .as_array()
                        .unwrap()
                        .iter()
                        .filter(|o| !o["trials"].as_array().unwrap().is_empty())
                        .count()
                );
                for decision in &decisions {
                    let trials = decision["trials"].as_array().unwrap();
                    assert_eq!(trials.len(), 16);
                    for (i, row) in trials.iter().enumerate() {
                        assert_eq!(row["mask"], i / 2);
                        assert_eq!(row["variant"], ["V0", "V1"][i % 2]);
                        assert_eq!(
                            row["proofs"].as_array().unwrap().len(),
                            row["steps"].as_array().unwrap().len()
                        );
                    }
                }
                accord.push(json!({"branch":branch, "decisions":decisions}));
                assert_eq!(search["origin"], runs[0]["steps"][0]["before"]);
                assert!(search["observations"].as_array().unwrap().len() <= 80);
                let (at, paid_status) = super::order_status(&mut expanded, &buy);
                assert_eq!(at, n);
                assert_eq!(
                    Fingerprint::of(&copy, seat),
                    Fingerprint::of(expanded.game(), seat)
                );
                let deploy: Action = serde_json::from_value(w[branch]["deploy"].clone()).unwrap();
                runs.extend(choice::phase("paid", &expanded, &paid_status));
                assert_eq!(runs.len(), 21);
                let audits = choice::take_audits(&mut runs);
                assert_eq!(audits.len(), 9);
                earned.push(json!({"branch":branch, "search":search, "audits":audits}));
                choices.push(
                    json!({"branch":branch, "trials":runs, "reason":null,"balances":balances}),
                );
                // Check the two broken dependencies *after* observing a paid
                // birth. Neither attribution nor the control's clone advises
                // the script. Use successful log positions as local step IDs.
                verify_dependencies(&occupied, &original, &expanded, &copy, &buy, &deploy);
                assert_eq!(
                    order(&mut expanded, &deploy),
                    w[branch]["deploy_index"].as_u64().unwrap() as usize
                );
                let end = Fingerprint::of(expanded.game(), seat);
                assert_eq!(format!("{:016x}", end.log), w[branch]["log"]);
                check_refusal_mask(&original, &buy);
                purchase_alias::check(&original, &buy, seed, branch);
                comparisons.push(json!({"branch":branch, "stock_len":n,
                    "before":format!("{:016x}",Fingerprint::of(original.game(),seat).game),
                    "after":format!("{:016x}",end.game)}));
            }
        } else {
            assert_eq!(result["result"], "terrain");
            for branch in ["blocked", "open"] {
                trials.push(json!({"branch":branch, "setup":[], "trial":null}));
                earned.push(json!({"branch":branch, "search":null, "audits":[]}));
                accord.push(json!({"branch":branch, "decisions":[]}));
                continuation.push(json!({"branch":branch,"observations":[],"trials":[]}));
                choices
                    .push(json!({"branch":branch, "trials":[], "reason":"terrain","balances":[]}));
            }
        }
        assert_eq!(trials.len(), 2);
        assert_eq!(choices.len(), 2);
        assert_eq!(earned.len(), 2);
        assert_eq!(accord.len(), 2);
        assert_eq!(continuation.len(), 2);
        assert_eq!(
            steps.len(),
            match (seed, seat) {
                (100123, 1) => 4,
                (100139, 0) => 1,
                _ => 0,
            }
        );
        assert_eq!(
            purchases.len(),
            if (seed, seat) == (100123, 0) { 12 } else { 0 }
        );
        eprintln!(
            "av2_purchase case {}",
            json!({"seed":seed,"seat":seat,"trials":purchases})
        );
        eprintln!(
            "av2_step case {}",
            json!({"seed":seed, "seat":seat, "checks":steps})
        );
        eprintln!(
            "av2_continuation case {}",
            json!({"seed":seed,"seat":seat,"branches":continuation})
        );
        eprintln!(
            "av2_accord case {}",
            json!({"seed":seed, "seat":seat, "branches":accord})
        );
        eprintln!(
            "av2_earned case {}",
            json!({"seed":seed, "seat":seat, "branches":earned})
        );
        eprintln!(
            "av2_choice case {}",
            json!({"seed":seed, "seat":seat, "branches":choices})
        );
        eprintln!(
            "av2_deployment case {}",
            json!({"seed":seed, "seat":seat, "prefix":prefix, "branches":trials})
        );
        eprintln!(
            "av2_narrow case {}",
            json!({"seed":seed,"seat":seat,"evidence":result,
            "prefix_len":prefix.len(),"comparisons":comparisons})
        );
        assert_eq!(
            result["result"],
            if seed == 100139 && seat == 1 {
                assert!(result["flats"].as_array().unwrap().is_empty());
                assert_eq!(result["hills"].as_array().unwrap().len(), 4);
                "terrain"
            } else {
                "deployed"
            }
        );
    }
}

// Hold the view, treasury, available orders and stock prefix fixed. The same
// public purchase must disappear solely because of the recorded C10 refusal.
fn check_refusal_mask(original: &Env, buy: &Action) {
    let menu = Restore::default();
    let pending = original.decision().unwrap();
    let mut refused = pending.turn.clone();
    assert!(!refused.refused.contains(buy));
    let mut offers = vec![];
    assert_eq!(menu.candidates(&pending, &mut offers), MenuOutcome::Ready);
    assert_eq!(offers.pop().as_ref(), Some(buy));
    assert_eq!(offers, original.candidates());
    refused.refused.push(buy.clone());
    let masked = DecisionCtx {
        turn: &refused,
        ..pending
    };
    offers.clear();
    assert_eq!(menu.candidates(&masked, &mut offers), MenuOutcome::Ready);
    assert_eq!(offers, original.candidates());
}

fn verify_dependencies(
    occupied: &civvis::game::Game,
    stock: &Env,
    restored: &Env,
    matched: &civvis::game::Game,
    buy: &Action,
    deploy: &Action,
) {
    use civvis_ttm::lab::attribution::{links, Lineage};
    use std::collections::BTreeMap;

    let seat = stock.decision().unwrap().seat;
    let vacant = stock.game();
    let paid = restored.game();
    let clearance = vacant.log.len() as u64;
    let purchase = paid.log.len() as u64;
    assert_eq!(clearance, occupied.log.len() as u64 + 1);
    assert_eq!(purchase, clearance + 1);

    let mut cleared = Lineage::default();
    cleared.observe(occupied, vacant, seat, clearance);
    assert_eq!(
        links(buy, vacant, occupied, &cleared, &Lineage::default(), seat),
        BTreeMap::from([("center", Some(clearance))])
    );
    let mut bought = cleared.clone();
    bought.observe(vacant, paid, seat, purchase);
    assert_eq!(
        links(deploy, paid, vacant, &bought, &cleared, seat),
        BTreeMap::from([("birth", Some(purchase))])
    );
    // The same birth on both sides is provenance, never a divergent cause.
    let mut replayed = cleared;
    replayed.observe(vacant, matched, seat, purchase);
    assert!(links(deploy, paid, matched, &bought, &replayed, seat).is_empty());
}

fn shared(stock: &mut Env, one: &mut Env, entry: &Value) -> (usize, Action) {
    let a: Action = serde_json::from_value(entry.clone()).unwrap();
    let index = order(stock, &a);
    assert_eq!(index, order(one, &a));
    matched(stock, one);
    (index, a)
}

fn matched(stock: &Env, one: &Env) {
    let a = stock.decision().unwrap();
    let b = one.decision().unwrap();
    assert_eq!((a.seat, a.turn, a.cfg), (b.seat, b.turn, b.cfg));
    assert_eq!(
        Fingerprint::of(a.game, a.seat),
        Fingerprint::of(b.game, b.seat)
    );
    let before = stock.candidates();
    let after = one.candidates();
    assert!(after.starts_with(before));
    assert!(after.len() <= before.len() + 1 && after.len() <= b.cfg.k_max);
}

#[derive(Default)]
struct Restore {
    stock: DominationMenu,
    active: AtomicU8,
}

impl Restore {
    // Fork copies the pending decision and shares the profile. Run just one
    // continuation at a time on this profile. Its other forks stay parked.
    fn with_mask<T>(&self, mask: u8, play: impl FnOnce() -> T) -> T {
        assert!(mask < 8);
        struct Clear<'a>(&'a AtomicU8);
        impl Drop for Clear<'_> {
            fn drop(&mut self) {
                self.0.store(0, Ordering::Relaxed);
            }
        }
        // Bit 3 distinguishes the all-off trial from a passive or old fork.
        self.active
            .compare_exchange(0, 8 | mask, Ordering::Relaxed, Ordering::Relaxed)
            .unwrap();
        let _clear = Clear(&self.active);
        play()
    }
}

impl MenuSource for Restore {
    fn wants_view(&self) -> bool {
        true
    }
    fn auto_single(&self) -> bool {
        self.stock.auto_single()
    }
    fn auto_actions(&self, ctx: &DecisionCtx<'_>) -> Vec<Action> {
        self.stock.auto_actions(ctx)
    }
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        let result = self.stock.candidates(ctx, out);
        if result == MenuOutcome::Ready
            && out.first() == Some(&Action::EndTurn)
            && ctx.turn.orders < ctx.cfg.order_cap
        {
            // Fixed treatment for any one-city decision. No witness, actor,
            // true-state eligibility, or post-application result is an input.
            let view = ctx.view.expect("V1 requires the player's view");
            // Faith building purchases also appear in CIVVIS's empire
            // block. Keep the original Warrior-only opening byte-identical.
            let families = if view.turn <= 17 {
                ActionFamilies::PURCHASES
            } else {
                ActionFamilies::PURCHASES | ActionFamilies::EMPIRE
            };
            let public = view.legal_actions_within(ctx.seat, families);
            for order in public {
                // Keep the entire registered opening unchanged. Only the passive
                // continuation reaches later turns in this test profile.
                let allowed = if view.turn <= 17 {
                    matches!(&order, Action::Buy { unit, formation: 0, currency, .. }
                        if unit.as_str() == "warrior" && currency == "gold")
                } else {
                    matches!(
                        &order,
                        Action::Buy { .. }
                            | Action::BuyPlot { .. }
                            | Action::BuyBuilding { .. }
                            | Action::BuyDistrict { .. }
                    )
                };
                if allowed
                    && out.len() < ctx.cfg.k_max
                    && !ctx.turn.refused.contains(&order)
                    && !out.contains(&order)
                {
                    out.push(order);
                }
            }
            let mask = self.active.load(Ordering::Relaxed) & 7;
            if mask != 0 && ctx.turn.orders >= 2 {
                for order in accord_offers::additions(view, ctx.seat, mask) {
                    if out.len() < ctx.cfg.k_max
                        && !ctx.turn.refused.contains(&order)
                        && !out.contains(&order)
                    {
                        out.push(order);
                    }
                }
            }
        }
        result
    }
}
