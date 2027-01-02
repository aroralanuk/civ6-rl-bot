#![cfg(feature = "v2-lab")]

use std::collections::BTreeSet;

use civvis::action_space::{kind_name, KINDS};
use civvis::game::Action;
use civvis_ttm::lab::{
    handler,
    interventions::{classify, historical_purchase_excludes, Group, Projection, Switch},
    Handler,
};
use serde_json::json;

const COVERAGE: &str =
    include_str!("../../../results/action_v2/families-992b59c6b868/coverage.csv");

// Serde ignores unused fields. Share dummy operands across kinds so the CSV
// supplies the inventory and the pin supplies the constructors, with no game.
fn fixture(tag: &str) -> Action {
    let mut fields = json!({
        "type": tag, "item": {"unit": "warrior"}, "offer": {}, "request": {},
        "thermonuclear": false, "to": [1, 0], "target": [1, 0],
        "site": [0, 0], "source": [0, 0], "pos": [0, 0],
    });
    for key in [
        "unit",
        "other",
        "from",
        "city",
        "player",
        "gold",
        "deal",
        "votes",
        "spy",
        "with",
        "target_unit",
    ] {
        fields[key] = json!(1);
    }
    for key in [
        "improvement",
        "product",
        "building",
        "district",
        "tech",
        "civic",
        "casus_belli",
        "promise",
        "resolution",
        "choice",
        "mission",
        "promotion",
        "dedication",
        "government",
        "policy",
        "kind",
        "belief",
        "society",
        "governor",
        "follower",
        "founder",
        "ore",
    ] {
        fields[key] = json!("fixture");
    }
    // Three field names have different types depending on the action.
    match tag {
        "buy" => fields["unit"] = json!("warrior"),
        "upgrade" => fields["to"] = json!("swordsman"),
        "move_product" => fields["to"] = json!(2),
        "propose_joint_war" => fields["target"] = json!(2),
        _ => {}
    }
    serde_json::from_value(fields).unwrap_or_else(|err| panic!("{tag}: {err}"))
}

#[test]
fn every_typed_action_and_wire_code_matches_the_inventory() {
    use Projection::*;

    let mut rows = COVERAGE.lines();
    assert!(rows.next().unwrap().starts_with("tag,variant,group,"));
    let mut seen = BTreeSet::new();
    for row in rows {
        let mut cols = row.split(',');
        let tag = cols.next().unwrap();
        let variant = cols.next().unwrap();
        let code = cols.next().unwrap();
        assert!(seen.insert(tag), "duplicate {tag}");

        let action = fixture(tag);
        assert_eq!(
            format!("{action:?}").split_whitespace().next(),
            Some(variant)
        );
        assert_eq!(kind_name(&action), tag);
        assert_eq!(json!(action)["type"], tag);
        let group = classify(&action);
        assert_eq!(json!(group), code, "{tag}");
        assert_eq!(serde_json::from_value::<Group>(json!(code)).unwrap(), group);
        assert_eq!(
            historical_purchase_excludes(&action),
            matches!(tag, "buy" | "buy_building"),
            "{tag}"
        );

        for switch in Switch::ALL {
            let expected = match tag {
                _ if json!(switch) != code => Keep,
                "produce" => CheckProduction,
                "move" => Keep,
                "move_to" => OfferedSteps,
                _ => Exclude,
            };
            assert_eq!(
                switch.project_exclusion(&action),
                expected,
                "{tag} {switch:?}"
            );
        }
    }
    assert_eq!(seen.len(), 88);
    assert_eq!(seen, BTreeSet::from(KINDS));
}

#[test]
fn only_the_ten_strategic_groups_are_switches() {
    assert!(matches!(
        handler("interventions").unwrap(),
        Handler::Pending(29)
    ));
    assert_eq!(
        json!(Switch::ALL),
        json!(["G", "P", "Q", "Mv", "Gv", "T", "Bp", "Fm", "Dp", "O"])
    );
    for (action, expected) in [
        (Action::DeclareWar { player: 1 }, Group::FixedTactical),
        (Action::KeepCity { city: 1 }, Group::Mandatory),
        (Action::RazeCity { city: 1 }, Group::Mandatory),
        (Action::LiberateCity { city: 1 }, Group::Mandatory),
        (Action::EndTurn, Group::End),
    ] {
        assert_eq!(classify(&action), expected);
        assert!(serde_json::from_value::<Switch>(json!(expected)).is_err());
        for switch in Switch::ALL {
            assert_eq!(switch.project_exclusion(&action), Projection::Keep);
        }
    }
}
