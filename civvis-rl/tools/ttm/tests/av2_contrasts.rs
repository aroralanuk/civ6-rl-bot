//! Cross-language contract only. No split, board or campaign required.
#![cfg(feature = "v2-lab")]

use std::collections::BTreeSet;

use civvis_env::config::SeatKind::{Advanced, Basic, Learner, Random};
use civvis_ttm::lab::contrasts;
use civvis_ttm::lab::executor::menu_configuration;
use civvis_ttm::lab::interventions::menu::MenuControl;
use civvis_ttm::lab::interventions::replay_configuration;
use civvis_ttm::lab::native::screen_configs;
use civvis_ttm::lab::protocol::{digest, BuildStamp, Study};
use civvis_ttm::lab::runner::{fixture, Inputs, Plan, Protocol};
use serde_json::{json, Value};

const DRAFT: &[u8] = include_bytes!("fixtures/av2_screen1.json");

#[test]
fn every_template_resolves_the_same_ordered_cases_as_the_python_reducer() {
    // In-memory synthetic roles only, as in av2_protocol. No campaign
    // split, run callback, or simulator constructor is involved.
    let mut build = BuildStamp::current().unwrap();
    build.clean = true;
    let (mut split, _) = fixture(build.clone()).unwrap();
    split.roles.screen1 = (760_100..760_112).collect();
    let input = Inputs {
        command: "interventions".into(),
        root: Default::default(),
        workers: 1,
        protocol: Protocol::new(build.clone()),
        split,
    };
    let expected: Value =
        serde_json::from_str(include_str!("fixtures/av2_screen1_keys.json")).unwrap();
    let mut distinct_runs = BTreeSet::new();
    let mut native_origins = std::collections::BTreeMap::new();
    let mut pairs = 0;
    for design in contrasts::templates(DRAFT).unwrap() {
        let plan = Plan {
            seeds: input.split.roles.screen1.clone(),
            design,
            inputs_sha256: Default::default(),
            run: |_, _, _| unreachable!("design-only fixture"),
        };
        let spec = input.resolve(build.clone(), plan).unwrap();
        assert!(distinct_runs.insert(spec.design_sha256.clone()));
        let mut keys = vec![];
        for &seed in &spec.seeds {
            keys.extend(spec.keys(&input.split, seed).unwrap());
        }
        let opp = spec.design.config.seats[1];
        let label = if opp == Basic { "Basic" } else { "Random" };
        assert_eq!(expected[label], digest(&keys).unwrap());
        let control = (spec.design.profile != "U").then(|| {
            let treatment = &spec.design.settings["treatment"];
            let control = serde_json::from_value::<MenuControl>(treatment.clone()).unwrap();
            assert_eq!(control.template(opp).unwrap(), spec.design.config);
            assert_eq!(json!(control.settings()), spec.design.settings["teacher"]);
            let profile = control.profile();
            assert!(profile.menu.wants_view());
            assert_eq!(json!(profile.menu.auto_single()), treatment["auto_single"]);
            assert_eq!(
                profile.encoder.cand_vocab(),
                spec.design.vocabulary.as_slice()
            );
            control
        });
        for key in &keys {
            let (native, cfg) = screen_configs(key, &spec.design).unwrap();
            assert_eq!(cfg, key.config(&spec.design).unwrap());
            // A changed menu must never change N, even on the swapped
            // Random seat. Keep C5 replicates separate.
            assert_eq!(native.seats[key.seat], Advanced);
            assert_eq!(native.seats[1 - key.seat], opp);
            assert_eq!(native.seats[2], Basic);
            assert_eq!(native.opponent_seed_salt, key.opponent_seed_salt);
            assert!(native.opponents_fog_honest);
            assert_eq!(native.max_turns, key.max_turns);
            let original = native_origins
                .entry(digest(key).unwrap())
                .or_insert_with(|| native.clone());
            assert_eq!(*original, native);
            if let Some(control) = control {
                assert!(replay_configuration(key, &spec.design).is_err());
                assert_eq!(control.config(key).unwrap(), cfg);
                let (resolved, profile, teacher) = menu_configuration(key, &spec.design).unwrap();
                assert_eq!(resolved, cfg);
                assert_eq!(teacher, control.settings());
                assert_eq!(
                    profile.menu.auto_single(),
                    control.profile().menu.auto_single()
                );
                assert_eq!(
                    profile.encoder.cand_vocab(),
                    spec.design.vocabulary.as_slice()
                );
            } else {
                assert_eq!(native, cfg);
                let filter = replay_configuration(key, &spec.design).unwrap();
                assert_eq!(json!(filter), spec.design.settings["treatment"]);
                // U is always a control. Never give it a through-menu teacher.
                assert!(menu_configuration(key, &spec.design).is_err());
            }
            assert_eq!(cfg.seats[key.seat], spec.design.config.seats[0]);
            assert_eq!(cfg.seats[1 - key.seat], opp);
            assert_eq!(cfg.opponent_seed_salt, key.opponent_seed_salt);
        }
        assert!(spec.keys(&input.split, 760_112).is_err());
        pairs += keys.len();
    }
    assert_eq!(
        (distinct_runs.len(), pairs, native_origins.len()),
        (112, 4032, 72)
    );
}

