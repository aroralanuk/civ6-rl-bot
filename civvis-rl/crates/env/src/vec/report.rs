//! Panic diagnostics are assembled only on the cold path.

use std::any::Any;
use std::collections::VecDeque;
use std::fs::{self, File};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;

use civvis::game::Action;
use serde::Serialize;
use serde_json::Value;

use crate::env::panic_message;
use crate::manifest::{CIVVIS_COMMIT, CONTRACT};

const HISTORY: usize = 32;

pub(super) struct DumpContext<'a> {
    pub dir: &'a Path,
    pub manifest: &'a Value,
}

/// Attempts since the most recent reset or restore. A restored game can
/// diverge from seed replay, so a dump needs its exact starting snapshot.
#[derive(Clone, Default)]
pub(super) struct History {
    snapshot: Option<Arc<str>>,
    fork_offsets: Vec<usize>,
    actions: VecDeque<Action>,
}

impl History {
    pub fn restart(&mut self, snapshot: Option<&str>) {
        self.snapshot = snapshot.map(Arc::from);
        self.fork_offsets.clear();
        self.actions.clear();
    }

    pub fn fork(&self, dumping: bool) -> Self {
        let mut branch = self.clone();
        if dumping {
            // A fork can restart an opponent's RNG. Replay it before the next attempt.
            branch.fork_offsets.push(self.actions.len());
        }
        branch
    }

    pub fn record(&mut self, action: &Action, dumping: bool) {
        if !dumping && self.actions.len() == HISTORY {
            self.actions.pop_front();
        }
        self.actions.push_back(action.clone());
    }
}

#[derive(Debug)]
pub struct PanicReport {
    pub env: usize,
    pub seed: u64,
    pub episode: u64,
    pub message: String,
    pub last_actions: Vec<String>,
    pub dump: Option<PathBuf>,
}

impl PanicReport {
    #[cold]
    pub(super) fn new(
        id: usize,
        seed: u64,
        episode: u64,
        history: &History,
        dump: Option<&DumpContext<'_>>,
        payload: Box<dyn Any + Send>,
    ) -> Self {
        let mut report = Self {
            env: id,
            seed,
            episode,
            message: panic_message(payload),
            last_actions: history
                .actions
                .iter()
                .skip(history.actions.len().saturating_sub(HISTORY))
                .map(|a| format!("{a:?}"))
                .collect(),
            dump: None,
        };
        if let Some(dump) = dump {
            match report.write_dump(dump, history) {
                Ok(path) => report.dump = Some(path),
                Err(e) => report.message.push_str(&format!(
                    " (could not save dump in {}: {e})",
                    dump.dir.display()
                )),
            }
        }
        report
    }

    fn write_dump(&self, dump: &DumpContext<'_>, history: &History) -> io::Result<PathBuf> {
        #[derive(Serialize)]
        struct Dump<'a> {
            contract: &'static str,
            civvis_commit: &'static str,
            profile: &'a str,
            config: &'a Value,
            seed: u64,
            #[serde(skip_serializing_if = "Option::is_none")]
            snapshot: Option<&'a str>,
            fork_offsets: &'a [usize],
            learner_actions: &'a VecDeque<Action>,
        }
        let bytes = serde_json::to_vec(&Dump {
            contract: CONTRACT,
            civvis_commit: CIVVIS_COMMIT,
            profile: dump.manifest["profile"].as_str().ok_or_else(|| {
                io::Error::new(io::ErrorKind::InvalidData, "missing replay profile")
            })?,
            config: &dump.manifest["config"],
            seed: self.seed,
            snapshot: history.snapshot.as_deref(),
            fork_offsets: &history.fork_offsets,
            learner_actions: &history.actions,
        })?;
        // Separate VecEnv instances may share all other fields and the directory.
        static NEXT: AtomicU64 = AtomicU64::new(0);
        fs::create_dir_all(dump.dir)?;
        let path = dump.dir.join(format!(
            "panic-{}-{}-env{}-episode{}-seed{}.json",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed),
            self.env,
            self.episode,
            self.seed
        ));
        File::create_new(&path)?.write_all(&bytes)?;
        Ok(path)
    }
}
