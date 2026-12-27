//! Keep the offline visibility adjudication attached to the exact reference
//! projection across dispatch, workers and resume. Never feed it to M.
use super::{sha256, BTreeMap, Result};

pub(super) const FILE: &str = "visibility/report.json";
const EVENTS: &str = "becc3c0111d6fedab131bfb861241306cea896f44f1c66584091901e869aecf1";
const PAIRS: &str = "577ef7fa24df2489790cbef96e400f3d944af21f134907fa84794038d49f0a74";
const REPORT: &str = "64d75e7fb952187a3e41392ff3cb2ef5afbe371f27e5df956c0ccd6332305b3f";

pub(super) fn check(
    inputs: &BTreeMap<String, String>,
    original: bool,
    bytes: Option<&[u8]>,
) -> Result<()> {
    let events = inputs.get("reference/first.jsonl").map(String::as_str) == Some(EVENTS);
    let pairs = inputs.get("reference/pairs.jsonl").map(String::as_str) == Some(PAIRS);
    if original {
        if !events
            || !pairs
            || inputs.len() != 17
            || inputs.get(FILE).map(String::as_str) != Some(REPORT)
            || bytes.map(sha256).as_deref() != Some(REPORT)
        {
            return Err("missing or changed Task 26 visibility proof".into());
        }
    } else if inputs.len() != 16 || events || pairs || inputs.contains_key(FILE) || bytes.is_some()
    {
        return Err("mixed Task 26 reference inputs".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    const PROOF: &[u8] =
        include_bytes!("../../../../../results/action_v2/visibility-457ab36d6c73/report.json");

    fn frozen() -> BTreeMap<String, String> {
        let mut files = (0..14)
            .map(|i| (i.to_string(), String::new()))
            .collect::<BTreeMap<_, _>>();
        let report: Value = serde_json::from_slice(PROOF).unwrap();
        files.insert(
            "reference/first.jsonl".into(),
            report["events"].as_str().unwrap().into(),
        );
        files.insert(
            "reference/pairs.jsonl".into(),
            report["pairs"].as_str().unwrap().into(),
        );
        files.insert(FILE.into(), sha256(PROOF));
        files
    }

    #[test]
    fn original_panel_needs_the_exact_replay_on_all_paths() {
        let mut hashes = frozen();
        assert!(check(&hashes, true, Some(PROOF)).is_ok());
        assert!(check(&hashes, true, None).is_err());
        assert!(check(&hashes, true, Some(b"{}")).is_err());
        assert!(check(&hashes, false, Some(PROOF)).is_err());
        for key in [FILE, "reference/first.jsonl", "reference/pairs.jsonl"] {
            let mut damaged = hashes.clone();
            damaged.insert(key.into(), sha256(b"{}"));
            assert!(check(&damaged, true, Some(PROOF)).is_err());
            assert!(check(&damaged, true, Some(b"{}")).is_err());
        }
        hashes.remove(FILE);
        assert!(check(&hashes, true, None).is_err());
        assert!(check(&hashes, false, None).is_err());
    }

    #[test]
    fn independent_single_worker_reference_keeps_its_original_inputs() {
        let mut files = frozen();
        files.remove(FILE);
        files.insert("reference/first.jsonl".into(), sha256(b"other events"));
        files.insert("reference/pairs.jsonl".into(), sha256(b"other pairs"));
        assert!(check(&files, false, None).is_ok());
        assert!(check(&files, true, Some(PROOF)).is_err());
        files.insert(FILE.into(), sha256(PROOF));
        assert!(check(&files, false, Some(PROOF)).is_err());
    }
}
