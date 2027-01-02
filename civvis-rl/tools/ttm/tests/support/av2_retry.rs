//! A paired V1 check at the blocked replan. The decision and complete
//! proposal come from the original teacher, never from the scorer.
use super::{run, Env, Restore, Settings, Status, Study, Teacher};
use civvis_ttm::lab::executor::RetryPrefix;
use serde_json::{json, Value};

pub(super) fn deny(source: &Env, pending: &Status, extra: u8) {
    let teacher = Teacher::new(pending.seat.unwrap(), true, Settings::observed(extra)).unwrap();
    assert!(teacher
        .retry_fixture(source, pending, RetryPrefix::Stop)
        .is_err());
}

pub(super) fn compare(
    source: &Env,
    pending: &Status,
    profile: &Restore,
    mask: u8,
    controls: [&Value; 3],
) {
    let [stop, scout, full] = controls;
    let check = |prefix, control: &Value| {
        let mut trial = profile.with_mask(mask, || {
            run(
                source,
                pending,
                "V1",
                Settings::observed(1),
                Study::Retry { mask, prefix },
            )
        });
        trial["phase"] = json!("expanded");
        let report = &trial["report"];
        let expected = &control["report"];
        let steps = control["steps"].as_array().unwrap();
        let index = steps.len() - 1;
        assert_eq!(steps[index]["selection"]["synthetic"], true);
        for key in ["steps", "payments", "proofs"] {
            assert_eq!(
                &trial[key].as_array().unwrap()[..index],
                &control[key].as_array().unwrap()[..index]
            );
        }
        for key in ["before", "menu"] {
            assert_eq!(trial["steps"][index][key], steps[index][key]);
        }
        let frames = trial["frames"].as_array().unwrap();
        assert_eq!(frames.len(), 2);
        for (i, frame) in frames.iter().enumerate() {
            assert_eq!(frame["overflow"], false);
            let entries = expected["ledger"]
                .as_array()
                .unwrap()
                .iter()
                .filter(|e| e["plan"] == i + 1 && e["status"] != "synthetic")
                .map(|e| &e["action"])
                .collect::<Vec<_>>();
            let requests = frame["requests"].as_array().unwrap();
            assert_eq!(
                requests.iter().map(|r| &r["action"]).collect::<Vec<_>>(),
                entries
            );
            assert!(requests.iter().all(|r| r["target"].is_null()));
        }
        let ledger = report["ledger"].as_array().unwrap();
        let original = expected["ledger"].as_array().unwrap();
        let repeat = original.iter().position(|e| e["plan"] == 2).unwrap();
        assert_eq!(ledger[..=repeat], original[..=repeat]);
        assert_eq!(ledger[repeat]["status"], "prevented");
        assert_eq!(ledger[repeat]["action"], ledger[3]["action"]);
        assert_eq!(ledger[3]["status"], "refused");
        let proposals = |entries: &[Value]| {
            entries
                .iter()
                .filter(|d| d["status"] != "synthetic")
                .map(|d| json!([d["plan"], d["offset"], d["action"]]))
                .collect::<Vec<_>>()
        };
        assert_eq!(proposals(ledger), proposals(original));
        assert_eq!(report["rollbacks"], 2);
        assert_eq!(report["commits"], 0);
        assert_eq!(report["prevented"], 1);
        assert_eq!(report["plans"], 2);
        assert!(trial["steps"].as_array().unwrap()[index..].iter().all(|s| {
            let selected = &s["selection"];
            selected["synthetic"] == true
                || (selected["plan"] == 2
                    && selected["offset"] == 1
                    && s["action"] == ledger[repeat + 1]["action"])
        }));
        trial
    };
    let a = check(RetryPrefix::Stop, stop);
    let b = check(RetryPrefix::Scout, scout);
    let c = check(RetryPrefix::Full, full);
    eprintln!(
        "av2_retry case {}",
        json!({"view":stop["steps"][0]["before"]["view"],"turn":source.game().turn,
          "mask":mask,"stop":a,"scout":b,"full":c})
    );
}

pub(super) fn unoffered(
    source: &Env,
    pending: &Status,
    profile: &Restore,
    mask: u8,
    control: &Value,
) {
    let mut trial = profile.with_mask(mask, || {
        run(
            source,
            pending,
            "V1",
            Settings::observed(1),
            Study::Retry {
                mask,
                prefix: RetryPrefix::Stop,
            },
        )
    });
    trial["phase"] = json!("expanded");
    assert_eq!(trial["report"]["ledger"][3]["status"], "unoffered");
    assert_eq!(trial["report"]["prevented"], 1);
    assert!(trial
        .as_object_mut()
        .unwrap()
        .remove("work")
        .unwrap()
        .is_null());
    trial.as_object_mut().unwrap().remove("frames").unwrap();
    assert_eq!(&trial, control);
}

// Audit only. The compact owned-unit record omits both tile and charges.
pub(super) fn work(a: &super::Attempt) -> Value {
    let super::Action::Improve { unit, .. } = a.action else {
        unreachable!()
    };
    let u = &a.before.units[&unit];
    let pos = u.pos;
    let city = a.before.map.tiles[&pos].owner_city;
    assert_eq!(city, a.after.map.tiles[&pos].owner_city);
    let snapshot = |g: &super::Game| {
        json!({"improvement":g.map.tiles[&pos].improvement,
        "charges":g.units.get(&unit).map(|x|x.charges)})
    };
    json!({"unit":unit,"pos":pos,"owner_city":city,
        "before":snapshot(&a.before),"after":snapshot(&a.after)})
}
