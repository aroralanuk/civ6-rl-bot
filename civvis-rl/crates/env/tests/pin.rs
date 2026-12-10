//! Task 1 guards: the CIVVIS pin, the lockfile seeded from CIVVIS's, the seed
//! manifest, and the `Send` bounds the batched env relies on.

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};
use std::process::Command;

const PIN: &str = "0e087d42e7e21ccba2bf941a528bf305fc9da50f";

#[test]
fn civvis_is_pinned() {
    assert_eq!(git_head(&repo("third_party/CIVVIS")), PIN);
    // `fetch_civvis.sh` checks out whatever this file names.
    assert_eq!(
        read(&repo("manifests/civvis_pin.txt")).trim(),
        PIN,
        "manifests/civvis_pin.txt disagrees with the pin"
    );
}

#[test]
fn shared_lock_versions_match_civvis() {
    let theirs = lock_versions(&repo("third_party/CIVVIS/Cargo.lock"));
    let ours = lock_versions(&repo("civvis-rl/Cargo.lock"));
    // CIVVIS has no dev-dependencies, so its whole graph must be in our lock;
    // otherwise the comparison below could pass by having nothing to compare.
    for name in theirs.keys() {
        assert!(
            ours.contains_key(name),
            "{name} from CIVVIS's lock is missing from ours"
        );
    }
    for (name, ours) in ours {
        if let Some(v) = theirs.get(&name) {
            assert_eq!(&ours, v, "{name} drifted from CIVVIS's lock");
        }
    }
}

#[test]
fn splits_are_valid_and_disjoint() {
    let s = splits();
    assert_eq!(
        (s.train, s.dev, s.blind),
        ((100000, 999999), (10000, 10049), (20100, 20199))
    );
    assert!(s.blind_locked && disjoint(&[s.train, s.dev, s.blind]));
}

#[test]
fn game_and_controllers_are_send() {
    fn send<T: Send>() {}
    send::<civvis::game::Game>();
    send::<Box<dyn civvis::ai::Ai + Send>>();
}

/// A path relative to the repository root.
fn repo(rel: &str) -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .join(rel)
}

fn read(path: &Path) -> String {
    std::fs::read_to_string(path).unwrap_or_else(|e| panic!("read {}: {e}", path.display()))
}

fn git_head(dir: &Path) -> String {
    let git = |args: &[&str]| {
        let out = Command::new("git")
            .arg("-C")
            .arg(dir)
            .args(args)
            .output()
            .expect("spawn git");
        assert!(
            out.status.success(),
            "git {args:?} in {}: {}",
            dir.display(),
            String::from_utf8_lossy(&out.stderr)
        );
        String::from_utf8(out.stdout)
            .expect("git prints UTF-8")
            .trim()
            .to_owned()
    };
    // An uninitialised submodule directory has no repository of its own, and
    // `git -C` would quietly answer with the superproject's HEAD instead.
    let top = PathBuf::from(git(&["rev-parse", "--show-toplevel"]));
    let canon = |p: &Path| {
        p.canonicalize()
            .unwrap_or_else(|e| panic!("canonicalize {}: {e}", p.display()))
    };
    assert_eq!(
        canon(&top),
        canon(dir),
        "{} is not a git checkout of its own",
        dir.display()
    );
    git(&["rev-parse", "HEAD"])
}

/// Package name → every version of it in a `Cargo.lock`. A plain line scan for
/// `name = ` / `version = ` pairs, so no TOML dependency is needed. A set, not
/// one version, so a package locked at two versions cannot hide one of them.
fn lock_versions(path: &Path) -> BTreeMap<String, BTreeSet<String>> {
    let unquote = |v: &str| v.trim().trim_matches('"').to_owned();
    let mut out: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    let mut name = None;
    for line in read(path).lines() {
        if line == "[[package]]" {
            name = None;
        } else if let Some(v) = line.strip_prefix("name = ") {
            name = Some(unquote(v));
        } else if let Some(v) = line.strip_prefix("version = ") {
            // The lockfile's own `version = 4` header precedes any `name`.
            if let Some(n) = name.take() {
                out.entry(n).or_default().insert(unquote(v));
            }
        }
    }
    assert!(
        !out.is_empty(),
        "no packages parsed from {}",
        path.display()
    );
    out
}

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Splits {
    train: (u64, u64),
    dev: (u64, u64),
    blind: (u64, u64),
    blind_locked: bool,
}

fn splits() -> Splits {
    let path = repo("manifests/splits.json");
    serde_json::from_str(&read(&path)).unwrap_or_else(|e| panic!("parse {}: {e}", path.display()))
}

/// Inclusive ranges: each is non-empty and no two overlap.
fn disjoint(ranges: &[(u64, u64)]) -> bool {
    ranges.iter().all(|&(lo, hi)| lo <= hi)
        && ranges
            .iter()
            .enumerate()
            .all(|(i, a)| ranges[i + 1..].iter().all(|b| a.1 < b.0 || b.1 < a.0))
}
