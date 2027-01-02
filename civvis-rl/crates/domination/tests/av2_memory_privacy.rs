//! A real sighting on one guarded engineering start. The conditional
//! Hungarian levy bonus makes a hidden field observable if C6 uses it.
#![cfg(feature = "testing")]

use civvis::game::{Action, Game};
use civvis::hex::{axial_to_offset, canon};
use civvis_domination::menu::domination_profile;
use civvis_env::config::EnvConfig;
use civvis_env::layout::{split_rows, BatchBuffers, BatchSpec};
use civvis_env::plugin::{DecisionCtx, MenuOutcome, TurnState};

fn encode(game: &Game, cfg: &EnvConfig) -> (Vec<Action>, BatchBuffers) {
    let profile = domination_profile(Default::default(), Default::default());
    let view = game.player_decision_view(0);
    let ctx = DecisionCtx {
        game,
        view: Some(&view),
        seat: 0,
        cfg,
        turn: &TurnState {
            turn: game.turn,
            orders: 2,
            ..Default::default()
        },
    };
    let mut menu = Vec::new();
    assert_eq!(profile.menu.candidates(&ctx, &mut menu), MenuOutcome::Ready);
    assert!(!menu.is_empty() && menu.len() <= cfg.k_max);
    let spec = BatchSpec {
        num_envs: 1,
        players: game.players.len(),
        k_max: cfg.k_max,
        obs: profile.encoder.spec(cfg),
    };
    let mut output = BatchBuffers::new(&spec);
    let row = split_rows(output.as_mut(), &spec).unwrap().pop().unwrap();
    profile.encoder.encode(&ctx, &menu, row.obs);
    (menu, output)
}

#[test]
fn remembered_strength_uses_only_public_unit_attributes() {
    let cfg = EnvConfig::micro_duel();
    eprintln!("av2_memory_privacy start 100123 fixture");
    let mut game = cfg.build(100123).unwrap();
    game.set_fog_memory(true);
    game.set_war_ledger(false);
    let [own, rival] = [0, 1].map(|seat| {
        game.units
            .values()
            .find(|u| u.owner == seat && u.kind == "warrior")
            .unwrap()
            .id
    });
    let pos = game.units[&rival].pos;
    game.players[1].civ = "Hungary".into();
    game.players[0].met.insert(1);
    game.players[1].met.insert(0);
    game.at_war.insert((0, 1));
    game.host_observed = std::sync::Arc::new([pos].into());
    let tech = game.available_techs(0)[0];
    let mut levy = game.clone();
    levy.units.get_mut(&rival).unwrap().levied_from = Some(2);
    let mut corps = game.clone();
    corps.units.get_mut(&rival).unwrap().formation = 1;

    // Refresh on real successful actions. Remove the live differences once
    // out of sight, leaving only what the observer previously saw.
    for board in [&mut game, &mut levy, &mut corps] {
        board.apply(0, &Action::Research { tech }).unwrap();
        assert!(board.players[0].turn_units[&rival] == board.units[&rival]);
        assert!(board.player_decision_view(0).units[&rival]
            .levied_from
            .is_none());
        board.host_observed = Default::default();
        board.units.get_mut(&rival).unwrap().levied_from = None;
        board.units.get_mut(&rival).unwrap().formation = 0;
        board.apply(0, &Action::Fortify { unit: own }).unwrap();
        assert!(!board.player_decision_view(0).units.contains_key(&rival));
    }
    let raw = |g: &Game| {
        let v = g.player_decision_view(0);
        v.unit_strength(&v.players[0].turn_units[&rival], false)
    };
    assert!(
        raw(&levy) > raw(&game),
        "the unsanitized levy bonus must be active"
    );
    let (a, normal) = encode(&game, &cfg);
    let (b, private) = encode(&levy, &cfg);
    let (_, public) = encode(&corps, &cfg);
    let (q, r) = canon(pos, cfg.width);
    let (col, row) = axial_to_offset(q, r);
    let index = ((40 * cfg.height + row) * cfg.width + col) as usize;
    assert!(public.spatial[index] > normal.spatial[index] && normal.spatial[index] > 0.);
    assert_eq!(a, b);
    assert_eq!(normal.spatial[index], private.spatial[index]);
    assert!(
        normal == private,
        "another encoded value discloses a private levy"
    );
    assert_eq!(levy.players[0].turn_units[&rival].levied_from, Some(2));
}
