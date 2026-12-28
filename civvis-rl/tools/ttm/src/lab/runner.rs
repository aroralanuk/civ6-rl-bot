//! Plan factories are pure. The parent and every worker independently resolve
//! the same inputs. Only the worker calls run(case, design, sink), after checks.
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader, BufWriter, Write};
use std::path::{Path, PathBuf};
use std::process::Command;

use civvis_env::config::{EnvConfig, SeatKind};
use rayon::prelude::*;
use serde::{Deserialize, Serialize};

use super::protocol::*;
use super::{handler, Result, COMMANDS};

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Protocol {
    pub schema: String,
    pub base: String,
    pub pin: String,
    pub initializer: BuildStamp,
    pub records: Vec<String>,
    pub commands: Vec<String>,
}

impl Protocol {
    pub fn new(initializer: BuildStamp) -> Self {
        Self {
            schema: "av2.protocol/1".into(),
            base: BASE.into(),
            pin: PIN.into(),
            initializer,
            records: [
                "av2.split/1",
                "av2.run/1",
                "av2.case/1",
                OUTCOME,
                EVENT,
                SAMPLE,
            ]
            .map(String::from)
            .into(),
            commands: COMMANDS.iter().map(|(s, _)| s.to_string()).collect(),
        }
    }

    pub fn validate(&self) -> Result<()> {
        self.initializer.validate()?;
        if digest(self)? != digest(&Self::new(self.initializer.clone()))? {
            return Err("unknown lab protocol".into());
        }
        Ok(())
    }
}

pub struct Inputs {
    pub root: PathBuf,
    pub command: String,
    pub workers: usize,
    pub split: Split,
    pub protocol: Protocol,
}

pub type Run = fn(&CaseKey, &Design, &mut dyn TraceSink) -> Result<Outcome>;

pub struct Plan {
    pub seeds: Vec<u64>,
    pub design: Design,
    /// Digests of dependencies specific to this command (including any wheel).
    pub inputs_sha256: BTreeMap<String, String>,
    pub run: Run,
}

impl Inputs {
    pub fn resolve(&self, build: BuildStamp, plan: Plan) -> Result<RunSpec> {
        self.protocol.validate()?;
        let Plan {
            seeds,
            design,
            inputs_sha256,
            ..
        } = plan;
        let spec = RunSpec {
            schema: "av2.run/1".into(),
            build_sha256: digest(&build)?,
            executor_sha256: digest(&(&build.repo_commit, &design.executor, &design.settings))?,
            build,
            command: self.command.clone(),
            workers: self.workers,
            protocol_sha256: digest(&self.protocol)?,
            split_sha256: self.split.commitment()?,
            inputs_sha256,
            design_sha256: digest(&design)?,
            seed_plan_sha256: digest(&(&seeds, &design.study, &design.modes, &design.config))?,
            seeds,
            design,
        };
        spec.validate(&self.split)?;
        Ok(spec)
    }
}

/// Owned facts only. Neither callbacks nor samples can see a mutable simulator.
pub trait TraceSink {
    fn event(&mut self, event: &Event) -> Result<()>;
    fn sample(&mut self, sample: &DecisionSample) -> Result<()>;
    /// Call immediately before each Task 29 Screen1 build or reset. A failure
    /// must stop construction. Other studies keep their original diagnostics.
    fn screen_start(&mut self, _: &CaseKey, _: &str) -> Result<()> {
        Err("no active Screen1 pair".into())
    }
}

/// Only the runner owns case transitions. A Run receives just TraceSink.
pub trait MapSink: TraceSink {
    fn begin(&mut self, key: &CaseKey) -> Result<()>;
    fn screen_marker(&mut self, _: &[u8]) -> Result<()> {
        Err("missing Screen1 constructor log".into())
    }
}

impl MapSink for io::Sink {
    fn begin(&mut self, _: &CaseKey) -> Result<()> {
        Ok(())
    }
}

impl TraceSink for io::Sink {
    fn event(&mut self, _: &Event) -> Result<()> {
        Ok(())
    }
    fn sample(&mut self, _: &DecisionSample) -> Result<()> {
        Ok(())
    }
}

fn line(mut writer: impl Write, record: &impl Serialize) -> Result<()> {
    serde_json::to_writer(&mut writer, record)?;
    writer.write_all(b"\n")?;
    Ok(())
}