#[test]
fn both_panels_use_every_switch_once_and_keep_the_same_baseline() {
    let source: Value = serde_json::from_slice(DRAFT).unwrap();
    let designs = contrasts::templates(DRAFT).unwrap();
    let mut seen = BTreeSet::new();
    let mut pairs = 0;
    assert_eq!(designs.len(), 112);
    for d in designs {
        let spec = &source["variants"][d.variant.as_str()];
        assert!(!spec.is_null());
        assert_eq!(d.study, Study::Screen1);
        assert_eq!(d.modes, [true]);
        assert_eq!(d.settings["treatment"], *spec);
        assert_eq!(d.settings["contrast_sha256"], source["design_sha256"]);
        assert_eq!(d.profile, spec["profile"].as_str().unwrap());
        assert_eq!(d.executor, spec["mode"].as_str().unwrap_or("U"));
        assert_eq!(d.arms, ["N".to_owned(), d.executor.clone()]);
        assert_eq!(
            d.config.seats[0],
            if d.profile == "U" { Advanced } else { Learner }
        );
        assert_eq!(d.config.seats[2], Basic);
        assert_eq!(d.config.max_decisions, 0);
        assert_eq!(d.config.opponent_seed_salt, 0);
        assert!(d.config.opponents_fog_honest);
        let (opp, reps) = match d.config.max_turns {
            250 => (Basic, 1),
            100 => (Random, 2),
            _ => panic!("wrong study"),
        };
        assert_eq!(d.config.seats[1], opp);
        assert!(seen.insert((d.config.max_turns, d.variant.clone())));
        pairs += reps * 2 * 12;
        if d.profile == "M" {
            assert_eq!(d.encoder, "DominationEncoder");
            assert!(!d.vocabulary.is_empty());
        } else {
            assert_eq!(d.encoder, "none");
            assert!(d.vocabulary.is_empty());
        }
        if d.profile != "U" {
            assert_eq!(
                d.config.order_cap as u64,
                spec["cap"].as_u64().unwrap_or(u32::MAX.into())
            );
            assert_eq!(
                d.config.k_max as u64,
                spec["k"].as_u64().unwrap_or(u32::MAX.into())
            );
        }
        if d.executor != "L" && d.executor != "U" {
            assert_eq!(d.settings["teacher"]["extra"], spec["extra"]);
            assert_eq!(
                d.settings["teacher"]["fresh_per_turn"],
                spec["fresh_per_turn"]
            );
        }
    }
    assert_eq!(pairs, 4032);
}

