//! Feature-gated, game-free initialization and fail-closed laboratory dispatch.
#![forbid(unsafe_code)]

use civvis_ttm::lab::{
    attribution, handler,
    protocol::Split,
    runner::{causes_spec, check_causes, dispatch, init, Inputs},
    Result,
};
use std::{env, ffi::OsStr, fs, path::PathBuf, process, thread};

fn worker_count(
    command: &str,
    explicit: Option<usize>,
    configured: Option<&OsStr>,
) -> Result<usize> {
    // Private children replay their parent's exact count. Other commands may
    // have frozen one-worker receipts, so opt in only reviewed map handlers.
    if let Some(n) = explicit {
        return Ok(n);
    }
    // The later development panels stay unavailable until their handlers
    // are registered. Final, registered and confirmation settings stay fixed.
    if !matches!(
        command,
        "controls" | "causes" | "check-causes" | "screen" | "samples" | "scenarios"
    ) {
        return Ok(1);
    }
    match configured {
        None => Ok(attribution::MAX_WORKERS),
        Some(value) => match value.to_str() {
            Some(n @ ("1" | "2" | "3" | "4")) => Ok(n.parse()?),
            _ => Err("AV2_WORKERS must be 1, 2, 3 or 4".into()),
        },
    }
}

fn run() -> Result<()> {
    let mut args = env::args().skip(1);
    let command = args
        .next()
        .ok_or("expected COMMAND --root OUT [--workers N]")?;
    let (mut root, mut workers, mut worker) = (None, None, None);
    let mut json = false;
    while let Some(flag) = args.next() {
        let value = args.next().ok_or("missing option value")?;
        match flag.as_str() {
            "--root" if root.is_none() && !value.is_empty() => root = Some(PathBuf::from(value)),
            "--workers" if workers.is_none() => workers = Some(value.parse()?),
            "--format" if command == "check-causes" && value == "json" && !json => json = true,
            "--worker" if worker.is_none() => {
                worker = Some((value, args.next().ok_or("missing worker map")?.parse()?))
            }
            _ => return Err(format!("unknown or repeated option {flag}").into()),
        }
    }
    let root = root.ok_or("missing --root")?;
    let workers = worker_count(&command, workers, env::var_os("AV2_WORKERS").as_deref())?;
    if workers == 0 {
        return Err("--workers must be positive".into());
    }
    if command == "init" && worker.is_none() {
        return init(&root);
    }
    if command == "check-split" && worker.is_none() {
        let split = Split::parse(&fs::read(root.join("split.json"))?)?;
        println!("{}", serde_json::to_string(&split)?);
        return Ok(());
    }
    if command == "check-custody" && worker.is_none() {
        println!("{}", Split::load_campaign(&root)?.commitment()?);
        return Ok(());
    }
    let check = command == "check-causes";
    let command = if check {
        if worker.is_some() || workers > attribution::MAX_WORKERS {
            return Err(format!(
                "check-causes requires a single coordinator and 1..={} workers",
                attribution::MAX_WORKERS
            )
            .into());
        }
        "causes".into()
    } else {
        command
    };
    handler(&command)?.require()?;
    let input = Inputs {
        split: Split::load_campaign(&root)?,
        protocol: serde_json::from_slice(&fs::read(root.join("protocol.json"))?)?,
        root,
        command,
        workers,
    };
    if check {
        if json {
            // No trailing newline. The exact byte stream identifies the run.
            serde_json::to_writer(std::io::stdout().lock(), &causes_spec(&input)?)?;
        } else {
            println!("{}", check_causes(&input)?);
        }
        return Ok(());
    }
    dispatch(input, worker)
}

fn main() {
    let result = thread::Builder::new()
        .stack_size(32 << 20)
        .spawn(run)
        .map_err(Into::into)
        .and_then(|t| {
            t.join()
                .unwrap_or_else(|_| Err("lab worker panicked".into()))
        });
    if let Err(error) = result {
        eprintln!("v2lab: {error}");
        process::exit(2);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn worker_defaults_bind_preview_and_execution_to_the_same_budget() {
        for cmd in [
            "controls",
            "check-causes",
            "causes",
            "screen",
            "samples",
            "scenarios",
        ] {
            assert_eq!(worker_count(cmd, None, None).unwrap(), 4);
            for n in 1..=4 {
                let value = n.to_string();
                assert_eq!(
                    worker_count(cmd, None, Some(OsStr::new(&value))).unwrap(),
                    n
                );
            }
            assert_eq!(
                worker_count(cmd, Some(1), Some(OsStr::new("4"))).unwrap(),
                1
            );
            for bad in ["", "0", "5", "04", "many"] {
                assert!(worker_count(cmd, None, Some(OsStr::new(bad))).is_err());
            }
        }
    }

    #[test]
    fn worker_defaults_preserve_serial_and_frozen_commands() {
        for cmd in [
            "init",
            "reference",
            "executor",
            "interventions",
            "registered",
            "pilot",
            "samples-final",
            "scenarios-final",
            "confirm",
        ] {
            assert_eq!(worker_count(cmd, None, Some(OsStr::new("4"))).unwrap(), 1);
        }
        assert_eq!(worker_count("reference", Some(6), None).unwrap(), 6);
    }
}