struct Files<'a> {
    design: &'a Design,
    current: Option<CaseKey>,
    uses: File,
    events: BufWriter<File>,
    samples: BufWriter<File>,
}

impl MapSink for Files<'_> {
    fn begin(&mut self, key: &CaseKey) -> Result<()> {
        self.current = Some(key.clone());
        line(&mut self.uses, key)?;
        self.uses.sync_data()?;
        Ok(())
    }
    fn screen_marker(&mut self, bytes: &[u8]) -> Result<()> {
        let mut log = io::stderr().lock();
        log.write_all(bytes)?;
        log.flush()?;
        Ok(())
    }
}

impl TraceSink for Files<'_> {
    fn event(&mut self, event: &Event) -> Result<()> {
        if self.current.as_ref() != Some(&event.key) {
            return Err("event for wrong case".into());
        }
        event.validate(self.design)?;
        line(&mut self.events, event)
    }
    fn sample(&mut self, sample: &DecisionSample) -> Result<()> {
        if self.current.as_ref() != Some(&sample.key) {
            return Err("sample for wrong case".into());
        }
        sample.validate(self.design)?;
        line(&mut self.samples, sample)
    }
}

// The worker supplies the run identity. A callback can request a constructor
// for the current case, but cannot select another run or label a different
// RandomAI replicate. Case entry alone never emits a constructor marker.
#[derive(Serialize)]
struct ScreenStart<'a> {
    run_sha256: &'a str,
    variant: &'a str,
    key: &'a CaseKey,
    arm: &'a str,
}

struct ScreenPair<'a> {
    run_sha256: &'a str,
    design: &'a Design,
    key: &'a CaseKey,
    sink: &'a mut dyn MapSink,
    next: Option<usize>,
}

impl TraceSink for ScreenPair<'_> {
    fn event(&mut self, event: &Event) -> Result<()> {
        self.sink.event(event)
    }
    fn sample(&mut self, sample: &DecisionSample) -> Result<()> {
        self.sink.sample(sample)
    }
    fn screen_start(&mut self, key: &CaseKey, arm: &str) -> Result<()> {
        // Leave the pair invalid even if the callback discards an error.
        let i = self.next.take().ok_or("failed Screen1 start")?;
        if self.key != key || self.design.arms.get(i).map(String::as_str) != Some(arm) {
            return Err("wrong Screen1 case or arm order".into());
        }
        let mut bytes = b"av2_screen1 start ".to_vec();
        line(
            &mut bytes,
            &ScreenStart {
                run_sha256: self.run_sha256,
                variant: &self.design.variant,
                key,
                arm,
            },
        )?;
        self.sink.screen_marker(&bytes)?;
        self.next = Some(i + 1);
        Ok(())
    }
}

pub fn run_map(
    spec: &RunSpec,
    split: &Split,
    seed: u64,
    run: Run,
    sink: &mut dyn MapSink,
) -> Result<Vec<u8>> {
    let mut rows = vec![];
    let run_sha256 = digest(spec)?;
    let keys = spec.keys(split, seed)?;
    let screen = spec.command == "interventions" && spec.design.study == Study::Screen1;
    if screen {
        super::contrasts::validate_treatment(&spec.design)?;
        if spec.build.profile != "release"
            || spec.workers != 1
            || spec.seeds.len() != 12
            || spec.seeds != split.roles.screen1
        {
            return Err("expected the complete serial Screen1 release".into());
        }
    }
    for key in keys {
        key.authorize(split)?;
        sink.begin(&key)?;
        let outcome = if screen {
            let mut pair = ScreenPair {
                run_sha256: &run_sha256,
                key: &key,
                design: &spec.design,
                sink,
                next: Some(0),
            };
            let outcome = run(&key, &spec.design, &mut pair)?;
            if pair.next != Some(spec.design.arms.len()) {
                return Err("incomplete Screen1 starts".into());
            }
            outcome
        } else {
            run(&key, &spec.design, sink)?
        };
        outcome.validate(&key, &spec.design)?;
        line(
            &mut rows,
            &OutcomeRow {
                schema: OUTCOME.into(),
                key,
                variant: spec.design.variant.clone(),
                executor: spec.design.executor.clone(),
                run_sha256: run_sha256.clone(),
                outcome,
            },
        )?;
    }
    Ok(rows)
}

