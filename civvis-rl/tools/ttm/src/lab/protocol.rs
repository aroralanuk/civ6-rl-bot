//! Stable wire types. All digests of records use compact serde_json in field
//! order, sorted maps, no trailing newline. JSONL files end in a newline.
//! The split commitment uses Python's canonical file bytes, including newline.
use std::collections::{BTreeMap, BTreeSet};
use std::{env, fs};

use civvis::action_space::KINDS;
use civvis::game::Action;
use civvis::rules::Rules;
use civvis_domination::encoder::DominationEncoder;
use civvis_env::config::{EnvConfig, SeatKind, SeatKind::*};
use civvis_env::manifest::CIVVIS_COMMIT;
use civvis_env::plugin::Encoder;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use super::Result;

pub const BASE: &str = "f5f79281e73f58de9de0bd2375b855b87bd73bd2";
pub const PIN: &str = "0e087d42e7e21ccba2bf941a528bf305fc9da50f";
pub const OUTCOME: &str = "av2.outcome/1";
pub const EVENT: &str = "av2.event/1";
pub const SAMPLE: &str = "av2.sample/1";

pub fn sha256(bytes: &[u8]) -> String {
    format!("{:x}", Sha256::digest(bytes))
}

pub fn digest(value: &impl Serialize) -> Result<String> {
    Ok(sha256(&serde_json::to_vec(value)?))
}

pub(super) fn hex(value: &str, len: usize) -> bool {
    value.len() == len
        && value
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
}

#[derive(Clone, Debug, Deserialize, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Split {
    pub schema: String,
    pub base: String,
    pub pin: String,
    pub roles: Roles,
    pub confirmation: Confirmation,
    pub exclusions_sha256: String,
    pub policy_sha256: String,
}

#[derive(Clone, Debug, Default, Deserialize, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Roles {
    pub dev: Vec<u64>,
    pub calibration: Vec<u64>,
    pub engineering: Vec<u64>,
    pub screen1: Vec<u64>,
    pub screen2: Vec<u64>,
    pub extension: Vec<u64>,
    pub pilot: Vec<u64>,
    pub stress: Vec<u64>,
    pub fit: Vec<u64>,
    pub tune: Vec<u64>,
    pub r#final: Vec<u64>,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Confirmation {
    pub state: String,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    pub digest: Option<String>,
}

fn ordered(seeds: &[u64]) -> bool {
    seeds.windows(2).all(|w| w[0] < w[1])
}

impl Split {
    pub fn parse(bytes: &[u8]) -> Result<Self> {
        let split: Self = serde_json::from_slice(bytes)?;
        split.validate()?;
        Ok(split)
    }

    /// Match custody._encode(document) followed by the file's final newline.
    pub(super) fn canonical_bytes(&self) -> Result<Vec<u8>> {
        let mut doc = serde_json::to_value(self)?;
        doc.sort_all_objects();
        let mut bytes = serde_json::to_vec(&doc)?;
        bytes.push(b'\n');
        Ok(bytes)
    }

    pub fn commitment(&self) -> Result<String> {
        Ok(sha256(&self.canonical_bytes()?))
    }

    pub fn validate(&self) -> Result<()> {
        if self.schema != "av2.split/1"
            || self.base != BASE
            || self.pin != PIN
            || !hex(&self.exclusions_sha256, 64)
            || !hex(&self.policy_sha256, 64)
        {
            return Err("unknown or unpinned split".into());
        }
        match (self.confirmation.state.as_str(), &self.confirmation.digest) {
            ("HOLD", None) => (),
            ("SEALED", Some(d)) if hex(d, 64) => (),
            _ => return Err("invalid confirmation commitment".into()),
        }
        use Study::*;
        let mut seen = BTreeSet::new();
        for study in [
            A,
            D,
            Engineering,
            Screen1,
            Screen2,
            Extension,
            PilotA,
            Stress,
            Fit,
            Tune,
            Final,
        ] {
            let ids = study.maps(&self.roles);
            if !ordered(ids)
                || ids
                    .iter()
                    .any(|&id| !study.in_range(id) || !seen.insert(id))
            {
                return Err(
                    format!("unsorted, overlapping or out-of-role maps for {study:?}").into(),
                );
            }
        }
        Ok(())
    }
}

