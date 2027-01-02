//! One guarded engineering case at the full horizon. No development dispatch.
//! Only a coordinator reservation for this exact release enables the three starts.
#![forbid(unsafe_code)]

use civvis_env::config::SeatKind::Basic;
use civvis_ttm::lab::{
    attribution::{design, evaluate},
    protocol::{
        digest, BuildStamp, CaseKey, DecisionSample, Event, OutcomeRow, Split, Study, OUTCOME,
    },
    runner::TraceSink,
    Result,
};
use serde_json::{json, Value};
use std::{
    env, fs,
    io::{self, Write},
    path::Path,
    thread,
};

fn reserved(entry: &Value, binary: &str) -> Result<CaseKey> {
    for seed in [100123, 100139] {
        let usage =
            json!({"role":"engineering","kind":"game","seed":seed,"row":null,"episode":null});
        if entry["event"] != "plan" || entry["uses"] != json!(vec![usage; 3]) {
            continue;
        }
        for seat in 0..2 {
            for fog_honest in [true, false] {
                if entry["id"] == format!("causes250/{binary}/{seed}/{seat}/{fog_honest}") {
                    return Ok(CaseKey {
                        study: Study::Engineering,
                        seed,
                        seat,
                        fog_honest,
                        replicate: 0,
                        opponent_seed_salt: 0,
                        opp: Basic,
                        free_cities: Basic,
                        max_turns: 250,
                    });
                }
            }
        }
    }
    Err("expected a pending three-start T250 engineering reservation".into())
}

struct Events<W>(W);
impl<W: Write> Events<W> {
    fn line(&mut self, value: &impl serde::Serialize) -> Result<()> {
        serde_json::to_writer(&mut self.0, value)?;
        self.0.write_all(b"\n")?;
        Ok(())
    }
}

impl<W: Write> TraceSink for Events<W> {
    fn event(&mut self, event: &Event) -> Result<()> {
        self.line(event)
    }
    fn sample(&mut self, _: &DecisionSample) -> Result<()> {
        Err("unexpected learner sample in diagnostic rehearsal".into())
    }
}

fn run() -> Result<()> {
    let mut args = env::args_os().skip(1);
    let (Some(flag), Some(directory), None) = (args.next(), args.next(), args.next()) else {
        return Err("expected --root CAMPAIGN".into());
    };
    let build = BuildStamp::current()?;
    build.validate()?;
    if flag != "--root" || build.profile != "release" {
        return Err("expected release probe --root CAMPAIGN".into());
    }
    let root = Path::new(&directory);
    let split = Split::load_campaign(root)?;
    if split.confirmation.state != "HOLD" {
        return Err("expected public engineering campaign".into());
    }
    let ledger = fs::read_to_string(root.join("ledger.jsonl"))?;
    let entry: Value = serde_json::from_str(ledger.lines().last().ok_or("missing plan")?)?;
    let key = reserved(&entry, &build.binary_sha256)?;
    key.authorize(&split)?;
    let d = design(key.study, key.max_turns);
    let header = json!({"schema":"task27.engineering/1","build":build,"key":key,"design":d,
        "split_sha256":split.commitment()?,"reservation":entry["id"]});
    let run_sha256 = digest(&header)?;
    // Never replay a partially completed case under its old reservation.
    let stamp = root.join(format!("probe-{run_sha256}.started"));
    fs::File::create_new(stamp)?.write_all(entry["id"].as_str().unwrap().as_bytes())?;
    let mut out = Events(io::BufWriter::new(io::stdout().lock()));
    out.line(&header)?;
    out.0.flush()?;
    let outcome = evaluate(&key, &mut out)?;
    out.line(&OutcomeRow {
        schema: OUTCOME.into(),
        key,
        variant: d.variant,
        executor: d.executor,
        run_sha256,
        outcome,
    })?;
    out.0.flush()?;
    Ok(())
}

fn main() -> Result<()> {
    thread::Builder::new()
        .stack_size(32 << 20)
        .spawn(run)?
        .join()
        .map_err(|_| "probe panicked")?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn requires_three_physical_starts_bound_to_one_engineering_key_and_executable() {
        let bin = "1".repeat(64);
        let usage =
            json!({"role":"engineering","kind":"game","seed":100123,"row":null,"episode":null});
        let plan = json!({"id":format!("causes250/{bin}/100123/1/true"),"event":"plan","uses":vec![usage;3]});
        let key = reserved(&plan, &bin).unwrap();
        assert_eq!(key.study, Study::Engineering);
        assert_eq!(
            (key.seed, key.seat, key.fog_honest, key.max_turns),
            (100123, 1, true, 250)
        );
        assert!(reserved(&plan, &"2".repeat(64)).is_err());
        for (field, value) in [
            ("event", json!("actual")),
            ("id", json!(format!("causes250/{bin}/100139/1/true"))),
            ("id", json!(format!("causes250/{bin}/10000/1/true"))),
            ("id", json!(format!("causes250/{bin}/100123/2/true"))),
            ("id", json!(format!("causes250/{bin}/100123/1/1"))),
            ("uses", json!([plan["uses"][0], plan["uses"][1]])),
        ] {
            let mut bad = plan.clone();
            bad[field] = value;
            assert!(reserved(&bad, &bin).is_err());
        }
        for i in 0..3 {
            let mut bad = plan.clone();
            bad["uses"][i]["role"] = json!("dev");
            assert!(reserved(&bad, &bin).is_err());
        }
        let mut bad = plan;
        bad["id"] = json!(format!("causes250/{bin}/10000/1/true"));
        for usage in bad["uses"].as_array_mut().unwrap() {
            usage["seed"] = json!(10000);
        }
        assert!(reserved(&bad, &bin).is_err());
    }
}
