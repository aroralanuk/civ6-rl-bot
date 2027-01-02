//! The normal tests use synthetic roles and stop before any Game exists.
#![cfg(feature = "v2-lab")]

#[path = "support/av2_fixture_clock.rs"]
mod av2_fixture_clock;

use std::io::{self, Write};

use civvis_env::config::SeatKind::{Basic, Random};
use civvis_ttm::lab::{
    handler,
    interventions::controls,
    protocol::{digest, sha256, CaseKey, Confirmation, Roles, Split, Study, BASE, PIN},
    Handler, Result,
};
use serde_json::{json, Value};

fn synthetic() -> Split {
    Split {
        schema: "av2.split/1".into(),
        base: BASE.into(),
        pin: PIN.into(),
        roles: Roles {
            screen1: (760_100..760_112).collect(),
            ..Default::default()
        },
        confirmation: Confirmation {
            state: "HOLD".into(),
            digest: None,
        },
        policy_sha256: sha256(b"synthetic policy"),
        exclusions_sha256: sha256(b"synthetic exclusions"),
    }
}

#[test]
fn plan_matches_both_ordered_python_panels_without_starts() -> Result<()> {
    assert!(matches!(handler("interventions")?, Handler::Pending(29)));
    let split = synthetic();
    let mut keys = Vec::new();
    controls::plan(&split, |key| {
        key.authorize(&split)?;
        keys.push(key.clone());
        Ok(())
    })?;
    assert_eq!(keys.len(), 72);
    let expected: Value = serde_json::from_str(include_str!("fixtures/av2_screen1_keys.json"))?;
    let (basic, random) = keys.split_at(24);
    assert_eq!(expected["Basic"], digest(&basic)?);
    assert_eq!(expected["Random"], digest(&random)?);
    for (i, key) in keys.iter().enumerate() {
        let (opp, turns, index, replicate) = if i < 24 {
            (Basic, 250, i, 0)
        } else {
            (Random, 100, (i - 24) / 2, (i % 2) as u64)
        };
        assert_eq!(key.study, Study::Screen1);
        assert_eq!(
            (key.opp, key.max_turns, key.replicate),
            (opp, turns, replicate)
        );
        assert_eq!(key.seed, split.roles.screen1[index / 2]);
        assert_eq!(key.seat, index % 2);
        assert!(key.fog_honest);
        assert_eq!(key.free_cities, Basic);
        let word = (0xb1_u64 << 56) | (key.seed << 8) | ((key.seat as u64) << 4) | replicate;
        let salt = if opp == Basic {
            0
        } else {
            word ^ key.seed ^ (1 - key.seat as u64)
        };
        assert_eq!(key.opponent_seed_salt, salt);
    }
    Ok(())
}

#[test]
fn malformed_allocations_are_rejected_before_visiting_any_key() {
    for fault in [
        "short",
        "extra",
        "duplicate",
        "order",
        "range",
        "overlap",
        "pin",
    ] {
        let mut split = synthetic();
        let maps = &mut split.roles.screen1;
        match fault {
            "short" => maps.truncate(11),
            "extra" => maps.push(760_112),
            "duplicate" => maps[11] = maps[10],
            "order" => maps.swap(10, 11),
            "range" => maps[11] = 770_000,
            "overlap" => split.roles.screen2.push(maps[11]),
            _ => split.pin.clear(),
        }
        assert!(controls::plan(&split, |_| panic!("visited a key with {fault}")).is_err());
    }
}

#[test]
fn stream_requires_campaign_admission_before_calling_the_gate() {
    // A regular file can never contain split.json. No campaign is consulted.
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("Cargo.toml");
    let (mut markers, mut rows) = (Vec::new(), Vec::new());
    assert!(controls::stream(
        &root,
        |_| panic!("gate reached without campaign admission"),
        &mut markers,
        &mut rows,
    )
    .is_err());
    assert!(markers.is_empty() && rows.is_empty());
}

#[test]
fn rehearsal_stops_at_the_first_failed_callback() {
    let mut count = 0;
    let err = controls::plan(&synthetic(), |key| {
        count += 1;
        if count == 26 {
            assert_eq!((key.opp, key.seat, key.replicate), (Random, 0, 1));
            return Err("unreserved replicate".into());
        }
        Ok(())
    })
    .unwrap_err();
    assert_eq!(err.to_string(), "unreserved replicate");
    assert_eq!(count, 26);
}