#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Serialize)]
pub enum Study {
    A,
    B,
    C,
    D,
    #[serde(rename = "H-A")]
    ConfirmationA,
    #[serde(rename = "H-C")]
    ConfirmationC,
    #[serde(rename = "P-A")]
    PilotA,
    #[serde(rename = "P-C")]
    PilotC,
    #[serde(rename = "screen1")]
    Screen1,
    #[serde(rename = "screen2")]
    Screen2,
    #[serde(rename = "extension")]
    Extension,
    #[serde(rename = "stress")]
    Stress,
    #[serde(rename = "engineering")]
    Engineering,
    #[serde(rename = "fit")]
    Fit,
    #[serde(rename = "tune")]
    Tune,
    #[serde(rename = "final")]
    Final,
}

impl Study {
    fn in_range(self, seed: u64) -> bool {
        use Study::*;
        match self {
            A | B | C => (10000..10050).contains(&seed),
            ConfirmationA | ConfirmationC => (800000..900000).contains(&seed),
            D => (300000..300200).contains(&seed),
            Engineering => {
                (100000..1000000).contains(&seed)
                    && !(300000..300200).contains(&seed)
                    && !(760000..778000).contains(&seed)
                    && !(800000..900000).contains(&seed)
            }
            Screen1 | Screen2 | Extension | PilotA | PilotC | Stress => {
                (760000..770000).contains(&seed)
            }
            Fit => (770000..774000).contains(&seed),
            Tune => (774000..776000).contains(&seed),
            Final => (776000..778000).contains(&seed),
        }
    }

    fn maps(self, r: &Roles) -> &[u64] {
        match self {
            Self::A | Self::B | Self::C => &r.dev,
            Self::D => &r.calibration,
            // The public split never contains a roster. A commitment is not
            // an authorization, even after the custodian marks it SEALED.
            Self::ConfirmationA | Self::ConfirmationC => &[],
            Self::PilotA | Self::PilotC => &r.pilot,
            Self::Screen1 => &r.screen1,
            Self::Screen2 => &r.screen2,
            Self::Extension => &r.extension,
            Self::Stress => &r.stress,
            Self::Engineering => &r.engineering,
            Self::Fit => &r.fit,
            Self::Tune => &r.tune,
            Self::Final => &r.r#final,
        }
    }

    fn replicates(self, opp: SeatKind) -> u64 {
        match (opp, self) {
            (Basic, _) => 1,
            (Random, Self::Screen1) => 2,
            (Random, _) => 6,
            _ => 0,
        }
    }
}

#[derive(Clone, Debug, Deserialize, PartialEq, Serialize)]
#[serde(deny_unknown_fields)]
pub struct CaseKey {
    pub study: Study,
    pub seed: u64,
    pub seat: usize,
    pub fog_honest: bool,
    pub replicate: u64,
    pub opponent_seed_salt: u64,
    pub opp: SeatKind,
    pub free_cities: SeatKind,
    pub max_turns: u32,
}

impl CaseKey {
    pub(super) fn salt(&self) -> u64 {
        if self.opp == Basic {
            return 0;
        }
        let domain = match self.study {
            Study::A => return self.replicate,
            Study::PilotA => 0xb2_u64,
            Study::ConfirmationA => 0xb3,
            _ => 0xb1,
        };
        // Disjoint maps, seat bit and replicate nibble guarantee distinct C5
        // words across new cases. Only modes/variants intentionally pair.
        let word = (domain << 56) | (self.seed << 8) | ((self.seat as u64) << 4) | self.replicate;
        word ^ self.seed ^ (1 - self.seat as u64)
    }

    pub fn validate(&self) -> Result<()> {
        let matchup = (self.opp, self.max_turns);
        let valid = match self.study {
            Study::A | Study::PilotA | Study::ConfirmationA => matchup == (Random, 100),
            Study::B => matchup == (Basic, 100),
            Study::C | Study::D | Study::PilotC | Study::ConfirmationC => matchup == (Basic, 250),
            Study::Engineering => (1..=250).contains(&self.max_turns),
            _ => matches!(matchup, (Random, 100) | (Basic, 250)),
        };
        if !valid
            || !self.study.in_range(self.seed)
            || self.seat > 1
            || self.free_cities != Basic
            || self.replicate >= self.study.replicates(self.opp)
            || self.opponent_seed_salt != self.salt()
        {
            return Err("invalid matchup, seat, replicate or C5 salt".into());
        }
        Ok(())
    }

