//! Keep the offline visibility adjudication attached to the exact reference
//! projection across dispatch, workers and resume. Never feed it to M.
use super::{sha256, BTreeMap, Event, Origin, Result, Source, Study};
use serde::Deserialize;

pub(super) const FILE: &str = "visibility/report.json";
const EVENTS: &str = "becc3c0111d6fedab131bfb861241306cea896f44f1c66584091901e869aecf1";
const PAIRS: &str = "577ef7fa24df2489790cbef96e400f3d944af21f134907fa84794038d49f0a74";
const REPORT: &str = "64d75e7fb952187a3e41392ff3cb2ef5afbe371f27e5df956c0ccd6332305b3f";

// Only the two frozen streams and the reviewed report can populate this
// set. Each arm has to account for its own observed successful batch end.
#[derive(Deserialize)]
struct Report {
    results: Vec<Batch>,
}

#[derive(Deserialize)]
struct Batch {
    seed: u64,
    seat: usize,
    turn: u32,
    arms: Vec<String>,
    orders: u32,
    reason: String,
}

#[derive(Default)]
pub(super) struct Review {
    pending: BTreeMap<(u64, usize, u32, String), (u32, bool)>,
}

impl Review {
    pub(super) fn account(&mut self, event: &Event) -> Result<()> {
        let key = (event.key.seed, event.seat, event.turn, event.arm.clone());
        let orders = event
            .order_offset
            .checked_add(1)
            .ok_or("invalid batch offset")?;
        let observed = (orders, event.before.game != event.after.game);
        if event.key.study != Study::C
            || event.key.fog_honest
            || event.key.seat != event.seat
            || event.status != "first_board_difference"
            || !matches!(event.source, Source::Boundary)
            || !matches!(event.origin, Origin::Observed)
            || event.error.is_some()
            || event.before.log != event.after.log
            || self.pending.get(&key) != Some(&observed)
        {
            return Err(format!("unreviewed reference board difference at {key:?}").into());
        }
        self.pending.remove(&key);
        Ok(())
    }

    pub(super) fn finish(self) -> Result<()> {
        if !self.pending.is_empty() {
            return Err("missing reviewed reference board differences".into());
        }
        Ok(())
    }
}

pub(super) fn check(
    inputs: &BTreeMap<String, String>,
    original: bool,
    bytes: Option<&[u8]>,
) -> Result<Review> {
    let mut review = Review::default();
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
        let report: Report = serde_json::from_slice(bytes.ok_or("missing visibility report")?)?;
        for batch in report.results {
            let changed = match batch.reason.as_str() {
                "deferred_visibility" => false,
                "deferred_visibility_and_gameplay" => true,
                _ => return Err("unreviewed visibility mechanism".into()),
            };
            for arm in batch.arms {
                let key = (batch.seed, batch.seat, batch.turn, arm);
                if review
                    .pending
                    .insert(key, (batch.orders, changed))
                    .is_some()
                {
                    return Err("duplicate reviewed visibility arm".into());
                }
            }
        }
    } else if inputs.len() != 16 || events || pairs || inputs.contains_key(FILE) || bytes.is_some()
    {
        return Err("mixed Task 26 reference inputs".into());
    }
    Ok(review)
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

    fn difference() -> Event {
        use crate::lab::protocol::CaseKey;
        use civvis_env::config::SeatKind::Basic;
        let mut e = Event::example(CaseKey {
            study: Study::C,
            seed: 10_003,
            seat: 1,
            fog_honest: false,
            replicate: 0,
            opponent_seed_salt: 0,
            opp: Basic,
            free_cities: Basic,
            max_turns: 250,
        });
        e.status = "first_board_difference".into();
        e.arm = "E+-exact".into();
        e.source = Source::Boundary;
        e.action = None;
        e.turn = 36;
        e.order_offset = 14;
        e
    }

    #[test]
    fn no_other_batch_can_use_a_reviewed_difference() {
        let mut review = check(&frozen(), true, Some(PROOF)).unwrap();
        let mutations: &[fn(&mut Event)] = &[
            |e| e.key.seed += 1,
            |e| e.turn -= 1,
            |e| e.key.fog_honest = true,
            |e| e.seat = 0,
            |e| e.source = Source::AiLog,
            |e| e.origin = Origin::Reconstructed,
            |e| e.arm = "E0".into(),
            |e| e.order_offset = 0,
            |e| e.order_offset = u32::MAX,
            |e| e.after.log = sha256(b"later"),
            |e| e.after.game = sha256(b"new gameplay"),
            |e| e.status = "mismatch".into(),
            |e| e.error = Some("failed".into()),
        ];
        for mutate in mutations {
            let mut e = difference();
            mutate(&mut e);
            assert!(review.account(&e).is_err());
        }
        assert!(Review::default().account(&difference()).is_err());
        review.account(&difference()).unwrap();
        assert!(review.account(&difference()).is_err());
        assert!(review.finish().is_err());
    }

    #[test]
    fn every_reviewed_arm_is_required_once() {
        let mut review = check(&frozen(), true, Some(PROOF)).unwrap();
        let report: Report = serde_json::from_slice(PROOF).unwrap();
        assert_eq!(report.results.len(), 26);
        assert_eq!(review.pending.len(), 62);
        for batch in report.results {
            let mut event = difference();
            event.key.seed = batch.seed;
            event.key.seat = batch.seat;
            event.seat = batch.seat;
            event.turn = batch.turn;
            event.order_offset = batch.orders - 1;
            if (batch.seed, batch.seat, batch.turn) == (10_007, 1, 25) {
                event.after.game = sha256(b"explored");
            }
            for arm in batch.arms {
                event.arm = arm;
                review.account(&event).unwrap();
            }
        }
        review.finish().unwrap();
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
