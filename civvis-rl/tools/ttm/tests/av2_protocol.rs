//! No Env, games or external data. The same fixtures are exported by v2lab init.
use std::fs;
use std::process::Command;

use civvis_env::config::SeatKind::{Basic, Random};
use civvis_ttm::lab::protocol::*;
use civvis_ttm::lab::runner::*;
use civvis_ttm::lab::{handler, Handler, Unavailable, COMMANDS};
use serde_json::{json, Value};

fn example() -> (Split, RunSpec) {
    // Permit synthetic records in a test build of an uncommitted tree. The CLI
    // must never rewrite its own build stamp this way.
    let mut build = BuildStamp::current().unwrap();
    build.clean = true;
    fixture(build).unwrap()
}

fn data(split: &Split, spec: &RunSpec) -> Vec<u8> {
    run_map(
        spec,
        split,
        spec.seeds[0],
        |_, _, _| Ok(Outcome::example()),
        &mut std::io::sink(),
    )
    .unwrap()
}

#[test]
fn split_requires_exact_pinned_public_custody() {
    let (split, _) = example();
    let mut doc = serde_json::to_value(&split).unwrap();
    let parse = |d: &Value| Split::parse(&serde_json::to_vec(d).unwrap());
    assert_eq!(parse(&doc).unwrap(), split);
    for (ptr, value) in [
        ("/schema", json!("av2.split/2")),
        ("/base", json!("a".repeat(40))),
        ("/pin", json!("a".repeat(40))),
        ("/exclusions_sha256", json!("A".repeat(64))),
        ("/policy_sha256", json!("f".repeat(63))),
        ("/roles/dev", json!([10000, 10000])),
        ("/roles/dev", json!([10001, 10000])),
        ("/roles/dev", json!(["10000"])),
        ("/roles/engineering", json!([20000])),
        ("/roles/engineering", json!([20100])),
        ("/roles/engineering", json!([800000])),
        ("/roles/fit", json!([774000])),
        (
            "/confirmation",
            json!({"state":"HOLD","digest":"a".repeat(64)}),
        ),
        ("/confirmation", json!({"state":"HOLD"})),
        ("/confirmation", json!({"state":"SEALED","digest":null})),
    ] {
        let mut bad = doc.clone();
        *bad.pointer_mut(ptr).unwrap() = value;
        assert!(parse(&bad).is_err(), "{ptr}: {bad}");
    }
    doc["confirmation"] = json!({"state":"SEALED","digest":"a".repeat(64)});
    assert!(parse(&doc).is_ok());
    doc["roles"]["H"] = json!([]);
    assert!(parse(&doc).is_err());
    doc["roles"].as_object_mut().unwrap().remove("H");
    doc["roles"]["screen1"] = json!([760001]);
    doc["roles"]["pilot"] = json!([760001]);
    assert!(parse(&doc).is_err());
    doc["roles"].as_object_mut().unwrap().remove("pilot");
    assert!(parse(&doc).is_err());
}

#[test]
fn registered_random_and_new_streams_match_section_six() {
    let mut case = CaseKey {
        study: Study::A,
        seed: 10000,
        seat: 1,
        fog_honest: true,
        replicate: 5,
        opponent_seed_salt: 5,
        opp: Random,
        free_cities: Basic,
        max_turns: 100,
    };
    assert_eq!(
        serde_json::to_value(&case).unwrap(),
        json!({
            "study":"A","seed":10000,"seat":1,"fog_honest":true,"replicate":5,
            "opponent_seed_salt":5,"opp":"Random","free_cities":"Basic","max_turns":100
        })
    );
    case.validate().unwrap();
    case.replicate = 6;
    case.opponent_seed_salt = 6;
    assert!(case.validate().is_err());
    case.seed = 760001;
    case.replicate = 1;
    for (study, domain) in [(Study::Screen1, 0xb1_u64), (Study::PilotA, 0xb2)] {
        case.study = study;
        case.opponent_seed_salt = ((domain << 56) | (760001 << 8) | 0x11) ^ 760001;
        case.validate().unwrap();
        case.seat = 0;
        assert!(case.validate().is_err());
        case.seat = 1;
    }
    case.max_turns = 250;
    assert!(case.validate().is_err());
    case.max_turns = 100;
    case.free_cities = Random;
    assert!(case.validate().is_err());
}

#[test]
fn pilot_studies_match_the_statistical_reader() {
    for (study, label) in [(Study::PilotA, "P-A"), (Study::PilotC, "P-C")] {
        assert_eq!(serde_json::to_value(study).unwrap(), json!(label));
    }
}

#[test]
fn run_commits_to_the_exact_python_ledger_allocation() {
    let (split, spec) = example();
    let mut value = serde_json::to_value(split).unwrap();
    value.sort_all_objects();
    let line = format!("{value}\n");
    assert_eq!(spec.split_sha256, sha256(line.as_bytes()));
}