fn validate_shard_turns(
    spec: &RunSpec,
    split: &Split,
    seed: u64,
    bytes: &[u8],
) -> Result<Vec<[u32; 2]>> {
    let mut lines = std::str::from_utf8(bytes)?.lines();
    let expected = digest(spec)?;
    let mut turns = vec![];
    for key in spec.keys(split, seed)? {
        let row: OutcomeRow = serde_json::from_str(lines.next().ok_or("partial map shard")?)?;
        if row.schema != OUTCOME
            || row.key != key
            || row.run_sha256 != expected
            || row.variant != spec.design.variant
            || row.executor != spec.design.executor
        {
            return Err(format!("mismatched shard for {key:?}").into());
        }
        row.outcome.validate(&key, &spec.design)?;
        turns.push([row.outcome.native.turn, row.outcome.ttm.turn]);
    }
    if lines.next().is_some() || !bytes.ends_with(b"\n") {
        return Err("extra or unterminated row".into());
    }
    Ok(turns)
}

pub fn validate_shard(spec: &RunSpec, split: &Split, seed: u64, bytes: &[u8]) -> Result<()> {
    validate_shard_turns(spec, split, seed, bytes).map(|_| ())
}

/// Validate the same bytes that are hashed, one record at a time. Sample
/// tensors and full-game event logs must not be buffered for the whole map.
fn audit_lines<T: serde::de::DeserializeOwned>(
    path: &Path,
    mut check: impl FnMut(T) -> Result<()>,
) -> Result<String> {
    use sha2::{Digest, Sha256};
    let mut input = BufReader::new(File::open(path)?);
    let mut hash = Sha256::new();
    let mut row = vec![];
    while input.read_until(b'\n', &mut row)? != 0 {
        if !row.ends_with(b"\n") {
            return Err("unterminated sidecar row".into());
        }
        check(serde_json::from_slice(&row)?)?;
        hash.update(&row);
        row.clear();
    }
    Ok(format!("{:x}", hash.finalize()))
}

/// A case can emit no events or samples. Once its successor emits a row, it
/// can never appear again. Return true at a change of case.
fn advance(keys: &mut &[CaseKey], key: &CaseKey) -> Result<bool> {
    let n = keys
        .iter()
        .position(|k| k == key)
        .ok_or("foreign or out-of-order sidecar key")?;
    *keys = &keys[n..];
    Ok(n != 0)
}

fn audit_map(
    dir: &Path,
    spec: &RunSpec,
    split: &Split,
    seed: u64,
    bytes: &[u8],
) -> Result<Vec<u8>> {
    let turns = validate_shard_turns(spec, split, seed, bytes)?;
    let keys = spec.map_keys(split, seed)?;
    let mut sums = BTreeMap::new();
    sums.insert("outcomes.jsonl", sha256(bytes));
    let mut expected = keys.iter();
    let uses = audit_lines(&dir.join("uses.jsonl"), |key: CaseKey| {
        if expected.next() != Some(&key) {
            return Err("unexpected or duplicate map use".into());
        }
        Ok(())
    })?;
    if expected.next().is_some() {
        return Err("missing map use".into());
    }
    sums.insert("uses.jsonl", uses);

    let mut remaining = keys.as_slice();
    let mut next = [0; 2];
    let events = audit_lines(&dir.join("events.jsonl"), |event: Event| {
        if advance(&mut remaining, &event.key)? {
            next = [0; 2];
        }
        let case_index = keys.len() - remaining.len();
        event.validate(&spec.design)?;
        let arm = spec
            .design
            .arms
            .iter()
            .position(|id| *id == event.arm)
            .ok_or("unknown event arm")?;
        if event.sequence != next[arm] || event.turn > turns[case_index][arm] {
            return Err("invalid event sequence or turn".into());
        }
        next[arm] += 1;
        Ok(())
    })?;
    sums.insert("events.jsonl", events);

    let mut remaining = keys.as_slice();
    let mut last = None;
    let samples = audit_lines(&dir.join("samples.jsonl"), |sample: DecisionSample| {
        if advance(&mut remaining, &sample.key)? {
            last = None;
        }
        if last.is_some_and(|step| step >= sample.step) {
            return Err("duplicate or out-of-order decision sample".into());
        }
        last = Some(sample.step);
        sample.validate(&spec.design)
    })?;
    sums.insert("samples.jsonl", samples);
    Ok(serde_json::to_vec(&sums)?)
}

