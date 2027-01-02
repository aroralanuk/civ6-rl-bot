//! Privileged attribution for the frozen Task 16 L policy. No diagnostic
//! predicate participates in selecting M's actions. A separate fresh reset
//! tests at most one view-offered change, then follows the same L policy.
mod balances;

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io::{BufRead, BufReader};
use std::sync::Arc;
use std::time::Instant;

use civvis::action_space::{acting_unit, kind_name};
use civvis::ai::{AdvancedAi, Ai};
use civvis::game::{Action, Game, Item};
use civvis::world::Tile;
use civvis::Pos;
use civvis_domination::encoder::{production_label, DominationEncoder};
use civvis_domination::menu::{domination_profile, DominationMenu, MENU_KINDS};
use civvis_domination::verdict::{DominationJudge, DominationState};
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::env::{Env, Status};
use civvis_env::manifest;
use civvis_env::plugin::{
    DecisionCtx, Encoder, EndCause, JudgeState, MenuOutcome, MenuSource, ObsRowMut, TurnState,
};
use civvis_env::trace::{self, Source as Issuer};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use super::native::{self, Fingerprint};
use super::production_audit::{self, Production};
use super::protocol::{
    digest, hex, sha256, Arm, CaseKey, Change, Coverage, Design, Digests, Event, Origin, Outcome,
    OutcomeRow, RunSpec, Snapshot, Source, Study, EVENT, HORIZONS, OUTCOME, PIN,
};
use super::reference::{closer_move, exact_index, movement};
use super::runner::{Inputs, Plan, TraceSink};
use super::supplements::Offers;
use super::{Handler, Result};

mod identity;
mod visibility;

pub const HANDLER: Handler = Handler::Ready(plans);
/// Parallelism is between whole maps only. Do not change the Task 26 allowlist.
pub const MAX_WORKERS: usize = 4;
type Counts = BTreeMap<String, u64>;
type Flags = BTreeSet<&'static str>;

/// Pure design for offline schedule validation and later matched controls.
pub fn design(study: Study, max_turns: u32) -> Design {
    Design {
        study,
        config: EnvConfig {
            max_turns,
            seats: vec![SeatKind::Learner, SeatKind::Basic, SeatKind::Basic],
            ..EnvConfig::micro_duel()
        },
        modes: vec![false, true],
        arms: ["N".into(), "M".into()],
        variant: "M".into(),
        executor: "L".into(),
        profile: "domination".into(),
        contract: manifest::CONTRACT.into(),
        encoder: "DominationEncoder".into(),
        vocabulary: DominationEncoder.cand_vocab().to_vec(),
        settings: BTreeMap::from([
            ("attribution_diagnostics".into(), json!(2)),
            ("starts".into(), json!(["N", "M", "M-toggle"])),
            (
                "teacher".into(),
                json!("AdvancedAi, retain entire speculative fork"),
            ),
            (
                "menu".into(),
                json!("default DominationMenu with automation, auto-single, C10, K and cap"),
            ),
            (
                "judge".into(),
                json!("DominationJudge per attempt and per AI batch including fallback"),
            ),
            (
                "branch".into(),
                json!("first aligned single restriction, once, then L; identity if unavailable"),
            ),
            ("primary".into(), json!(PRIORITY)),
            ("growth".into(), json!("owned population")),
            (
                "spend".into(),
                json!("purchase debits in thousandths of gold and faith"),
            ),
            ("cpu_ns".into(), json!("unmeasured")),
        ]),
    }
}

// Validate the stream on the bytes being hashed, even if somebody supplied
// a hand-made receipt. Skip large probe payloads here. The Python join checks
// their semantics and reconciles every per-mode counter before binding.
#[derive(Deserialize)]
struct Header {
    schema: String,
    key: CaseKey,
    sequence: u64,
    arm: String,
    status: String,
    error: Option<String>,
}

fn reference_streams(
    input: &Inputs,
    specs: &BTreeMap<String, RunSpec>,
    hashes: &BTreeMap<String, String>,
    mut reviewed: visibility::Review,
) -> Result<()> {
    let open = |name: &str| fs::File::open(input.root.join(name)).map(BufReader::new);
    let pairs = "reference/pairs.jsonl";
    let events = "reference/first.jsonl";
    let (mut rows, mut stream) = (open(pairs)?, open(events)?);
    let mut controls = identity::Controls::default();
    let (mut row_digest, mut event_digest) = (Sha256::new(), Sha256::new());
    let mut buf = Vec::new();
    let line =
        |reader: &mut BufReader<fs::File>, digest: &mut Sha256, buf: &mut Vec<u8>| -> Result<()> {
            buf.clear();
            reader.read_until(b'\n', buf)?;
            if !buf.ends_with(b"\n") {
                return Err("partial reference projection".into());
            }
            digest.update(&buf);
            Ok(())
        };
    for (run, spec) in specs {
        for &seed in &spec.seeds {
            for key in spec.map_keys(&input.split, seed)? {
                line(&mut rows, &mut row_digest, &mut buf)?;
                let row: OutcomeRow = serde_json::from_slice(&buf)?;
                if row.key != key
                    || row.run_sha256 != *run
                    || row.variant != spec.design.variant
                    || row.schema != OUTCOME
                    || row.executor != spec.design.executor
                {
                    return Err("misordered reference outcome".into());
                }
                row.outcome.validate(&key, &spec.design)?;
                for seq in 0.. {
                    line(&mut stream, &mut event_digest, &mut buf)?;
                    let e: Header = serde_json::from_slice(&buf)?;
                    if e.key != key
                        || e.arm != spec.design.variant
                        || e.schema != EVENT
                        || e.sequence != seq
                        || matches!(e.status.as_str(), "mismatch" | "mutable_refusal")
                    {
                        return Err("misordered or failed reference event".into());
                    }
                    if e.status == "first_board_difference" {
                        reviewed.account(&serde_json::from_slice(&buf)?)?;
                    }
                    if e.status == "terminal" {
                        if e.error.is_some() {
                            return Err("failed reference terminal".into());
                        }
                        controls.join(&key, &row.outcome, &serde_json::from_slice(&buf)?)?;
                        break;
                    }
                }
            }
        }
    }
    if !rows.fill_buf()?.is_empty()
        || !stream.fill_buf()?.is_empty()
        || hashes[pairs] != format!("{:x}", row_digest.finalize())
        || hashes[events] != format!("{:x}", event_digest.finalize())
    {
        return Err("extra or changed reference data".into());
    }
    reviewed.finish()
}

/// Frozen d9e6289 calibration. The digest covers all nine sorted RunSpec IDs,
/// including worker count, build and protocol, exactly as in causes.py.
const PARALLEL_REFERENCE: &str = "e83e2c26322930f7cd1d4f55122dfd29e52da4c42cab38b02d0b9441dd31de90";

/// Version 1 differs from version 2 only by the absent diagnostics marker.
/// RunSpec::validate checks the submitted digests against the original bytes.
pub fn reference_version(mut current: Design, submitted: &Design) -> Result<u8> {
    let marker = "reference_diagnostics";
    if current.settings.get(marker) != Some(&json!(2)) {
        return Err("unrecognized current reference design".into());
    }
    let version = if submitted.settings.contains_key(marker) {
        2
    } else {
        current.settings.remove(marker);
        1
    };
    if digest(&current)? != digest(submitted)? {
        return Err("unregistered reference design".into());
    }
    Ok(version)
}

// The reader validates the cross-file joins before creating this receipt.
// Bind the actual bytes again on every dispatch (including workers/resume).
fn plans(input: &Inputs) -> Result<Vec<Plan>> {
    input.split.validate()?;
    if input.command != "causes"
        || !(1..=MAX_WORKERS).contains(&input.workers)
        || !input.split.roles.dev.iter().copied().eq(10000..10050)
    {
        return Err("causes requires the complete C panel".into());
    }
    let read = |path: &str| fs::read(input.root.join(path));
    let receipt = read("causes-inputs.json")?;
    let mut hashes: BTreeMap<String, String> = serde_json::from_slice(&receipt)?;
    let caps: Value = serde_json::from_slice(&read("reference/capabilities.json")?)?;
    let variants = caps["variants"]
        .as_object()
        .ok_or("missing reference variants")?;
    if caps["schema"] != "task26.reference-capabilities/1"
        || caps["pin"] != PIN
        || caps["constructors"] != 3600
        || variants.len() != 9
    {
        return Err("incomplete causes input binding".into());
    }
    let reviewed: Value = serde_json::from_str(include_str!(
        "../../../../results/action_v2/controls-34e139886c4f/manifest.json"
    ))?;
    for (name, expected) in [
        ("controls/pairs.jsonl", &reviewed["pairs_sha256"]),
        ("controls/witnesses.jsonl", &reviewed["witnesses_sha256"]),
        ("reference/pairs.jsonl", &caps["sha256"]["pairs.jsonl"]),
        ("reference/first.jsonl", &caps["sha256"]["first.jsonl"]),
    ] {
        if expected.as_str() != hashes.get(name).map(String::as_str) || expected.is_null() {
            return Err(format!("changed {name}").into());
        }
    }
    let mut provenance = BTreeSet::new();
    let mut specs = BTreeMap::new();
    let reference = Inputs {
        command: "reference".into(),
        root: input.root.clone(),
        workers: 1,
        protocol: input.protocol.clone(),
        split: input.split.clone(),
    };
    for plan in super::reference::HANDLER.require()?(&reference)? {
        let cell = &caps["variants"][&plan.design.variant];
        let id = cell["run_sha256"]
            .as_str()
            .filter(|s| hex(s, 64))
            .ok_or("reference run id")?;
        let path = format!("reference/{id}/run.json");
        let data = read(&path)?;
        let spec: RunSpec = serde_json::from_slice(&data)?;
        spec.validate(&input.split)?;
        let version = reference_version(plan.design, &spec.design)?;
        if sha256(&data) != id
            || hashes.get(&path).map(String::as_str) != Some(id)
            || spec.command != "reference"
            || !spec.inputs_sha256.is_empty()
            || spec.build.rules_fingerprint != input.protocol.initializer.rules_fingerprint
            || cell["arms"] != json!(spec.design.arms)
            || cell["executor"] != spec.design.executor
            || cell["settings"] != json!(spec.design.settings)
            || spec.seeds != input.split.roles.dev
            || cell["modes"]["fog"]["cases"] != 100
            || cell["modes"]["full"]["cases"] != 100
        {
            return Err("wrong reference run or mode".into());
        }
        provenance.insert((
            spec.protocol_sha256.clone(),
            spec.build_sha256.clone(),
            spec.workers,
            version,
        ));
        specs.insert(id.to_owned(), spec);
    }
    if provenance.len() != 1 || specs.len() != 9 {
        return Err("mixed reference provenance".into());
    }
    let (_, _, workers, version) = provenance
        .pop_first()
        .ok_or("missing reference provenance")?;
    if workers != 1
        && !(workers == 6
            && version == 1
            && digest(&specs.keys().collect::<Vec<_>>())? == PARALLEL_REFERENCE)
    {
        return Err("unreviewed parallel reference panel".into());
    }
    let replay = hashes
        .contains_key(visibility::FILE)
        .then(|| read(visibility::FILE))
        .transpose()?;
    let reviewed = visibility::check(&hashes, workers == 6, replay.as_deref())?;
    reference_streams(input, &specs, &hashes, reviewed)?;
    for file in [
        "controls/pairs.jsonl",
        "controls/witnesses.jsonl",
        "reference/capabilities.json",
        "split.json",
        "protocol.json",
    ] {
        let bytes = read(file)?;
        if hashes.get(file) != Some(&sha256(&bytes)) || bytes.is_empty() {
            return Err(format!("stale dependency {file}").into());
        }
    }
    hashes.insert("causes-inputs.json".into(), sha256(&receipt));
    Ok(vec![Plan {
        seeds: input.split.roles.dev.clone(),
        design: design(Study::C, 250),
        inputs_sha256: hashes,
        run,
    }])
}

fn run(key: &CaseKey, d: &Design, sink: &mut dyn TraceSink) -> Result<Outcome> {
    if digest(d)? != digest(&design(key.study, key.max_turns))? {
        return Err("changed M design".into());
    }
    evaluate(key, sink)
}

/// Order is part of the RunSpec. Diagnostics outside this list are flags only.
pub const PRIORITY: &[&str] = &[
    "advanced",
    "missing",
    "wrong_owner",
    "id_collision",
    "missing_target",
    "wrong_target",
    "mandatory",
    "view_unavailable",
    "authority_unavailable",
    "unlisted",
    "family",
    "same_front",
    "repeat_city",
    "c10",
    "cap",
    "overflow",
    "ambiguous",
    "substituted",
    "declined",
    "refusal",
    "partial",
    "noop",
    "exact",
];

pub fn classify(flags: &Flags) -> Result<&'static str> {
    PRIORITY
        .iter()
        .copied()
        .find(|s| flags.contains(s))
        .ok_or_else(|| "unclassified request".into())
}

/// Call at the next aligned boundary. A changed hash with no measured state
/// difference stays unresolved. Notes and log-only drift cannot qualify.
pub fn consequential(
    left: &Fingerprint,
    right: &Fingerprint,
    material: bool,
    termination: bool,
) -> bool {
    material || termination || left.fog_memory != right.fog_memory
}

// Step is the producer's chronological id within this case, not an allocator
// guess. Both trajectories inherit the same live identities at plan entry.
#[derive(Clone, Debug, Serialize, PartialEq)]
pub struct Birth {
    pub step: u64,
    pub kind: String,
    pub owner: usize,
    pub pos: Pos,
}

// Mirror CIVVIS land_combat_purchase_slot_open for simulated cities.
// The center and the active queue independently reserve the combat layer.
// Record a source only when that predicate changes, so later civilian
// arrivals and replacements of one noncombat order with another cannot
// erase the original cause.
fn land_combat(g: &Game, kind: &civvis::name::Name) -> bool {
    g.rules.units.get(kind).is_some_and(|s| {
        s.class == "military" && !matches!(s.domain.as_deref(), Some("sea" | "air"))
    })
}

fn occupied(g: &Game, seat: usize, pos: Pos) -> bool {
    g.unit_ids_at(pos).iter().any(|id| {
        let u = &g.units[id];
        u.owner != seat || land_combat(g, &u.kind)
    })
}

fn reserved(g: &Game, city: &civvis::game::City) -> bool {
    match city.queue.first() {
        Some(Item::Unit { unit } | Item::Formation { unit, .. }) => land_combat(g, unit),
        _ => false,
    }
}

fn changed_amounts<'a, K: Ord>(
    left: &'a BTreeMap<K, f64>,
    right: &'a BTreeMap<K, f64>,
) -> BTreeSet<&'a K> {
    left.keys()
        .chain(right.keys())
        .filter(|key| left.get(*key) != right.get(*key))
        .collect()
}

// Record and probe the same individual placement inputs. An unrelated
// improvement or pillage on this plot must not overwrite a foundation.
type SiteEdit = fn(&mut Tile, &Tile);

