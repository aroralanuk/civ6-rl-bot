//! Decode a Python mapping once. Simulation uses only typed Rust settings.

use std::collections::BTreeSet;

use civvis::rules::Rules;
use civvis_domination::menu::{
    ancient_classical_produce_allowlist, domination_profile, Autopilot, DominationMenu,
};
use civvis_domination::probes::Probe;
use civvis_domination::verdict::VerdictRewards;
use civvis_env::config::{EnvConfig, SeatKind};
use civvis_env::manifest::NamedProfile;
use civvis_env::raw::raw_profile;
use civvis_env::seed::SeedPolicy;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyMapping, PyString};
use serde_json::{json, Map, Value};

#[derive(Default)]
struct Domination {
    menu: DominationMenu,
    rewards: VerdictRewards,
}

impl Domination {
    fn apply(&mut self, key: &str, value: &Bound<'_, PyAny>) -> PyResult<()> {
        match key {
            "cap_policy" => {
                self.menu.cap_policy = serde_json::from_value(json!(value.extract::<String>()?))
                    .map_err(|e| PyValueError::new_err(e.to_string()))?;
            }
            "autopilot" => {
                self.menu.autopilot = value
                    .extract::<Vec<String>>()?
                    .iter()
                    .map(|name| autopilot(name))
                    .collect::<PyResult<_>>()?;
            }
            "produce_allowlist" => self.menu.produce_allowlist = produce_allowlist(value)?,
            "verdict_rewards" => self.rewards = verdict_rewards(value.cast::<PyMapping>()?)?,
            _ => return Err(PyValueError::new_err("unknown config field")),
        }
        Ok(())
    }

    fn settings(&self) -> Map<String, Value> {
        let autopilot: Vec<_> = self
            .menu
            .autopilot
            .iter()
            .map(|rule| match rule {
                Autopilot::Government(name) | Autopilot::Policy(name) => *name,
            })
            .collect();
        let mut settings = Map::new();
        settings.insert("cap_policy".into(), json!(self.menu.cap_policy));
        settings.insert("autopilot".into(), json!(autopilot));
        settings.insert(
            "produce_allowlist".into(),
            json!(self.menu.produce_allowlist),
        );
        settings.insert("verdict_rewards".into(), json!(self.rewards));
        settings
    }
}