/// An interrupted attempt retains its use ledger. Never silently rerun a
/// partially consumed map. A directory rename publishes all streams together.
pub fn publish_map(dir: &Path, spec: &RunSpec, split: &Split, seed: u64, run: Run) -> Result<()> {
    spec.keys(split, seed)?;
    let ready = dir.join(seed.to_string());
    let tmp = dir.join(format!("{seed}.partial"));
    // Claim first. Another writer could otherwise publish between the
    // existence check and our acquisition of the partial directory.
    fs::create_dir(&tmp)?;
    if ready.try_exists()? {
        fs::remove_dir(&tmp)?;
        return Err("map already published".into());
    }
    let mut sink = Files {
        design: &spec.design,
        current: None,
        uses: File::create_new(tmp.join("uses.jsonl"))?,
        events: BufWriter::new(File::create_new(tmp.join("events.jsonl"))?),
        samples: BufWriter::new(File::create_new(tmp.join("samples.jsonl"))?),
    };
    let bytes = run_map(spec, split, seed, run, &mut sink)?;
    sink.events.flush()?;
    sink.samples.flush()?;
    let sums = audit_map(&tmp, spec, split, seed, &bytes)?;
    fs::write(tmp.join("outcomes.jsonl"), bytes)?;
    fs::write(tmp.join("sha256.json"), sums)?;
    fs::rename(tmp, ready)?;
    Ok(())
}

pub fn resume_map(dir: &Path, spec: &RunSpec, split: &Split, seed: u64) -> Result<Vec<u8>> {
    let map = dir.join(seed.to_string());
    let bytes = fs::read(map.join("outcomes.jsonl"))?;
    if fs::read(map.join("sha256.json"))? != audit_map(&map, spec, split, seed, &bytes)? {
        return Err("modified map artifact".into());
    }
    Ok(bytes)
}

// Keep the game-free check, parent and worker on the same input validation
// path. Building a plan neither publishes a directory nor invokes its Run.
fn resolve_plans(input: &Inputs) -> Result<BTreeMap<String, (RunSpec, Run)>> {
    let build = BuildStamp::current()?;
    build.validate()?;
    input.protocol.validate()?;
    let plans = handler(&input.command)?.require()?(input)?;
    if plans.is_empty() {
        return Err("empty lab handler".into());
    }
    let mut runs = BTreeMap::new();
    for plan in plans {
        let run = plan.run;
        let spec = input.resolve(build.clone(), plan)?;
        if runs.insert(digest(&spec)?, (spec, run)).is_some() {
            return Err("duplicate plan".into());
        }
    }
    Ok(runs)
}

/// Resolve the exact digest a subsequent Task 27 dispatch would publish.
pub fn check_causes(input: &Inputs) -> Result<String> {
    digest(&causes_spec(input)?)
}

/// Return the same manifest the coordinator would publish as run.json.
/// Keep the callback private and never invoke it during a preview.
pub fn causes_spec(input: &Inputs) -> Result<RunSpec> {
    if input.command != "causes" {
        return Err("expected attribution".into());
    }
    let runs = resolve_plans(input)?;
    if runs.len() != 1 {
        return Err("expected one attribution plan".into());
    }
    runs.into_values()
        .next()
        .map(|(spec, _)| spec)
        .ok_or_else(|| "missing attribution plan".into())
}

/// A serial reservation binds the order of the physical starts, including
/// failures. The marker rehearsal uses the same traversal as the dispatcher.
pub fn serial_maps<T>(spec: &RunSpec, run: impl FnMut(u64) -> Result<T>) -> Result<Vec<T>> {
    if spec.workers != 1 {
        return Err("serial map traversal requires one worker".into());
    }
    spec.seeds.iter().copied().map(run).collect()
}