#[test]
fn changed_rehashed_partial_or_ambiguous_plans_are_rejected() {
    let mut changed: Value = serde_json::from_slice(DRAFT).unwrap();
    changed["variants"]["M"]["cap"] = json!(128);
    let obj = changed.as_object_mut().unwrap();
    obj.remove("design_sha256");
    let hash = digest(&obj).unwrap();
    obj.insert("design_sha256".into(), hash.into());
    assert!(contrasts::templates(&serde_json::to_vec(&changed).unwrap()).is_err());
    let mut duplicated = br#"{"maps":1,"#.to_vec();
    duplicated.extend_from_slice(&DRAFT[1..]);
    assert!(contrasts::templates(&duplicated).is_err());
    assert!(contrasts::templates(&DRAFT[..DRAFT.len() - 2]).is_err());
}

#[test]
fn a_valid_teacher_or_world_cannot_be_substituted_into_another_treatment() {
    use civvis_ttm::lab::protocol::CaseKey;
    let designs = contrasts::templates(DRAFT).unwrap();
    let named = |name: &str| {
        designs
            .iter()
            .find(|d| d.variant == name && d.config.seats[1] == Basic)
            .unwrap()
            .clone()
    };
    let key = CaseKey {
        study: Study::Screen1,
        seed: 760_100,
        seat: 1,
        fog_honest: true,
        opp: Basic,
        free_cities: Basic,
        max_turns: 250,
        replicate: 0,
        opponent_seed_salt: 0,
    };
    let menu = named("M");
    let full = named("F");
    let (cfg, _, _) = menu_configuration(&key, &menu).unwrap();
    let unrestricted = named("U");
    let mut swapped = unrestricted.clone();
    swapped.settings = named("U-queue").settings;
    assert!(replay_configuration(&key, &swapped).is_err());
    let mut bad_skip = unrestricted.clone();
    bad_skip.settings.get_mut("treatment").unwrap()["skip"] = json!(["end_turn"]);
    assert!(replay_configuration(&key, &bad_skip).is_err());
    let mut changed = unrestricted.clone();
    changed.config.seats[0] = Learner;
    assert!(screen_configs(&key, &changed).is_err());
    let mut changed = unrestricted.clone();
    changed.config.width += 2;
    assert!(screen_configs(&key, &changed).is_err());
    let random = designs
        .iter()
        .find(|d| d.config.seats[1] == Random)
        .unwrap();
    assert!(screen_configs(&key, random).is_err());
    for change in ["salt", "fog", "study", "seat"] {
        let mut wrong = key.clone();
        match change {
            "salt" => wrong.opponent_seed_salt = 1,
            "fog" => wrong.fog_honest = false,
            "study" => wrong.study = Study::Screen2,
            _ => wrong.seat = 2,
        }
        assert!(screen_configs(&wrong, &unrestricted).is_err());
        assert!(replay_configuration(&wrong, &unrestricted).is_err());
    }
    assert_eq!(cfg.seats, [Basic, Learner, Basic]);
    let mut bad = menu.clone();
    bad.settings = full.settings;
    assert!(menu_configuration(&key, &bad).is_err());
    let mut bad = menu.clone();
    bad.variant = "F".into();
    assert!(menu_configuration(&key, &bad).is_err());
    let mut bad = menu.clone();
    bad.config.k_max = 1024;
    assert!(menu_configuration(&key, &bad).is_err());
    let mut bad = menu.clone();
    bad.encoder = "none".into();
    assert!(menu_configuration(&key, &bad).is_err());
    let mut bad = menu.clone();
    bad.settings.insert(
        "teacher".into(),
        json!({"mode":"R", "extra":1,"fresh_per_turn":false}),
    );
    assert!(menu_configuration(&key, &bad).is_err());
    let mut bad_key = key.clone();
    bad_key.fog_honest = false;
    assert!(menu_configuration(&bad_key, &menu).is_err());
    bad_key = key;
    bad_key.study = Study::Engineering;
    assert!(menu_configuration(&bad_key, &menu).is_err());
}