#[test]
fn summary_power_round_trips_without_rounding() {
    let mut summary = Outcome::example().native;
    for n in 0..10000 {
        summary.power = [n as f64 / 100., n as f64 * 0.01];
        let restored: Summary =
            serde_json::from_slice(&serde_json::to_vec(&summary).unwrap()).unwrap();
        assert_eq!(restored.power, summary.power);
    }
}

#[test]
fn cap_draw_requires_exact_turn_and_terminal_snapshots_never_reopen() {
    let (split, spec) = example();
    let mut key = spec.keys(&split, spec.seeds[0]).unwrap()[0].clone();
    key.max_turns = 100;
    let mut result = Outcome::example();
    for arm in [&mut result.native, &mut result.ttm] {
        arm.turn = 101;
    }
    for detail in [&mut result.native_detail, &mut result.ttm_detail] {
        detail.turns = 100;
        for s in &mut detail.snapshots[..2] {
            s.at_risk = true;
            s.terminal = false;
        }
        detail.snapshots[2].at_risk = true;
        detail.snapshots[2].terminal = true;
    }
    result.validate(&key, &spec.design).unwrap();
    for turn in [90, 100] {
        let mut bad = result.clone();
        bad.ttm.turn = turn;
        assert!(bad.validate(&key, &spec.design).is_err(), "draw at {turn}");
    }
    result.native_detail.snapshots[0].terminal = true;
    assert!(result.validate(&key, &spec.design).is_err());
}

#[test]
fn reject_impossible_winner_and_verdict_combinations_before_publication() {
    let (split, spec) = example();
    let key = &spec.keys(&split, spec.seeds[0]).unwrap()[0];
    assert_eq!(key.seat, 0);
    for (winner, verdict) in [
        (None, 0),
        (Some(0), 1),
        (Some(0), 2),
        (None, 3),
        (Some(1), 4),
        (Some(1), 5),
        (Some(0), 6),
        (None, 7),
    ] {
        let mut outcome = Outcome::example();
        outcome.ttm.winner = winner;
        outcome.ttm.verdict = verdict;
        assert!(
            outcome.validate(key, &spec.design).is_err(),
            "{winner:?}/{verdict}"
        );
    }
    let mut outcome = Outcome::example();
    outcome.native.verdict = 1; // Eliminated without a winner.
    outcome.validate(key, &spec.design).unwrap();
    outcome.ttm.power[0] = -1.0;
    for snap in &mut outcome.ttm_detail.snapshots {
        snap.power = outcome.ttm.power;
    }
    assert!(outcome.validate(key, &spec.design).is_err());
}

#[test]
fn lab_protocol_requires_trace_provenance() {
    let _: fn(&mut civvis_env::env::Env, bool) = civvis_env::env::Env::set_trace;
    let _: fn(&mut civvis_env::env::Env) -> Vec<civvis_env::trace::Event> =
        civvis_env::env::Env::drain_trace;
    let (_, spec) = example();
    let mut build = spec.build;
    assert!(build.features.iter().any(|f| f == "civvis-env/trace"));
    build.features.retain(|f| f != "civvis-env/trace");
    assert!(build.validate().is_err());
    assert!(Protocol::new(build).validate().is_err());
}

#[test]
fn out_of_role_or_dirty_stamp_never_reaches_setup() {
    let (split, spec) = example();
    for change in 0..5 {
        let mut bad = spec.clone();
        match change {
            0 => bad.build.clean = false,
            1 => bad.schema = "av2.run/2".into(),
            2 => bad.seeds[0] += 1,
            3 => bad.design.config.max_turns += 1,
            _ => bad.build.submodule_clean = false,
        }
        assert!(run_map(
            &bad,
            &split,
            bad.seeds[0],
            |_, _, _| panic!("setup reached"),
            &mut std::io::sink()
        )
        .is_err());
    }
    assert!(run_map(
        &spec,
        &split,
        spec.seeds[0] + 1,
        |_, _, _| panic!("setup reached"),
        &mut std::io::sink()
    )
    .is_err());
}

