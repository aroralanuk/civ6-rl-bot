//! Admission for public lab workers. A self-consistent collection of files is
//! insufficient: the release embeds the two reviewed public role allocations.
use super::protocol::{digest, hex, sha256, Roles, Split};
use super::Result;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::{BufRead, BufReader};
use std::path::Path;

const POLICY: &[u8] = include_bytes!("../../../../scripts/av2/allocations.json");

#[derive(Deserialize)]
struct Policy {
    approved: Approved,
}

#[derive(Deserialize)]
struct Approved {
    task15: String,
    replay_sha256: String,
    public_denied_sha256: String,
    development_roles_sha256: String,
    controls_roles_sha256: String,
}

#[derive(Deserialize)]
struct Audit {
    source: String,
    denied: Vec<u64>,
    changed_schedules: Option<Vec<String>>,
    task15: Option<String>,
    replay_sha256: Option<String>,
    draw_commitment: Option<String>,
    #[serde(flatten)]
    metadata: BTreeMap<String, serde_json::Value>,
}

impl Split {
    /// Recheck in the parent and every worker. Python derives the allocation
    /// from generator evidence. Both readers require identical reviewed lists.
    pub fn load_campaign(root: &Path) -> Result<Self> {
        let bytes = fs::read(root.join("split.json"))?;
        let split = Self::parse(&bytes)?;
        let evidence = fs::read(root.join("exclusions.json"))?;
        if split.canonical_bytes()? != bytes
            || split.policy_sha256 != sha256(POLICY)
            || split.exclusions_sha256 != sha256(&evidence)
        {
            return Err("noncanonical allocation or unverified policy or exclusions".into());
        }
        let policy = serde_json::from_slice::<Policy>(POLICY)?.approved;
        let audit: Audit = serde_json::from_slice(&evidence)?;
        if !matches!(audit.source.as_str(), "BASE" | "unknown")
            || audit.metadata.contains_key("replay")
            || !audit.denied.windows(2).all(|p| p[0] < p[1])
            || audit
                .denied
                .iter()
                .any(|s| *s > 999999 || (800000..900000).contains(s))
        {
            return Err("invalid public exclusions".into());
        }
        let verified = audit.source == "BASE"
            && audit.changed_schedules.as_ref().is_some_and(Vec::is_empty)
            && audit.task15 == Some(policy.task15)
            && audit.replay_sha256 == Some(policy.replay_sha256)
            && digest(&audit.denied)? == policy.public_denied_sha256;
        let expected = if verified {
            policy.development_roles_sha256
        } else {
            policy.controls_roles_sha256
        };
        let mut roles = serde_json::to_value(&split.roles)?;
        roles.sort_all_objects();
        if digest(&roles)? != expected {
            return Err("roles differ from approved allocation".into());
        }
        if split.confirmation.state == "SEALED"
            && (!verified || !audit.draw_commitment.is_some_and(|s| hex(&s, 64)))
        {
            return Err("unregistered confirmation commitment".into());
        }
        check_ledger(root, &sha256(&bytes), &split.roles)?;
        Ok(split)
    }
}

// Keep field order identical to the writer's sorted UTF-8 ledger encoding.
#[derive(Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Usage {
    #[serde(deserialize_with = "Deserialize::deserialize")]
    episode: Option<u64>,
    kind: String,
    role: String,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    row: Option<u64>,
    seed: u64,
}