fn verdict_rewards(mapping: &Bound<'_, PyMapping>) -> PyResult<VerdictRewards> {
    let mut overrides = json!({});
    for pair in mapping.items()? {
        let (key, value) = pair.extract::<(String, Bound<'_, PyAny>)>()?;
        // Python bool is a subclass of int. A flag must not turn a loss into +1.
        let number = value
            .extract::<f32>()
            .ok()
            .filter(|r| r.is_finite() && value.extract::<bool>().is_err())
            .ok_or_else(|| PyValueError::new_err(format!("{key} must be a finite number")))?;
        overrides[key] = number.into();
    }
    serde_json::from_value(overrides).map_err(|e| PyValueError::new_err(e.to_string()))
}

fn produce_allowlist(value: &Bound<'_, PyAny>) -> PyResult<Option<BTreeSet<String>>> {
    if value.is_none() {
        return Ok(None);
    }
    if value.is_instance_of::<PyString>() {
        return match value.extract::<String>()?.as_str() {
            "ancient_classical" => Ok(Some(ancient_classical_produce_allowlist())),
            other => Err(PyValueError::new_err(format!(
                "unknown production preset {other:?}"
            ))),
        };
    }
    let items = value.extract::<Vec<String>>()?;
    let rules = Rules::shared();
    for name in &items {
        // Formations use unit names. Repairs use a building name or "district".
        let known = name == "district"
            || rules.units.contains_key(name)
            || rules.buildings.contains_key(name)
            || rules.districts.contains_key(name)
            || rules.wonders.contains_key(name)
            || rules.projects.contains_key(name)
            || rules.resources.contains_key(name);
        if !known {
            return Err(PyValueError::new_err(format!(
                "unknown production item {name:?}"
            )));
        }
    }
    Ok(Some(items.into_iter().collect()))
}

// Only use names already interned by the pinned rules. Arbitrary Python
// strings must not consume slots in CIVVIS's finite, process-wide name table.
fn autopilot(name: &str) -> PyResult<Autopilot> {
    let rules = Rules::shared();
    if let Some((id, _)) = rules.governments.get_key_value(name) {
        return Ok(Autopilot::Government(id.as_str()));
    }
    if let Some((id, _)) = rules.policies.get_key_value(name) {
        return Ok(Autopilot::Policy(id.as_str()));
    }
    Err(PyValueError::new_err(format!(
        "unknown government or policy {name:?}"
    )))
}

pub(crate) fn parse<'a>(
    name: &'a str,
    config: Option<&Bound<'_, PyMapping>>,
    seeds: &mut SeedPolicy,
) -> PyResult<(EnvConfig, NamedProfile<'a>)> {
    let mut game = EnvConfig::micro_duel();
    let mut dom = Domination::default();
    let mut probe_split = String::from("fixture");
    if let Some(mapping) = config {
        for pair in mapping.items()? {
            let (key, value) = pair.extract::<(String, Bound<'_, PyAny>)>()?;
            if key == "probe_split" && matches!(name, "probe_found_city" | "probe_hills") {
                probe_split = value.extract()?;
                continue;
            }
            apply(&mut game, &mut dom, name, &key, &value).map_err(|e| {
                PyValueError::new_err(format!("invalid {name} config field {key:?}: {e}"))
            })?;
        }
    }
    let mut settings = Map::new();
    let plugins = match name {
        "raw" => raw_profile(),
        "domination" => {
            settings = dom.settings();
            domination_profile(dom.menu, dom.rewards)
        }
        "probe_found_city" | "probe_hills" => {
            if game.seats.first() != Some(&SeatKind::Learner) {
                return Err(PyValueError::new_err(
                    "a probe requires seat 0 to be a learner",
                ));
            }
            // C5 also generates the constructor's readback map, before reset.
            // Limit that map and every implicit reset to the probe allocation.
            let bounds = match probe_split.as_str() {
                "fixture" => (750_000, 759_999),
                "fit" => (712_000, 729_999),
                "eval" => (730_000, 749_999),
                _ => {
                    return Err(PyValueError::new_err(
                        "expected probe_split fixture, fit or eval",
                    ))
                }
            };
            if bounds.0 < seeds.train.0 || bounds.1 > seeds.train.1 {
                return Err(PyValueError::new_err("probe_split outside training maps"));
            }
            seeds.train = bounds;
            settings.insert("probe_split".into(), json!(probe_split));
            if name == "probe_hills" {
                Probe::Hills.profile()
            } else {
                Probe::FoundCity.profile()
            }
        }
        #[cfg(feature = "test-profiles")]
        "test_panic" => crate::fault::profile(),
        _ => return Err(PyValueError::new_err(format!("unknown profile {name:?}"))),
    };
    Ok((
        game,
        NamedProfile {
            name,
            plugins,
            settings,
        },
    ))
}

fn apply(
    game: &mut EnvConfig,
    dom: &mut Domination,
    profile: &str,
    key: &str,
    value: &Bound<'_, PyAny>,
) -> PyResult<()> {
    if !matches!(key, "barbarians" | "opponents_fog_honest") && value.extract::<bool>().is_ok() {
        return Err(PyValueError::new_err("unexpected boolean"));
    }
    match key {
        "players" => game.players = value.extract()?,
        "width" => game.width = value.extract()?,
        "height" => game.height = value.extract()?,
        "max_turns" => game.max_turns = value.extract()?,
        "city_states" => game.city_states = value.extract()?,
        "barbarians" => game.barbarians = value.extract()?,
        "map_script" => game.map_script = value.extract()?,
        "speed" => game.speed = value.extract()?,
        "civs" => game.civs = value.extract()?,
        "victory" => game.victory = value.extract()?,
        "seats" => {
            game.seats = serde_json::from_value(json!(value.extract::<Vec<String>>()?))
                .map_err(|e| PyValueError::new_err(e.to_string()))?;
        }
        "opponents_fog_honest" => game.opponents_fog_honest = value.extract()?,
        "opponent_seed_salt" => game.opponent_seed_salt = value.extract()?,
        "order_cap" => game.order_cap = value.extract()?,
        "k_max" => game.k_max = value.extract()?,
        "max_decisions" => game.max_decisions = value.extract()?,
        _ if profile == "domination" => dom.apply(key, value)?,
        _ => return Err(PyValueError::new_err("unknown config field")),
    }
    Ok(())
}