fn site_changes<'a>(
    x: &'a Tile,
    y: &'a Tile,
) -> impl Iterator<Item = (&'static str, SiteEdit)> + 'a {
    const FIELDS: &[(&str, SiteEdit)] = &[
        ("owner", |t, other| t.owner_city = other.owner_city),
        ("foundation", |t, other| {
            t.district_foundation = other.district_foundation
        }),
        ("district", |t, other| t.district = other.district),
        ("pillaged", |t, other| t.pillaged = other.pillaged),
        ("flooded", |t, other| t.flooded = other.flooded),
        ("submerged", |t, other| t.submerged = other.submerged),
        ("wonder", |t, other| t.wonder = other.wonder),
        ("improvement", |t, other| t.improvement = other.improvement),
        ("feature", |t, other| t.feature = other.feature),
        ("resource", |t, other| t.resource = other.resource),
        ("terrain", |t, other| t.terrain = other.terrain),
        ("hills", |t, other| t.hills = other.hills),
        ("river", |t, other| t.river_edges = other.river_edges),
    ];
    FIELDS.iter().copied().filter(move |(_, replace)| {
        let mut tile = *x;
        replace(&mut tile, y);
        tile != *x
    })
}

#[derive(Clone, Default)]
pub struct Lineage {
    pub units: BTreeMap<u32, Birth>,
    changes: BTreeMap<String, u64>,
    balances: balances::Balances,
}

impl Lineage {
    pub fn birth(&mut self, id: u32, birth: Birth) {
        self.units.insert(id, birth);
    }
    pub fn change(&mut self, key: &str, step: u64) {
        if let Some(previous) = self.changes.insert(key.into(), step) {
            if previous != step {
                self.changes.insert(format!("previous.{key}"), previous);
            }
        }
    }
    pub fn source(&self, key: &str) -> Option<u64> {
        self.changes.get(key).copied()
    }

    // Both ledgers start at the same prefix. If each has a different
    // producer, require evidence that one superseded the other.
    fn producer(&self, other: &Self, key: &str) -> Option<u64> {
        if matches!(key, "gold" | "faith") || key.starts_with("strategic.") {
            return self.balances.source(&other.balances, key);
        }
        match (self.source(key), other.source(key)) {
            (Some(p), Some(r)) if p != r => {
                let previous = format!("previous.{key}");
                if self.source(&previous) == Some(r) {
                    Some(p)
                } else if other.source(&previous) == Some(p) {
                    Some(r)
                } else {
                    None
                }
            }
            (p, r) => p.or(r),
        }
    }

    fn observe_defense(&mut self, before: &Game, after: &Game, seat: usize, pos: Pos, step: u64) {
        let (old, new) = (defense(before, pos), defense(after, pos));
        if old != new && (before.player_can_see(seat, pos) || after.player_can_see(seat, pos)) {
            self.change(&format!("defense.{pos:?}"), step);
            // A bombardment only depends on the presence of the shield.
            // A later hit can change its pools without exposing the unit.
            if old.is_some() != new.is_some() {
                self.change(&format!("shield.{pos:?}"), step);
            }
        }
    }

    // Track a change of physical occupants separately from diplomacy. A
    // second bystander or an injury to the first cannot renew a veto.
    fn observe_blockers(&mut self, before: &Game, after: &Game, seat: usize, pos: Pos, step: u64) {
        let blocked = |g: &Game| foreign_occupants(g, seat, pos).any(|(_, hostile)| !hostile);
        if blocked(before) != blocked(after) {
            self.change(&format!("blocker.{pos:?}"), step);
        }
    }

    pub fn observe(&mut self, before: &Game, after: &Game, seat: usize, step: u64) {
        let (a, b) = (&before.players[seat], &after.players[seat]);
        self.balances.record("gold", step, a.gold, b.gold);
        self.balances.record("faith", step, a.faith, b.faith);
        for (name, changed) in [
            ("gold", a.gold != b.gold),
            ("faith", a.faith != b.faith),
            (
                "government",
                a.government != b.government || before.in_anarchy(seat) != after.in_anarchy(seat),
            ),
            ("cards", a.policies != b.policies),
            ("strategic", a.strategic_resources != b.strategic_resources),
            ("war", before.at_war != after.at_war),
            (
                "routes",
                route_slot(before, seat) != route_slot(after, seat),
            ),
            (
                "titles",
                (before.governor_titles_available(seat) > 0)
                    != (after.governor_titles_available(seat) > 0),
            ),
        ] {
            if changed {
                self.change(name, step);
            }
        }
        for policy in a.policies.symmetric_difference(&b.policies) {
            self.change(&format!("card.{policy}"), step);
        }
        if a.strategic_resources != b.strategic_resources {
            for name in a
                .strategic_resources
                .keys()
                .chain(b.strategic_resources.keys())
            {
                if before.strategic_stockpile(seat, name) != after.strategic_stockpile(seat, name) {
                    let key = format!("strategic.{name}");
                    self.balances.record(
                        &key,
                        step,
                        before.strategic_stockpile(seat, name),
                        after.strategic_stockpile(seat, name),
                    );
                    self.change(&key, step);
                }
            }
        }
        // Effective hostility can also change through a city-state's patron.
        for owner in 0..before.players.len() {
            if before.is_at_war(seat, owner) != after.is_at_war(seat, owner) {
                self.change(&format!("war.{owner}"), step);
            }
        }
        let destinations = |game: &Game| {
            game.routes
                .iter()
                .filter(|r| r.owner == seat)
                .map(|r| r.dest)
                .collect::<BTreeSet<_>>()
        };
        for dest in destinations(before).symmetric_difference(&destinations(after)) {
            self.change(&format!("route.{dest}"), step);
        }
        if before.map.tiles.epoch() != after.map.tiles.epoch() {
            for (x, y) in before.map.tiles.values().zip(after.map.tiles.values()) {
                if x != y {
                    for (key, _) in site_changes(x, y) {
                        self.change(&format!("site.{:?}.{key}", x.pos), step);
                    }
                }
                if x.owner_city != y.owner_city
                    || x.district_foundation != y.district_foundation
                    || x.district != y.district
                    || x.pillaged != y.pillaged
                {
                    self.observe_defense(before, after, seat, x.pos, step);
                }
            }
        }
        for (id, piece) in &before.units {
            let new = after.units.get(id);
            if new != Some(piece) {
                self.change(&format!("unit.{id}"), step);
            }
            if new.map(|u| (u.pos, u.owner)) != Some((piece.pos, piece.owner)) {
                self.observe_blockers(before, after, seat, piece.pos, step);
                if let Some(u) = new.filter(|u| u.pos != piece.pos) {
                    self.observe_blockers(before, after, seat, u.pos, step);
                }
            }
            if new.is_none() {
                let birth = self.units.remove(id);
                self.change(&format!("lost.{id}"), step);
                self.change(&lifetime_key("lost", *id, birth.as_ref()), step);
            }
            if new.is_some_and(|u| u.owner != piece.owner) {
                self.change(&format!("owner.{id}"), step);
            }
            if let Some(next) = new {
                for field in movement_changes(piece, next) {
                    self.change(&lifetime_key(field, *id, self.units.get(id)), step);
                }
            }
            // A stop can block linking even with zero moves. Keep its
            // producer separate from later spending and prior occupants.
            if new.is_some_and(|u| u.zoc_stopped != piece.zoc_stopped) {
                self.change(&lifetime_key("zoc", *id, self.units.get(id)), step);
            }
            if new.is_some_and(|u| (u.kind, u.formation) != (piece.kind, piece.formation)) {
                self.change(&format!("replacement.{id}"), step);
            }
        }
        for (id, u) in &after.units {
            if !before.units.contains_key(id) {
                self.observe_blockers(before, after, seat, u.pos, step);
                self.birth(
                    *id,
                    Birth {
                        step,
                        kind: u.kind.to_string(),
                        owner: u.owner,
                        pos: u.pos,
                    },
                );
                self.change(&format!("unit.{id}"), step);
            }
        }
        let added = after
            .cities
            .values()
            .filter(|c| !before.cities.contains_key(&c.id));
        for c in before.cities.values().chain(added) {
            let (a, b) = (before.cities.get(&c.id), after.cities.get(&c.id));
            let identity_changed = a.map(city_identity) != b.map(city_identity);
            if identity_changed || a.map(|x| x.owner) != b.map(|x| x.owner) {
                self.change(&format!("city.{}", c.id), step);
            }
            for city in a.into_iter().chain(b) {
                if identity_changed {
                    // The plans can allocate one number at the same step on
                    // two different tiles. Mark both the old and new identities.
                    self.change(&city_key(city), step);
                }
                self.observe_defense(before, after, seat, city.pos, step);
                for state in &city.defending_districts {
                    self.observe_defense(before, after, seat, state.pos, step);
                }
            }
            // Public legacy cities have no Encampment roster. Consult the
            // actual parent tile when the city's inline pools change.
            let camp = |c: &civvis::game::City| {
                (
                    c.owner,
                    city_identity(c),
                    c.encampment_hp,
                    c.encampment_wall_hp,
                    c.encampment_pillaged,
                )
            };
            if a.map(camp) != b.map(camp) {
                for tile in before
                    .map
                    .tiles
                    .values()
                    .filter(|t| t.owner_city == Some(c.id) && t.district.is_some())
                {
                    self.observe_defense(before, after, seat, tile.pos, step);
                }
            }
            if a.map(|x| &x.queue) != b.map(|x| &x.queue) {
                self.change(&format!("queue.{}", c.id), step);
            }
            if let (Some(left), Some(right)) = (a, b) {
                for key in changed_amounts(
                    &left.strategic_resource_commitments,
                    &right.strategic_resource_commitments,
                ) {
                    self.change(&format!("commitment.{}.{key}", c.id), step);
                }
            }
            let old = a.and_then(|x| x.queue.first());
            let new = b.and_then(|x| x.queue.first());
            if old != new {
                // Replacing one unrelated front with another cannot become
                // the source of a previous same-front filter change.
                for item in old.into_iter().chain(new) {
                    self.change(&format!("front.{}.{item:?}", c.id), step);
                }
            }
            if a.is_some_and(|x| reserved(before, x)) != b.is_some_and(|x| reserved(after, x)) {
                self.change(&format!("reservation.{}", c.id), step);
            }
            if occupied(before, seat, c.pos) != occupied(after, seat, c.pos) {
                self.change(&format!("center.{}", c.id), step);
            }
        }
    }
}

pub fn actor_flags(
    seat: usize,
    owner: Option<usize>,
    planned: Option<&Birth>,
    actual: Option<&Birth>,
) -> Flags {
    let mut flags = Flags::new();
    match owner {
        None => {
            flags.insert("missing");
        }
        Some(p) if p != seat => {
            flags.insert("wrong_owner");
        }
        _ => {}
    }
    if owner.is_some() && planned != actual {
        flags.insert("id_collision");
    }
    flags
}

fn unit(action: &Action) -> Option<u32> {
    use Action::*;
    match *action {
        ContributeProject { unit, .. }
        | ContributeDistrict { unit, .. }
        | CombineUnits { unit, .. }
        | LinkUnits { unit, .. }
        | UnlinkUnits { unit }
        | TradeRoute { unit, .. }
        | TheologicalAttack { unit, .. }
        | CondemnHeretic { unit, .. }
        | HealReligious { unit }
        | RemoveHeresy { unit }
        | LaunchInquisition { unit }
        | EvangelizeBelief { unit, .. }
        | ConvertBarbarians { unit }
        | BuildRailroad { unit } => Some(unit),
        _ => acting_unit(action),
    }
}
fn city(action: &Action) -> Option<u32> {
    use Action::*;
    match *action {
        Produce { city, .. }
        | Buy { city, .. }
        | BuyBuilding { city, .. }
        | BuyDistrict { city, .. }
        | BuyPlot { city, .. }
        | CityStrike { city, .. }
        | WmdStrike { city, .. }
        | EncampmentStrike { city, .. }
        | DistrictStrike { city, .. }
        | KeepCity { city }
        | RazeCity { city }
        | LiberateCity { city }
        | AssignGovernor { city }
        | AppointGovernor { city, .. }
        | ReassignGovernor { city, .. }
        | ContributeProject { city, .. }
        | ContributeDistrict { city, .. }
        | MoveProduct { from: city, .. } => Some(city),
        _ => None,
    }
}
fn city_target(action: &Action) -> Option<u32> {
    match *action {
        Action::MoveProduct { to, .. } => Some(to),
        Action::TradeRoute { city, .. } | Action::AssignSpy { city, .. } => Some(city),
        _ => None,
    }
}

fn city_identity(c: &civvis::game::City) -> (Pos, usize) {
    (c.pos, c.original_owner)
}

fn city_key(c: &civvis::game::City) -> String {
    format!("founded.{}.{:?}", c.id, city_identity(c))
}

fn city_reused(c: &civvis::game::City, planned: &Lineage, actual: &Lineage) -> bool {
    let key = city_key(c);
    planned.source(&key) != actual.source(&key)
}

fn lifetime_key(field: &str, id: u32, birth: Option<&Birth>) -> String {
    let Some(birth) = birth else {
        return format!("{field}.{id}.initial");
    };
    format!(
        "{field}.{id}.{}.{}.{}.{:?}",
        birth.step, birth.owner, birth.kind, birth.pos
    )
}

// Keep location, link state and movement budgets independent. For example,
// spending the last move on Fortify cannot explain a later failed link.
fn movement_changes(
    p: &civvis::game::Unit,
    r: &civvis::game::Unit,
) -> impl Iterator<Item = &'static str> {
    [
        ("position", p.pos != r.pos),
        ("link", p.linked_to != r.linked_to),
        ("moves", p.moves_left != r.moves_left),
        ("mobile", (p.moves_left > 0.) != (r.moves_left > 0.)),
        ("attacks", p.attacks_left != r.attacks_left),
    ]
    .into_iter()
    .filter_map(|(name, differs)| differs.then_some(name))
}

fn strike(action: &Action) -> Option<Pos> {
    use Action::*;
    match *action {
        Attack { target, .. }
        | Ranged { target, .. }
        | AirStrike { target, .. }
        | CityStrike { target, .. }
        | EncampmentStrike { target, .. }
        | DistrictStrike { target, .. }
        | PriorityTarget { target, .. }
        | TheologicalAttack { target, .. } => Some(target),
        _ => None,
    }
}

#[derive(PartialEq, Serialize)]
struct Defense {
    city: u32,
    owner: usize,
    identity: (Pos, usize),
    district: Option<civvis::name::Name>,
    hp: i32,
    wall_hp: i32,
}

// Mirrors the pin's private defending_district_at. Encampment replacements
// share the inline pools (also on a public city without a roster). Other
// defenses, e.g. an Oppidum, have a separate pool at each placement.
fn defense(game: &Game, pos: Pos) -> Option<Defense> {
    let tile = game.map.get(pos)?;
    let center = game.city_at(pos);
    let id = center.or(tile.owner_city)?;
    let c = game.cities.get(&id)?;
    let mut result = Defense {
        city: id,
        owner: c.owner,
        identity: city_identity(c),
        district: None,
        hp: c.hp,
        wall_hp: c.wall_hp,
    };
    if center.is_some() {
        return Some(result);
    }
    let kind = tile.district?;
    if tile.pillaged
        || kind == "city_center"
        || game.rules.districts.get_interned(kind)?.defense <= 0.0
    {
        return None;
    }
    result.district = Some(kind);
    let mut family = kind;
    for _ in 0..game.rules.districts.len() {
        let Some(parent) = game
            .rules
            .districts
            .get_interned(family)
            .and_then(|spec| spec.replaces)
        else {
            break;
        };
        family = parent;
    }
    // Zero HP still admits melee entry. Only pillage retires the target.
    if family == "encampment" {
        result.hp = c.encampment_hp;
        result.wall_hp = c.encampment_wall_hp;
        (!c.encampment_pillaged).then_some(result)
    } else {
        let state = c
            .defending_districts
            .iter()
            .find(|d| d.pos == pos && d.kind == kind)?;
        result.hp = state.hp;
        result.wall_hp = state.wall_hp;
        (!state.pillaged && c.districts.positions(kind).contains(&pos)).then_some(result)
    }
}

// CIVVIS peaceful_foreign_unit_at checks the whole physical stack, even
// civilians and undetected units. A patrol based elsewhere cannot veto.
fn foreign_occupants(
    game: &Game,
    seat: usize,
    pos: Pos,
) -> impl Iterator<Item = (&civvis::game::Unit, bool)> {
    game.unit_ids_at(pos).iter().filter_map(move |id| {
        let unit = &game.units[id];
        (unit.owner != seat).then(|| (unit, game.is_at_war(seat, unit.owner)))
    })
}

#[derive(Default)]
struct StrikeTargets {
    visible: bool,
    defense: Option<Defense>,
    targetable_defense: bool,
    blocked_by_defense: bool,
    targetable_units: Vec<u32>,
    blocking_units: Vec<u32>,
    war: BTreeMap<usize, bool>,
    friendly: bool,
}

impl StrikeTargets {
    fn defender(&self) -> Option<&Defense> {
        self.defense.as_ref().filter(|_| self.targetable_defense)
    }
}