    /// Validate membership again at the constructor boundary, including resume.
    pub fn authorize(&self, split: &Split) -> Result<()> {
        self.validate()?;
        if self
            .study
            .maps(&split.roles)
            .binary_search(&self.seed)
            .is_err()
        {
            return Err("map not allocated to study".into());
        }
        Ok(())
    }

    /// Resolve the teacher-first template without constructing a game.
    pub fn config(&self, design: &Design) -> Result<EnvConfig> {
        self.validate()?;
        let mut cfg = design.config.clone();
        if cfg.seats.len() != 3
            || cfg.seats[1..] != [self.opp, self.free_cities]
            || cfg.max_turns != self.max_turns
            || design.study != self.study
        {
            return Err("case and design disagree".into());
        }
        cfg.seats.swap(0, self.seat);
        cfg.opponents_fog_honest = self.fog_honest;
        cfg.opponent_seed_salt = self.opponent_seed_salt;
        Ok(cfg)
    }
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct BuildStamp {
    pub repo_commit: String,
    pub clean: bool,
    pub civvis_commit: String,
    pub submodule_clean: bool,
    pub cargo_lock_sha256: String,
    pub civvis_lock_sha256: String,
    pub scripts_config_sha256: String,
    pub binary_sha256: String,
    pub rustc: String,
    pub platform: String,
    pub profile: String,
    pub rustflags: String,
    pub features: Vec<String>,
    pub rules_fingerprint: String,
}

impl BuildStamp {
    // These are the required capabilities of this revision of the lab, even
    // when an individual run leaves trace collection disabled at runtime.
    const FEATURES: [&str; 4] = [
        "v2-lab",
        "civvis-domination/testing",
        "civvis-env/trace",
        "civvis/closed-experiments",
    ];
    // Bind the declared civvis-env/trace capability to compiled symbols so
    // dropping the Cargo feature breaks compilation instead of passing tests.
    const _TRACE_SET: fn(&mut civvis_env::env::Env, bool) = civvis_env::env::Env::set_trace;
    const _TRACE_DRAIN: fn(&mut civvis_env::env::Env) -> Vec<civvis_env::trace::Event> =
        civvis_env::env::Env::drain_trace;

    pub fn current() -> Result<Self> {
        if env::vars_os().any(|(k, _)| k.as_encoded_bytes().starts_with(b"CIVVIS_")) {
            return Err("unset CIVVIS_ overrides for lab provenance".into());
        }
        Ok(Self {
            repo_commit: env!("AV2_REVISION").into(),
            clean: env!("AV2_CLEAN") == "true",
            civvis_commit: env!("AV2_PIN").into(),
            submodule_clean: env!("AV2_SUB_CLEAN") == "true",
            cargo_lock_sha256: sha256(include_bytes!("../../../../Cargo.lock")),
            civvis_lock_sha256: sha256(include_bytes!(
                "../../../../../third_party/CIVVIS/Cargo.lock"
            )),
            scripts_config_sha256: sha256(include_bytes!(concat!(env!("OUT_DIR"), "/av2-inputs"))),
            binary_sha256: sha256(&fs::read(env::current_exe()?)?),
            rustc: env!("AV2_RUSTC").into(),
            platform: env!("AV2_TARGET").into(),
            profile: env!("AV2_PROFILE").into(),
            rustflags: env!("AV2_CARGO_ENCODED_RUSTFLAGS").into(),
            features: Self::FEATURES.map(String::from).into(),
            rules_fingerprint: Rules::shared().source_fingerprint().into(),
        })
    }

