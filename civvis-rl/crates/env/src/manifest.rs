//! Provenance for training runs and reproducible panic reports.

use crate::config::{readback, EnvConfig};
use crate::plugin::Profile;
use crate::seed::SeedPolicy;
use civvis::game::Game;
use serde_json::{json, Map, Value};
use std::env::consts::{ARCH, OS};

pub const CONTRACT: &str = "civvis-rl/2";
pub const CIVVIS_COMMIT: &str = include_str!("../../../../manifests/civvis_pin.txt").trim_ascii();

/// A profile selected by name, with its resolved settings for C11 and C16.
pub struct NamedProfile<'a> {
    pub name: &'a str,
    pub plugins: Profile,
    pub settings: Map<String, Value>,
}

pub(crate) fn manifest(
    cfg: &EnvConfig,
    probe: &Game,
    seeds: SeedPolicy,
    num_envs: usize,
    num_threads: usize,
    vocab: &[String],
) -> Value {
    let readback = readback(probe);
    json!({
        "contract": CONTRACT,
        "civvis_commit": CIVVIS_COMMIT,
        "crate_versions": {
            "civvis-env": env!("CARGO_PKG_VERSION"),
            "civvis": env!("BUILD_CIVVIS_VERSION"),
            "rayon": env!("BUILD_RAYON_VERSION"),
        },
        "rustc": env!("BUILD_RUSTC"),
        "os": OS, "arch": ARCH, "cpu": cpu_name().as_deref().unwrap_or(ARCH),
        "num_threads": num_threads, "num_envs": num_envs,
        "config": cfg, "seats": cfg.seats, "seeds": seeds,
        "readback_seed": probe.seed, "rules_fingerprint": readback["rules_fingerprint"],
        "readback": readback, "cand_vocab": vocab,
    })
}

#[cfg(target_os = "macos")]
pub(crate) fn sysctl(key: &str) -> Option<String> {
    let output = std::process::Command::new("/usr/sbin/sysctl")
        .args(["-n", key])
        .output()
        .ok()?;
    output
        .status
        .success()
        .then(|| String::from_utf8_lossy(&output.stdout).trim().to_owned())
}

#[cfg(target_os = "macos")]
fn cpu_name() -> Option<String> {
    sysctl("machdep.cpu.brand_string")
}

#[cfg(not(target_os = "macos"))]
fn cpu_name() -> Option<String> {
    std::fs::read_to_string("/proc/cpuinfo")
        .ok()?
        .lines()
        .find_map(|line| {
            let (key, value) = line.split_once(':')?;
            (key.trim() == "model name").then(|| value.trim().to_owned())
        })
}