fn strike_targets(game: &Game, seat: usize, action: &Action, pos: Pos) -> StrikeTargets {
    use Action::*;
    let mut result = StrikeTargets {
        visible: game.player_can_see(seat, pos),
        defense: defense(game, pos),
        ..Default::default()
    };
    if !result.visible {
        return result;
    }
    if let Some(d) = &result.defense {
        match action {
            // Only a hostile defense takes the hit ahead of the unit scan
            // and its peaceful-bystander veto.
            Attack { .. } | Ranged { .. } | AirStrike { .. } => {
                if d.owner == seat {
                    result.friendly = true;
                } else {
                    let hostile = game.is_at_war(seat, d.owner);
                    result.war.insert(d.owner, hostile);
                    if hostile {
                        result.targetable_defense = true;
                        return result;
                    }
                }
            }
            CityStrike { .. } | EncampmentStrike { .. } | DistrictStrike { .. } => {
                result.blocked_by_defense = true;
                return result;
            }
            TheologicalAttack { .. } if d.district.is_none() && d.owner != seat => {
                result.blocked_by_defense = true;
                return result;
            }
            _ => {}
        }
    }
    if !matches!(action, PriorityTarget { .. } | TheologicalAttack { .. }) {
        // Record both sides of the veto, including an at-war civilian
        // whose owner could make peace while the warrior stays hostile.
        for (unit, hostile) in foreign_occupants(game, seat, pos) {
            result.war.insert(unit.owner, hostile);
            if !hostile {
                result.blocking_units.push(unit.id);
            }
        }
        if !result.blocking_units.is_empty() {
            return result;
        }
    }
    for id in strike_candidates(game, seat, action, pos) {
        let owner = game.units[&id].owner;
        if owner == seat {
            result.friendly = true;
        } else if matches!(action, TheologicalAttack { .. })
            || *result
                .war
                .entry(owner)
                .or_insert_with(|| game.is_at_war(seat, owner))
        {
            result.targetable_units.push(id);
        }
    }
    result
}

fn strike_candidates(game: &Game, seat: usize, action: &Action, pos: Pos) -> Vec<u32> {
    use Action::*;
    let mut ids: Vec<_> = game
        .unit_ids_at(pos)
        .iter()
        .copied()
        .filter(|&id| game.unit_visible_to(id, seat))
        .filter(|id| {
            let spec = &game.rules.units[game.units[id].kind];
            match action {
                Attack { .. } | Ranged { .. } => {
                    spec.class == "military" && spec.domain.as_deref() != Some("air")
                }
                AirStrike { .. } => {
                    spec.class == "support"
                        || (spec.class == "military" && spec.domain.as_deref() != Some("air"))
                }
                PriorityTarget { .. } => {
                    spec.class == "support"
                        && game.unit_ids_at(pos).iter().any(|escort| {
                            let unit = &game.units[escort];
                            let spec = &game.rules.units[unit.kind];
                            unit.owner == game.units[id].owner
                                && spec.class == "military"
                                && spec.domain.as_deref() != Some("air")
                        })
                }
                TheologicalAttack { unit, .. } => {
                    let faith = game.units.get(unit).and_then(|u| u.religion.as_ref());
                    spec.class == "religious"
                        && faith
                            .zip(game.units[id].religion.as_ref())
                            .is_some_and(|(a, b)| a != b)
                }
                _ => spec.class == "military",
            }
        })
        .collect();
    if matches!(action, Ranged { .. } | AirStrike { .. }) {
        ids.extend(
            game.units
                .values()
                .filter(|u| {
                    u.air_patrol
                        && u.air_patrol_pos == Some(pos)
                        && game.rules.units[u.kind].promotion_class == "air_fighter"
                        && game.unit_visible_to(u.id, seat)
                })
                .map(|u| u.id),
        );
        ids.sort_unstable();
        ids.dedup();
    }
    ids
}

/// Diagnostic board inventory and the subset targetable by this strike.
/// A district uses its own pools even when its owning city is elsewhere.
pub fn strike_witness(game: &Game, seat: usize, action: &Action) -> Option<Value> {
    let pos = strike(action)?;
    let targets = strike_targets(game, seat, action, pos);
    Some(json!({
        "pos":pos,
        "city":game.city_at(pos).map(|id| (id,game.cities[&id].owner)),
        "units":game.unit_ids_at(pos).iter().map(|id| (*id,game.units[id].owner)).collect::<Vec<_>>(),
        "visible":targets.visible,
        "defense":targets.defense,
        "targetable_defense":targets.targetable_defense,
        "blocked_by_defense":targets.blocked_by_defense,
        "targetable_units":targets.targetable_units,
        "blocking_units":targets.blocking_units,
        "war":targets.war,
    }))
}

/// Compare ownership and lifetimes at the pending request. If the
/// projection has been lost, only the observed ownership is available.
pub fn ownership(
    game: &Game,
    seat: usize,
    action: &Action,
    planned: Option<&Lineage>,
    actual: &Lineage,
) -> Flags {
    use Action::*;
    let planned = planned.unwrap_or(actual);
    let mut flags = Flags::new();
    if let Some(id) = unit(action) {
        flags.extend(actor_flags(
            seat,
            game.units.get(&id).map(|u| u.owner),
            planned.units.get(&id),
            actual.units.get(&id),
        ));
    }
    if let Some(id) = city(action) {
        flags.extend(actor_flags(
            seat,
            game.cities.get(&id).map(|c| c.owner),
            None,
            None,
        ));
        if game
            .cities
            .get(&id)
            .is_some_and(|c| city_reused(c, planned, actual))
        {
            flags.insert("id_collision");
        }
    }
    if city_target(action)
        .and_then(|id| game.cities.get(&id))
        .is_some_and(|c| city_reused(c, planned, actual))
    {
        flags.insert("wrong_target");
    }
    if let AssignSpy { spy, .. } | SpyMission { spy, .. } | PromoteSpy { spy, .. } = *action {
        flags.extend(actor_flags(
            seat,
            game.spies.get(&spy).map(|s| s.owner),
            None,
            None,
        ));
    }
    let mut target = |owner: Option<usize>, own: Option<bool>| {
        if let Some(p) = owner {
            if own.is_some_and(|o| o != (p == seat)) {
                flags.insert("wrong_target");
            }
        } else {
            flags.insert("missing_target");
        }
    };
    if let Some(id) = secondary_unit(action) {
        let owner = game.units.get(&id).map(|u| u.owner);
        target(owner, Some(!matches!(action, CondemnHeretic { .. })));
        if owner.is_some() && planned.units.get(&id) != actual.units.get(&id) {
            flags.extend(["partner_collision", "wrong_target"]);
        }
        return flags;
    }
    match *action {
        AcceptDeal { deal } | RejectDeal { deal } => {
            target(
                game.pending_deals
                    .iter()
                    .find(|d| d.id == deal)
                    .map(|d| d.to),
                Some(true),
            );
        }
        MoveProduct { to, .. } => target(game.cities.get(&to).map(|c| c.owner), Some(true)),
        TradeRoute { city, .. } | AssignSpy { city, .. } => {
            target(game.cities.get(&city).map(|c| c.owner), None)
        }
        _ => {
            if let Some(pos) = strike(action) {
                let targets = strike_targets(game, seat, action, pos);
                if let Some(d) = targets.defender() {
                    if city_reused(&game.cities[&d.city], planned, actual) {
                        flags.insert("wrong_target");
                    }
                } else if targets.targetable_units.is_empty() {
                    target(targets.friendly.then_some(seat), Some(false));
                }
            }
        }
    }
    flags
}

fn bump(counts: &mut Counts, key: impl Into<String>) {
    *counts.entry(key.into()).or_default() += 1;
}

// A difference can survive from a much earlier action. The first
// invalidated consumer needs its own failed execution probe or broken
// operand. Keep family, rank and partial-effect evidence separately.
fn invalidated_consumer(flags: &Flags, reconstructed: bool, difference: bool) -> bool {
    difference
        && reconstructed
        && !flags.contains("advanced")
        && [
            "authority_unavailable",
            "missing",
            "wrong_owner",
            "id_collision",
            "wrong_target",
            "missing_target",
        ]
        .iter()
        .any(|name| flags.contains(name))
}

fn new_invalidations(
    seen: &mut BTreeSet<u64>,
    links: &BTreeMap<&str, Option<u64>>,
    invalidated: bool,
) -> usize {
    if !invalidated {
        return 0;
    }
    let before = seen.len();
    seen.extend(links.values().flatten().copied());
    seen.len() - before
}

#[test]
fn first_invalidations_are_per_producer_not_per_link_name() {
    let mut seen = BTreeSet::new();
    let mut edges = BTreeMap::from([("birth", Some(17)), ("loss", None)]);
    for flags in [
        Flags::from(["partial"]),
        Flags::from(["declined", "family"]),
        Flags::from(["expansion", "partial"]),
    ] {
        assert_eq!(
            new_invalidations(&mut seen, &edges, invalidated_consumer(&flags, true, true)),
            0
        );
    }
    for cause in [
        "missing",
        "wrong_owner",
        "id_collision",
        "missing_target",
        "wrong_target",
        "authority_unavailable",
    ] {
        let flags = Flags::from([cause]);
        assert!(invalidated_consumer(&flags, true, true));
        assert!(!invalidated_consumer(&flags, false, true));
        assert!(!invalidated_consumer(&flags, true, false));
        assert!(!invalidated_consumer(
            &Flags::from([cause, "advanced"]),
            true,
            true
        ));
    }
    assert_eq!(new_invalidations(&mut seen, &edges, true), 1);
    edges.insert("birth", Some(19));
    edges.insert("movement", Some(20));
    edges.insert("replacement", Some(20));
    assert_eq!(new_invalidations(&mut seen, &edges, true), 2);
    assert_eq!(new_invalidations(&mut seen, &edges, true), 0);
    assert_eq!(seen, BTreeSet::from([17, 19, 20]));
}

fn state(fp: &Fingerprint) -> Value {
    json!({"game":format!("fnv1a64:{:016x}",fp.game),"log":format!("fnv1a64:{:016x}",fp.log),
        "log_len":fp.log_len,"visible":fp.visible,"without_notes":fp.view_without_notes,
        "notes":fp.notes,"fog_memory":fp.fog_memory})
}
fn digests(fp: &Fingerprint) -> Digests {
    Digests {
        game: format!("fnv1a64:{:016x}", fp.game),
        log: format!("fnv1a64:{:016x}", fp.log),
        visible: fp.visible.clone(),
    }
}
fn change(name: &str, before: Value, after: Value) -> Change {
    Change {
        field: name.into(),
        before,
        after,
    }
}

fn event(key: &CaseKey, turn: u32, status: &str, a: &Fingerprint, b: &Fingerprint) -> Event {
    Event {
        schema: EVENT.into(),
        key: key.clone(),
        arm: "M".into(),
        sequence: 0,
        turn,
        seat: key.seat,
        decision: 0,
        plan: None,
        frame: None,
        parent: None,
        order_offset: 0,
        source: Source::Boundary,
        origin: Origin::Observed,
        action: None,
        prefix_len: 0,
        index: None,
        full_rank: None,
        refused: None,
        error: None,
        before: digests(a),
        after: digests(b),
        units: vec![],
        queues: vec![],
        captures: vec![],
        resources: vec![change("state", state(a), state(b))],
        status: status.into(),
        end_cause: None,
    }
}

// Cached until Env consumes an index. An unoffered proposal may leave the
// same decision pending for many requests. Only encode the exposed prefix.
struct Lists {
    real: Vec<Action>,
    view: Vec<Action>,
    aliases: BTreeSet<usize>,
    tensors: String,
}

/// Reuse the frozen M encoding for independent, same-decision diagnostics.
pub fn tensor_sha256(ctx: &DecisionCtx<'_>, prefix: &[Action]) -> Result<String> {
    Ok(Lists::new(ctx, prefix)?.tensors)
}

impl Lists {
    fn new(ctx: &DecisionCtx<'_>, prefix: &[Action]) -> Result<Self> {
        let encoder = DominationEncoder;
        let s = encoder.spec(ctx.cfg);
        let n = prefix.len();
        let mut spatial = vec![0.; s.planes * s.height * s.width];
        let mut global = vec![0.; s.global];
        let mut feats = vec![0.; s.feat_dim * n];
        let mut ids = vec![0; n];
        let mut tiles = vec![0; n * 4];
        encoder.encode(
            ctx,
            prefix,
            ObsRowMut {
                spatial: &mut spatial,
                global: &mut global,
                cand_feats: &mut feats,
                cand_id: &mut ids,
                cand_tiles: &mut tiles,
            },
        );
        let mut seen = BTreeMap::new();
        let mut aliases = BTreeSet::new();
        let mut bytes = Vec::with_capacity((spatial.len() + global.len() + feats.len()) * 4);
        for x in spatial.iter().chain(&global) {
            bytes.extend(x.to_le_bytes());
        }
        for (i, a) in prefix.iter().enumerate() {
            let start = bytes.len();
            bytes.extend((civvis::action_space::kind_index(a) as i16).to_le_bytes());
            bytes.extend(ids[i].to_le_bytes());
            for x in &tiles[4 * i..4 * i + 4] {
                bytes.extend(x.to_le_bytes());
            }
            for x in &feats[i * s.feat_dim..(i + 1) * s.feat_dim] {
                bytes.extend(x.to_le_bytes());
            }
            if let Some(j) = seen.insert(bytes[start..].to_vec(), i) {
                if prefix[j] != *a {
                    aliases.extend([j, i]);
                }
            }
        }
        Ok(Self {
            real: ctx.game.legal_actions(ctx.seat),
            view: ctx
                .view
                .ok_or("missing M decision view")?
                .legal_actions(ctx.seat),
            aliases,
            tensors: sha256(&bytes),
        })
    }
}

#[derive(Serialize)]
struct Probe {
    rank: Option<usize>,
    error: Option<String>,
    movement: Option<super::reference::Movement>,
}
fn probe(game: &Game, seat: usize, action: &Action, list: &[Action]) -> Result<(Probe, Game)> {
    let mut after = game.clone();
    let error = after.apply(seat, action).err();
    if error.is_some()
        && (game.log.len() != after.log.len()
            || serde_json::to_vec(game)? != serde_json::to_vec(&after)?)
    {
        return Err(format!("mutable clone refusal: {action:?}").into());
    }
    let movement = match *action {
        Action::Move { unit, to } | Action::MoveTo { unit, to } => {
            Some(movement(game, &after, unit, to))
        }
        _ => None,
    };
    Ok((
        Probe {
            rank: exact_index(list, action),
            error,
            movement,
        },
        after,
    ))
}

struct Checks {
    flags: Flags,
    real: Probe,
    view: Probe,
    applied: Game,
    production: Option<Production>,
}

/// Match DominationMenu's cap predicate. Mandatory captures take precedence.
pub fn cap_restricts(turn: &TurnState, cap: u32, legal: &[Action]) -> bool {
    turn.orders >= cap
        && legal.last() == Some(&Action::EndTurn)
        && !turn.refused.contains(&Action::EndTurn)
}

/// Task 24's missing() tests ended and past-K before actor ownership.
pub fn historical_missing_actor(flags: &Flags) -> bool {
    !flags.contains("advanced")
        && !flags.contains("overflow")
        && (flags.contains("missing") || flags.contains("wrong_owner"))
}

fn inspect(
    ctx: &DecisionCtx<'_>,
    lists: &Lists,
    action: &Action,
    rank: Option<usize>,
) -> Result<Checks> {
    let board = ctx.game;
    let observed = ctx.view.ok_or("missing view")?;
    let (real, applied) = probe(board, ctx.seat, action, &lists.real)?;
    let (view, _) = probe(observed, ctx.seat, action, &lists.view)?;
    let production = production_audit::audit(
        board,
        observed,
        &applied,
        ctx.turn,
        action,
        &lists.real,
        &lists.view,
    );
    let mut flags = Flags::new();
    for (name, test) in [
        (
            "mandatory",
            !lists.view.is_empty()
                && lists.view.last() != Some(&Action::EndTurn)
                && view.rank.is_none(),
        ),
        ("view_unavailable", view.error.is_some()),
        ("authority_unavailable", real.error.is_some()),
        ("real_unlisted", real.error.is_none() && real.rank.is_none()),
        ("view_unlisted", view.error.is_none() && view.rank.is_none()),
        ("family", !MENU_KINDS.contains(&kind_name(action))),
        (
            "same_front",
            production.as_ref().is_some_and(|p| p.same_front),
        ),
        (
            "repeat_city",
            production.as_ref().is_some_and(|p| p.repeat_city),
        ),
        ("c10", ctx.turn.refused.contains(action)),
        (
            "cap",
            cap_restricts(ctx.turn, ctx.cfg.order_cap, &lists.view),
        ),
        ("overflow", rank.is_some_and(|i| i >= ctx.cfg.k_max)),
        (
            "ambiguous",
            rank.is_some_and(|i| lists.aliases.contains(&i)),
        ),
    ] {
        if test {
            flags.insert(name);
        }
    }
    if flags.contains("real_unlisted") || flags.contains("view_unlisted") {
        flags.insert("unlisted");
    }
    Ok(Checks {
        flags,
        real,
        view,
        applied,
        production,
    })
}

