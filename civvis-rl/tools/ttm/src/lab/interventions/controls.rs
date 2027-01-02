//! Independent, serial N histories for screen_panel.read_controls. No CLI
//! handler, reservations, publication or reuse of a treatment's native arm.
use std::io::Write;
use std::path::Path;

use civvis_env::config::SeatKind::{Basic, Random};
use serde::ser::{Error as _, SerializeSeq};
use serde::{Serialize, Serializer};

use crate::lab::{
    executor, native,
    protocol::{Arm, CaseKey, DecisionSample, Event, Split, Study, Summary},
    runner::TraceSink,
    Result,
};

/// Rehearse the full Python screen_keys order without creating an Env.
/// A synthetic split suffices here. No callback receives a reset gate.
pub fn plan(split: &Split, mut visit: impl FnMut(&CaseKey) -> Result<()>) -> Result<()> {
    split.validate()?;
    if split.roles.screen1.len() != 12 {
        return Err("expected exactly 12 allocated Screen1 maps".into());
    }
    grid(Study::Screen1, &split.roles.screen1, |key| {
        key.authorize(split)?;
        visit(key)
    })
}

fn grid(study: Study, seeds: &[u64], mut visit: impl FnMut(&CaseKey) -> Result<()>) -> Result<()> {
    for (opp, turns, replicates) in [(Basic, 250, 1), (Random, 100, 2)] {
        for &seed in seeds {
            for seat in 0..2 {
                for replicate in 0..replicates {
                    let mut key = CaseKey {
                        study,
                        seed,
                        seat,
                        fog_honest: true,
                        replicate,
                        opponent_seed_salt: 0,
                        opp,
                        free_cities: Basic,
                        max_turns: if study == Study::Engineering {
                            3
                        } else {
                            turns
                        },
                    };
                    key.opponent_seed_salt = key.salt();
                    visit(&key)?;
                }
            }
        }
    }
    Ok(())
}

/// Load the reviewed allocation and stream one JSONL record per physical N
/// start. The coordinator must authorize each exact use in `gate` and supply
/// separate fresh marker and record streams. Any error ends the attempt.
pub fn stream(
    root: &Path,
    mut gate: impl FnMut(&CaseKey) -> Result<()>,
    markers: &mut dyn Write,
    rows: &mut dyn Write,
) -> Result<()> {
    let split = Split::load_campaign(root)?;
    plan(&split, |key| produce(key, &mut gate, markers, rows))
}

/// Six independent three-turn starts, pinned to the public engineering map.
/// Keep the actual study, horizon and C5 keys on every marker and event.
pub fn engineering_fixture(
    mut gate: impl FnMut(&CaseKey) -> Result<()>,
    markers: &mut dyn Write,
    rows: &mut dyn Write,
) -> Result<()> {
    grid(Study::Engineering, &[100_123], |key| {
        produce(key, &mut gate, markers, rows)
    })
}

// Only this module can issue a Start. The shared traced reset consumes it
// after Env setup, with no fallible work left between the flush and reset.
pub(in crate::lab) struct Start<'a> {
    key: &'a CaseKey,
    gate: &'a mut dyn FnMut(&CaseKey) -> Result<()>,
    markers: &'a mut dyn Write,
}

#[derive(Serialize)]
struct Marker<'a> {
    key: &'a CaseKey,
    arm: &'static str,
}

impl Start<'_> {
    pub(in crate::lab) fn mark(self, key: &CaseKey) -> Result<()> {
        if self.key != key {
            return Err("native reset differs from scheduled control".into());
        }
        let mut line = b"av2_screen_controls start ".to_vec();
        serde_json::to_writer(&mut line, &Marker { key, arm: "N" })?;
        line.push(b'\n');
        (self.gate)(key)?;
        self.markers.write_all(&line)?;
        self.markers.flush()?;
        Ok(())
    }
}

fn produce(
    key: &CaseKey,
    gate: &mut dyn FnMut(&CaseKey) -> Result<()>,
    markers: &mut dyn Write,
    rows: &mut dyn Write,
) -> Result<()> {
    let episode = native::control_episode(key, Start { key, gate, markers })?;
    let record = Record {
        key: &episode.key,
        native: &episode.summary,
        native_detail: &episode.detail,
        events: Events(&episode),
    };
    serde_json::to_writer(&mut *rows, &record)?;
    rows.write_all(b"\n")?;
    rows.flush()?;
    Ok(())
}

#[derive(Serialize)]
struct Record<'a> {
    key: &'a CaseKey,
    native: &'a Summary,
    native_detail: &'a Arm,
    events: Events<'a>,
}

// Forward each event directly into the JSON array in Rust wire order.
// No event tree or second copy of the complete history is retained.
struct Events<'a>(&'a native::Episode);
struct Sink<S>(S);

impl Serialize for Events<'_> {
    fn serialize<S: Serializer>(&self, serializer: S) -> std::result::Result<S::Ok, S::Error> {
        let mut sink = Sink(serializer.serialize_seq(Some(self.0.turns.len() + 1))?);
        executor::emit_native(Study::Screen1, self.0, &mut sink).map_err(S::Error::custom)?;
        sink.0.end()
    }
}

impl<S: SerializeSeq> TraceSink for Sink<S> {
    fn event(&mut self, event: &Event) -> Result<()> {
        self.0
            .serialize_element(event)
            .map_err(|e| e.to_string().into())
    }

    fn sample(&mut self, _: &DecisionSample) -> Result<()> {
        Err("unexpected sample in standalone native control".into())
    }
}