#[test]
fn exact_map_join_rejects_partial_duplicate_swapped_and_stale_rows() {
    let (split, spec) = example();
    let seed = spec.seeds[0];
    let good = data(&split, &spec);
    let validate = |bytes: &[u8]| validate_shard(&spec, &split, seed, bytes);
    validate(&good).unwrap();
    assert_eq!(data(&split, &spec), good);
    let lines: Vec<_> = good.split_inclusive(|&b| b == b'\n').collect();
    assert_eq!(lines.len(), 4);
    assert!(validate(&good[..good.len() - 1]).is_err());
    assert!(validate(&lines[..3].concat()).is_err());
    assert!(validate(&[&good[..], lines[0]].concat()).is_err());
    assert!(validate(&[lines[1], lines[0], lines[2], lines[3]].concat()).is_err());
    assert!(validate(&[lines[0], lines[0], lines[2], lines[3]].concat()).is_err());
    for (ptr, value) in [
        ("/schema", json!("av2.outcome/99")),
        ("/key/opponent_seed_salt", json!(1)),
        ("/key/seat", json!(1)),
        ("/key/max_turns", json!(1)),
        ("/key/opp", json!("Random")),
        ("/variant", json!("other")),
        ("/executor", json!("other")),
        ("/run_sha256", json!("0".repeat(64))),
        ("/coverage", json!({})),
        ("/ttm/score", json!([1])),
        ("/ttm_detail/id", json!("different")),
        ("/native_detail/snapshots/0/at_risk", json!(true)),
        ("/native_detail/snapshots/0/score", json!([7, 3])),
    ] {
        let mut row: Value = serde_json::from_slice(lines[0]).unwrap();
        *row.pointer_mut(ptr).unwrap() = value;
        let mut bad = serde_json::to_vec(&row).unwrap();
        bad.push(b'\n');
        bad.extend(lines[1..].concat());
        assert!(validate(&bad).is_err(), "{ptr}");
    }
    let mut stale = spec.clone();
    stale.build.binary_sha256 = "a".repeat(64);
    assert!(validate_shard(&stale, &split, seed, &good).is_err());
    let mut other = split.clone();
    other.policy_sha256 = "b".repeat(64);
    assert!(validate_shard(&spec, &other, seed, &good).is_err());
}

#[test]
fn examples_separate_public_inputs_from_event_witnesses() {
    let (split, spec) = example();
    let key = spec.keys(&split, spec.seeds[0]).unwrap()[0].clone();
    let mut sample = DecisionSample::example(key.clone());
    sample.validate(&spec.design).unwrap();
    sample.chosen = sample.inputs.count;
    assert!(sample.validate(&spec.design).is_err());
    let mut doc = serde_json::to_value(&sample).unwrap();
    doc["inputs"]["board"] = json!({});
    assert!(serde_json::from_value::<DecisionSample>(doc).is_err());
    let event = Event::example(key);
    event.validate(&spec.design).unwrap();
    let bytes = serde_json::to_vec(&event).unwrap();
    assert_eq!(
        serde_json::to_vec(&serde_json::from_slice::<Event>(&bytes).unwrap()).unwrap(),
        bytes
    );
}

#[test]
fn pending_handlers_fail_before_input_or_game_setup() {
    assert!(handler("typo").is_err());
    assert_eq!(COMMANDS.len(), 13);
    for &(name, registration) in COMMANDS {
        if let Handler::Pending(owner) = registration {
            let err = handler(name).unwrap().require().unwrap_err();
            assert_eq!(err.downcast_ref::<Unavailable>().unwrap().0, owner);
        }
    }
}

