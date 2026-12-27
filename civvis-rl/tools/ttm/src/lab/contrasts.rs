//! Proposed Task 29 whole-game comparisons. No run function or seed authority.
//! The run's own design_sha256 also includes the resolved opponent and lab
//! configuration. contrast_sha256 identifies the complete Python draft.
use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;

use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::manifest;
use serde::Deserialize;
use serde_json::{json, Value};

use super::interventions::menu::MenuControl;
use super::interventions::replay::ReplayFilter;
use super::protocol::{digest, sha256, Design, Study, PIN};
use super::Result;

// Exact output of 'python -m scripts.av2.interventions --contrast-plan'.
// Pin the file as well as its canonical payload. Ambiguous duplicate names
// must fail even when a JSON parser would keep a single, correct value.
pub const FILE_SHA256: &str = "9f895f0a2f3e03bf1f0a933da981ecb1ad6e7bb967356787d2ef0c3ae87cb0cf";

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Panel {
    opp: SeatKind,
    max_turns: u32,
    replicates: usize,
}

fn design(panel: &Panel, name: &str, treatment: &Value, hash: &str) -> Result<Design> {
    let profile = treatment["profile"]
        .as_str()
        .ok_or("missing control profile")?;
    let mut settings = BTreeMap::from([
        ("contrast_sha256".to_string(), json!(hash)),
        ("treatment".to_string(), treatment.clone()),
        ("intervention_diagnostics".to_string(), json!(1)),
    ]);
    let (cfg, executor, encoder, vocabulary) = match profile {
        "U" => {
            let filter: ReplayFilter = serde_json::from_value(treatment.clone())?;
            if json!(filter) != *treatment {
                return Err("replay treatment changed on round trip".into());
            }
            let cfg = EnvConfig {
                seats: vec![SeatKind::Advanced, panel.opp, SeatKind::Basic],
                max_turns: panel.max_turns,
                opponents_fog_honest: true,
                ..EnvConfig::micro_duel()
            };
            (cfg, "U".to_string(), "none", Vec::new())
        }
        "F" | "M" => {
            // The same typed control defines both the hashed design and the
            // runtime menu. An unsliced scalar bound is never a tensor size.
            let control: MenuControl = serde_json::from_value(treatment.clone())?;
            let cfg = control.template(panel.opp)?;
            let teacher = json!(control.settings());
            let mode = teacher["mode"]
                .as_str()
                .ok_or("missing teacher mode")?
                .to_owned();
            settings.insert("teacher".into(), teacher);
            let encoder = if profile == "M" {
                "DominationEncoder"
            } else {
                "none"
            };
            let vocabulary = control.profile().encoder.cand_vocab().to_vec();
            (cfg, mode, encoder, vocabulary)
        }
        _ => return Err("unsupported control profile".into()),
    };
    Ok(Design {
        study: Study::Screen1,
        config: cfg,
        modes: vec![true],
        arms: ["N".into(), executor.clone()],
        variant: name.into(),
        executor,
        profile: profile.into(),
        contract: manifest::CONTRACT.into(),
        encoder: encoder.into(),
        vocabulary,
        settings,
    })
}

/// Expand a complete draft to one teacher-first template per matchup and
/// variant. The dispatcher still needs reviewed prerequisites, an authorized
/// split, actual constructor accounting and the separate handler activation.
pub fn templates(bytes: &[u8]) -> Result<Vec<Design>> {
    if sha256(bytes) != FILE_SHA256 {
        return Err("unexpected Task 29 draft bytes".into());
    }
    let mut doc: BTreeMap<String, Value> = serde_json::from_slice(bytes)?;
    let declared = doc
        .remove("design_sha256")
        .ok_or("missing contrast plan hash")?;
    let hash = digest(&doc)?;
    if declared != hash
        || doc["civvis"] != PIN
        || doc["study"] != "screen1"
        || doc["promotion"] != "HOLD"
        || doc["fog_honest"] != true
    {
        return Err("incorrect control payload or scope".into());
    }
    let panels: Vec<Panel> = serde_json::from_value(doc["panels"].clone())?;
    let variants = doc["variants"].as_object().ok_or("missing controls")?;
    let mut result = Vec::new();
    let mut cases = 0;
    for panel in &panels {
        match (panel.opp, panel.max_turns, panel.replicates) {
            (SeatKind::Basic, 250, 1) | (SeatKind::Random, 100, 2) => (),
            _ => return Err("incorrect matchup".into()),
        }
        for (name, treatment) in variants {
            result.push(design(panel, name, treatment, &hash)?);
            cases += 12 * 2 * panel.replicates;
        }
    }
    if result.len() != 112 || cases != 4032 || doc["outcomes"] != cases {
        return Err("partial control grid".into());
    }
    Ok(result)
}

/// Bind the whole design to the reviewed draft, including variant, teacher,
/// vocabulary and world. Valid individual fields can form an invalid pair.
/// A match does not authorize a map or enable the intervention handler.
pub(super) fn validate_treatment(d: &Design) -> Result<()> {
    static DRAFT: LazyLock<Result<BTreeSet<String>>> = LazyLock::new(|| {
        templates(include_bytes!("../../tests/fixtures/av2_screen1.json"))?
            .iter()
            .map(digest)
            .collect()
    });
    let allowed = DRAFT
        .as_ref()
        .map_err(|e| format!("invalid Task 29 draft: {e}"))?;
    if !allowed.contains(&digest(d)?) {
        return Err("unregistered comparison design".into());
    }
    Ok(())
}
