//! A surviving defender releases a reserve whose attack needs an approach.
use super::{
    av2_reserve, home, teacher, Edit, Feedback, Frame, Offer, Result, Script, Selection, Table,
    View,
};
use civvis::game::{Action, Game};

const BACKUP: u32 = 995;

struct Volley {
    script: Script,
    after_move: Option<Edit>,
    decisions: Vec<(String, Vec<Action>)>,
}

impl Table for Volley {
    fn offer(&self) -> Option<&Offer> {
        self.script.offer()
    }

    fn step(&mut self, choice: &Selection) -> Result<Feedback> {
        let offer = self.script.offer().unwrap();
        assert!(offer.refused.is_empty());
        for board in [&self.script.game, offer.view.game()] {
            let legal = board.legal_actions(0);
            assert!(
                offer.menu.iter().all(|a| legal.contains(a)),
                "{:?}",
                offer.menu
            );
        }
        self.decisions
            .push((offer.view.digest(), offer.menu.clone()));
        if matches!(offer.menu[choice.index], Action::Move { unit: BACKUP, .. }) {
            // Script consumes this only after apply succeeds, before both
            // immediate feedback and the next offer are observed.
            self.script.edit_first_success = self.after_move.take();
        }
        let feedback = self.script.step(choice)?;
        assert!(!feedback.refused);
        if let Some(next) = self.offer() {
            assert_eq!(feedback.after.digest(), next.view.digest());
        }
        Ok(feedback)
    }
}

pub(super) fn check(game: &Game, unit: u32, target: u32) {
    let mut staged = game.clone();
    let pos = staged.units[&target].pos;
    let center = staged.units[&BACKUP].pos;
    let start = staged
        .map
        .tiles
        .values()
        .find(|t| {
            staged.wdist(t.pos, center) == 1
                && staged.wdist(t.pos, pos) == 2
                && staged.unit_ids_at(t.pos).is_empty()
                && staged.rules.is_passable(t)
                && !staged.rules.is_water(t)
        })
        .expect("open land one step behind the city")
        .pos;
    staged.units.get_mut(&BACKUP).unwrap().pos = start;
    // A road lets the warrior pay for both entries with its normal moves.
    for tile in [start, center, pos] {
        staged.map.tiles.get_mut(&tile).unwrap().road = 1;
    }
    // Rebuild occupancy before pricing the first blow without the flanker.
    let live = av2_reserve::stage(&staged.player_decision_view(0), unit, target);
    let strike = Action::Attack { unit, target: pos };
    let approach = Action::Move {
        unit: BACKUP,
        to: center,
    };
    let finish = Action::Attack {
        unit: BACKUP,
        target: pos,
    };

    // finishing.rs proves the reserve on the original public board, while
    // the defender is still there. Its primary line projects a kill.
    let mut projection = View::observe(&live, 0).game().clone();
    let mut reserve = projection.clone();
    reserve.apply(0, &approach).unwrap();
    reserve.apply(0, &finish).unwrap();
    assert!(reserve.units.contains_key(&BACKUP));
    projection.apply(0, &strike).unwrap();
    assert!(!projection.units.contains_key(&target));
    let mut struck = live.clone();
    struck.apply(0, &strike).unwrap();
    let victim = &struck.units[&target];
    assert_eq!((victim.owner, victim.pos), (1, pos));
    assert!((1..live.units[&target].hp).contains(&victim.hp));
    assert!(struck.units[&unit].hp < live.units[&unit].hp);
    assert!(struck.player_can_see(0, pos));
    assert!(!struck.legal_actions(0).contains(&finish));
    let mut approached = struck.clone();
    approached.apply(0, &approach).unwrap();
    assert_eq!(approached.units[&BACKUP].pos, center);
    assert_eq!(approached.units[&target].hp, victim.hp);

    let edits: [(&str, Option<Edit>); 4] = [
        ("unchanged", None),
        ("gold", Some(|g| g.players[0].gold -= 1.)),
        ("food", Some(|g| home(g).food += 1.)),
        ("research", Some(|g| g.players[0].research_progress += 1.)),
    ];
    let menu = |order: &Action| vec![order.clone(), Action::EndTurn];
    let digest = |g: &Game| View::observe(g, 0).digest();
    let common = [
        (digest(&live), menu(&strike)),
        (digest(&struck), menu(&approach)),
    ];
    let clean = digest(&approached);
    let mut unexpected = Vec::new();
    for (name, edit) in edits {
        let mut proof = approached.clone();
        if let Some(change) = edit {
            change(&mut proof);
        }
        let finish_input = digest(&proof);
        assert_eq!(finish_input != clean, edit.is_some(), "{name}");
        proof.apply(0, &finish).unwrap();
        assert!(!proof.units.contains_key(&target));

        let mut table = Volley {
            script: Script::new(
                live.clone(),
                vec![menu(&strike), menu(&approach), menu(&finish)],
            ),
            after_move: edit,
            decisions: vec![],
        };
        let report = teacher(0)
            .observed_turn(&mut table, |_, _| {
                Frame::conditional(
                    vec![
                        (target, vec![strike.clone()]),
                        (target, vec![approach.clone(), finish.clone()]),
                    ],
                    [],
                )
            })
            .unwrap();
        // The first two inputs match across all arms. At the third decision
        // even the fallback must see the legal finish alongside EndTurn.
        assert!(table.decisions.starts_with(&common), "{name}: {report:?}");
        assert_eq!(
            table.decisions.get(2),
            Some(&(finish_input, vec![finish.clone(), Action::EndTurn])),
            "{name}: {report:?}"
        );
        assert_eq!(
            report.ledger[0].status, "roster_changed",
            "{name}: {report:?}"
        );
        assert_eq!((report.plans, report.commits, report.rollbacks), (1, 0, 1));
        assert_eq!((report.skipped_conditions, report.synthetic), (0, 1));
        assert!(table.offer().is_none());
        let mut expected = vec![strike.clone(), approach.clone()];
        if edit.is_none() {
            expected.push(finish.clone());
        }
        expected.push(Action::EndTurn);
        let survived = table.script.game.units.contains_key(&target);
        if table.script.taken != expected
            || survived != edit.is_some()
            || report.cancelled != u64::from(edit.is_some())
            || edit.is_some() && report.ledger[2].status != "cancelled"
        {
            unexpected.push((
                name,
                table.script.taken,
                survived,
                report.cancelled,
                report.ledger,
            ));
        }
    }
    assert!(
        unexpected.is_empty(),
        "unexpected reserve finishes: {unexpected:?}"
    );
}