fn purchase(a: &Action) -> bool {
    matches!(
        a,
        Action::Buy { .. }
            | Action::BuyBuilding { .. }
            | Action::BuyDistrict { .. }
            | Action::BuyPlot { .. }
    )
}

fn resources(g: &Game, seat: usize) -> Value {
    let p = &g.players[seat];
    let mut value = json!({"gold":p.gold,"faith":p.faith,"government":p.government,"cards":p.policies,
        "strategic":p.strategic_resources,"routes":g.routes.len(),"titles":g.governor_titles_available(seat),
        "war":g.at_war});
    // Keep the original scalar counters. A reassignment spends no title,
    // and two routes to different cities can have the same count.
    if !p.governor_roster.is_empty() || !p.governors.is_empty() {
        value["governor_roster"] = json!(p.governor_roster);
        // sync_governor_cities records domestic assignments immediately.
        // Roster timers and disabled turns govern actual establishment.
        value["assigned_cities"] = json!(p.governors);
    }
    if !g.routes.is_empty() {
        value["trade_routes"] = json!(g.routes);
    }
    if p.anarchy_turns != 0 || p.pending_government.is_some() {
        value["anarchy_turns"] = json!(p.anarchy_turns);
        value["pending_government"] = json!(p.pending_government);
    }
    value
}

fn effect_state(g: &Game) -> Value {
    // Exclude action logs (not serialized), chronicle narration, fog memory,
    // and private planner notes while comparing full gameplay state.
    let mut state = civvis_env::hash::gameplay_value(g);
    if let Some(obj) = state.as_object_mut() {
        for key in [
            "events",
            "concluded_wars",
            "nuclear_strikes",
            "turn_stats",
            "unit_move_trails",
        ] {
            obj.remove(key);
        }
    }
    state
}

fn changed(a: &Game, b: &Game, _seat: usize) -> bool {
    effect_state(a) != effect_state(b)
}

/// A successful command is distinct from successful replication. A stale
/// actor or a different city position must not earn exact-effect credit.
pub fn effect_class(
    projected: Option<(&Game, &Game)>,
    before: &Game,
    after: &Game,
    seat: usize,
) -> &'static str {
    let Some((old, new)) = projected else {
        return "unknown_effect";
    };
    if changed(old, before, seat) || changed(new, after, seat) {
        "partial"
    } else if changed(before, after, seat) {
        "exact"
    } else {
        "noop"
    }
}

/// Evaluate the same public menu as M without stepping Env or adding a play.
pub fn reachable(game: &Game, turn: &TurnState, cfg: &EnvConfig) -> Vec<Action> {
    if game.is_finished() || (game.current, game.turn) != (turn.seat, turn.turn) {
        return vec![];
    }
    let view = game.player_decision_view(turn.seat);
    let ctx = DecisionCtx {
        game,
        view: Some(&view),
        seat: turn.seat,
        turn,
        cfg,
    };
    let mut offered = vec![];
    DominationMenu::default().candidates(&ctx, &mut offered);
    offered.truncate(cfg.k_max);
    offered
}

fn record_choice(turn: &mut TurnState, action: &Action, refused: bool) {
    turn.orders += 1;
    if refused {
        turn.refused.push(action.clone());
    } else if let Action::Produce { city, .. } = action {
        turn.produced.push(*city);
    }
}

#[derive(Default)]
struct Accounting {
    judge: Option<DominationState>,
    gold: [u64; 2],
    faith: [u64; 2],
    snapshots: Vec<Snapshot>,
    end: Option<EndCause>,
}

impl Accounting {
    fn snapshot(&self, g: &Game, seat: usize, horizon: u32, terminal: bool) -> Snapshot {
        let players = [seat, 1 - seat];
        Snapshot {
            horizon,
            terminal,
            at_risk: horizon <= g.turn.min(g.max_turns),
            alive: players.map(|id| g.players[id].alive),
            score: players.map(|id| g.score(id)),
            cities: players.map(|id| g.player_city_ids(id).len() as u32),
            power: players.map(|id| g.military_power(id)),
            growth: players.map(|id| {
                g.cities
                    .values()
                    .filter(|c| c.owner == id)
                    .map(|c| i64::from(c.pop))
                    .sum()
            }),
            spend: players.map(|id| self.gold[id] + self.faith[id]),
        }
    }

    fn observe(&mut self, before: &Game, after: &Game, seat: usize) -> Result<()> {
        let judge = self.judge.get_or_insert_with(|| {
            let mut j = DominationJudge::default().start_episode(before);
            j.observe(before, &before.log.iter().cloned().collect::<Vec<_>>());
            j
        });
        let orders: Vec<_> = after.log.since(before.log.len()).cloned().collect();
        judge.observe(after, &orders);
        // Match Task 25/26 spending. Opponent *state* always comes from the
        // actual batch. The private copy is used solely to price purchases.
        if let Some(last) = orders.iter().rposition(|(_, a)| purchase(a)) {
            let mut copy = before.clone();
            for (id, a) in &orders[..=last] {
                let p = &copy.players[*id];
                let (gold, faith) = (p.gold, p.faith);
                copy.apply(*id, a)
                    .map_err(|e| format!("unverified debit {a:?}: {e}"))?;
                if *id < 2 && purchase(a) {
                    let p = &copy.players[*id];
                    self.gold[*id] += ((gold - p.gold).max(0.) * 1000.).round() as u64;
                    self.faith[*id] += ((faith - p.faith).max(0.) * 1000.).round() as u64;
                }
            }
        }
        if before.turn < after.turn
            && HORIZONS.contains(&before.turn)
            && !after.is_finished()
            && after.turn <= after.max_turns
        {
            self.snapshots
                .push(self.snapshot(after, seat, before.turn, false));
        }
        Ok(())
    }
}

// The branch menu can expose exactly one additional tuple at one decision.
// It consults F/F+ on the view only, never an authoritative apply result.
#[derive(Clone)]
struct Switch {
    step: u64,
    turn: u32,
    orders: u32,
    action: Action,
    gate: &'static str,
    before: Fingerprint,
    pending: String,
}

struct Alternative(Switch);
impl MenuSource for Alternative {
    fn wants_view(&self) -> bool {
        true
    }
    fn auto_single(&self) -> bool {
        true
    }
    fn auto_actions(&self, ctx: &DecisionCtx<'_>) -> Vec<Action> {
        DominationMenu::default().auto_actions(ctx)
    }
    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        let result = DominationMenu::default().candidates(ctx, out);
        let s = &self.0;
        if (ctx.turn.turn, ctx.turn.orders) == (s.turn, s.orders) && s.gate != "overflow" {
            let mut list = vec![];
            Offers::FPlus.profile().menu.candidates(ctx, &mut list);
            if list.contains(&s.action) && !out.contains(&s.action) {
                out.push(s.action.clone());
            }
        }
        result
    }
}

fn switch_gate(
    ctx: &DecisionCtx<'_>,
    a: &Action,
    checks: &Checks,
    menu: &[Action],
) -> Option<&'static str> {
    let flags = &checks.flags;
    if flags.contains("mandatory") || flags.contains("c10") || flags.contains("cap") {
        return None;
    }
    if flags.contains("overflow") {
        return Some("overflow");
    }
    if menu.len() >= ctx.cfg.k_max || checks.view.error.is_some() {
        return None;
    }
    let gate = if flags.contains("view_unlisted") {
        let mut plus = vec![];
        Offers::FPlus.profile().menu.candidates(ctx, &mut plus);
        if !plus.contains(a) {
            return None;
        }
        // MoveTo is both outside M and absent from raw enumeration. The
        // toggle is the combined endpoint capability, not either factor alone.
        if matches!(a, Action::MoveTo { .. }) {
            "move_to_endpoint"
        } else if matches!(a, Action::Produce { .. })
            && !flags.contains("repeat_city")
            && !flags.contains("same_front")
        {
            "site"
        } else {
            return None;
        }
    } else if flags.contains("family") {
        "family"
    } else if flags.contains("same_front") && !flags.contains("repeat_city") {
        "same_front"
    } else if flags.contains("repeat_city") && !flags.contains("same_front") {
        "repeat_city"
    } else {
        return None;
    };
    Some(gate)
}

#[derive(Default)]
struct Comparison {
    intervention_result: Option<Value>,
    next_order: Option<Value>,
    next_turn: Option<Value>,
    prefix: Option<Value>,
    activated: bool,
}

impl Comparison {
    // The first attempted choice can be a refused order or the first step
    // of an expansion. A skipped proposal is recorded when execute returns.
    fn attempt(&mut self, a: &trace::Attempt, teacher: usize, source: &str) {
        if !self.activated {
            return;
        }
        let index = match a.source {
            Issuer::Learner { index, .. } => Some(index),
            _ => None,
        };
        let intervention = index.is_some() && self.intervention_result.is_none();
        let first = self.next_order.is_none() && a.error.is_none();
        let boundary = self.next_turn.is_none() && a.after.turn > a.before.turn;
        if !intervention && !first && !boundary {
            return;
        }
        let post = state(&Fingerprint::of(&a.after, teacher));
        if intervention {
            self.intervention_result = Some(json!({
                "status":if a.error.is_some() { "refused" } else { "applied" },
                "decision":a.decision,"index":index,"action":a.action,"error":a.error,"state":post
            }));
        }
        if first {
            self.next_order = Some(json!({
                "source":source,"decision":a.decision,"index":index,"turn":a.before.turn,
                "seat":a.seat,"log_index":a.before.log.len(),"action":a.action,"state":post
            }));
        }
        if boundary {
            self.boundary(&a.after, source, Some(post));
        }
    }

    fn batch(&mut self, before: &Game, after: &Game, teacher: usize, decision: u64) {
        if !self.activated {
            return;
        }
        let start = before.log.len();
        if self.next_order.is_none() {
            // The successful entry is visible, its individual post-state is not.
            if let Some((seat, action)) = after.log.since(start).next() {
                self.next_order = Some(json!({
                    "source":"ai_log","decision":decision,"index":null,"turn":before.turn,
                    "seat":seat,"log_index":start,"action":action,"state":null
                }));
            }
        }
        if self.next_turn.is_none() && after.turn > before.turn {
            // A batch can witness the wrap only if it ends there. Never
            // substitute a later learner Advance for an opaque boundary.
            let end = after
                .log
                .since(start)
                .position(|(_, a)| *a == Action::EndTurn);
            let observed = end.is_some_and(|i| start + i + 1 == after.log.len());
            self.boundary(
                after,
                "ai_log",
                observed.then(|| state(&Fingerprint::of(after, teacher))),
            );
        }
    }

    fn boundary(&mut self, after: &Game, source: &str, post: Option<Value>) {
        self.next_turn = Some(json!({
            "source":source,"turn":after.turn,"seat":after.current,
            "terminal":after.is_finished() || after.turn > after.max_turns,"state":post
        }));
    }
}

struct Driver<'a> {
    key: &'a CaseKey,
    baseline: &'a native::Episode,
    aligned: usize,
    batch: usize,
    env: Env,
    status: Status,
    coverage: Coverage,
    accounting: Accounting,
    counts: Counts,
    branching: BTreeMap<u32, u64>,
    actual: Lineage,
    sources: BTreeMap<u64, Value>,
    step: u64,
    cache: Option<Lists>,
    alternate: bool,
    switch: Option<Switch>,
    comparison: Comparison,
    witnesses: Vec<Event>,
    seen: BTreeSet<String>,
    invalidated_producers: BTreeSet<u64>,
    cap_turn: Option<u32>,
    exit: Option<AutomaticExit>,
    first: Option<u64>,
    first_effect: Option<u64>,
    plan_first: Option<u64>,
    plan_effect: Option<u64>,
    recent_automatic: Option<u64>,
    overflows: u64,
    caps: u64,
}

// Only the automatic end itself can be compared to the next projected order.
// Later requests see the same frozen cutoff, never the subsequent AI batch.
struct AutomaticExit {
    step: u64,
    before: Box<Game>,
    after: Box<Game>,
}

#[derive(Default)]
struct Played {
    steps: Vec<(usize, Action, Option<String>)>,
    decisions: Vec<(u64, u64, u32)>,
    last: Option<Box<Game>>,
    exact: bool,
    covered: bool,
    moved: bool,
    arrived: bool,
}

