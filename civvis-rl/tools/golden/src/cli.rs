//! Validate the entire request before generating any fixture.

use std::path::PathBuf;

use serde_json::Value;

use super::{Opponent, Policy, Scenario};

impl Opponent {
    fn parse(name: &str) -> Result<Self, String> {
        match name {
            "advanced" => Ok(Self::Advanced),
            "basic" => Ok(Self::Basic),
            "random" => Ok(Self::Random),
            _ => Err(format!(
                "unknown opponent {name:?}, expected advanced, basic or random"
            )),
        }
    }
}

fn train_seed(text: &str) -> Result<u64, String> {
    let splits: Value =
        serde_json::from_str(include_str!("../../../../manifests/splits.json")).unwrap();
    let [lo, hi]: [u64; 2] = serde_json::from_value(splits["train"].clone()).expect("train split");
    let seed = text.parse().map_err(|_| format!("invalid seed {text:?}"))?;
    if !(lo..=hi).contains(&seed) {
        return Err(format!("seed {seed} outside train split {lo}..={hi}"));
    }
    Ok(seed)
}

pub(super) fn parse_args(
    mut args: impl Iterator<Item = String>,
) -> Result<(PathBuf, Vec<Scenario>), String> {
    let mut seeds = Vec::new();
    let mut opponents = Vec::new();
    let mut passive = None;
    let mut out = None;
    while let Some(flag) = args.next() {
        let value = args
            .next()
            .ok_or_else(|| format!("missing value for {flag}"))?;
        match flag.as_str() {
            "--seeds" if seeds.is_empty() => {
                seeds = value.split(',').map(train_seed).collect::<Result<_, _>>()?;
            }
            "--opponents" if opponents.is_empty() => {
                opponents = value
                    .split(',')
                    .map(Opponent::parse)
                    .collect::<Result<_, _>>()?;
            }
            "--passive" if passive.is_none() => {
                let (seed, opponent) = value
                    .split_once(':')
                    .ok_or("expected --passive SEED:OPPONENT")?;
                passive = Some(Scenario {
                    seed: train_seed(seed)?,
                    opponent: Opponent::parse(opponent)?,
                    policy: Policy::Passive,
                });
            }
            "--out" if out.is_none() => out = Some(PathBuf::from(value)),
            _ => return Err(format!("unknown or duplicate argument {flag:?}")),
        }
    }
    if seeds.is_empty() != opponents.is_empty() {
        return Err("--seeds and --opponents must be given together".into());
    }
    let mut scenarios = Vec::new();
    for seed in seeds {
        for &opponent in &opponents {
            scenarios.push(Scenario {
                seed,
                opponent,
                policy: Policy::Random,
            });
        }
    }
    scenarios.extend(passive);
    if scenarios.is_empty() {
        return Err("expected --seeds S1,S2 --opponents O1,O2 or --passive S:O".into());
    }
    Ok((out.ok_or("missing --out DIR")?, scenarios))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_train_seeds_are_allowed() {
        assert_eq!(train_seed("100000"), Ok(100_000));
        assert_eq!(train_seed("999999"), Ok(999_999));
        for invalid in ["20100", "10000", "1000000", "-5", ""] {
            assert!(train_seed(invalid).is_err(), "{invalid}");
        }
    }

    #[test]
    fn rejects_invalid_requests_before_generation() {
        for args in [
            "--seeds 100001 --out traces",
            "--passive 20100:advanced --out traces",
            "--seeds 100001,20100 --opponents random --out traces",
            "--seeds 100001 --opponents other --out traces",
            "--passive 100139:advanced --out",
            "--passive 100139:advanced --out traces --typo x",
        ] {
            let words = args.split_whitespace().map(str::to_owned);
            assert!(parse_args(words).is_err(), "{args}");
        }
    }
}
