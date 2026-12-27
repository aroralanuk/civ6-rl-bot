//! Feature-gated, game-free initialization and fail-closed laboratory dispatch.
#![forbid(unsafe_code)]

use civvis_ttm::lab::{
    handler,
    protocol::{digest, BuildStamp, Split},
    runner::{dispatch, init, Inputs},
    Result,
};
use std::{env, fs, path::PathBuf, process, thread};

fn run() -> Result<()> {
    let mut args = env::args().skip(1);
    let command = args
        .next()
        .ok_or("expected COMMAND --root OUT [--workers N]")?;
    let (mut root, mut workers, mut worker) = (None, None, None);
    while let Some(flag) = args.next() {
        let value = args.next().ok_or("missing option value")?;
        match flag.as_str() {
            "--root" if root.is_none() && !value.is_empty() => root = Some(PathBuf::from(value)),
            "--workers" if workers.is_none() => workers = Some(value.parse()?),
            "--worker" if worker.is_none() => {
                worker = Some((value, args.next().ok_or("missing worker map")?.parse()?))
            }
            _ => return Err(format!("unknown or repeated option {flag}").into()),
        }
    }
    let root = root.ok_or("missing --root")?;
    let workers = workers.unwrap_or(1);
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
    // Exercise the same frozen inputs and plan factory as the parent and
    // workers, before any reservation. Never enter dispatch in check mode.
    if command == "check-causes" {
        if worker.is_some() || workers != 1 {
            return Err("check-causes requires a single coordinator".into());
        }
        let input = Inputs {
            split: Split::load_campaign(&root)?,
            protocol: serde_json::from_slice(&fs::read(root.join("protocol.json"))?)?,
            root,
            command: "causes".into(),
            workers,
        };
        let build = BuildStamp::current()?;
        build.validate()?;
        input.protocol.validate()?;
        let mut plans = handler(&input.command)?.require()?(&input)?;
        if plans.len() != 1 {
            return Err("expected one attribution plan".into());
        }
        let spec = input.resolve(build, plans.remove(0))?;
        println!("{}", digest(&spec)?);
        return Ok(());
    }
    handler(&command)?.require()?;
    let input = Inputs {
        split: Split::load_campaign(&root)?,
        protocol: serde_json::from_slice(&fs::read(root.join("protocol.json"))?)?,
        root,
        command,
        workers,
    };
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