#[test]
fn reader_pins_the_complete_design_grid_and_vocab() {
    let designs = contrasts::templates(DRAFT).unwrap();
    let mut digests = designs
        .iter()
        .map(|d| digest(d).unwrap())
        .collect::<Vec<_>>();
    digests.sort_unstable();
    let menu = designs
        .iter()
        .find(|d| d.variant == "M" && d.config.seats[1] == Basic)
        .unwrap();
    let manifest = (digest(&digests).unwrap(), menu);
    // The first field authenticates every full design. The second lets
    // the offline tests build realistic RunSpecs with the real vocabulary.
    let fixture = include_str!("fixtures/av2_screen1_designs.json");
    assert_eq!(
        serde_json::to_string(&manifest).unwrap(),
        fixture.trim_end()
    );
}

// No Env or Game in this rehearsal. Run the normal map callback boundary,
// collecting marker bytes in memory instead of writing to a campaign log.
mod starts {
    use super::*;
    use civvis_ttm::lab::{
        protocol::{sha256, CaseKey, DecisionSample, Design, Event, Outcome, RunSpec},
        runner::{run_map, serial_maps, MapSink, Run, TraceSink},
        Result,
    };

    #[derive(Default)]
    struct Capture {
        cases: usize,
        lines: Vec<u8>,
    }
    impl MapSink for Capture {
        fn begin(&mut self, _: &CaseKey) -> Result<()> {
            self.cases += 1;
            Ok(())
        }
        fn screen_marker(&mut self, line: &[u8]) -> Result<()> {
            self.lines.extend_from_slice(line);
            Ok(())
        }
    }
    impl TraceSink for Capture {
        fn event(&mut self, _: &Event) -> Result<()> {
            unreachable!()
        }
        fn sample(&mut self, _: &DecisionSample) -> Result<()> {
            unreachable!()
        }
    }

    fn synthetic() -> (Value, Inputs) {
        let expected: Value =
            serde_json::from_slice(include_bytes!("fixtures/av2_screen1_starts.json")).unwrap();
        let build: BuildStamp = serde_json::from_value(expected["build"].clone()).unwrap();
        let (mut split, _) = fixture(build.clone()).unwrap();
        split.roles.screen1 = (760_100..760_112).collect();
        let input = Inputs {
            command: "interventions".into(),
            root: Default::default(),
            workers: 1,
            protocol: Protocol::new(build),
            split,
        };
        (expected, input)
    }

    fn resolve(input: &Inputs, design: Design) -> RunSpec {
        input
            .resolve(
                input.protocol.initializer.clone(),
                Plan {
                    design,
                    seeds: input.split.roles.screen1.clone(),
                    inputs_sha256: Default::default(),
                    run: pair,
                },
            )
            .unwrap()
    }

    fn outcome(d: &Design) -> Outcome {
        let mut row = Outcome::example();
        for (detail, summary, arm) in [
            (&mut row.native_detail, &mut row.native, &d.arms[0]),
            (&mut row.ttm_detail, &mut row.ttm, &d.arms[1]),
        ] {
            detail.id = arm.clone();
            detail.turns = d.config.max_turns;
            summary.turn = d.config.max_turns + 1;
            for snapshot in &mut detail.snapshots {
                snapshot.at_risk = snapshot.horizon <= detail.turns;
                snapshot.terminal = snapshot.horizon >= detail.turns;
            }
        }
        row
    }

    fn pair(key: &CaseKey, d: &Design, sink: &mut dyn TraceSink) -> Result<Outcome> {
        sink.screen_start(key, "N")?;
        sink.screen_start(key, &d.executor)?;
        Ok(outcome(d))
    }