#[test]
fn split_cli_only_needs_the_split_and_writes_nothing() {
    let (split, _) = example();
    let root = std::env::temp_dir().join(format!("av2-check-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    let check = |cmd, workers| {
        Command::new(env!("CARGO_BIN_EXE_v2lab"))
            .arg(cmd)
            .arg("--root")
            .arg(&root)
            .args(["--workers", workers])
            .output()
            .unwrap()
    };
    assert!(!check("check-split", "1").status.success());
    let path = root.join("split.json");
    fs::write(&path, serde_json::to_vec(&split).unwrap()).unwrap();
    let result = check("check-split", "1");
    assert!(
        result.status.success(),
        "{}",
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(Split::parse(&result.stdout).unwrap(), split);
    for (cmd, workers) in [("check-split", "0"), ("other", "1"), ("controls", "1")] {
        assert!(!check(cmd, workers).status.success());
    }
    // A check cannot run a worker, write shards or use a split by itself.
    for workers in ["1", "2", "3", "4"] {
        let result = check("check-causes", workers);
        assert!(!result.status.success());
        assert!(!String::from_utf8_lossy(&result.stderr).contains("single coordinator"));
        assert!(result.stdout.is_empty());
    }
    for (command, formats) in [
        ("check-split", &["--format", "json"][..]),
        ("init", &["--format", "json"]),
        ("check-causes", &["--format", "other"]),
        ("check-causes", &["--format", "json", "--format", "json"]),
    ] {
        let result = Command::new(env!("CARGO_BIN_EXE_v2lab"))
            .args([command, "--root"])
            .arg(&root)
            .args(formats)
            .output()
            .unwrap();
        assert_eq!(result.status.code(), Some(2));
        assert!(result.stdout.is_empty());
        assert!(String::from_utf8_lossy(&result.stderr).contains("unknown or repeated option"));
    }
    for rejected in [
        check("check-causes", "5"),
        Command::new(env!("CARGO_BIN_EXE_v2lab"))
            .args(["check-causes", "--root"])
            .arg(&root)
            .args(["--worker", "synthetic", "10000"])
            .output()
            .unwrap(),
    ] {
        assert_eq!(rejected.status.code(), Some(2));
        assert!(rejected.stdout.is_empty());
        assert!(String::from_utf8_lossy(&rejected.stderr)
            .contains("check-causes requires a single coordinator"));
    }
    fs::write(path, b"{}").unwrap();
    assert!(!check("check-split", "1").status.success());
    assert_eq!(fs::read_dir(&root).unwrap().count(), 1);
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn published_maps_are_immutable_and_audited_on_resume() {
    let (split, spec) = example();
    let seed = spec.seeds[0];
    let root = std::env::temp_dir().join(format!("av2-atomic-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    publish_map(&root, &spec, &split, seed, |case, design, sink| {
        let cfg = case.config(design)?;
        assert_eq!(cfg.seats[case.seat], design.config.seats[0]);
        sink.event(&Event::example(case.clone()))?;
        sink.sample(&DecisionSample::example(case.clone()))?;
        Ok(Outcome::example())
    })
    .unwrap();
    let path = root.join(seed.to_string());
    for file in ["uses.jsonl", "events.jsonl", "samples.jsonl"] {
        assert_eq!(
            fs::read_to_string(path.join(file)).unwrap().lines().count(),
            4
        );
    }
    let resumed = resume_map(&root, &spec, &split, seed).unwrap();
    assert_eq!(resumed, data(&split, &spec));
    assert!(publish_map(&root, &spec, &split, seed, |_, _, _| panic!("overwrite")).is_err());
    fs::write(path.join("events.jsonl"), b"").unwrap();
    assert!(resume_map(&root, &spec, &split, seed).is_err());
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn reject_invalid_sidecars_before_publishing() {
    let (split, spec) = example();
    let seed = spec.seeds[0];
    let bad: [Run; 4] = [
        |case, _, sink| {
            let mut event = Event::example(case.clone());
            event.arm = "other".into();
            sink.event(&event)?;
            Ok(Outcome::example())
        },
        |case, _, sink| {
            let event = Event::example(case.clone());
            sink.event(&event)?;
            sink.event(&event)?;
            Ok(Outcome::example())
        },
        |case, _, sink| {
            let mut event = Event::example(case.clone());
            event.sequence = 1;
            sink.event(&event)?;
            Ok(Outcome::example())
        },
        |case, _, sink| {
            let sample = DecisionSample::example(case.clone());
            sink.sample(&sample)?;
            sink.sample(&sample)?;
            Ok(Outcome::example())
        },
    ];
    for (n, run) in bad.into_iter().enumerate() {
        let root = std::env::temp_dir().join(format!("av2-reject-{}-{n}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let result = publish_map(&root, &spec, &split, seed, run);
        let published = root.join(seed.to_string()).exists();
        fs::remove_dir_all(root).unwrap();
        assert!(
            result.is_err() && !published,
            "published invalid stream {n}"
        );
    }
}

#[test]
fn fresh_checksums_cannot_hide_invalid_sidecar_keys() {
    let (split, spec) = example();
    let seed = spec.seeds[0];
    let root = std::env::temp_dir().join(format!("av2-links-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    publish_map(&root, &spec, &split, seed, |case, design, sink| {
        if case.seat == 0 {
            let mut event = Event::example(case.clone());
            for i in 0..2 {
                event.sequence = i;
                for arm in &design.arms {
                    event.arm.clone_from(arm);
                    sink.event(&event)?;
                }
            }
            let mut sample = DecisionSample::example(case.clone());
            for step in [1, 4] {
                sample.step = step;
                sink.sample(&sample)?;
            }
        }
        Ok(Outcome::example())
    })
    .unwrap();
    let dir = root.join(seed.to_string());
    let checksums = dir.join("sha256.json");
    let original = fs::read(&checksums).unwrap();
    resume_map(&root, &spec, &split, seed).unwrap();
    for name in ["uses.jsonl", "events.jsonl", "samples.jsonl"] {
        let data = fs::read(dir.join(name)).unwrap();
        let rows: Vec<_> = data.split_inclusive(|&b| b == b'\n').collect();
        let mut swapped = rows.clone();
        swapped.swap(0, rows.len() - 1);
        for bad in [
            [rows[0], &data].concat(),
            swapped.concat(),
            data[..data.len() - 1].to_vec(),
        ] {
            fs::write(dir.join(name), &bad).unwrap();
            let mut sums: std::collections::BTreeMap<String, String> =
                serde_json::from_slice(&original).unwrap();
            sums.insert(name.to_owned(), sha256(&bad));
            fs::write(&checksums, serde_json::to_vec(&sums).unwrap()).unwrap();
            assert!(
                resume_map(&root, &spec, &split, seed).is_err(),
                "accepted re-hashed {name}"
            );
        }
        fs::write(dir.join(name), data).unwrap();
        fs::write(&checksums, &original).unwrap();
    }
    resume_map(&root, &spec, &split, seed).unwrap();
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn interrupted_worker_leaves_a_use_record_but_no_ready_shard() {
    let (split, spec) = example();
    let seed = spec.seeds[0];
    let root = std::env::temp_dir().join(format!("av2-interrupt-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    assert!(publish_map(&root, &spec, &split, seed, |_, _, _| Err(
        "interrupted".into()
    ))
    .is_err());
    assert!(!root.join(seed.to_string()).exists());
    assert_eq!(
        fs::read_to_string(root.join(format!("{seed}.partial/uses.jsonl")))
            .unwrap()
            .lines()
            .count(),
        1
    );
    assert!(publish_map(&root, &spec, &split, seed, |_, _, _| panic!(
        "uncertain prior use"
    ))
    .is_err());
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn even_freshly_digested_plans_must_obey_study_and_role() {
    let (split, spec) = example();
    let mut input = Inputs {
        root: ".".into(),
        command: "controls".into(),
        workers: 1,
        split,
        protocol: Protocol::new(spec.build.clone()),
    };
    let plan = || Plan {
        seeds: spec.seeds.clone(),
        design: spec.design.clone(),
        inputs_sha256: Default::default(),
        run: |_, _, _| panic!("setup reached"),
    };
    let mut other = plan();
    other.seeds[0] += 1;
    assert!(input.resolve(spec.build.clone(), other).is_err());
    for command in [
        "registered",
        "screen",
        "samples",
        "scenarios-final",
        "pilot",
        "confirm",
    ] {
        input.command = command.into();
        assert!(
            input.resolve(spec.build.clone(), plan()).is_err(),
            "{command}"
        );
    }
    input.command = "registered".into();
    input.split.roles.dev = vec![10000];
    let mut registered = plan();
    registered.seeds = vec![10000];
    registered.design.study = Study::A;
    registered.design.config.max_turns = 100;
    registered.design.config.seats[1] = Random;
    registered.design.modes = vec![true];
    assert!(input.resolve(spec.build.clone(), registered).is_err());
    input.protocol.schema = "av2.protocol/99".into();
    assert!(input.protocol.validate().is_err());
}

#[test]
fn outcomes_require_all_legacy_fields_and_no_extra_fields() {
    let (split, spec) = example();
    let seed = spec.seeds[0];
    let bytes = data(&split, &spec);
    let mut rows: Vec<Value> = std::str::from_utf8(&bytes)
        .unwrap()
        .lines()
        .map(|s| serde_json::from_str(s).unwrap())
        .collect();
    rows[0]["native"].as_object_mut().unwrap().remove("winner");
    let render = |rows: &[Value]| {
        rows.iter()
            .map(|row| format!("{row}\n"))
            .collect::<String>()
    };
    assert!(validate_shard(&spec, &split, seed, render(&rows).as_bytes()).is_err());
    rows[0]["native"]["winner"] = Value::Null;
    rows[0]["unexpected"] = json!(1);
    assert!(validate_shard(&spec, &split, seed, render(&rows).as_bytes()).is_err());
}

#[test]
fn plan_resolves_every_case_and_only_intentional_random_pairings() {
    use std::collections::BTreeSet;
    let (mut split, spec) = example();
    split.roles.dev = vec![10000];
    split.roles.pilot = vec![760001];
    for (command, study, seed, distinct) in [
        ("registered", Study::A, 10000, 6),
        ("pilot", Study::PilotA, 760001, 12),
    ] {
        let inputs = Inputs {
            root: ".".into(),
            command: command.into(),
            workers: 1,
            split: split.clone(),
            protocol: Protocol::new(spec.build.clone()),
        };
        let mut design = spec.design.clone();
        design.study = study;
        design.config.max_turns = 100;
        design.config.seats[1] = Random;
        let resolve = |design| {
            inputs.resolve(
                spec.build.clone(),
                Plan {
                    seeds: vec![seed],
                    design,
                    inputs_sha256: Default::default(),
                    run: |_, _, _| panic!("setup reached"),
                },
            )
        };
        design.executor = "X-V".into();
        assert!(resolve(design.clone()).is_err());
        design.modes = vec![true];
        let visible = resolve(design.clone()).unwrap().keys(&split, seed).unwrap();
        assert_eq!(visible.len(), 12);
        assert!(visible.iter().all(|k| k.fog_honest));
        design.executor = "X-L".into();
        assert!(resolve(design.clone()).is_err());
        design.modes = vec![false, true];
        for (field, value) in [
            ("players", json!(3)),
            ("width", json!(30)),
            ("height", json!(19)),
            ("city_states", json!(1)),
            ("barbarians", json!(true)),
            ("map_script", json!("continents")),
            ("speed", json!("standard")),
            ("civs", json!(["Rome", "Egypt"])),
            ("victory", json!("science")),
        ] {
            let mut bad = design.clone();
            let mut cfg = serde_json::to_value(&bad.config).unwrap();
            cfg[field] = value;
            bad.config = serde_json::from_value(cfg).unwrap();
            assert!(resolve(bad).is_err(), "{command} accepted {field} drift");
        }
        // Candidate budgets can change without altering the simulated map.
        design.config.k_max = 1024;
        design.config.order_cap = 96;
        let run = resolve(design).unwrap();
        let keys = run.keys(&split, seed).unwrap();
        assert_eq!(keys.len(), 24);
        let words = keys
            .iter()
            .map(|key| {
                let config = key.config(&run.design).unwrap();
                assert_eq!(config.opponents_fog_honest, key.fog_honest);
                assert_eq!(config.seats[1 - key.seat], Random);
                key.seed ^ config.opponent_seed_salt ^ (1 - key.seat as u64)
            })
            .collect::<BTreeSet<_>>();
        assert_eq!(words.len(), distinct);
    }
}

#[test]
fn init_requires_a_clean_stamp_and_never_overwrites_an_attempt() {
    let root = std::env::temp_dir().join(format!("av2-init-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    let init = || {
        Command::new(env!("CARGO_BIN_EXE_v2lab"))
            .arg("init")
            .arg("--root")
            .arg(&root)
            .output()
            .unwrap()
    };
    let result = init();
    if env!("AV2_CLEAN") == "true" {
        assert!(
            result.status.success(),
            "{}",
            String::from_utf8_lossy(&result.stderr)
        );
        let protocol: Protocol =
            serde_json::from_slice(&fs::read(root.join("protocol.json")).unwrap()).unwrap();
        protocol.validate().unwrap();
        let dir = root.join("fixtures");
        let split = Split::parse(&fs::read(dir.join("split.json")).unwrap()).unwrap();
        let spec: RunSpec =
            serde_json::from_slice(&fs::read(dir.join("run.json")).unwrap()).unwrap();
        assert_eq!(spec.protocol_sha256, digest(&protocol).unwrap());
        validate_shard(
            &spec,
            &split,
            spec.seeds[0],
            &fs::read(dir.join("good.jsonl")).unwrap(),
        )
        .unwrap();
        assert!(validate_shard(
            &spec,
            &split,
            spec.seeds[0],
            &fs::read(dir.join("bad.jsonl")).unwrap()
        )
        .is_err());
        assert!(!init().status.success());
    } else {
        assert_eq!(result.status.code(), Some(2));
        assert!(String::from_utf8_lossy(&result.stderr).contains("dirty"));
        assert_eq!(fs::read_dir(&root).unwrap().count(), 0);
    }
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn roundtrip_an_actual_branch_count_and_request_histogram() {
    let (split, spec) = example();
    let seed = spec.seeds[0];
    let bytes = run_map(
        &spec,
        &split,
        seed,
        |_, _, _| {
            let mut outcome = Outcome::example();
            outcome.ttm_detail.branching.push((2, 17));
            outcome.coverage.requested.insert("end_turn".into(), 3);
            Ok(outcome)
        },
        &mut std::io::sink(),
    )
    .unwrap();
    validate_shard(&spec, &split, seed, &bytes).unwrap();
}

#[test]
fn keys_reject_reserved_or_out_of_role_ids_even_without_a_split() {
    let (split, spec) = example();
    let mut key = spec.keys(&split, spec.seeds[0]).unwrap()[0].clone();
    for seed in [10000, 20000, 20100, 760001, 776000, 800000, 1_000_000] {
        key.seed = seed;
        assert!(key.validate().is_err(), "{seed}");
    }
}

#[test]
fn build_and_executor_digests_bind_the_manifest() {
    let (_, spec) = example();
    let value = serde_json::to_value(&spec).unwrap();
    assert_eq!(value["build_sha256"], digest(&spec.build).unwrap());
    assert_eq!(
        value["executor_sha256"],
        digest(&(
            &spec.build.repo_commit,
            &spec.design.executor,
            &spec.design.settings
        ))
        .unwrap()
    );
}

#[test]
fn a_sealed_commitment_never_grants_public_confirmation_access() {
    let (mut split, _) = example();
    split.confirmation = Confirmation {
        state: "SEALED".into(),
        digest: Some("0".repeat(64)),
    };
    split.validate().unwrap();
    // Arithmetic on a synthetic range boundary only. No roster or game.
    let seed = 800000u64;
    let word = (0xb3u64 << 56) | (seed << 8) | 1;
    let mut key: CaseKey = serde_json::from_value(json!({
        "study":"H-A","seed":seed,"seat":0,"fog_honest":true,"replicate":1,
        "opponent_seed_salt":word^seed^1,"opp":"Random","free_cities":"Basic","max_turns":100,
    }))
    .unwrap();
    key.validate().unwrap();
    assert!(key.authorize(&split).is_err());
    key.opponent_seed_salt ^= 1;
    assert!(key.validate().is_err());
}

#[test]
fn snapshots_reject_future_terminal_state_before_outcome_turn() {
    let (split, spec) = example();
    let mut key = spec.keys(&split, spec.seeds[0]).unwrap()[0].clone();
    key.max_turns = 100;
    let mut outcome = Outcome::example();
    for (summary, detail) in [
        (&mut outcome.native, &mut outcome.native_detail),
        (&mut outcome.ttm, &mut outcome.ttm_detail),
    ] {
        summary.winner = Some(key.seat);
        summary.verdict = 0;
        summary.turn = 90;
        detail.end_cause = "finished".into();
        detail.turns = 90;
        for s in &mut detail.snapshots[..2] {
            s.at_risk = true;
            s.terminal = false;
        }
        for s in &mut detail.snapshots[2..] {
            s.at_risk = false;
            s.terminal = true;
        }
    }
    outcome.validate(&key, &spec.design).unwrap();

    // Turn-25 or turn-50 snapshots cannot carry future terminal state for a turn-90 finish.
    for idx in [0, 1] {
        let mut bad = outcome.clone();
        bad.ttm_detail.snapshots[idx].terminal = true;
        assert!(bad.validate(&key, &spec.design).is_err(), "horizon idx {idx}");
    }
    let mut both = outcome.clone();
    both.ttm_detail.snapshots[0].terminal = true;
    both.ttm_detail.snapshots[1].terminal = true;
    assert!(both.validate(&key, &spec.design).is_err());

    // Arm turn count must match summary.turn.min(max_turns).
    let mut mismatch = outcome.clone();
    mismatch.ttm_detail.turns = 89;
    assert!(mismatch.validate(&key, &spec.design).is_err());

    // Finishing during the 25 -> 26 turn wrap permits terminal carry at horizon 25 only.
    let mut wrap = outcome;
    wrap.ttm.turn = 26;
    wrap.ttm_detail.turns = 26;
    wrap.ttm_detail.snapshots[0].at_risk = true;
    wrap.ttm_detail.snapshots[0].terminal = true;
    for s in &mut wrap.ttm_detail.snapshots[1..] {
        s.at_risk = false;
        s.terminal = true;
    }
    wrap.validate(&key, &spec.design).unwrap();
}

#[test]
fn samples_bind_to_observation_layout_vocabulary_and_map_bounds() {
    let (split, spec) = example();
    let seed = spec.seeds[0];
    let key = spec.keys(&split, seed).unwrap()[0].clone();
    let base = DecisionSample::example(key);
    base.validate(&spec.design).unwrap();

    // Valid padded trailing row passes.
    let mut padded = DecisionSample::example(base.key.clone());
    padded.inputs.mask = vec![true, false];
    padded.inputs.count = 1;
    padded.inputs.cand_kind[1] = -1;
    padded.inputs.cand_id[1] = -1;
    padded.inputs.cand_tiles[1] = [-1; 4];
    padded.validate(&spec.design).unwrap();

    let mutations: Vec<(&str, Box<dyn Fn(&mut DecisionSample)>)> = vec![
        ("spatial len", Box::new(|s| s.inputs.spatial = vec![0.])),
        ("global len", Box::new(|s| s.inputs.global = vec![0.])),
        ("cand_feats width", Box::new(|s| s.inputs.cand_feats = vec![0., 1.])),
        ("negative live kind", Box::new(|s| s.inputs.cand_kind[0] = -1)),
        ("oob live kind", Box::new(|s| s.inputs.cand_kind[0] = 9999)),
        ("negative live vocab id", Box::new(|s| s.inputs.cand_id[0] = -1)),
        ("oob vocab id", Box::new(|s| s.inputs.cand_id[0] = 2)),
        ("extreme tile row", Box::new(|s| s.inputs.cand_tiles[0] = [999, 0, -1, -1])),
        ("oob tile col", Box::new(|s| s.inputs.cand_tiles[0] = [0, 28, -1, -1])),
        ("half-sentinel tile", Box::new(|s| s.inputs.cand_tiles[0] = [-1, 0, -1, -1])),
        ("dirty padded kind", Box::new(|s| {
            s.inputs.mask = vec![true, false];
            s.inputs.count = 1;
            s.inputs.cand_kind[1] = 0;
            s.inputs.cand_id[1] = -1;
            s.inputs.cand_tiles[1] = [-1; 4];
        })),
        ("dirty padded feats", Box::new(|s| {
            s.inputs.mask = vec![true, false];
            s.inputs.count = 1;
            s.inputs.cand_kind[1] = -1;
            s.inputs.cand_id[1] = -1;
            s.inputs.cand_tiles[1] = [-1; 4];
            s.inputs.cand_feats[144] = 1.0;
        })),
    ];
    for (label, mutate) in mutations {
        let mut bad = DecisionSample::example(base.key.clone());
        mutate(&mut bad);
        assert!(bad.validate(&spec.design).is_err(), "accepted {label}");
    }

    // Re-hashed tampered sample on disk is rejected on resume_map.
    let root = std::env::temp_dir().join(format!("av2-sample-resume-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    publish_map(&root, &spec, &split, seed, |case, _, sink| {
        sink.sample(&DecisionSample::example(case.clone()))?;
        Ok(Outcome::example())
    })
    .unwrap();
    let dir = root.join(seed.to_string());
    let mut bad = DecisionSample::example(base.key);
    bad.inputs.cand_tiles[0] = [500, 500, -1, -1];
    let mut row = serde_json::to_vec(&bad).unwrap();
    row.push(b'\n');
    fs::write(dir.join("samples.jsonl"), &row).unwrap();
    let mut sums: std::collections::BTreeMap<String, String> =
        serde_json::from_slice(&fs::read(dir.join("sha256.json")).unwrap()).unwrap();
    sums.insert("samples.jsonl".into(), sha256(&row));
    fs::write(dir.join("sha256.json"), serde_json::to_vec(&sums).unwrap()).unwrap();
    assert!(resume_map(&root, &spec, &split, seed).is_err());
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn events_validate_seat_turn_and_state_digests_on_publish_and_resume() {
    let (split, spec) = example();
    let seed = spec.seeds[0];
    let key = spec.keys(&split, seed).unwrap()[0].clone();

    // Both sha256 and fnv1a64 game/log digests are accepted.
    let mut fnv = Event::example(key.clone());
    fnv.before.game = "fnv1a64:0123456789abcdef".into();
    fnv.after.log = "fnv1a64:fedcba9876543210".into();
    fnv.validate(&spec.design).unwrap();

    let mutations: Vec<(&str, Box<dyn Fn(&mut Event)>)> = vec![
        ("invalid seat", Box::new(|e| e.seat = 3)),
        ("turn zero", Box::new(|e| e.turn = 0)),
        ("turn past cap", Box::new(|e| e.turn = e.key.max_turns + 2)),
        ("empty game digest", Box::new(|e| e.before.game.clear())),
        ("malformed log digest", Box::new(|e| e.after.log = "not-a-digest".into())),
        ("short fnv digest", Box::new(|e| e.before.game = "fnv1a64:1234".into())),
        ("uppercase visible digest", Box::new(|e| e.after.visible = "A".repeat(64))),
        ("empty status", Box::new(|e| e.status = "   ".into())),
        ("empty end_cause", Box::new(|e| e.end_cause = Some("".into()))),
        ("empty change field", Box::new(|e| e.units.push(Change {
            field: "".into(),
            before: json!(0),
            after: json!(1),
        }))),
    ];
    for (label, mutate) in mutations {
        let mut bad = Event::example(key.clone());
        mutate(&mut bad);
        assert!(bad.validate(&spec.design).is_err(), "accepted {label}");
    }

    // Re-hashed invalid event on disk (invalid seat & empty digest) fails resume_map.
    let root = std::env::temp_dir().join(format!("av2-event-resume-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    publish_map(&root, &spec, &split, seed, |case, _, sink| {
        sink.event(&Event::example(case.clone()))?;
        Ok(Outcome::example())
    })
    .unwrap();
    let dir = root.join(seed.to_string());
    let mut bad = Event::example(key);
    bad.seat = 99;
    bad.before.game.clear();
    let mut row = serde_json::to_vec(&bad).unwrap();
    row.push(b'\n');
    fs::write(dir.join("events.jsonl"), &row).unwrap();
    let mut sums: std::collections::BTreeMap<String, String> =
        serde_json::from_slice(&fs::read(dir.join("sha256.json")).unwrap()).unwrap();
    sums.insert("events.jsonl".into(), sha256(&row));
    fs::write(dir.join("sha256.json"), serde_json::to_vec(&sums).unwrap()).unwrap();
    assert!(resume_map(&root, &spec, &split, seed).is_err());
    fs::remove_dir_all(root).unwrap();
}