impl Driver<'_> {
    fn menu(&self, turn: u32) -> &[Action] {
        if let Some(ctx) = self.env.decision().filter(|ctx| ctx.turn.turn == turn) {
            let list = self.env.candidates();
            let k = if self.alternate
                && self
                    .switch
                    .as_ref()
                    .is_some_and(|s| s.gate == "overflow" && self.step == s.step)
            {
                list.len()
            } else {
                ctx.cfg.k_max
            };
            &list[..list.len().min(k)]
        } else {
            &[]
        }
    }

    fn emit(&mut self, mut event: Event) {
        event.sequence = self.witnesses.len() as u64;
        self.witnesses.push(event);
    }

    fn observe(&mut self, before: &Game, after: &Game, step: u64) -> Result<()> {
        if !after.log.continues(&before.log) {
            return Err("broken transition prefix".into());
        }
        self.accounting.observe(before, after, self.key.seat)?;
        if self.alternate {
            return Ok(());
        }
        self.actual.observe(before, after, self.key.seat, step);
        if self.aligned == before.log.len() {
            for order in after.log.since(before.log.len()) {
                let expected = self.baseline.log.get(self.aligned);
                if expected != Some(order) {
                    let mut e = event(
                        self.key,
                        before.turn,
                        "native_first_log",
                        &Fingerprint::of(before, self.key.seat),
                        &Fingerprint::of(after, self.key.seat),
                    );
                    e.seat = order.0;
                    e.source = if order.0 != self.key.seat {
                        // Only the offset is entry-specific. State witnesses
                        // still bracket this entire opponent batch.
                        e.order_offset = (self.aligned - before.log.len()).try_into()?;
                        Source::AiLog
                    } else if self.recent_automatic == Some(step) {
                        Source::Automatic
                    } else {
                        Source::LearnerAttempt
                    };
                    e.action = Some(order.1.clone());
                    e.decision = self.coverage.decisions;
                    e.resources
                        .push(change("entry", json!(expected), json!(order)));
                    e.resources
                        .push(change("aligned", json!(self.aligned), json!(step)));
                    bump(&mut self.counts, "native_first_log");
                    self.emit(e);
                    break;
                }
                self.aligned += 1;
            }
        }
        // Compare like seat boundaries only while the successful-order prefix
        // is still identical. Notes can drift before the first changed order.
        if before.current != after.current || before.turn != after.turn || after.is_finished() {
            if self.aligned == after.log.len() && !self.counts.contains_key("native_first_boundary")
            {
                if let Some(turn) = self.baseline.turns.get(self.batch) {
                    let actual = Fingerprint::of(after, self.key.seat);
                    let expected = &turn.after;
                    let same = (before.turn, before.current) == (turn.turn, turn.seat)
                        && actual.game == expected.game
                        && actual.log == expected.log
                        && actual.log_len == expected.log_len
                        && actual.fog_memory == expected.fog_memory
                        && actual.view_without_notes == expected.view_without_notes;
                    let status = if same {
                        "native_notes_drift"
                    } else {
                        "native_first_boundary"
                    };
                    if (!same || &actual != expected) && self.seen.insert(status.into()) {
                        let mut e = event(self.key, before.turn, status, expected, &actual);
                        e.decision = self.coverage.decisions;
                        e.seat = before.current;
                        e.resources.push(change(
                            "boundary",
                            json!([turn.turn, turn.seat]),
                            json!([before.turn, before.current, step]),
                        ));
                        bump(&mut self.counts, status);
                        self.emit(e);
                    }
                }
            }
            self.batch += 1;
        }
        Ok(())
    }

    fn drain(&mut self, mut played: Option<&mut Played>) -> Result<()> {
        if self.status.truncated {
            return Err("truncated M".into());
        }
        let mut events = self.env.drain_trace().into_iter();
        while let Some(event_row) = events.next() {
            match event_row {
                trace::Event::AiTurn { before, after, .. } => {
                    self.comparison
                        .batch(&before, &after, self.key.seat, self.coverage.decisions);
                    let fallback = after.winner.is_none() && after.current == before.current;
                    let end = if fallback {
                        let Some(trace::Event::Attempt(a)) = events.next() else {
                            return Err("missing AI fallback".into());
                        };
                        if a.source != Issuer::AiFallback
                            || a.action != Action::EndTurn
                            || a.error.is_some()
                            || a.seat != before.current
                            || !a.before.log.continues(&after.log)
                            || a.before.log.len() != after.log.len()
                        {
                            return Err("invalid AI fallback".into());
                        }
                        self.comparison.attempt(&a, self.key.seat, "ai_fallback");
                        a.after
                    } else {
                        after
                    };
                    self.step += 1;
                    self.sources.insert(self.step,json!({"step":self.step,"turn":before.turn,
                        "seat":before.current,"source":"opponent_batch","private_attempts":"unknown",
                        "includes_incoming_upkeep":end.current!=before.current || end.turn!=before.turn}));
                    bump(&mut self.counts, "ai_batches");
                    self.observe(&before, &end, self.step)?;
                }
                trace::Event::Attempt(a) => {
                    if a.seat != self.key.seat {
                        return Err("unexpected attempt seat".into());
                    }
                    if a.error.is_some() {
                        if a.before.log.len() != a.after.log.len()
                            || serde_json::to_vec(&a.before)? != serde_json::to_vec(&a.after)?
                        {
                            return Err("mutable Env refusal".into());
                        }
                    } else if a.after.log.len() != a.before.log.len() + 1
                        || a.after.log.last() != Some(&(a.seat, a.action.clone()))
                    {
                        return Err("missing successful Env log entry".into());
                    }
                    if let Issuer::Learner { index, menu_len } = a.source {
                        let p = played.take().ok_or("unsubmitted learner order")?;
                        if self.status.refused != a.error.is_some()
                            || a.decision as u64 != self.coverage.decisions
                            || index >= menu_len
                        {
                            return Err("wrong learner trace".into());
                        }
                        self.observe(&a.before, &a.after, self.step)?;
                        self.coverage.decisions += 1;
                        if a.error.is_some() {
                            self.coverage
                                .refusals
                                .push((a.before.turn, a.action.clone()));
                        }
                        self.comparison.attempt(&a, self.key.seat, "learner");
                        p.steps.push((index, a.action, a.error));
                        p.last = Some(a.after);
                    } else {
                        self.step += 1;
                        let label = match a.source {
                            Issuer::AutoSingle
                                if a.action == Action::EndTurn
                                    && a.order_offset.is_some_and(|n| n >= 64) =>
                            {
                                self.caps += 1;
                                self.cap_turn = Some(a.before.turn);
                                "cap_end"
                            }
                            Issuer::AutoSingle => "auto_single",
                            Issuer::Automatic => "autopilot",
                            Issuer::DeadSeat => "dead_end",
                            _ => return Err("unexpected standalone fallback".into()),
                        };
                        self.recent_automatic = Some(self.step);
                        if !self.alternate
                            && a.action == Action::EndTurn
                            && a.error.is_none()
                            && self.exit.is_none()
                        {
                            self.exit = Some(AutomaticExit {
                                step: self.step,
                                before: a.before.clone(),
                                after: a.after.clone(),
                            });
                        }
                        self.sources.insert(
                            self.step,
                            json!({"step":self.step,"turn":a.before.turn,
                            "source":label,"action":a.action,"error":a.error}),
                        );
                        bump(&mut self.counts, format!("automatic.{label}"));
                        if a.error.is_some() {
                            bump(&mut self.counts, "automatic_refused");
                        }
                        self.observe(&a.before, &a.after, self.step)?;
                        self.comparison.attempt(&a, self.key.seat, label);
                        if !self.alternate && self.seen.insert(label.into()) {
                            let mut e = event(
                                self.key,
                                a.before.turn,
                                label,
                                &Fingerprint::of(&a.before, a.seat),
                                &Fingerprint::of(&a.after, a.seat),
                            );
                            e.source = Source::Automatic;
                            e.action = Some(a.action);
                            e.decision = a.decision as u64;
                            e.order_offset = a.order_offset.unwrap_or_default();
                            e.error = a.error;
                            e.refused = Some(e.error.is_some());
                            e.resources
                                .push(change("step", Value::Null, json!(self.step)));
                            self.emit(e);
                        }
                    }
                }
                trace::Event::Advance {
                    decision,
                    cause,
                    game: _,
                    offer,
                } => {
                    if played.is_some()
                        || events.len() != 0
                        || decision as u64 != self.coverage.decisions
                        || self.status.terminated != cause.is_some()
                        || offer.is_some() != self.env.decision().is_some()
                    {
                        return Err("inconsistent M advance".into());
                    }
                    self.accounting.end = cause;
                    return Ok(());
                }
            }
        }
        Err("missing M advance".into())
    }

    fn submit(&mut self, turn: u32, index: usize, p: &mut Played) -> Result<bool> {
        let menu = self.menu(turn);
        let count = menu.len() as u32;
        let a = menu.get(index).ok_or("selection outside prefix")?.clone();
        self.overflows += u64::from(menu.len() < self.env.candidates().len());
        *self.branching.entry(count).or_default() += 1;
        self.cache = None;
        p.decisions
            .push((self.step, self.coverage.decisions, count));
        self.status = self.env.step(index)?;
        self.drain(Some(p))?;
        if !p
            .steps
            .last()
            .is_some_and(|(i, b, _)| index == *i && *b == a)
        {
            return Err("selected index disagrees with observed attempt".into());
        }
        Ok(!self.status.refused)
    }

    // Keep this ordering identical to play::Replay, including the unusual
    // post-advance arrival check. Charge the pre-advance effect separately.
    fn execute(&mut self, turn: u32, a: &Action) -> Result<Played> {
        let mut p = Played::default();
        if let Some(i) = exact_index(self.menu(turn), a) {
            p.exact = true;
            p.covered = self.submit(turn, i, &mut p)?;
        } else if let Action::MoveTo { unit, to } = *a {
            let parent = self.step;
            while let Some(i) = closer_move(self.env.game(), self.menu(turn), unit, to) {
                if !p.steps.is_empty() {
                    self.step += 1;
                    self.sources.insert(
                        self.step,
                        json!({"step":self.step,"turn":turn,"parent":parent,
                        "root":parent,"source":"expansion","action":self.menu(turn)[i]}),
                    );
                }
                if !self.submit(turn, i, &mut p)? {
                    break;
                }
                p.moved = true;
                p.arrived = p
                    .last
                    .as_ref()
                    .is_some_and(|g| g.units.get(&unit).is_some_and(|u| u.pos == to));
                if self
                    .env
                    .game()
                    .units
                    .get(&unit)
                    .is_some_and(|u| u.pos == to)
                {
                    p.covered = true;
                    break;
                }
            }
            self.coverage.move_to_progress += u64::from(p.moved);
        }
        let kind = kind_name(a);
        bump(&mut self.coverage.requested, kind);
        if let Action::Produce { item, .. } = a {
            bump(&mut self.coverage.produce, production_label(item));
        }
        if p.covered {
            bump(&mut self.coverage.covered, kind);
        }
        Ok(p)
    }

    fn compare_pending(&mut self, step: u64, action: &Action) -> Result<()> {
        let Some(s) = self.switch.as_ref().filter(|s| s.step == step) else {
            return Ok(());
        };
        let ctx = self
            .env
            .decision()
            .ok_or("branch advanced before trigger")?;
        let mut menu = self.env.candidates().to_vec();
        if self.alternate && s.gate != "overflow" && menu.pop().as_ref() != Some(action) {
            return Err("counterfactual tuple not supplied by view".into());
        }
        if s.action != *action
            || s.before != Fingerprint::of(ctx.game, ctx.seat)
            || s.pending != digest(&(ctx.turn, &menu))?
            || (self.alternate && !self.menu(s.turn).contains(action))
        {
            return Err("counterfactual prefix mismatch".into());
        }
        self.comparison.activated = true;
        self.comparison.prefix = Some(json!({"step":step,"turn":s.turn,"orders":s.orders,
            "decision":self.coverage.decisions,"pending":s.pending,
            "tensors":Lists::new(&ctx,&menu[..menu.len().min(ctx.cfg.k_max)])?.tensors}));
        Ok(())
    }

    fn request(&mut self, plan: &mut Projection, offset: u32, a: &Action) -> Result<()> {
        self.step += 1;
        let step = self.step;
        let turn = plan.turn;
        if self.alternate {
            self.compare_pending(step, a)?;
            self.execute(turn, a)?;
            self.capture_skip(step);
            return Ok(());
        }
        let seat = self.key.seat;
        let decision = self.coverage.decisions;
        let prefix = self.menu(turn).len();
        let advanced = prefix == 0;
        let exit = self.exit.as_ref().filter(|x| x.before.turn == turn);
        let first_exit = advanced && !plan.tail && exit.is_some();
        let cutoff_step = exit.map(|x| x.step);
        let before = if advanced {
            exit.map(|x| x.before.as_ref())
                .or(plan.stopped.as_deref())
                .ok_or("missing pre-advance cutoff")?
                .clone()
        } else {
            self.env.game().clone()
        };
        let mut actual_turn = self
            .env
            .decision()
            .filter(|ctx| ctx.turn.turn == turn)
            .map(|ctx| ctx.turn.clone());
        let rank = (prefix > 0)
            .then(|| exact_index(self.env.candidates(), a))
            .flatten();
        let mut flags = if advanced {
            // The current lineage can already contain future losses. No
            // inferred producer or identity edge is valid past this boundary.
            Flags::new()
        } else {
            ownership(
                &before,
                seat,
                a,
                plan.known.then_some(&plan.lineage),
                &self.actual,
            )
        };
        // Dependencies describe the *pre*-states. Never let the consumer
        // replace its own birth, loss or treasury source.
        let prior_auto = if advanced {
            cutoff_step
        } else {
            self.recent_automatic
        };
        // A refusal leaves the last reconstructed game in memory. It still
        // describes the input of that order, but no later projected actor.
        let projected = plan.known.then_some((&plan.game, &plan.lineage));
        let birth = projected
            .and_then(|(_, lineage)| lineage.units.get(&unit(a)?))
            .cloned();
        let live_birth = unit(a)
            .filter(|_| !advanced)
            .and_then(|id| self.actual.units.get(&id).cloned());
        let partner = partner_evidence(
            a,
            projected,
            (&before, (!advanced).then_some(&self.actual)),
            step,
            &self.sources,
        )?;
        let links = if plan.known && !advanced {
            links(a, &plan.game, &before, &plan.lineage, &self.actual, seat)
        } else {
            BTreeMap::new()
        };
        let aligned_prefix = plan.known
            && self.plan_effect.is_none()
            && (!advanced || first_exit)
            && !changed(&plan.game, &before, seat);
        let checks = if prefix > 0 {
            let ctx = self.env.decision().ok_or("missing M decision")?;
            if self.cache.is_none() {
                self.cache = Some(Lists::new(&ctx, self.menu(turn))?);
            }
            let checks = inspect(&ctx, self.cache.as_ref().unwrap(), a, rank)?;
            flags.extend(&checks.flags);
            bump(&mut self.counts, "four_checks");
            if self.switch.is_none() && aligned_prefix && rank.is_none_or(|i| i >= prefix) {
                if let Some(gate) = switch_gate(&ctx, a, &checks, self.menu(turn)) {
                    self.switch = Some(Switch {
                        step,
                        turn,
                        orders: ctx.turn.orders,
                        action: a.clone(),
                        gate,
                        before: Fingerprint::of(&before, seat),
                        pending: digest(&(ctx.turn, self.env.candidates()))?,
                    });
                }
            }
            Some(checks)
        } else {
            flags.insert("advanced");
            plan.tail = true;
            if let Some(id) = unit(a) {
                if before.units.get(&id).is_none_or(|u| u.owner != seat) {
                    flags.insert("cutoff_unowned");
                }
            }
            if self.cap_turn == Some(turn) {
                flags.insert("cap");
            }
            None
        };
        let tensors = self.cache.as_ref().map(|l| l.tensors.clone());
        self.compare_pending(step, a)?;
        let p = self.execute(turn, a)?;
        self.capture_skip(step);
        let after = p.last.as_deref().unwrap_or(&before);
        if prefix > 0 && self.menu(turn).is_empty() {
            plan.stopped = Some(Box::new(after.clone()));
        }
        if let Some(state) = &mut actual_turn {
            for (_, action, error) in &p.steps {
                record_choice(state, action, error.is_some());
            }
        }
        let expected = plan.game.clone();
        let known_before = plan.known;
        let reconstructed = known_before && plan.game.apply(seat, a).is_ok();
        if reconstructed {
            plan.lineage.observe(&expected, &plan.game, seat, step);
            record_choice(&mut plan.state, a, false);
        } else {
            plan.known = false;
            flags.insert("unknown_prefix");
        }
        if p.exact {
            let check = checks.as_ref().ok_or("missing attempt checks")?;
            if check.real.error != p.steps[0].2 {
                return Err("real clone/attempt error mismatch".into());
            }
            if p.covered {
                let result = effect_class(
                    reconstructed.then_some((&expected, &plan.game)),
                    &before,
                    after,
                    seat,
                );
                if result == "unknown_effect" {
                    flags.insert("unknown_effect");
                }
                let incomplete = matches!(result, "partial" | "unknown_effect")
                    || check.real.movement.as_ref().is_some_and(|m| !m.arrived)
                    || [
                        "missing",
                        "wrong_owner",
                        "id_collision",
                        "wrong_target",
                        "missing_target",
                    ]
                    .iter()
                    .any(|s| flags.contains(s));
                flags.insert(if incomplete { "partial" } else { result });
            } else {
                flags.insert("refusal");
            }
        } else if !p.steps.is_empty() {
            flags.extend(["expansion", "substituted"]);
            if p.moved && !p.arrived {
                flags.insert("partial");
            }
            if p.steps.last().unwrap().2.is_some() {
                flags.insert("refusal");
            }
        } else {
            flags.insert("declined");
        }
        let primary = classify(&flags)?;
        let kind = kind_name(a);
        let prior = self.first;
        let local = self.plan_first;
        let difference =
            !p.exact || !p.covered || flags.contains("partial") || flags.contains("id_collision");
        // The projected action ends at Game::apply. The learner action must
        // end there too, even if Env subsequently ran an entire opponent turn.
        // Only the first unapplied tail can stand opposite the automatic end.
        let mut effect = false;
        let mut changes = vec![];
        if difference && reconstructed && aligned_prefix {
            let aligned = if first_exit {
                self.exit
                    .as_ref()
                    .ok_or("missing automatic end")?
                    .after
                    .as_ref()
            } else {
                after
            };
            let x = Fingerprint::of(&plan.game, seat);
            let y = Fingerprint::of(aligned, seat);
            let material = changed(&plan.game, aligned, seat);
            let terminal = plan.game.is_finished() != aligned.is_finished();
            let mut options = false;
            if let Some(actual) = actual_turn.filter(|_| !terminal && *a != Action::EndTurn) {
                let left = reachable(&plan.game, &plan.state, &plan.cfg);
                let right = reachable(aligned, &actual, &plan.cfg);
                // Remaining order budget is an Env constraint, even when
                // the two currently exposed action lists still coincide.
                let snapshot = |turn: &TurnState, choices: &[Action]| -> Result<Value> {
                    Ok(
                        json!({"orders_left":plan.cfg.order_cap.saturating_sub(turn.orders),
                        "prefix":digest(&choices)?, "count":choices.len()}),
                    )
                };
                let l = snapshot(&plan.state, &left)?;
                let r = snapshot(&actual, &right)?;
                options = l != r;
                changes.push(change("reachable", l, r));
            }
            effect = consequential(&x, &y, material || options, terminal);
            changes.push(change("projected_vs_actual", state(&x), state(&y)));
            changes.push(change(
                "survival",
                Value::Null,
                json!({"material":material,"options":options,
                "termination":terminal,"consequential":effect,
                "automatic_end":if first_exit { cutoff_step } else { None }}),
            ));
            if !effect && x.game != y.game {
                flags.insert("unresolved_delta");
            }
        }
        if difference && !(reconstructed && aligned_prefix) {
            flags.insert("unknown_consequence");
        }
        if difference {
            if self.first.is_none() {
                self.first = Some(step);
                bump(&mut self.counts, format!("first_game.{primary}"));
            }
            if self.plan_first.is_none() {
                self.plan_first = Some(step);
                bump(&mut self.counts, format!("first_turn.{primary}"));
            }
        }
        if effect {
            if self.first_effect.is_none() {
                self.first_effect = Some(step);
                bump(&mut self.counts, format!("consequential_game.{primary}"));
            }
            self.plan_effect = Some(step);
            bump(&mut self.counts, format!("consequential_turn.{primary}"));
        }
        if prior.is_some() {
            flags.insert("prior_divergence");
        }
        if local.is_some() {
            flags.insert("post_treatment");
            bump(&mut self.counts, "post_treatment");
        }
        // A prior divergence alone is not a producer. Prefer a proven loss
        // over an earlier birth. Preserve all competing edges on the witness.
        let parent = [
            "loss",
            "ownership",
            "birth",
            "replacement",
            "movement",
            "city",
            "site",
            "queue",
            "center",
            "faith",
            "gold",
            "strategic",
            "government",
            "cards",
            "titles",
            "routes",
            "war",
            "target",
        ]
        .iter()
        .find_map(|name| links.get(name).copied().flatten());
        if links
            .values()
            .flatten()
            .any(|id| *id >= step || !self.sources.contains_key(id))
        {
            return Err("unresolved or forward producer step".into());
        }
        let root = parent
            .map(|id| self.sources[&id]["root"].as_u64().unwrap_or(id))
            .unwrap_or(step);
        let debit = |from: &Game, to: &Game| {
            let (x, y) = (&from.players[seat], &to.players[seat]);
            json!({"gold":x.gold-y.gold,"faith":x.faith-y.faith})
        };
        let source = json!({"step":step,"root":root,"parent":parent,"turn":turn,"offset":offset,
            "decision":decision,"action":a,"kind":kind,"primary":primary,"executed":p.exact && p.covered,
            "known":reconstructed,"projected_debit":reconstructed.then(||debit(&expected,&plan.game)),
            "actual_debit":debit(&before,after),"inputs":links});
        self.sources.insert(step, source);
        for &(substep, _, _) in p.decisions.iter().skip(1) {
            let sub = self
                .sources
                .get_mut(&substep)
                .ok_or("missing expansion source")?;
            sub["root"] = json!(root);
        }
        let production = checks.as_ref().and_then(|p| p.production.as_ref());
        self.count(a, primary, &flags, &p, production);
        for (name, id) in &links {
            bump(
                &mut self.counts,
                format!(
                    "link.{name}.{}",
                    if id.is_some() { "known" } else { "unknown" }
                ),
            );
        }
        let mut first_axis = false;
        if let Some(prod) = production {
            for axis in [
                format!("real.{}", prod.real),
                format!("view.{}", prod.view),
                format!("family.{}", prod.family),
                format!("same_front.{}.{}", prod.same_front, prod.foundation_changed),
            ] {
                first_axis |= self.seen.insert(format!("production.{axis}"));
            }
        }
        let melee = matches!(a, Action::Attack { .. });
        if melee {
            // Birth is useful provenance even when it matches on both
            // trajectories. Only a divergent dependency can become a parent.
            let source = birth.as_ref().and_then(|b| self.sources.get(&b.step));
            let origin = source
                .and_then(|v| v["kind"].as_str().or_else(|| v["source"].as_str()))
                .unwrap_or(if flags.contains("missing") || !reconstructed {
                    "unknown"
                } else {
                    "initial"
                });
            bump(&mut self.counts, format!("attack.birth.{origin}"));
            if !p.covered {
                bump(&mut self.counts, format!("attack.miss_birth.{origin}"));
            }
        }
        if root != step {
            if let Some(v) = self.sources.get(&root) {
                bump(
                    &mut self.counts,
                    format!(
                        "downstream.{}.{}",
                        v["primary"].as_str().unwrap_or("boundary"),
                        kind
                    ),
                );
            }
        }
        let interesting =
            difference || primary != "exact" || !links.is_empty() || production.is_some();
        let first_kind = interesting && self.seen.insert(format!("{kind}.{primary}"));
        let first_flag = flags
            .iter()
            .map(|s| self.seen.insert(format!("flag.{s}")))
            .fold(false, |a, b| a | b);
        let first_link = links
            .keys()
            .map(|s| self.seen.insert(format!("link.{s}")))
            .fold(false, |a, b| a | b);
        // A category can cover many purchases. Keep the first invalidated
        // consumer of EACH producer, including joint dependencies. Recording
        // a successful consumer must not use up its producer's witness.
        let new_sources = new_invalidations(
            &mut self.invalidated_producers,
            &links,
            invalidated_consumer(&flags, reconstructed, difference),
        );
        if new_sources != 0 {
            self.counts.insert(
                "invalidated_producers".into(),
                self.invalidated_producers.len() as u64,
            );
        }
        let selected = self.switch.as_ref().is_some_and(|s| s.step == step);
        // Retain the two archived buys and their downstream attacks even
        // when a much earlier turn already supplied the first-kind sample.
        // This is the baseline pass only. Never change the selected switch.
        let historical = self.key.study == Study::C
            && self.key.fog_honest
            && (self.key.seed, seat, turn) == (10028, 1, 137)
            && matches!(offset, 16 | 28 | 31 | 35);
        if first_kind
            || first_axis
            || first_flag
            || first_link
            || new_sources != 0
            // Preserve each plan's failure boundary even when another
            // plan has already supplied the first unknown-prefix sample.
            || (known_before && !reconstructed)
            || melee
            || selected
            || historical
            || self.first_effect == Some(step)
            || self.first == Some(step)
        {
            let left = Fingerprint::of(&before, seat);
            let right = Fingerprint::of(after, seat);
            if p.exact
                && checks
                    .as_ref()
                    .is_none_or(|c| Fingerprint::of(&c.applied, seat) != right)
            {
                return Err("observed result differs from clone".into());
            }
            let mut e = event(self.key, turn, "request", &left, &right);
            e.plan = Some(self.coverage.turns - 1);
            e.order_offset = offset;
            e.decision = decision;
            e.action = Some(a.clone());
            e.prefix_len = prefix;
            e.full_rank = rank;
            e.index = p.steps.first().map(|s| s.0);
            e.parent = parent;
            e.source = if p.steps.is_empty() {
                Source::Proposal
            } else {
                Source::LearnerAttempt
            };
            e.origin = if p.steps.is_empty() {
                Origin::Reconstructed
            } else {
                Origin::Observed
            };
            e.error = p.steps.last().and_then(|s| s.2.clone());
            e.refused = (!p.steps.is_empty()).then_some(e.error.is_some());
            e.resources.extend(changes);
            if historical && !advanced && matches!(offset, 16 | 31) {
                let projection = if reconstructed {
                    let births: Vec<_> = plan
                        .game
                        .player_unit_ids(seat)
                        .into_iter()
                        .filter(|id| !expected.units.contains_key(id))
                        .collect();
                    json!({"projected_government":expected.players[seat].government,
                           "projected_births":births,"reconstructed":true})
                } else {
                    json!({"reconstructed":false})
                };
                e.resources.push(change(
                    "faith_probe",
                    projection,
                    json!(super::faith::probe(&before, seat, a)),
                ));
            }
            let linked: BTreeMap<_, _> = links
                .iter()
                .map(|(name, id)| (*name, id.and_then(|id| self.sources.get(&id))))
                .collect();
            let mut ancestors = Vec::new();
            let mut cursor = parent;
            while let Some(id) = cursor {
                let upstream = &self.sources[&id];
                ancestors.push(upstream);
                cursor = upstream["parent"].as_u64();
            }
            e.resources.push(change("request",Value::Null,json!({
                "ancestors":ancestors,"aligned_prefix":aligned_prefix,
                "step":step,"kind":kind,"primary":primary,"flags":flags,"prior":prior,"local":local,
                "root":self.sources.get(&root),"links":linked,"turn_first":self.plan_first==Some(step),
                "first":self.first==Some(step),"consequential":self.first_effect==Some(step),
                "prior_auto":prior_auto.and_then(|id|self.sources.get(&id)),
                "choices":p.steps,"decisions":p.decisions,"legacy_covered":p.covered,"pre_advance_arrival":p.arrived,
                "tensor_sha256":tensors,"reconstructed":reconstructed
            })));
            if let Some(c) = &checks {
                e.resources.push(change(
                    "clone_apply",
                    Value::Null,
                    json!({"real":c.real,"view":c.view}),
                ));
                if let Some(prod) = production {
                    e.resources
                        .push(change("production", Value::Null, json!(prod)));
                }
            }
            if let Some(id) = unit(a) {
                e.units.push(change(
                    "actor",
                    json!(before.units.get(&id)),
                    json!(after.units.get(&id)),
                ));
                e.units
                    .push(change("birth", json!(birth), json!(live_birth)));
                if melee {
                    // Origins belong to the two pre-action trajectories.
                    // Matching origins carry no implication of a causal edge.
                    e.units.push(change(
                        "birth_source",
                        birth_source(birth.as_ref(), step, &self.sources)?,
                        birth_source(live_birth.as_ref(), step, &self.sources)?,
                    ));
                }
            }
            e.units.extend(partner);
            if let Some(id) = city(a) {
                e.queues.push(change(
                    "city",
                    production_audit::queue(&before, id),
                    production_audit::queue(after, id),
                ));
                if reconstructed {
                    e.queues.push(change(
                        "projected",
                        production_audit::queue(&expected, id),
                        production_audit::queue(&plan.game, id),
                    ));
                }
            }
            if let Some(target) = strike_witness(&before, seat, a) {
                let targets = |g: &Game| strike_witness(g, seat, a).expect("same strike action");
                e.captures.push(change("target", target, targets(after)));
                if reconstructed {
                    e.captures.push(change(
                        "projected_target",
                        targets(&expected),
                        targets(&plan.game),
                    ));
                }
            }
            if reconstructed {
                e.resources.push(change(
                    "prerequisites",
                    resources(&expected, seat),
                    resources(&before, seat),
                ));
                e.resources.push(change(
                    "projected_effect",
                    resources(&expected, seat),
                    resources(&plan.game, seat),
                ));
            }
            e.resources.push(change(
                "actual_effect",
                resources(&before, seat),
                resources(after, seat),
            ));
            self.emit(e);
        }
        Ok(())
    }

    fn capture_skip(&mut self, step: u64) {
        if let Some(s) = self.switch.as_ref().filter(|s| s.step == step) {
            self.comparison.intervention_result.get_or_insert_with(|| {
                json!({"status":"skipped","decision":self.coverage.decisions,
                    "index":null,"action":null,"error":null,"state":state(&s.before)})
            });
        }
    }

    fn count(
        &mut self,
        a: &Action,
        primary: &str,
        flags: &Flags,
        p: &Played,
        production: Option<&Production>,
    ) {
        let counts = &mut self.counts;
        let kind = kind_name(a);
        bump(counts, "requested");
        bump(counts, format!("primary.{primary}"));
        bump(counts, format!("kind.{kind}.{primary}"));
        for flag in flags {
            bump(counts, format!("flag.{flag}"));
        }
        if p.exact {
            bump(
                counts,
                format!(
                    "{}.{}",
                    if p.covered {
                        "applied_kind"
                    } else {
                        "refused_kind"
                    },
                    kind
                ),
            );
            bump(
                counts,
                if p.covered {
                    "exact_applied"
                } else {
                    "refused_requests"
                },
            );
            if flags.contains("exact") {
                bump(counts, "effect");
            }
        } else {
            bump(counts, "skipped_exact");
            if matches!(a, Action::MoveTo { .. }) {
                bump(counts, "expansion_requests");
                *counts.entry("expansion_steps".into()).or_default() += p.steps.len() as u64;
                if p.arrived {
                    bump(counts, "pre_advance_arrivals");
                }
                if p.covered {
                    bump(counts, "expansion_arrivals");
                } else if p.moved {
                    bump(counts, "partial_expansions");
                }
                if flags.contains("refusal") {
                    bump(counts, "expansion_refusals");
                }
            }
        }
        if matches!(a, Action::Attack { .. }) && !p.covered {
            bump(counts, "attack.missed");
            let unowned = flags.contains("missing") || flags.contains("wrong_owner");
            if unowned {
                bump(counts, "attack.unowned");
            }
            if !p.exact {
                bump(counts, "attack.absent");
                if unowned {
                    bump(counts, "attack.absent_unowned");
                }
                if historical_missing_actor(flags) {
                    bump(counts, "attack.historical_missing");
                } else if unowned && flags.contains("overflow") {
                    bump(counts, "attack.overflow_unowned");
                }
                if flags.contains("cutoff_unowned") {
                    bump(counts, "attack.cutoff_unowned");
                }
            }
            for name in [
                "missing",
                "wrong_owner",
                "id_collision",
                "advanced",
                "post_treatment",
                "refusal",
            ] {
                if flags.contains(name) {
                    bump(counts, format!("attack.{name}"));
                }
            }
        }
        if let Some(prod) = production {
            for field in [
                format!("family.{}", prod.family),
                format!("real.{}", prod.real),
                format!("view.{}", prod.view),
                format!("changes.{}", prod.prior_changes),
                format!(
                    "cross.{}.{}.{}.{}",
                    prod.family, prod.real, prod.view, primary
                ),
                format!("primary.{primary}"),
            ] {
                bump(counts, format!("production.{field}"));
            }
            for (gate, yes) in [
                ("real_can", prod.real_can == Some(true)),
                ("view_can", prod.view_can == Some(true)),
                ("real_apply", !flags.contains("authority_unavailable")),
                ("view_apply", !flags.contains("view_unavailable")),
                ("same_front", prod.same_front),
                ("repeat_city", prod.repeat_city),
                ("site_changed", prod.site_changed),
                ("foundation_changed", prod.foundation_changed),
                ("bank_changed", prod.bank_changed),
                ("commitments_changed", prod.commitments_changed),
                ("queue_changed", prod.queue_changed),
                (
                    "same_front_effect",
                    prod.same_front
                        && (prod.foundation_changed
                            || prod.site_changed
                            || prod.bank_changed
                            || prod.commitments_changed
                            || prod.queue_changed),
                ),
                ("c10", flags.contains("c10")),
                ("overflow", flags.contains("overflow")),
                ("cap", flags.contains("cap")),
            ] {
                if yes {
                    bump(counts, format!("production.{gate}"));
                }
            }
        } else if matches!(a, Action::Produce { .. }) {
            bump(counts, "production.advanced");
        }
    }

    fn fallback(&mut self, plan: &mut Projection, kind: &str) -> Result<()> {
        let turn = plan.turn;
        self.step += 1;
        let step = self.step;
        let before =
            (!self.alternate && self.seen.insert(kind.into())).then(|| self.env.game().clone());
        let mut p = Played::default();
        if !self.submit(turn, 0, &mut p)? {
            return Err("refused legacy fallback".into());
        }
        if self.menu(turn).is_empty() {
            plan.stopped = p.last.clone();
        }
        bump(&mut self.counts, kind);
        if let Some(before) = before {
            let after = p.last.as_ref().ok_or("missing fallback boundary")?;
            let mut e = event(
                self.key,
                turn,
                kind,
                &Fingerprint::of(&before, self.key.seat),
                &Fingerprint::of(after, self.key.seat),
            );
            e.source = Source::Fallback;
            e.plan = Some(self.coverage.turns - 1);
            e.index = Some(0);
            e.full_rank = Some(0);
            e.decision = p.decisions[0].1;
            e.prefix_len = p.decisions[0].2 as usize;
            e.action = Some(p.steps[0].1.clone());
            e.refused = Some(false);
            e.resources.push(change("step", Value::Null, json!(step)));
            self.emit(e);
        }
        self.sources.insert(
            step,
            json!({"step":step,"turn":turn,"source":kind,"action":p.steps[0].1}),
        );
        Ok(())
    }

    fn turn(&mut self, fork: &mut dyn Ai) -> Result<()> {
        let seat = self.key.seat;
        let mut proposal = self.env.game().clone();
        let turn = proposal.turn;
        let start = proposal.log.len();
        let ctx = self.env.decision().ok_or("missing plan boundary")?;
        // The new proposal starts from the actual treasury, even if the
        // last proposal ended with different balances.
        self.actual.balances = balances::Balances::default();
        let mut plan = Projection {
            game: proposal.clone(),
            turn,
            known: true,
            lineage: self.actual.clone(),
            state: ctx.turn.clone(),
            cfg: ctx.cfg.clone(),
            stopped: None,
            tail: false,
        };
        self.exit = None;
        self.plan_first = None;
        self.plan_effect = None;
        fork.take_turn(&mut proposal, seat);
        self.coverage.turns += 1;
        let mut end = None;
        for (i, (actor, a)) in proposal.log.since(start).enumerate() {
            if *actor != seat {
                plan.known = false;
                continue;
            }
            if *a == Action::EndTurn {
                end = Some(i as u32);
                break;
            }
            self.request(&mut plan, i as u32, a)?;
        }
        if let Some(first) = self.menu(turn).first() {
            if first != &Action::EndTurn {
                if !matches!(first, Action::KeepCity { .. } | Action::RazeCity { .. }) {
                    return Err("unexpected capture fallback".into());
                }
                self.coverage.capture_fallbacks += 1;
                self.fallback(&mut plan, "capture_fallbacks")?;
            }
        }
        if let Some(offset) = end {
            self.request(&mut plan, offset, &Action::EndTurn)?;
        } else if let Some(first) = self.menu(turn).first() {
            if first != &Action::EndTurn {
                return Err("unexpected synthetic end".into());
            }
            self.fallback(&mut plan, "synthetic_ends")?;
        }
        if !self.menu(turn).is_empty() {
            return Err("legacy end did not advance".into());
        }
        Ok(())
    }

    fn finish(&mut self, started: Instant) -> Result<(super::protocol::Summary, Arm)> {
        let g = self.env.game();
        let seat = self.key.seat;
        let cause = self.accounting.end.ok_or("no M terminal")?;
        if !matches!(cause, EndCause::Finished | EndCause::TurnCap) || !self.status.terminated {
            return Err("abnormal M termination".into());
        }
        let judge = self.accounting.judge.as_mut().ok_or("no M observations")?;
        judge.end(g, cause).ok_or("missing shadow verdict")?;
        let facts = judge.terminal_facts().ok_or("missing capital evidence")?;
        let summary = native::summary(g, seat, facts);
        if summary.verdict
            != u32::try_from(
                self.status.outcomes.as_ref().ok_or("missing Env verdict")?[seat].code,
            )?
        {
            return Err("M judge disagreement".into());
        }
        let military_provenance = native::provenance(facts);
        let end = self.accounting.snapshot(g, seat, g.turn, true);
        let snapshots = HORIZONS.map(|horizon| {
            self.accounting
                .snapshots
                .iter()
                .find(|s| s.horizon == horizon)
                .cloned()
                .unwrap_or_else(|| Snapshot {
                    horizon,
                    at_risk: horizon <= g.turn.min(g.max_turns),
                    ..end.clone()
                })
        });
        let cov = &self.coverage;
        let mut counters = std::mem::take(&mut self.counts);
        if !self.alternate {
            let n = |name: &str| counters.get(name).copied().unwrap_or_default();
            if n("requested") != cov.requested.values().sum::<u64>()
                || n("requested") != n("exact_applied") + n("refused_requests") + n("skipped_exact")
                || n("exact_applied") + n("expansion_arrivals") != cov.covered.values().sum::<u64>()
                || n("exact_applied")
                    + n("refused_requests")
                    + n("expansion_steps")
                    + n("synthetic_ends")
                    + cov.capture_fallbacks
                    != cov.decisions
            {
                return Err("M coverage failed to reconcile".into());
            }
        }
        for (field, n) in [
            ("attribution_diagnostics", 2),
            ("turns", cov.turns),
            ("successful_orders", g.log.len() as u64),
            ("aligned_orders", self.aligned as u64),
            ("teacher_gold_milli", self.accounting.gold[seat]),
            ("teacher_faith_milli", self.accounting.faith[seat]),
            ("opponent_gold_milli", self.accounting.gold[1 - seat]),
            ("opponent_faith_milli", self.accounting.faith[1 - seat]),
        ] {
            counters.insert(field.into(), n);
        }
        Ok((
            summary,
            Arm {
                id: "M".into(),
                victory_type: g.victory_type.clone().ok_or("missing victory type")?,
                end_cause: if cause == EndCause::TurnCap {
                    "turn_cap"
                } else {
                    "finished"
                }
                .into(),
                military_provenance,
                alive: end.alive,
                turns: g.turn.min(g.max_turns),
                growth: end.growth,
                spend: end.spend,
                branching: std::mem::take(&mut self.branching).into_iter().collect(),
                overflows: self.overflows,
                caps: self.caps,
                replans: 0,
                cpu_ns: 0,
                wall_ns: started.elapsed().as_nanos() as u64,
                counters,
                snapshots,
            },
        ))
    }
}