fn parallel_causes(
    pool: &rayon::ThreadPool,
    dir: &Path,
    seeds: &[u64],
    command: impl Fn(u64) -> Result<Command> + Sync,
    read: impl Fn(u64) -> Result<Vec<u8>> + Sync,
    mut stderr: impl Write,
) -> Result<Vec<Vec<u8>>> {
    // Keep raw constructor logs even if a worker crashes. Never infer physical
    // starts from the expected schedule or interleave writes from processes.
    let log = |seed| dir.join(format!("{seed}.stderr"));
    let mut shards = vec![Vec::new(); seeds.len()];
    pool.install(|| {
        seeds
            .par_iter()
            .zip(&mut shards)
            .try_for_each(|(&seed, shard)| -> Result<()> {
                let mut child = command(seed)?;
                let status = child
                    .env("RAYON_NUM_THREADS", "1")
                    .stderr(File::create_new(log(seed))?)
                    .status()?;
                if !status.success() {
                    return Err(format!(
                        "worker {seed} exited {status}, see {}",
                        log(seed).display()
                    )
                    .into());
                }
                *shard = read(seed)?;
                Ok(())
            })
    })?;
    // This is a map-ordered projection of the original bytes, not a timeline.
    for &seed in seeds {
        io::copy(&mut File::open(log(seed))?, &mut stderr)?;
    }
    Ok(shards)
}

/// Replay the CLI in each process, binding private worker arguments to an
/// already published parent specification. No caller can supply a raw case.
pub fn dispatch(input: Inputs, worker: Option<(String, u64)>) -> Result<()> {
    let runs = resolve_plans(&input)?;
    let root = input.root.join(&input.command);
    let parallel = input.command == "causes" && input.workers > 1;
    if parallel {
        let (id, (spec, _)) = runs.first_key_value().ok_or("missing attribution plan")?;
        if runs.len() != 1
            || spec.build.profile != "release"
            || spec.build_sha256 != digest(&input.protocol.initializer)?
        {
            return Err("parallel causes requires the initializing release".into());
        }
        super::custody::check_causes_reservations(&input.root, &input.split, id)?;
        if worker.is_none() {
            // Claim the whole campaign before publishing any plan. No resume.
            fs::create_dir(&root)?;
        }
    }
    if let Some((id, seed)) = worker {
        let (spec, run) = runs.get(&id).ok_or("unknown or stale worker plan")?;
        let dir = root.join(id);
        if fs::read(dir.join("run.json"))? != serde_json::to_vec(spec)? {
            return Err("worker stamp differs from parent".into());
        }
        return publish_map(&dir, spec, &input.split, seed, *run);
    }
    let pool = (input.workers > 1)
        .then(|| {
            rayon::ThreadPoolBuilder::new()
                .num_threads(input.workers)
                .build()
        })
        .transpose()?;
    for (id, (spec, _)) in runs {
        let dir = root.join(&id);
        fs::create_dir_all(&dir)?;
        let manifest = dir.join("run.json");
        let bytes = serde_json::to_vec(&spec)?;
        if manifest.try_exists()? {
            if fs::read(&manifest)? != bytes {
                return Err("stale run manifest".into());
            }
        } else {
            File::create_new(&manifest)?.write_all(&bytes)?;
        }
        let command = |seed: u64| -> Result<Command> {
            let mut cmd = Command::new(std::env::current_exe()?);
            cmd.arg(&input.command)
                .arg("--root")
                .arg(&input.root)
                .arg("--workers")
                .arg(input.workers.to_string())
                .arg("--worker")
                .arg(&id)
                .arg(seed.to_string());
            Ok(cmd)
        };
        let read = |seed| resume_map(&dir, &spec, &input.split, seed);
        let run = |seed: u64| -> Result<_> {
            if !dir.join(seed.to_string()).try_exists()? {
                let mut child = command(seed)?;
                if input.workers > 1 {
                    child.env("RAYON_NUM_THREADS", "1");
                }
                let status = child.status()?;
                if !status.success() {
                    return Err(format!("worker {seed} exited {status}").into());
                }
            }
            read(seed)
        };
        let shards = match &pool {
            Some(pool) if parallel => {
                parallel_causes(pool, &dir, &spec.seeds, command, read, io::stderr())?
            }
            Some(pool) => pool.install(|| {
                spec.seeds
                    .par_iter()
                    .copied()
                    .map(run)
                    .collect::<Result<Vec<_>>>()
            })?,
            None => serial_maps(&spec, run)?,
        };
        let mut stdout = io::stdout().lock();
        for shard in shards {
            stdout.write_all(&shard)?;
        }
    }
    Ok(())
}