    pub fn validate(&self) -> Result<()> {
        if !self.clean
            || !self.submodule_clean
            || !hex(&self.repo_commit, 40)
            || self.civvis_commit != PIN
            || CIVVIS_COMMIT != PIN
            || [
                &self.cargo_lock_sha256,
                &self.civvis_lock_sha256,
                &self.binary_sha256,
                &self.scripts_config_sha256,
            ]
            .iter()
            .any(|s| !hex(s, 64))
            || self.scripts_config_sha256 == sha256(b"")
            || self.rules_fingerprint.is_empty()
            || self.platform.is_empty()
            || self.rustc.is_empty()
            || self.features != Self::FEATURES
        {
            return Err("dirty, incomplete or unpinned lab build".into());
        }
        Ok(())
    }
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Design {
    pub study: Study,
    /// Teacher in slot zero. CaseKey resolves the swap, mode and salt.
    pub config: EnvConfig,
    pub modes: Vec<bool>,
    /// Expected native and through-interface arm IDs, in summary order.
    pub arms: [String; 2],
    pub variant: String,
    pub executor: String,
    pub profile: String,
    pub contract: String,
    pub encoder: String,
    pub vocabulary: Vec<String>,
    pub settings: BTreeMap<String, serde_json::Value>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct RunSpec {
    pub schema: String,
    pub build: BuildStamp,
    pub build_sha256: String,
    pub executor_sha256: String,
    pub command: String,
    pub workers: usize,
    pub protocol_sha256: String,
    pub split_sha256: String,
    pub inputs_sha256: BTreeMap<String, String>,
    pub design: Design,
    pub design_sha256: String,
    pub seeds: Vec<u64>,
    pub seed_plan_sha256: String,
}

impl RunSpec {
    pub fn validate(&self, split: &Split) -> Result<()> {
        self.build.validate()?;
        split.validate()?;
        let d = &self.design;
        if self.schema != "av2.run/1"
            || self.workers == 0
            || !hex(&self.protocol_sha256, 64)
            || self.build_sha256 != digest(&self.build)?
            || self.executor_sha256 != digest(&(&self.build.repo_commit, &d.executor, &d.settings))?
            || self.split_sha256 != split.commitment()?
            || self.design_sha256 != digest(d)?
            || self.seed_plan_sha256 != digest(&(&self.seeds, &d.study, &d.modes, &d.config))?
            || self
                .inputs_sha256
                .iter()
                .any(|(k, v)| k.is_empty() || !hex(v, 64))
            || self.seeds.is_empty()
            || !ordered(&self.seeds)
            || self
                .seeds
                .iter()
                .any(|id| d.study.maps(&split.roles).binary_search(id).is_err())
            || !matches!(d.modes.as_slice(), [true] | [false] | [false, true])
            || !matches!(
                d.config.seats.as_slice(),
                [Learner | Advanced, Basic | Random, Basic]
            )
            || d.config.max_decisions != 0
            || d.arms.iter().any(String::is_empty)
            || d.arms[0] == d.arms[1]
            || d.config.opponent_seed_salt != 0
            || [&d.variant, &d.executor, &d.profile, &d.contract, &d.encoder]
                .iter()
                .any(|s| s.is_empty())
        {
            return Err("incomplete, stale or unauthorized run specification".into());
        }
        // A valid digest never grants access to another command's panel.
        use Study::*;
        // CaseKey fixes the horizon and controllers. Candidate budgets may
        // vary, but a matched map always uses the original world and rules.
        if d.study != Engineering {
            let expected = EnvConfig {
                max_turns: d.config.max_turns,
                seats: d.config.seats.clone(),
                opponents_fog_honest: d.config.opponents_fog_honest,
                k_max: d.config.k_max,
                order_cap: d.config.order_cap,
                ..EnvConfig::micro_duel()
            };
            if d.config != expected {
                return Err("study requires the registered Micro-Duel world and rules".into());
            }
        }
        let allowed = match (self.command.as_str(), d.study) {
            (
                "controls" | "reference" | "causes" | "executor" | "interventions",
                C | Engineering,
            ) => true,
            ("interventions" | "screen", Screen1) => d.modes == [true],
            ("screen", Screen2 | Extension | Stress) => true,
            ("samples" | "scenarios", Fit | Tune)
            | ("samples-final" | "scenarios-final", Final) => d.modes == [true],
            ("registered", A | B | C | D) | ("pilot", PilotA | PilotC) => match d.executor.as_str()
            {
                "X-L" | "X-R" => d.modes == [false, true],
                "X-V" => d.modes == [true],
                _ => false,
            },
            _ => false,
        };
        if !allowed {
            return Err("study or modes unavailable for this command".into());
        }
        self.map_keys(split, self.seeds[0])?;
        Ok(())
    }

    pub fn keys(&self, split: &Split, seed: u64) -> Result<Vec<CaseKey>> {
        self.validate(split)?;
        self.map_keys(split, seed)
    }

    pub(super) fn map_keys(&self, split: &Split, seed: u64) -> Result<Vec<CaseKey>> {
        if self.seeds.binary_search(&seed).is_err() {
            return Err("unexpected worker map".into());
        }
        let d = &self.design;
        let opp = d.config.seats[1];
        let mut keys = vec![];
        for &fog_honest in &d.modes {
            for seat in 0..2 {
                for replicate in 0..d.study.replicates(opp) {
                    let mut key = CaseKey {
                        study: d.study,
                        seed,
                        seat,
                        fog_honest,
                        replicate,
                        opponent_seed_salt: 0,
                        opp,
                        free_cities: Basic,
                        max_turns: d.config.max_turns,
                    };
                    key.opponent_seed_salt = key.salt();
                    key.authorize(split)?;
                    keys.push(key);
                }
            }
        }
        Ok(keys)
    }
}

// Task 16 fields retain their wire names and teacher-first array order.
#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Summary {
    #[serde(deserialize_with = "Deserialize::deserialize")]
    pub winner: Option<usize>,
    pub turn: u32,
    pub verdict: u32,
    pub score: [i64; 2],
    pub cities: [u32; 2],
    pub power: [f64; 2],
}

#[derive(Clone, Debug, Default, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Coverage {
    pub requested: BTreeMap<String, u64>,
    pub covered: BTreeMap<String, u64>,
    pub produce: BTreeMap<String, u64>,
    pub move_to_progress: u64,
    pub refusals: Vec<(u32, Action)>,
    pub decisions: u64,
    pub turns: u64,
    pub capture_fallbacks: u64,
}

pub const HORIZONS: [u32; 5] = [25, 50, 100, 150, 250];

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Snapshot {
    pub horizon: u32,
    pub at_risk: bool,
    pub terminal: bool,
    pub alive: [bool; 2],
    pub score: [i64; 2],
    pub cities: [u32; 2],
    pub power: [f64; 2],
    pub growth: [i64; 2],
    pub spend: [u64; 2],
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Arm {
    pub id: String,
    pub victory_type: String,
    pub end_cause: String,
    pub military_provenance: String,
    pub alive: [bool; 2],
    pub turns: u32,
    pub growth: [i64; 2],
    pub spend: [u64; 2],
    /// Sorted (number of offers, number of decisions) histogram.
    pub branching: Vec<(u32, u64)>,
    pub overflows: u64,
    pub caps: u64,
    pub replans: u64,
    pub cpu_ns: u64,
    pub wall_ns: u64,
    pub counters: BTreeMap<String, u64>,
    pub snapshots: [Snapshot; 5],
}

#[derive(Clone, Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Outcome {
    pub native: Summary,
    pub ttm: Summary,
    pub coverage: Coverage,
    pub native_detail: Arm,
    pub ttm_detail: Arm,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct OutcomeRow {
    pub schema: String,
    pub key: CaseKey,
    pub variant: String,
    pub executor: String,
    pub run_sha256: String,
    #[serde(flatten)]
    pub outcome: Outcome,
}

impl Outcome {
    pub fn validate(&self, key: &CaseKey, design: &Design) -> Result<()> {
        for ((summary, arm), id) in [
            (&self.native, &self.native_detail),
            (&self.ttm, &self.ttm_detail),
        ]
        .into_iter()
        .zip(&design.arms)
        {
            // Match domination::TerminalVerdict and gates._validate_arm. Loss
            // may mean elimination without a declared winner at the turn cap.
            let consistent = match summary.verdict {
                0 | 4 => summary.winner == Some(key.seat),
                1 => summary.winner != Some(key.seat),
                2 => summary.winner.is_none() && summary.turn == key.max_turns + 1,
                5 | 6 => summary.winner.is_none(),
                3 => summary.winner.is_some(),
                _ => false,
            };
            let turns = summary.turn.min(key.max_turns);
            if !consistent
                || summary.winner.is_some_and(|seat| seat > 1)
                || summary.turn == 0
                || summary.turn > key.max_turns + 1
                || &arm.id != id
                || arm.end_cause.is_empty()
                || arm.turns != turns
                || !arm.branching.windows(2).all(|pair| pair[0].0 < pair[1].0)
                || summary.power.iter().any(|p| !p.is_finite() || *p < 0.)
            {
                return Err("invalid arm summary".into());
            }
            let mut ended = false;
            let mut last_spend = [0u64; 2];
            for (state, horizon) in arm.snapshots.iter().zip(HORIZONS) {
                // Live snapshots are captured when `before.turn == horizon` wraps
                // to an unfinished `after.turn <= max_turns`. A game finishing on
                // that exact wrap suppresses the live snapshot and carries finish.
                let wrap_finish =
                    state.terminal && horizon + 1 == summary.turn && arm.end_cause == "finished";
                let expected_at_risk = horizon <= turns;
                let expected_terminal = horizon >= turns || wrap_finish;
                if state.horizon != horizon
                    || state.at_risk != expected_at_risk
                    || state.terminal != expected_terminal
                    || (ended && (!state.terminal || state.at_risk))
                    || state.power.iter().any(|p| !p.is_finite() || *p < 0.)
                    || state.spend[0] < last_spend[0]
                    || state.spend[1] < last_spend[1]
                    || state.terminal
                        && (state.score != summary.score
                            || state.power != summary.power
                            || state.cities != summary.cities
                            || state.alive != arm.alive
                            || state.spend != arm.spend
                            || state.growth != arm.growth)
                {
                    return Err("misaligned or inconsistent carried snapshot".into());
                }
                last_spend = state.spend;
                ended = state.terminal;
            }
        }
        if self
            .coverage
            .covered
            .iter()
            .any(|(kind, n)| *n > self.coverage.requested.get(kind).copied().unwrap_or(0))
        {
            return Err("coverage exceeds request count".into());
        }
        Ok(())
    }
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Source {
    AiLog,
    Proposal,
    LearnerAttempt,
    Automatic,
    Fallback,
    Boundary,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Origin {
    Observed,
    Reconstructed,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Digests {
    pub game: String,
    pub log: String,
    pub visible: String,
}

/// Engine-specific before/after values live only in the audit file.
#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Change {
    pub field: String,
    pub before: serde_json::Value,
    pub after: serde_json::Value,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Event {
    pub schema: String,
    pub key: CaseKey,
    pub arm: String,
    /// Zero-based, contiguous within (case, arm) for emitted witnesses.
    pub sequence: u64,
    pub turn: u32,
    pub seat: usize,
    pub decision: u64,
    pub plan: Option<u64>,
    pub frame: Option<u64>,
    pub parent: Option<u64>,
    pub order_offset: u32,
    pub source: Source,
    pub origin: Origin,
    pub action: Option<Action>,
    pub prefix_len: usize,
    pub index: Option<usize>,
    pub full_rank: Option<usize>,
    pub refused: Option<bool>,
    pub error: Option<String>,
    pub before: Digests,
    pub after: Digests,
    pub units: Vec<Change>,
    pub queues: Vec<Change>,
    pub resources: Vec<Change>,
    pub captures: Vec<Change>,
    pub status: String,
    pub end_cause: Option<String>,
}

/// Row-major public tensors only. Candidate rows may omit trailing padding.
#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct PublicTensors {
    pub spatial: Vec<f32>,
    pub global: Vec<f32>,
    pub cand_feats: Vec<f32>,
    pub cand_kind: Vec<i32>,
    pub cand_id: Vec<i32>,
    pub cand_tiles: Vec<[i32; 4]>,
    pub mask: Vec<bool>,
    pub count: usize,
}

#[derive(Debug, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct DecisionSample {
    pub schema: String,
    pub key: CaseKey,
    /// Strictly increasing within case. Gaps are allowed for skipped decisions.
    pub step: u64,
    pub inputs: PublicTensors,
    pub chosen: usize,
    pub intervention: bool,
    pub refused: bool,
    pub synthetic: bool,
    pub terminal: bool,
}

fn state_digest(value: &str) -> bool {
    hex(value, 64)
        || value
            .strip_prefix("fnv1a64:")
            .is_some_and(|tail| hex(tail, 16))
}

impl Digests {
    pub fn validate(&self) -> Result<()> {
        if !state_digest(&self.game) || !state_digest(&self.log) || !hex(&self.visible, 64) {
            return Err("invalid event state digest".into());
        }
        Ok(())
    }
}

impl Event {
    pub fn validate(&self, design: &Design) -> Result<()> {
        if self.schema != EVENT {
            return Err("invalid event schema".into());
        }
        self.key.config(design)?;
        if !design.arms.iter().any(|id| id == &self.arm) {
            return Err("unknown event arm".into());
        }
        if self.seat >= design.config.seats.len() {
            return Err("invalid event seat".into());
        }
        if self.turn == 0 || self.turn > self.key.max_turns + 1 {
            return Err("event turn outside case horizon".into());
        }
        if self.index.is_some_and(|i| i >= self.prefix_len) {
            return Err("invalid event menu index".into());
        }
        if self.status.trim().is_empty()
            || self
                .end_cause
                .as_deref()
                .is_some_and(|cause| cause.trim().is_empty())
            || self
                .error
                .as_deref()
                .is_some_and(|err| err.trim().is_empty())
            || self
                .units
                .iter()
                .chain(&self.queues)
                .chain(&self.resources)
                .chain(&self.captures)
                .any(|change| change.field.trim().is_empty())
        {
            return Err("invalid event status or change field".into());
        }
        self.before.validate()?;
        self.after.validate()?;
        Ok(())
    }
}

impl DecisionSample {
    pub fn validate(&self, design: &Design) -> Result<()> {
        if self.schema != SAMPLE {
            return Err("invalid public sample schema".into());
        }
        self.key.config(design)?;
        if design.config.height == 0
            || design.config.width == 0
            || design.vocabulary.is_empty()
            || design.vocabulary.iter().any(String::is_empty)
        {
            return Err("invalid design observation layout or vocabulary".into());
        }
        let obs = DominationEncoder.spec(&design.config);
        let spatial_len = obs
            .planes
            .checked_mul(obs.height)
            .and_then(|n| n.checked_mul(obs.width))
            .ok_or("observation layout overflow")?;
        let t = &self.inputs;
        let k = t.mask.len();
        let feats_len = k
            .checked_mul(obs.feat_dim)
            .ok_or("candidate feature length overflow")?;
        if self.chosen >= t.count
            || t.count > k
            || k > design.config.k_max
            || t.mask
                .iter()
                .enumerate()
                .any(|(i, &live)| live != (i < t.count))
            || t.spatial.len() != spatial_len
            || t.global.len() != obs.global
            || t.cand_feats.len() != feats_len
            || t.cand_kind.len() != k
            || t.cand_id.len() != k
            || t.cand_tiles.len() != k
            || t.spatial
                .iter()
                .chain(&t.global)
                .chain(&t.cand_feats)
                .any(|x| !x.is_finite())
        {
            return Err("invalid public sample shape, mask or values".into());
        }
        let height = i32::try_from(obs.height).map_err(|_| "map height out of range")?;
        let width = i32::try_from(obs.width).map_err(|_| "map width out of range")?;
        let max_kind = i32::try_from(KINDS.len()).map_err(|_| "kind table overflow")?;
        let max_id = i32::try_from(design.vocabulary.len()).map_err(|_| "vocab overflow")?;
        let valid_tile = |r: i32, c: i32| {
            (r == -1 && c == -1) || ((0..height).contains(&r) && (0..width).contains(&c))
        };
        for i in 0..t.count {
            let tiles = t.cand_tiles[i];
            if !(0..max_kind).contains(&t.cand_kind[i])
                || !(0..=max_id).contains(&t.cand_id[i])
                || !valid_tile(tiles[0], tiles[1])
                || !valid_tile(tiles[2], tiles[3])
            {
                return Err("invalid live candidate kind, id or tile".into());
            }
        }
        for i in t.count..k {
            if t.cand_kind[i] != -1
                || t.cand_id[i] != -1
                || t.cand_tiles[i] != [-1; 4]
                || t.cand_feats[i * obs.feat_dim..(i + 1) * obs.feat_dim]
                    .iter()
                    .any(|&x| x != 0.0)
            {
                return Err("invalid padded candidate row".into());
            }
        }
        Ok(())
    }
}