fn route_slot(game: &Game, seat: usize) -> bool {
    game.active_routes(seat) < game.trade_capacity(seat)
}

fn route_active(game: &Game, seat: usize, city: u32) -> bool {
    game.routes
        .iter()
        .any(|r| r.owner == seat && r.dest == city)
}

// Compare exact bills, avoiding roundoff from subtracting different opening
// balances. A paused production commitment can make a unit quotable even
// when the separate strategic payment at purchase time will fail. Only
// successful executions on disposable boards count.
fn economic_offer(g: &mut Game, seat: usize, a: &Action) -> Option<(f64, f64)> {
    use Action::*;
    if city(a).is_some_and(|id| g.cities.get(&id).is_none_or(|c| c.owner != seat)) {
        return None;
    }
    let bill = match a {
        Produce {
            city,
            item: Item::Unit { .. } | Item::Formation { .. },
        } => {
            // Starting a build records the exact price. A resume keeps the
            // previous entry, with no new payment.
            let prior = g.cities[city].strategic_resource_commitments.clone();
            g.apply(seat, a).ok()?;
            let next = &g.cities[city].strategic_resource_commitments;
            let paid = changed_amounts(&prior, next)
                .into_iter()
                .find_map(|key| next.get(key).copied())
                .unwrap_or(0.);
            return Some((0., paid));
        }
        Produce { .. } | SlotPolicy { .. } | TradeRoute { .. } => Some((0., 0.)),
        UpgradeUnit { unit } | Upgrade { unit, .. } => g
            .unit_gold_upgrade_offer(seat, *unit)
            .map(|(_, gold, material)| (gold, material)),
        // purchase_quote returns the submitted plot price. apply reprices it.
        BuyPlot { city, pos, .. } => g
            .plot_purchase_cost(seat, *city, *pos)
            .map(|cost| (cost, 0.)),
        Buy { .. } | BuyBuilding { .. } | BuyDistrict { .. } => {
            g.purchase_quote(seat, a).map(|cost| (cost, 0.))
        }
        _ => return None,
    };
    g.apply(seat, a).ok()?;
    bill
}