    #[test]
    fn serial_marker_bytes_match_the_python_projection() {
        let (expected, input) = synthetic();
        assert_eq!(
            digest(&input.protocol).unwrap(),
            expected["protocol_sha256"]
        );
        assert_eq!(input.split.commitment().unwrap(), expected["split_sha256"]);
        let mut runs = std::collections::BTreeMap::new();
        for d in contrasts::templates(DRAFT).unwrap() {
            let spec = resolve(&input, d);
            assert!(runs.insert(digest(&spec).unwrap(), spec).is_none());
        }
        let mut capture = Capture::default();
        for spec in runs.values() {
            serial_maps(spec, |seed| {
                run_map(spec, &input.split, seed, pair, &mut capture)
            })
            .unwrap();
        }
        assert_eq!(capture.cases, 4032);
        let lines: BTreeSet<_> = std::str::from_utf8(&capture.lines)
            .unwrap()
            .lines()
            .collect();
        assert_eq!(lines.len(), 8064);
        assert_eq!(sha256(&capture.lines), expected["markers_sha256"]);
    }

    #[test]
    fn serial_dispatch_stops_at_the_first_worker_failure() {
        let (_, input) = synthetic();
        let mut spec = resolve(&input, contrasts::templates(DRAFT).unwrap().remove(0));
        let mut visited = vec![];
        let stopped = serial_maps(&spec, |seed| {
            visited.push(seed);
            if seed == spec.seeds[2] {
                return Err("failed worker".into());
            }
            Ok(seed)
        });
        assert!(stopped.is_err());
        assert_eq!(visited, spec.seeds[..3]);
        spec.workers = 2;
        assert!(serial_maps::<()>(&spec, |_| panic!("unexpected worker")).is_err());
    }

    #[test]
    fn incomplete_wrong_and_ignored_start_errors_never_publish() {
        let (_, mut input) = synthetic();
        let d = contrasts::templates(DRAFT)
            .unwrap()
            .into_iter()
            .find(|d| d.variant == "M" && d.config.seats[1] == Random)
            .unwrap();
        let spec = resolve(&input, d.clone());
        let seed = spec.seeds[0];
        let bad: [Run; 5] = [
            |_, d, _| Ok(outcome(d)),
            |k, d, s| {
                s.screen_start(k, "N")?;
                Ok(outcome(d))
            },
            |k, d, s| {
                let _ = s.screen_start(k, &d.executor);
                pair(k, d, s)
            },
            |k, d, s| {
                let row = pair(k, d, s)?;
                let _ = s.screen_start(k, &d.executor);
                Ok(row)
            },
            |k, d, s| {
                let mut other = k.clone();
                other.replicate ^= 1;
                other.opponent_seed_salt ^= 1;
                other.validate().unwrap();
                let _ = s.screen_start(&other, "N");
                pair(k, d, s)
            },
        ];
        for run in bad {
            assert!(run_map(&spec, &input.split, seed, run, &mut Capture::default()).is_err());
        }
        // The default sink cannot silently drop a physical start.
        assert!(run_map(&spec, &input.split, seed, pair, &mut std::io::sink()).is_err());
        let mut changed = d.clone();
        changed.vocabulary.pop();
        let partial = resolve(&input, changed);
        let mut subset = spec.clone();
        subset.seeds.pop();
        subset.seed_plan_sha256 = digest(&(&subset.seeds, &d.study, &d.modes, &d.config)).unwrap();
        subset.validate(&input.split).unwrap();
        input.workers = 2;
        let parallel = resolve(&input, d.clone());
        input.workers = 1;
        input.protocol.initializer.profile = "debug".into();
        let debug = resolve(&input, d);
        for wrong in [partial, parallel, subset, debug] {
            let mut capture = Capture::default();
            assert!(run_map(&wrong, &input.split, seed, pair, &mut capture).is_err());
            assert_eq!(capture.cases, 0);
            assert!(capture.lines.is_empty());
        }
    }
}
