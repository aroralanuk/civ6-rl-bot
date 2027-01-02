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
    if std::env::var_os("CARGO_FEATURE_V2_LAB").is_some() {
        stamp_lab(&revision);
    }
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

// Keep the legacy stamp independent of the lab's stricter whole-tree policy.
// Record the actual compiler and Git objects, even for a later frozen binary.
fn stamp_lab(revision: &str) {
    let pin = git(&["-C", "third_party/CIVVIS", "rev-parse", "HEAD"]);
    let link = git(&["rev-parse", "HEAD:third_party/CIVVIS"]);
    let clean = git(&["status", "--porcelain", "--ignore-submodules=none", "-uall"]);
    let sub = git(&["-C", "third_party/CIVVIS", "status", "--porcelain", "-uall"]);
    println!("cargo:rustc-env=AV2_REVISION={revision}");
    println!("cargo:rustc-env=AV2_CLEAN={}", clean.as_deref() == Some(""));
    println!(
        "cargo:rustc-env=AV2_SUB_CLEAN={}",
        sub.as_deref() == Some("") && pin == link
    );
    println!("cargo:rustc-env=AV2_PIN={}", pin.unwrap_or_default());
    let rustc = Command::new(std::env::var_os("RUSTC").unwrap())
        .arg("-V")
        .output()
        .expect("rustc version");
    assert!(rustc.status.success());
    println!(
        "cargo:rustc-env=AV2_RUSTC={}",
        String::from_utf8_lossy(&rustc.stdout).trim()
    );
    for key in ["TARGET", "PROFILE", "CARGO_ENCODED_RUSTFLAGS"] {
        println!(
            "cargo:rustc-env=AV2_{key}={}",
            std::env::var(key).unwrap_or_default()
        );
    }
    // Includes paths, modes and blob IDs. The whole-tree check rejects local
    // edits and untracked scripts/configs even if the Git listing is unchanged.
    let files = git(&[
        "ls-tree",
        "-r",
        "HEAD",
        "--",
        "civvis-rl/scripts",
        "civvis-rl/python",
        "civvis-rl/Cargo.toml",
        "civvis-rl/pyproject.toml",
        "civvis-rl/rust-toolchain.toml",
        "manifests",
    ])
    .unwrap_or_default();
    let out = std::path::PathBuf::from(std::env::var_os("OUT_DIR").unwrap());
    std::fs::write(out.join("av2-inputs"), files).unwrap();
}
