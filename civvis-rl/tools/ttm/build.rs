//! Stamp the binary, so moving a checkout after a run cannot relabel a shard.
use std::process::Command;

fn git(args: &[&str]) -> Option<String> {
    let output = Command::new("git")
        .current_dir("../../..")
        .args(args)
        .output()
        .ok()?;
    output
        .status
        .success()
        .then(|| String::from_utf8_lossy(&output.stdout).trim().to_owned())
}

fn main() {
    // A commit can change without modifying any crate files. A deliberately
    // absent path makes Cargo refresh the stamp even in linked worktrees.
    println!("cargo:rerun-if-changed=.always-check-revision");
    let mut revision = git(&["rev-parse", "--verify", "HEAD"]).unwrap_or_else(|| "unknown".into());
    let status = git(&[
        "status",
        "--porcelain",
        "--ignore-submodules=none",
        "--",
        "civvis-rl/Cargo.toml",
        "civvis-rl/Cargo.lock",
        "civvis-rl/crates",
        "civvis-rl/tools/ttm",
        "manifests",
        "third_party/CIVVIS",
    ]);
    // Local experiments may run from edited sources. The statistics tool
    // requires an unqualified full commit id for a publishable sweep.
    if status.as_deref() != Some("") {
        revision.push_str("-dirty");
    }
    println!("cargo:rustc-env=TTM_REPO_COMMIT={revision}");
}