// Synthetic, game-free records. Never use the fixture allowlist as a campaign split.
pub fn fixture(build: BuildStamp) -> Result<(Split, RunSpec)> {
    let input = Inputs {
        root: PathBuf::new(),
        command: "controls".into(),
        workers: 1,
        protocol: Protocol::new(build.clone()),
        split: Split {
            schema: "av2.split/1".into(),
            base: BASE.into(),
            pin: PIN.into(),
            roles: Roles {
                engineering: vec![778000],
                ..Default::default()
            },
            confirmation: Confirmation {
                state: "HOLD".into(),
                digest: None,
            },
            policy_sha256: sha256(b"synthetic policy"),
            exclusions_sha256: sha256(b"synthetic exclusions"),
        },
    };
    let mut config = EnvConfig::micro_duel();
    config.max_turns = 3;
    config.seats = vec![SeatKind::Learner, SeatKind::Basic, SeatKind::Basic];
    let spec = input.resolve(
        build,
        Plan {
            seeds: input.split.roles.engineering.clone(),
            inputs_sha256: BTreeMap::new(),
            design: Design {
                study: Study::Engineering,
                config,
                modes: vec![false, true],
                arms: ["native-fixture".into(), "ttm-fixture".into()],
                variant: "synthetic".into(),
                executor: "fixture".into(),
                profile: "fixture".into(),
                contract: civvis_env::manifest::CONTRACT.into(),
                encoder: "fixture".into(),
                vocabulary: vec!["none".into()],
                settings: BTreeMap::new(),
            },
            run: |_, _, _| Ok(Outcome::example()),
        },
    )?;
    Ok((input.split, spec))
}

impl Outcome {
    pub fn example() -> Self {
        let summary = Summary {
            winner: None,
            turn: 4,
            verdict: 2,
            score: [1, 1],
            cities: [1, 1],
            power: [1.5, 1.5],
        };
        let arm = |id: &str| Arm {
            id: id.into(),
            victory_type: "none".into(),
            end_cause: "turn_cap".into(),
            military_provenance: "none".into(),
            alive: [true; 2],
            turns: 3,
            growth: [0; 2],
            spend: [0; 2],
            branching: vec![],
            overflows: 0,
            caps: 0,
            replans: 0,
            cpu_ns: 0,
            wall_ns: 0,
            counters: BTreeMap::new(),
            snapshots: HORIZONS.map(|horizon| Snapshot {
                horizon,
                at_risk: false,
                terminal: true,
                alive: [true; 2],
                score: summary.score,
                cities: summary.cities,
                power: summary.power,
                growth: [0; 2],
                spend: [0; 2],
            }),
        };
        Self {
            native_detail: arm("native-fixture"),
            ttm_detail: arm("ttm-fixture"),
            native: summary.clone(),
            ttm: summary,
            coverage: Coverage::default(),
        }
    }
}

impl Event {
    pub fn example(key: CaseKey) -> Self {
        let digests = || Digests {
            game: sha256(b"game"),
            log: sha256(b"log"),
            visible: sha256(b"visible"),
        };
        Self {
            schema: EVENT.into(),
            seat: key.seat,
            key,
            arm: "ttm-fixture".into(),
            sequence: 0,
            turn: 1,
            decision: 0,
            plan: Some(0),
            frame: Some(0),
            parent: None,
            order_offset: 0,
            source: Source::Proposal,
            origin: Origin::Observed,
            action: Some(civvis::game::Action::EndTurn),
            prefix_len: 2,
            index: Some(0),
            full_rank: Some(0),
            refused: None,
            error: None,
            before: digests(),
            after: digests(),
            units: vec![],
            queues: vec![],
            resources: vec![],
            captures: vec![],
            status: "pending".into(),
            end_cause: None,
        }
    }
}

impl DecisionSample {
    pub fn example(key: CaseKey) -> Self {
        use civvis_domination::encoder::DominationEncoder;
        use civvis_env::plugin::Encoder;
        let obs = DominationEncoder.spec(&EnvConfig::micro_duel());
        Self {
            schema: SAMPLE.into(),
            key,
            step: 0,
            chosen: 0,
            intervention: false,
            refused: false,
            synthetic: true,
            terminal: false,
            inputs: PublicTensors {
                spatial: vec![0.; obs.planes * obs.height * obs.width],
                global: vec![0.; obs.global],
                cand_feats: vec![0.; 2 * obs.feat_dim],
                cand_kind: vec![0, 1],
                cand_id: vec![0, 0],
                cand_tiles: vec![[-1; 4]; 2],
                mask: vec![true, true],
                count: 2,
            },
        }
    }
}

