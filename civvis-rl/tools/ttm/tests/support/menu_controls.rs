//! Exercise the actual menu sources on the executor's existing observed war
//! fixture. All altered boards below are disposable copies of that one start.
use civvis::game::{Action, Game};
use civvis::name::Name;
use civvis_domination::menu::{domination_profile, DominationMenu};
use civvis_env::config::SeatKind::Basic;
use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource, TurnState};
use civvis_env::trace::Offer;
use civvis_ttm::lab::executor::{check_initial_position, offered_labels};
use civvis_ttm::lab::interventions::menu::MenuControl;
use civvis_ttm::lab::native::Fingerprint;
use civvis_ttm::lab::supplements::Offers;
use serde_json::Value;

fn candidates(source: &dyn MenuSource, ctx: &DecisionCtx<'_>) -> Vec<Action> {
    let mut orders = vec![];
    assert_eq!(source.candidates(ctx, &mut orders), MenuOutcome::Ready);
    orders
}

pub(super) fn verify(game: &Game, city: u32) {
    let plan: Value = serde_json::from_str(include_str!("../fixtures/av2_screen1.json")).unwrap();
    let turn = TurnState {
        turn: game.turn,
        ..Default::default()
    };
    let mut capture = game.clone();
    capture.cities.get_mut(&city).unwrap().captured_from = Some(1);
    let mut without_civic = game.clone();
    without_civic.players[0].civics.clear();
    let initial = Fingerprint::of(game, 0);
    check_initial_position(&initial, game, 0).unwrap();
    assert!(check_initial_position(&initial, &without_civic, 0).is_err());
    let oligarchy = Action::Government {
        government: Name::new("oligarchy"),
    };
    let mut n = 0;
    for (label, treatment) in plan["variants"].as_object().unwrap() {
        if treatment["profile"] == "U" {
            continue;
        }
        n += 1;
        let control: MenuControl = serde_json::from_value(treatment.clone()).unwrap();
        let cfg = control.template(Basic).unwrap();
        let profile = control.profile();
        let menu = profile.menu.as_ref();
        let full = treatment["profile"] == "F";
        let stock = if full {
            Offers::F.profile()
        } else {
            domination_profile(Default::default(), Default::default())
        };
        let ctx = DecisionCtx {
            game,
            view: Some(game),
            seat: 0,
            cfg: &cfg,
            turn: &turn,
        };
        let original = candidates(stock.menu.as_ref(), &ctx);
        assert_eq!(original[0], Action::EndTurn);
        assert_eq!(candidates(menu, &ctx), original, "{label}");
        let offer = Offer {
            view: Some(Box::new(game.clone())),
            turn: turn.clone(),
            menu: original.clone(),
        };
        let aliases = offered_labels(
            treatment["profile"].as_str().unwrap(),
            if full { "none" } else { "DominationEncoder" },
            &cfg,
            &offer,
        )
        .unwrap();
        if full {
            assert_eq!(aliases, None, "{label}");
            assert!(offered_labels("F", "DominationEncoder", &cfg, &offer).is_err());
        } else {
            assert_eq!(aliases.unwrap().len(), original.len().min(cfg.k_max));
            assert!(offered_labels("M", "none", &cfg, &offer).is_err());
        }
        let issued = original
            .iter()
            .find(|a| !matches!(a, Action::EndTurn | Action::Produce { .. }))
            .unwrap();
        let refused = TurnState {
            orders: 1,
            refused: vec![issued.clone()],
            ..turn.clone()
        };
        let expected: Vec<_> = original
            .iter()
            .filter(|a| treatment["mask_refused"] == false || *a != issued)
            .cloned()
            .collect();
        assert_eq!(
            candidates(
                menu,
                &DecisionCtx {
                    turn: &refused,
                    ..ctx
                }
            ),
            expected,
            "{label}"
        );
        assert_eq!(refused.refused.as_slice(), std::slice::from_ref(issued));
        // Clearing C10 for candidate filtering cannot undo M's queue rule.
        let produced = TurnState {
            produced: vec![city],
            ..refused
        };
        let queued = candidates(
            menu,
            &DecisionCtx {
                turn: &produced,
                ..ctx
            },
        );
        let production = |a: &Action| matches!(a, Action::Produce {city: id, ..} if *id == city);
        assert!(original.iter().any(production));
        assert_eq!(queued.iter().any(production), full, "{label}");
        assert_eq!(
            queued.contains(issued),
            treatment["mask_refused"] == false,
            "{label}"
        );

        for orders in [63, 64, 127, 128] {
            let at = TurnState {
                orders,
                ..turn.clone()
            };
            let choices = candidates(menu, &DecisionCtx { turn: &at, ..ctx });
            if treatment["cap"]
                .as_u64()
                .is_some_and(|cap| u64::from(orders) >= cap)
            {
                assert_eq!(choices, [Action::EndTurn], "{label}");
            } else {
                assert_eq!(choices, original, "{label}");
            }
            let mandatory = DecisionCtx {
                game: &capture,
                view: Some(&capture),
                turn: &at,
                ..ctx
            };
            assert_eq!(
                candidates(menu, &mandatory),
                [Action::KeepCity { city }],
                "{label}"
            );
        }

        // Only the board behind the fixed decision view changes. F must
        // preview on the view, M retains the legacy automation contract.
        let preview = DominationMenu::default();
        let changed = DecisionCtx {
            game: &without_civic,
            ..ctx
        };
        let normal = preview.auto_actions(&ctx);
        let other = preview.auto_actions(&changed);
        assert!(normal.contains(&oligarchy) && !other.contains(&oligarchy));
        if treatment["automation"] == true {
            assert_eq!(menu.auto_actions(&ctx), normal, "{label}");
            assert_eq!(
                menu.auto_actions(&changed),
                if full { normal } else { other },
                "{label}"
            );
        } else {
            assert!(
                menu.auto_actions(&ctx).is_empty() && menu.auto_actions(&changed).is_empty(),
                "{label}"
            );
        }
    }
    assert_eq!(n, 36);
}