// A changed precondition may have no unique observed producer. Keep the
// discrepancy with an unknown step instead of picking the last bystander.
fn unique_source(mut steps: impl Iterator<Item = Option<u64>>) -> Option<Option<u64>> {
    let first = steps.next()?;
    Some(if steps.all(|s| s == first) {
        first
    } else {
        None
    })
}

// Produce can resume a placed district at its locked cost. A district
// purchase requires an unplaced site.
#[derive(Clone, Copy, PartialEq)]
enum Placement {
    Available,
    Foundation(f64),
}

fn placement(g: &Game, seat: usize, a: &Action) -> Option<Placement> {
    match a {
        Action::BuyPlot { city, pos, .. } => {
            g.plot_purchase_cost(seat, *city, *pos)?;
        }
        Action::BuyDistrict {
            city,
            district,
            pos,
            ..
        } => {
            let item = Item::District {
                district: *district,
                pos: *pos,
            };
            if g.map.get(*pos)?.district_foundation.is_some() || !g.can_produce(seat, *city, &item)
            {
                return None;
            }
        }
        Action::Produce { city, item } => {
            if !g.can_produce(seat, *city, item) {
                return None;
            }
            if let Item::District { pos, .. } = item {
                if let Some(foundation) = g.map.get(*pos)?.district_foundation {
                    return Some(Placement::Foundation(foundation.cost));
                }
            }
        }
        _ => return None,
    }
    Some(Placement::Available)
}

// Only called for the same owned city on both boards. Check the requested
// item and coordinates, independently of a discount or funding difference.
fn site_link(
    a: &Action,
    expected: &Game,
    before: &Game,
    seat: usize,
    source: impl Fn(&str) -> Option<u64>,
) -> Option<Option<u64>> {
    let pos = match a {
        Action::Produce {
            item: Item::District { pos, .. } | Item::Wonder { pos, .. } | Item::Repair { pos, .. },
            ..
        }
        | Action::BuyDistrict { pos, .. }
        | Action::BuyPlot { pos, .. } => *pos,
        _ => return None,
    };
    let projected = placement(expected, seat, a);
    let actual = placement(before, seat, a);
    if projected == actual {
        return None;
    }
    let (x, y) = (expected.map.get(pos)?, before.map.get(pos)?);
    if let Action::BuyPlot { city, .. } = a {
        // Annexation also requires a connected border. A change in the
        // explored set alone has no observed plot-ownership producer.
        if expected.players[seat].explored.contains(&pos)
            != before.players[seat].explored.contains(&pos)
        {
            return Some(None);
        }
        let owned = |g: &Game, p| g.map.get(p).is_some_and(|t| t.owner_city == Some(*city));
        let connected = |g: &Game| g.nbrs(pos).into_iter().any(|p| owned(g, p));
        let border = connected(expected) != connected(before);
        let changed = (x.owner_city.is_some() != y.owner_city.is_some())
            .then_some(pos)
            .into_iter()
            .chain(
                expected
                    .nbrs(pos)
                    .into_iter()
                    .filter(|&p| border && owned(expected, p) != owned(before, p)),
            );
        return Some(
            unique_source(changed.map(|p| source(&format!("site.{p:?}.owner")))).flatten(),
        );
    }
    let id = city(a)?;
    let steps = site_changes(x, y)
        .filter(|(key, replace)| {
            [
                (expected, before, y, projected),
                (before, expected, x, actual),
            ]
            .into_iter()
            .any(|(board, other, tile, initial)| {
                let mut probe = board.clone();
                replace(probe.map.tiles.get_mut(&pos).unwrap(), tile);
                if *key == "owner" {
                    // district_sites and wonder_sites walk the city's
                    // owned plots. Change both sides of that membership.
                    let plots = &mut probe.cities.get_mut(&id).unwrap().owned_tiles;
                    plots.retain(|&p| p != pos);
                    if other.cities[&id].owned_tiles.contains(&pos) {
                        plots.push(pos);
                    }
                }
                placement(&probe, seat, a) != initial
            })
        })
        .map(|(key, _)| source(&format!("site.{pos:?}.{key}")));
    Some(unique_source(steps).flatten())
}

fn resource_links(
    a: &Action,
    expected: &Game,
    before: &Game,
    seat: usize,
    source: impl Fn(&str) -> Option<u64>,
    links: &mut BTreeMap<&'static str, Option<u64>>,
) {
    use Action::*;
    let (p, r) = (&expected.players[seat], &before.players[seat]);
    let currency = match a {
        AssignGovernor { .. } | AppointGovernor { .. } | PromoteGovernor { .. } => {
            if (expected.governor_titles_available(seat) > 0)
                != (before.governor_titles_available(seat) > 0)
            {
                links.insert("titles", source("titles"));
            }
            return;
        }
        UnslotPolicy { policy } => {
            if p.policies.contains(policy) != r.policies.contains(policy) {
                links.insert("cards", source(&format!("card.{policy}")));
            }
            return;
        }
        TradeRoute { city, .. } => {
            let slot = route_slot(expected, seat) != route_slot(before, seat);
            let active = route_active(expected, seat, *city) != route_active(before, seat, *city);
            if let Some(step) = unique_source(
                slot.then(|| source("routes"))
                    .into_iter()
                    .chain(active.then(|| source(&format!("route.{city}")))),
            ) {
                links.insert("routes", step);
            }
            None
        }
        Produce { .. } | SlotPolicy { .. } => None,
        Buy { currency, .. } | BuyBuilding { currency, .. } | BuyDistrict { currency, .. } => {
            Some(currency.as_str())
        }
        BuyPlot { .. } | UpgradeUnit { .. } | Upgrade { .. } => Some("gold"),
        _ => return,
    };
    // A blocked upgrade may have no funded target. Even a unit that needs
    // no material can be retired by access to its successor's resource.
    let training = match a {
        Buy { city, .. }
        | Produce {
            city,
            item: Item::Unit { .. } | Item::Formation { .. },
        } => Some(*city),
        _ => None,
    };
    let materials = if training.is_some() || matches!(a, UpgradeUnit { .. } | Upgrade { .. }) {
        changed_amounts(&p.strategic_resources, &r.strategic_resources)
    } else {
        BTreeSet::new()
    };
    let commitments = training.and_then(|id| {
        let (left, right) = (expected.cities.get(&id)?, before.cities.get(&id)?);
        if left.owner != seat || right.owner != seat || city_identity(left) != city_identity(right)
        {
            return None;
        }
        let keys = changed_amounts(
            &left.strategic_resource_commitments,
            &right.strategic_resource_commitments,
        );
        (!keys.is_empty()).then_some((id, keys))
    });
    let government =
        p.government != r.government || expected.in_anarchy(seat) != before.in_anarchy(seat);
    let cards = p.policies != r.policies;
    let gold = currency == Some("gold") && p.gold != r.gold;
    let faith = currency == Some("faith") && p.faith != r.faith;
    if !(government || cards || gold || faith) && materials.is_empty() && commitments.is_none() {
        return;
    }
    let projected = economic_offer(&mut expected.clone(), seat, a);
    let actual = economic_offer(&mut before.clone(), seat, a);
    if projected == actual {
        return;
    }
    // Change one input at a time in either direction. The actual treasury
    // may cover a projected discount but fall short at the actual price.
    let differs = |replace: &dyn Fn(&mut Game, &Game)| {
        [(expected, before, projected), (before, expected, actual)]
            .into_iter()
            .any(|(board, other, bill)| {
                let mut probe = board.clone();
                replace(&mut probe, other);
                economic_offer(&mut probe, seat, a) != bill
            })
    };
    if government
        && differs(&|g, other| {
            let (player, other) = (&mut g.players[seat], &other.players[seat]);
            player.government.clone_from(&other.government);
            player.anarchy_turns = other.anarchy_turns;
        })
    {
        links.insert("government", source("government"));
    }
    if cards
        && differs(&|g, other| {
            g.players[seat]
                .policies
                .clone_from(&other.players[seat].policies)
        })
    {
        let changes = p
            .policies
            .symmetric_difference(&r.policies)
            .map(|card| source(&format!("card.{card}")));
        links.insert("cards", unique_source(changes).flatten());
    }
    if gold && differs(&|g, other| g.players[seat].gold = other.players[seat].gold) {
        links.insert("gold", source("gold"));
    }
    if faith && differs(&|g, other| g.players[seat].faith = other.players[seat].faith) {
        links.insert("faith", source("faith"));
    }
    let stock = materials
        .into_iter()
        .filter(|&&name| {
            differs(&|g, other| {
                let amount = other.strategic_stockpile(seat, name);
                g.players[seat].strategic_resources.insert(name, amount);
            })
        })
        .map(|name| source(&format!("strategic.{name}")));
    let saved = commitments
        .into_iter()
        .flat_map(|(id, keys)| keys.into_iter().map(move |key| (id, key)))
        .filter(|&(id, key)| {
            differs(&|g, other| {
                let saved = &mut g
                    .cities
                    .get_mut(&id)
                    .unwrap()
                    .strategic_resource_commitments;
                if let Some(&amount) = other.cities[&id].strategic_resource_commitments.get(key) {
                    saved.insert(key.clone(), amount);
                } else {
                    saved.remove(key);
                }
            })
        })
        .map(|(id, key)| source(&format!("commitment.{id}.{key}")));
    if let Some(step) = unique_source(stock.chain(saved)) {
        links.insert("strategic", step);
    }
}

