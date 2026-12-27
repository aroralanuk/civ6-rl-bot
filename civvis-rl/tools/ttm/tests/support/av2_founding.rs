//! Replay five matched, offered actions from the seat-1 F opening.
//! All probes use disposable clones and independently initialized teachers.
//! The audit can compare the recorded proposal to a fresh observation after
//! the Settler acts. The production menu and controller remain unchanged.
use civvis::ai::{player, AdvancedAi, Ai, BasicAi};
use civvis::game::{Action, Game};
use civvis_env::hash::{gameplay_hash, log_hash};
use civvis_ttm::lab::observed::{self, View};
use serde_json::json;

fn teacher() -> AdvancedAi {
    let mut ai = AdvancedAi::new();
    ai.set_fog_honest(true);
    ai
}

fn native(g: &Game) -> Vec<Action> {
    let mut clone = g.clone();
    let begin = clone.log.len();
    teacher().take_turn(&mut clone, 1);
    clone
        .log
        .since(begin)
        .map(|(seat, a)| {
            assert_eq!(*seat, 1);
            a.clone()
        })
        .collect()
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
    let mut evidence = vec![];
    for (i, pair) in states.iter().enumerate() {
        assert_eq!((g.current, g.turn), (1, 1));
        assert_eq!((gameplay_hash(&g), log_hash(&g)), *pair);
        let view = View::observe(&g, 1);
        if i >= 3 {
            let v = visible(&view);
            let one = ordinary(&g);
            let r = native(&g);
            let offered: Vec<_> = view
                .game()
                .legal_actions(1)
                .into_iter()
                .filter(|a| matches!(a, Action::Produce { .. }))
                .collect();
            evidence.push(json!({"after":i,"V":v,"ordinary":one,"native":r,"production":offered,
                "view":view.digest(),"game":format!("{:016x}",pair.0),"log":format!("{:016x}",pair.1)}));
        }
        if let Some(action) = prefix.get(i) {
            assert!(view.game().legal_actions(1).contains(action));
            g.apply(1, action).unwrap();
        }
    }
    eprintln!("av2_founding probe {}", json!(evidence));
    assert_eq!(
        evidence[0]["V"], evidence[0]["native"],
        "single observed frame versus native turn"
    );
}