impl Usage {
    fn valid(&self, r: &Roles) -> bool {
        let ids = match self.role.as_str() {
            "dev" => &r.dev,
            "calibration" => &r.calibration,
            "engineering" => &r.engineering,
            "screen1" => &r.screen1,
            "screen2" => &r.screen2,
            "extension" => &r.extension,
            "pilot" => &r.pilot,
            "stress" => &r.stress,
            "fit" => &r.fit,
            "tune" => &r.tune,
            "final" => &r.r#final,
            _ => return false,
        };
        ids.binary_search(&self.seed).is_ok()
            && match (self.kind.as_str(), self.row, self.episode) {
                ("game", None, None) => true,
                ("constructor", Some(0), Some(0)) => self.role == "engineering",
                ("explicit" | "implicit" | "next_step" | "refresh", Some(_), Some(_)) => true,
                _ => false,
            }
    }
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Entry {
    event: String,
    id: String,
    previous: String,
    uses: Vec<Usage>,
}

// Permit outstanding reservations during dispatch. Only the coordinator can
// reconcile a finished campaign. Quarantine broken, spent and violated logs.
fn check_ledger(
    root: &Path,
    commitment: &str,
    roles: &Roles,
) -> Result<BTreeMap<String, Option<Vec<Usage>>>> {
    let file = File::open(root.join("ledger.jsonl"))?;
    file.lock_shared()?;
    let mut input = BufReader::new(file);
    let header = format!("{{\"event\":\"allocation\",\"split_sha256\":\"{commitment}\"}}\n");
    let mut line = Vec::new();
    input.read_until(b'\n', &mut line)?;
    if line != header.as_bytes() {
        return Err("allocation differs from ledger commitment".into());
    }
    let mut planned = BTreeMap::new();
    loop {
        let previous = sha256(&line);
        line.clear();
        if input.read_until(b'\n', &mut line)? == 0 {
            return Ok(planned);
        }
        let entry: Entry = serde_json::from_slice(&line)?;
        if line.strip_suffix(b"\n") != Some(serde_json::to_vec(&entry)?.as_slice())
            || entry.previous != previous
            || entry.id.trim().is_empty()
            || entry.uses.is_empty()
        {
            return Err("invalid use ledger entry".into());
        }
        match entry.event.as_str() {
            "plan"
                if !planned.contains_key(&entry.id)
                    && entry.uses.iter().all(|u| u.valid(roles)) =>
            {
                planned.insert(entry.id, Some(entry.uses));
            }
            "actual"
                if planned.get_mut(&entry.id).and_then(Option::take).as_ref()
                    == Some(&entry.uses) => {}
            _ => return Err("duplicate, spent or invalid use ledger".into()),
        }
    }
}

// A preview never needs reservations. At dispatch, both the coordinator and
// every child must see the complete open panel for precisely this RunSpec.
pub(super) fn check_causes_reservations(root: &Path, split: &Split, run: &str) -> Result<()> {
    let mut plans = check_ledger(root, &split.commitment()?, &split.roles)?;
    if !matches!(plans.remove("task27/engineering"), Some(None))
        || plans.len() != split.roles.dev.len()
    {
        return Err("expected closed engineering and fresh Task 27 map reservations".into());
    }
    for seed in &split.roles.dev {
        let id = format!("task27/dev/{run}/{seed}");
        let uses = plans
            .remove(&id)
            .flatten()
            .ok_or("missing parallel map reservation")?;
        if uses.len() != 12
            || uses
                .iter()
                .any(|u| u.role != "dev" || u.kind != "game" || u.seed != *seed)
        {
            return Err("wrong Task 27 map reservation".into());
        }
    }
    Ok(())
}

#[test]
fn parallel_causes_requires_all_open_maps_for_this_run() -> Result<()> {
    use serde_json::json;

    let root = std::env::temp_dir().join(format!("av2-reservations-{}", std::process::id()));
    fs::create_dir(&root)?;
    let mut build = super::protocol::BuildStamp::current()?;
    build.clean = true;
    let (mut split, _) = super::runner::fixture(build)?;
    split.roles.dev = (10000..10050).collect();
    split.roles.engineering = vec![100123];
    let ledger = root.join("ledger.jsonl");
    let mut previous = format!(
        "{}\n",
        json!({"event":"allocation", "split_sha256":split.commitment()?})
    );
    fs::write(&ledger, &previous)?;
    let mut append = |event: &str, id: &str, role: &str, seed: u64, count: usize| -> Result<()> {
        use std::io::Write;
        let usage = json!({"episode":null, "kind":"game", "role":role, "row":null, "seed":seed});
        let row = json!({"event":event, "id":id, "previous":sha256(previous.as_bytes()), "uses":vec![usage;count]});
        previous = format!("{row}\n");
        File::options()
            .append(true)
            .open(&ledger)?
            .write_all(previous.as_bytes())?;
        Ok(())
    };
    for event in ["plan", "actual"] {
        append(event, "task27/engineering", "engineering", 100123, 4)?;
    }
    for seed in &split.roles.dev {
        if *seed == 10049 {
            assert!(check_causes_reservations(&root, &split, "run").is_err());
        }
        append("plan", &format!("task27/dev/run/{seed}"), "dev", *seed, 12)?;
    }
    check_causes_reservations(&root, &split, "run")?;
    assert!(check_causes_reservations(&root, &split, "other").is_err());
    append("actual", "task27/dev/run/10000", "dev", 10000, 12)?;
    assert!(check_causes_reservations(&root, &split, "run").is_err());
    fs::remove_dir_all(root)?;
    Ok(())
}