fn secondary_unit(action: &Action) -> Option<u32> {
    use Action::*;
    match *action {
        LinkUnits { with, .. } | CombineUnits { with, .. } => Some(with),
        Swap { other, .. } => Some(other),
        CondemnHeretic { target_unit, .. } => Some(target_unit),
        _ => None,
    }
}

fn birth_source(birth: Option<&Birth>, step: u64, sources: &BTreeMap<u64, Value>) -> Result<Value> {
    match birth {
        Some(b) if b.step < step => sources
            .get(&b.step)
            .cloned()
            .ok_or_else(|| "missing unit birth source".into()),
        Some(_) => Err("forward unit birth source".into()),
        None => Ok(Value::Null),
    }
}

/// Compare pre-action operands. A lost projection has no planned input.
/// After automatic advance the frozen board still supplies the owner,
/// but the current live lineage may already contain later births or losses.
pub fn partner_evidence(
    action: &Action,
    planned: Option<(&Game, &Lineage)>,
    observed: (&Game, Option<&Lineage>),
    step: u64,
    sources: &BTreeMap<u64, Value>,
) -> Result<Option<Change>> {
    let Some(id) = secondary_unit(action) else {
        return Ok(None);
    };
    let input = |game: &Game, lineage: Option<&Lineage>| -> Result<Value> {
        let owner = game.units.get(&id).map(|u| u.owner);
        let birth = lineage.and_then(|l| l.units.get(&id));
        let source = birth_source(birth, step, sources)?;
        Ok(json!({"id":id, "owner":owner, "birth":birth, "source":source}))
    };
    let expected = match planned {
        Some((g, l)) => input(g, Some(l))?,
        None => Value::Null,
    };
    Ok(Some(change(
        "partner_inputs",
        expected,
        input(observed.0, observed.1)?,
    )))
}

fn uses_movement_field(action: &Action, primary: bool, field: &str) -> bool {
    match action {
        Action::LinkUnits { .. } => matches!(field, "position" | "link"),
        Action::CombineUnits { .. } => matches!(field, "position" | "link" | "mobile"),
        Action::Swap { .. } => matches!(field, "position" | "link" | "moves"),
        Action::CondemnHeretic { .. } if !primary => field == "position",
        Action::Fortify { .. } => field == "position",
        // The numeric budget already accounts for crossing zero.
        _ => field != "mobile",
    }
}

fn strike_links(
    action: &Action,
    expected: &Game,
    before: &Game,
    seat: usize,
    pos: Pos,
    source: impl Fn(&str) -> Option<u64>,
    links: &mut BTreeMap<&'static str, Option<u64>>,
) {
    let left = strike_targets(expected, seat, action, pos);
    let right = strike_targets(before, seat, action, pos);
    let mut physical: Vec<_> = left
        .targetable_units
        .iter()
        .chain(&right.targetable_units)
        .filter(|id| expected.units.get(id) != before.units.get(id))
        .map(|id| source(&format!("unit.{id}")))
        .collect();
    if left.defender() == right.defender()
        && left.targetable_units == right.targetable_units
        && physical.is_empty()
    {
        // Differences under a shield, or between two empty plots, cannot
        // explain a changed strike target.
        return;
    }
    if left.visible != right.visible {
        links.insert("target", None);
        return;
    }

    // Only compare a relationship consulted on both boards. An arriving
    // bystander can veto a shot without a change of diplomatic status.
    let war = unique_source(
        left.war
            .iter()
            .filter(|(owner, at_war)| right.war.get(*owner).is_some_and(|v| v != *at_war))
            .map(|(owner, _)| source(&format!("war.{owner}"))),
    );
    if left.blocked_by_defense != right.blocked_by_defense {
        // A theological attacker can enter its own center. A city or
        // district bombardment is blocked regardless of who owns it.
        let step = if matches!(action, Action::TheologicalAttack { .. }) {
            let blocked = if left.blocked_by_defense {
                &left
            } else {
                &right
            };
            blocked
                .defense
                .as_ref()
                .and_then(|d| source(&format!("city.{}", d.city)))
        } else {
            source(&format!("shield.{pos:?}"))
        };
        physical.push(step);
    } else if (left.targetable_defense || right.targetable_defense) && left.defense != right.defense
    {
        physical.push(source(&format!("defense.{pos:?}")));
    }
    // A treaty alone changes the veto without moving a single occupant.
    // Do not blame a previous arrival or an unrelated edit to the civilian.
    let moved_blocker = left
        .blocking_units
        .iter()
        .chain(&right.blocking_units)
        .any(|id| {
            let occupant = |game: &Game| game.units.get(id).map(|u| (u.pos, u.owner));
            occupant(expected) != occupant(before)
        });
    if moved_blocker {
        physical.push(source(&format!("blocker.{pos:?}")));
    }
    // Keep both discrepancies but never let the parent selector choose
    // between competing explanations for the same transition.
    let target = !physical.is_empty() || war.is_none();
    let step = unique_source(physical.into_iter().chain(war)).flatten();
    if war.is_some() {
        links.insert("war", step);
    }
    if target {
        links.insert("target", step);
    }
}

// An edge is an observed discrepancy in a relevant precondition. A known
// producer is evidence of dependence, never proof of a terminal effect.
pub fn links(
    a: &Action,
    expected: &Game,
    before: &Game,
    planned: &Lineage,
    real: &Lineage,
    seat: usize,
) -> BTreeMap<&'static str, Option<u64>> {
    let mut links = BTreeMap::new();
    let source = |name: &str| planned.producer(real, name);
    let changes_execution = |game: &Game, edit: &dyn Fn(&mut Game)| {
        let mut probe = game.clone();
        edit(&mut probe);
        probe.apply(seat, a).is_ok() != game.clone().apply(seat, a).is_ok()
    };
    // Both operands can depend on the same kind of change. Only name a
    // producer when every discrepancy in that class agrees on its step.
    let mut unit_link = |name, step| {
        let prior = links.entry(name).or_insert(step);
        if *prior != step {
            *prior = None;
        }
    };
    let primary = unit(a);
    for id in primary.into_iter().chain(secondary_unit(a)) {
        let (p, r) = (expected.units.get(&id), before.units.get(&id));
        let birth = planned.units.get(&id);
        // A shared birth establishes identity. Only a different or
        // unrealized birth can be a divergent dependency.
        let same_birth = birth == real.units.get(&id);
        if p.is_some() && (r.is_none() || !same_birth) {
            let death = real.source(&lifetime_key("lost", id, birth));
            if death.is_some() || same_birth {
                unit_link("loss", death);
            } else {
                unit_link("birth", birth.map(|b| b.step));
            }
        } else if let (Some(p), Some(r)) = (p, r) {
            if p.owner != r.owner {
                unit_link("ownership", source(&format!("owner.{id}")));
            }
            if (p.kind, p.formation) != (r.kind, r.formation) {
                unit_link("replacement", source(&format!("replacement.{id}")));
            }
            for field in movement_changes(p, r) {
                if uses_movement_field(a, primary == Some(id), field) {
                    unit_link("movement", source(&lifetime_key(field, id, birth)));
                }
            }
            // CIVVIS checks both swap steps, but only a noncombat stop
            // prevents linking. Isolate this operand on the projected board.
            if p.zoc_stopped != r.zoc_stopped
                && matches!(a, Action::LinkUnits { .. } | Action::Swap { .. })
                && changes_execution(expected, &|g| {
                    g.units.get_mut(&id).unwrap().zoc_stopped = r.zoc_stopped;
                })
            {
                unit_link("movement", source(&lifetime_key("zoc", id, birth)));
            }
            if let Action::CondemnHeretic { unit, target_unit } = *a {
                // Congress can authorize condemnation at peace. Changing
                // war alone must both block and restore the same order.
                if id == target_unit
                    && planned.units.get(&unit) == real.units.get(&unit)
                    && p.owner == r.owner
                    && expected.is_at_war(seat, p.owner) != before.is_at_war(seat, p.owner)
                    && changes_execution(expected, &|g| g.at_war.clone_from(&before.at_war))
                    && changes_execution(before, &|g| g.at_war.clone_from(&expected.at_war))
                {
                    unit_link("war", source(&format!("war.{}", p.owner)));
                }
            }
        }
    }
    for id in city(a).into_iter().chain(city_target(a)) {
        let (p, r) = (expected.cities.get(&id), before.cities.get(&id));
        if p.map(|c| (city_identity(c), c.owner)) != r.map(|c| (city_identity(c), c.owner))
            || r.is_some_and(|c| city_reused(c, planned, real))
        {
            let name = if city(a) == Some(id) {
                "city"
            } else {
                "target"
            };
            links.insert(name, source(&format!("city.{id}")));
            continue;
        }
        let (Some(left), Some(right)) = (p, r) else {
            continue;
        };
        if left.owner != seat {
            continue;
        }
        // Produce filters the exact requested head. A contribution also
        // needs a front this specific engineer or builder could advance.
        let relevant = |item: &&Item| match a {
            Action::Produce {
                item: requested, ..
            } => *item == requested,
            Action::ContributeDistrict { .. } | Action::ContributeProject { .. }
                if left.queue.first() != right.queue.first() =>
            {
                [expected, before].into_iter().any(|board| {
                    let mut probe = board.clone();
                    probe.cities.get_mut(&id).unwrap().queue = vec![(*item).clone()];
                    probe.apply(seat, a).is_ok()
                })
            }
            _ => false,
        };
        let old = left.queue.first().filter(relevant);
        let new = right.queue.first().filter(relevant);
        if old != new {
            let steps = old
                .into_iter()
                .chain(new)
                .map(|item| source(&format!("front.{id}.{item:?}")));
            links.insert("queue", unique_source(steps).flatten());
        }
        if let Action::Buy { unit, .. } = a {
            // Nihang faith purchases have a special city-state path.
            if unit.as_str() != "nihang" && land_combat(expected, unit) {
                if reserved(expected, left) != reserved(before, right) {
                    links.insert("queue", source(&format!("reservation.{id}")));
                }
                if occupied(expected, seat, left.pos) != occupied(before, seat, right.pos) {
                    links.insert("center", source(&format!("center.{id}")));
                }
            }
        }
        if let Some(step) = site_link(a, expected, before, seat, source) {
            links.insert("site", step);
        }
    }
    resource_links(a, expected, before, seat, source, &mut links);
    if let Some(pos) = strike(a) {
        strike_links(a, expected, before, seat, pos, source, &mut links);
    }
    links
}

struct Projection {
    game: Game,
    turn: u32,
    known: bool,
    lineage: Lineage,
    state: TurnState,
    cfg: EnvConfig,
    stopped: Option<Box<Game>>,
    tail: bool,
}

fn replay(
    baseline: &native::Episode,
    alternate: bool,
    switch: Option<Switch>,
) -> Result<Driver<'_>> {
    let key = &baseline.key;
    let cfg = key.config(&design(key.study, key.max_turns))?;
    let mut profile = domination_profile(Default::default(), Default::default());
    if let Some(s) = &switch {
        profile.menu = Arc::new(Alternative(s.clone()));
    }
    let mut teacher: Box<dyn Ai + Send> = Box::new(AdvancedAi::new());
    teacher.set_fog_honest(key.fog_honest);
    if teacher.uses_player_observation() != key.fog_honest {
        return Err("teacher fog mismatch".into());
    }
    let mut env = Env::try_new(cfg, profile)?;
    env.set_trace(true);
    native::start(key, if alternate { "M-toggle" } else { "M" });
    let status = env.try_reset(key.seed)?;
    let mut driver = Driver {
        key,
        baseline,
        aligned: 0,
        batch: 0,
        env,
        status,
        coverage: Coverage::default(),
        accounting: Accounting::default(),
        counts: Counts::new(),
        branching: BTreeMap::new(),
        actual: Lineage::default(),
        sources: BTreeMap::new(),
        step: 0,
        cache: None,
        alternate,
        switch,
        comparison: Comparison::default(),
        witnesses: vec![],
        seen: BTreeSet::new(),
        invalidated_producers: BTreeSet::new(),
        cap_turn: None,
        exit: None,
        first: None,
        first_effect: None,
        plan_first: None,
        plan_effect: None,
        recent_automatic: None,
        overflows: 0,
        caps: 0,
    };
    driver.drain(None)?;
    while driver.status.seat == Some(key.seat) {
        let mut fork = teacher.fork().ok_or("missing AdvancedAi fork")?;
        driver.turn(fork.as_mut())?;
        teacher = fork;
    }
    Ok(driver)
}

/// Caller must reserve three physical starts. The third is a deterministic
/// identity replay when no valid one-order intervention was available.
pub fn evaluate(key: &CaseKey, sink: &mut dyn TraceSink) -> Result<Outcome> {
    key.validate()?;
    if key.opp != SeatKind::Basic
        || !(key.study == Study::C
            || key.study == Study::Engineering && matches!(key.seed, 100123 | 100139))
    {
        return Err("unallocated attribution case".into());
    }
    let baseline = native::native(key)?;
    let started = Instant::now();
    let mut m = replay(&baseline, false, None)?;
    let (ttm, detail) = m.finish(started)?;
    let end = Fingerprint::of(m.env.game(), key.seat);
    let started = Instant::now();
    let mut alt = replay(&baseline, true, m.switch.clone())?;
    let (other, other_detail) = alt.finish(started)?;
    let alt_end = Fingerprint::of(alt.env.game(), key.seat);
    if let Some(s) = &m.switch {
        if !m.comparison.activated
            || !alt.comparison.activated
            || m.comparison.prefix != alt.comparison.prefix
            || m.comparison.intervention_result.is_none()
            || alt
                .comparison
                .intervention_result
                .as_ref()
                .is_none_or(|v| v["action"] != json!(s.action))
        {
            return Err("missing intervention".into());
        }
        let mut e = event(key, s.turn, "counterfactual", &end, &alt_end);
        e.action = Some(s.action.clone());
        e.decision = m
            .comparison
            .prefix
            .as_ref()
            .and_then(|v| v["decision"].as_u64())
            .ok_or("missing switch decision")?;
        e.parent = Some(s.step);
        e.order_offset = s.orders;
        e.resources.push(change(
            "aligned_prefix",
            json!(m.comparison.prefix),
            json!(alt.comparison.prefix),
        ));
        e.resources.push(change(
            "switch",
            state(&s.before),
            json!({"gate":s.gate,"pending":s.pending}),
        ));
        e.resources.push(change(
            "intervention_result",
            json!(m.comparison.intervention_result),
            json!(alt.comparison.intervention_result),
        ));
        e.resources.push(change(
            "next_order",
            json!(m.comparison.next_order),
            json!(alt.comparison.next_order),
        ));
        e.resources.push(change(
            "next_turn",
            json!(m.comparison.next_turn),
            json!(alt.comparison.next_turn),
        ));
        e.resources
            .push(change("summary", json!(ttm), json!(other)));
        e.captures.push(change(
            "military_provenance",
            json!(detail.military_provenance),
            json!(other_detail.military_provenance),
        ));
        m.emit(e);
    } else {
        if end != alt_end
            || !super::controls::same_summary(&ttm, &other)
            || digest(&m.coverage)? != digest(&alt.coverage)?
        {
            return Err("unperturbed M did not reproduce".into());
        }
        m.emit(event(
            key,
            ttm.turn,
            "unknown_counterfactual",
            &end,
            &alt_end,
        ));
    }
    let mut e = event(key, ttm.turn, "terminal", &baseline.terminal, &end);
    e.decision = m.coverage.decisions;
    e.end_cause = Some(detail.end_cause.clone());
    e.resources
        .push(change("summary", json!(baseline.summary), json!(ttm)));
    e.resources.push(change(
        "aligned",
        json!(baseline.log.get(m.aligned)),
        json!(m.aligned),
    ));
    e.resources
        .push(change("first", json!(m.first), json!(m.first_effect)));
    e.captures.push(change(
        "military_provenance",
        json!(baseline.detail.military_provenance),
        json!(detail.military_provenance),
    ));
    m.emit(e);
    for e in &m.witnesses {
        sink.event(e)?;
    }
    let outcome = Outcome {
        native: baseline.summary.clone(),
        native_detail: baseline.detail.clone(),
        ttm,
        ttm_detail: detail,
        coverage: m.coverage,
    };
    outcome.validate(key, &design(key.study, key.max_turns))?;
    Ok(outcome)
}