fn engineering_key(i: usize) -> CaseKey {
    let (opp, seat, replicate) = if i < 2 {
        (Basic, i, 0)
    } else {
        (Random, (i - 2) / 2, (i % 2) as u64)
    };
    let seed = 100_123;
    let word = (0xb1_u64 << 56) | (seed << 8) | ((seat as u64) << 4) | replicate;
    CaseKey {
        study: Study::Engineering,
        seed,
        seat,
        fog_honest: true,
        replicate,
        opponent_seed_salt: if opp == Basic {
            0
        } else {
            word ^ seed ^ (1 - seat as u64)
        },
        opp,
        free_cities: Basic,
        max_turns: 3,
    }
}

fn marker(key: &CaseKey) -> String {
    format!(
        "av2_screen_controls start {{\"key\":{},\"arm\":\"N\"}}\n",
        serde_json::to_string(key).unwrap()
    )
}

#[test]
fn denied_gate_never_marks_or_resets() {
    let (mut markers, mut rows) = (Vec::new(), Vec::new());
    let mut calls = 0;
    let err = controls::engineering_fixture(
        |key| {
            assert_eq!(key, &engineering_key(0));
            calls += 1;
            Err("no reservation".into())
        },
        &mut markers,
        &mut rows,
    )
    .unwrap_err();
    assert_eq!(err.to_string(), "no reservation");
    assert_eq!(calls, 1);
    assert!(markers.is_empty() && rows.is_empty());
}

#[test]
fn failed_marker_flush_stops_before_reset() {
    struct Reject(Vec<u8>);
    impl Write for Reject {
        fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
            self.0.write(bytes)
        }
        fn flush(&mut self) -> io::Result<()> {
            Err(io::Error::other("marker failed"))
        }
    }
    let mut markers = Reject(Vec::new());
    let mut rows = Vec::new();
    let mut calls = 0;
    let err = controls::engineering_fixture(
        |key| {
            assert_eq!(key, &engineering_key(0));
            calls += 1;
            Ok(())
        },
        &mut markers,
        &mut rows,
    )
    .unwrap_err();
    assert_eq!(err.to_string(), "marker failed");
    assert_eq!(calls, 1);
    assert_eq!(markers.0, marker(&engineering_key(0)).as_bytes());
    assert!(rows.is_empty());
}

// Forward each complete line at flush time so a failed run still accounts
// for attempted starts. Only the test log adds a tag to the raw JSONL rows.
#[derive(Default)]
struct Log {
    prefix: &'static str,
    pending: Vec<u8>,
    lines: Vec<String>,
}

impl Write for Log {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        self.pending.write(bytes)
    }

    fn flush(&mut self) -> io::Result<()> {
        let line = String::from_utf8(std::mem::take(&mut self.pending)).unwrap();
        assert!(line.ends_with('\n') && line.lines().count() == 1);
        let mut log = io::stderr().lock();
        write!(log, "{}{line}", self.prefix)?;
        log.flush()?;
        self.lines.push(line);
        Ok(())
    }
}

#[test]
#[ignore = "requires six separately reserved engineering N starts on public seed 100123"]
fn engineering_native_controls() -> Result<()> {
    let mut markers = Log::default();
    let mut rows = Log {
        prefix: "av2_screen_controls case ",
        ..Default::default()
    };
    let mut calls = 0;
    controls::engineering_fixture(
        |key| {
            assert!(calls < 6);
            assert_eq!(key, &engineering_key(calls));
            calls += 1;
            Ok(())
        },
        &mut markers,
        &mut rows,
    )?;
    assert_eq!((calls, markers.lines.len(), rows.lines.len()), (6, 6, 6));
    assert!(markers.pending.is_empty() && rows.pending.is_empty());
    for (i, line) in rows.lines.iter().enumerate() {
        let key = engineering_key(i);
        assert_eq!(markers.lines[i], marker(&key));
        let row: Value = serde_json::from_str(line)?;
        assert_eq!(row.as_object().unwrap().len(), 4);
        assert_eq!(row["key"], json!(key));
        assert_eq!(row["native"]["turn"], 4);
        assert_eq!(row["native_detail"]["id"], "N");
        assert_eq!(row["native_detail"]["turns"], 3);
        let events = row["events"].as_array().unwrap();
        assert_eq!(events.len(), 7);
        let detail = serde_json::from_value(row["native_detail"].clone())?;
        av2_fixture_clock::check(events, &detail);
        for (j, e) in events.iter().enumerate() {
            assert_eq!(e["key"], row["key"]);
            assert_eq!(e["arm"], "N");
            assert_eq!(e["sequence"], j);
            assert_eq!(e["status"], if j == 6 { "terminal" } else { "ai_batch" });
            if j > 0 {
                assert_eq!(e["before"], events[j - 1]["after"]);
            }
        }
    }
    Ok(())
}