pub fn init(root: &Path) -> Result<()> {
    let build = BuildStamp::current()?;
    build.validate()?;
    let (split, spec) = fixture(build.clone())?;
    let seed = spec.seeds[0];
    let key = spec.keys(&split, seed)?[0].clone();
    let good = run_map(
        &spec,
        &split,
        seed,
        |_, _, _| Ok(Outcome::example()),
        &mut io::sink(),
    )?;
    validate_shard(&spec, &split, seed, &good)?;
    let bad = &good[..good.iter().position(|&b| b == b'\n').unwrap() + 1];
    let protocol = root.join("protocol.json");
    let dir = root.join("fixtures");
    if protocol.try_exists()? {
        return Err("protocol already initialized".into());
    }
    fs::create_dir_all(root)?;
    fs::create_dir(&dir)?;
    fs::write(dir.join("split.json"), split.canonical_bytes()?)?;
    fs::write(dir.join("run.json"), serde_json::to_vec_pretty(&spec)?)?;
    fs::write(dir.join("good.jsonl"), &good)?;
    fs::write(dir.join("bad.jsonl"), bad)?;
    // Schema examples only. These keys grant no map access.
    let mut pilot = File::create_new(dir.join("pilot.jsonl"))?;
    for (study, opp, max_turns, replicate) in [
        (Study::PilotA, SeatKind::Random, 100, 5),
        (Study::PilotC, SeatKind::Basic, 250, 0),
    ] {
        let mut example = CaseKey {
            study,
            opp,
            max_turns,
            replicate,
            seed: 760001,
            seat: 1,
            ..key.clone()
        };
        example.opponent_seed_salt = example.salt();
        example.validate()?;
        line(&mut pilot, &example)?;
    }
    line(
        File::create_new(dir.join("event.jsonl"))?,
        &Event::example(key.clone()),
    )?;
    line(
        File::create_new(dir.join("sample.jsonl"))?,
        &DecisionSample::example(key),
    )?;
    File::create_new(protocol)?.write_all(&serde_json::to_vec_pretty(&Protocol::new(build))?)?;
    Ok(())
}

#[cfg(all(test, unix))]
#[test]
fn parallel_causes_preserves_order_and_failed_worker_logs() -> Result<()> {
    let dir = std::env::temp_dir().join(format!("av2-map-workers-{}", std::process::id()));
    fs::create_dir(&dir)?;
    let pool = rayon::ThreadPoolBuilder::new().num_threads(2).build()?;
    // The first process must be alive when the second starts, and cannot
    // finish until the second shard has been read. Bound both waits.
    let command = |seed: u64| {
        let mut cmd = Command::new("sh");
        cmd.current_dir(&dir)
            .args([
                "-ec",
                r#"
                test "$RAYON_NUM_THREADS" = 1
                echo "$1" >&2
                case "$1" in
                    10000) wait_for=second.read ;;
                    10001) wait_for=10000.stderr ;;
                    *) exit 42 ;;
                esac
                n=0
                until test -s "$wait_for"; do
                    n=$((n+1))
                    test "$n" -lt 100 || exit 43
                    sleep 0.05
                done
            "#,
                "worker",
            ])
            .arg(seed.to_string());
        Ok(cmd)
    };
    let read = |seed: u64| {
        if seed == 10001 {
            fs::write(dir.join("second.read"), b"done")?;
        }
        Ok(seed.to_string().into_bytes())
    };
    let mut log = Vec::new();
    let seeds = [10000, 10001];
    let shards = parallel_causes(&pool, &dir, &seeds, command, read, &mut log)?;
    assert_eq!(shards, [b"10000", b"10001"]);
    assert_eq!(log, b"10000\n10001\n");
    assert!(parallel_causes(&pool, &dir, &seeds, command, read, &mut log).is_err());
    assert!(parallel_causes(&pool, &dir, &[10002], command, read, &mut log).is_err());
    assert_eq!(fs::read(dir.join("10002.stderr"))?, b"10002\n");
    assert_eq!(log, b"10000\n10001\n");
    fs::remove_dir_all(&dir)?;
    Ok(())
}
