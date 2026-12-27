//! Matched visibility experiment for the 26 blocked C batches only.
//! Run via scripts.av2.boundary. This is an offline observer of a native Env.
//! No learner code can submit the observed log or change visibility scheduling.
#![forbid(unsafe_code)]
use std::{env, fs, path::Path};

use civvis::ai::{Ai, BasicAi};
use civvis::game::{Action, Game};
use civvis_domination::menu::domination_profile;
use civvis_env::{
    config::{EnvConfig, SeatKind},
    env::Env,
    hash,
    trace::{Event, Source},
};
use civvis_ttm::lab::{
    native::Fingerprint,
    protocol::{digest, BuildStamp, CaseKey, Split, Study},
};
use serde_json::{json, Value};

const SCHEDULE: &str = "f42f5cab741318744bee9ca53931e0177444a433d8809a12508417d12065c859";
const SPLIT: &str = "b27ea41f81635dc7efaed82a86c68cacec6029724af9918773729c7bd318aa75";

fn authorize(root: &Path, key: &CaseKey, turn: u32) {
    assert!(!env::vars_os().any(|(k, _)| k.as_encoded_bytes().starts_with(b"CIVVIS_")));
    let split = Split::load_campaign(root).unwrap();
    assert_eq!(split.commitment().unwrap(), SPLIT);
    key.authorize(&split).unwrap();
    assert!(key.study == Study::C && !key.fog_honest);
    let roster: Vec<(u64, usize, u32)> =
        serde_json::from_slice(&fs::read(root.join("batches.json")).unwrap()).unwrap();
    assert_eq!(digest(&roster).unwrap(), SCHEDULE);
    assert!(roster.contains(&(key.seed, key.seat, turn)));
    let ledger = fs::read_to_string(root.join("ledger.jsonl")).unwrap();
    let entry: Value = serde_json::from_str(ledger.lines().last().unwrap()).unwrap();
    assert_eq!(entry["event"], "plan");
    assert_eq!(entry["id"], format!("boundary/{}/{}", key.seed, key.seat));
    assert_eq!(
        entry["uses"],
        json!([{"role":"dev","kind":"game","seed":key.seed,"episode":null,"row":null}])
    );
}

fn fingerprint(g: &Game, teacher: usize) -> Value {
    let f = Fingerprint::of(g, teacher);
    json!({"game":format!("fnv1a64:{:016x}",f.game),"log":format!("fnv1a64:{:016x}",f.log),
           "log_len":f.log_len, "fog_memory":f.fog_memory,"visible":f.visible,
           "without_notes":f.view_without_notes,"notes":f.notes})
}

fn material(a: &Value, b: &Value) -> bool {
    ["game", "log", "log_len", "fog_memory", "without_notes"]
        .iter()
        .any(|k| a[*k] != b[*k])
}

// Emit paths, never raw map content. Include an absent key even when its
// counterpart is explicitly null. Memory and gameplay are disjoint in C14.
fn changed(a: &Value, b: &Value, path: &str, out: &mut Vec<String>) {
    if a == b {
        return;
    }
    match (a, b) {
        (Value::Object(x), Value::Object(y)) => {
            for k in x.keys().chain(y.keys().filter(|k| !x.contains_key(*k))) {
                let nested = format!("{path}/{}", k.replace('~', "~0").replace('/', "~1"));
                match (x.get(k), y.get(k)) {
                    (Some(l), Some(r)) => changed(l, r, &nested, out),
                    _ => out.push(nested),
                }
            }
        }
        (Value::Array(x), Value::Array(y)) if x.len() == y.len() => {
            for (i, (l, r)) in x.iter().zip(y).enumerate() {
                changed(l, r, &format!("{path}/{i}"), out);
            }
        }
        _ => out.push(path.to_owned()),
    }
}

fn gameplay(a: &Game, b: &Game) -> Vec<String> {
    let mut paths = Vec::new();
    changed(
        &hash::gameplay_value(a),
        &hash::gameplay_value(b),
        "",
        &mut paths,
    );
    paths
}

fn memory(a: &Game, b: &Game) -> Vec<Value> {
    let a = serde_json::to_value(a).unwrap();
    let b = serde_json::to_value(b).unwrap();
    let mut fields = vec![];
    for (seat, player) in a["players"].as_array().unwrap().iter().enumerate() {
        for field in hash::FOG_MEMORY_FIELDS {
            if player.get(field) != b["players"][seat].get(field) {
                fields.push(json!({"seat":seat,"field":field}));
            }
        }
    }
    fields
}

fn apply(game: &mut Game, orders: &[(usize, Action)]) {
    for (seat, action) in orders {
        game.apply(*seat, action).expect("refused native order");
    }
}

// Reproduce the prior scalar path on a clone of the first pre-AI board.
// The other two controllers retain their own memory and scheduling. Verify
// every batch against the native path up to the requested intervention.
fn observe(env: &mut Env, key: &CaseKey, turn: u32) -> Value {
    let teacher = key.seat;
    let mut opponents = [BasicAi::new(), BasicAi::new(), BasicAi::new()];
    let mut events = env.drain_trace().into_iter().peekable();
    let Some(Event::AiTurn { before, .. }) = events.peek() else {
        panic!("no native batches")
    };
    let mut rolling = before.as_ref().clone();
    let mut previous_differences = 0usize;
    while let Some(event) = events.next() {
        let Event::AiTurn {
            before,
            after,
            decision: 0,
        } = event
        else {
            panic!("missing target batch")
        };
        let at = before.current;
        assert_eq!((rolling.current, rolling.turn), (at, before.turn));
        let orders: Vec<_> = after.log.since(before.log.len()).cloned().collect();
        assert!(orders.iter().all(|(seat, _)| *seat == at));
        // A fallback is outside take_turn's defer scope. It is never reclassified as
        // a teacher request, even if the only visible effect is to advance the turn.
        let fallback = if let Some(Event::Attempt(_)) = events.peek() {
            let Some(Event::Attempt(f)) = events.next() else {
                unreachable!()
            };
            assert!(
                f.source == Source::AiFallback
                    && f.seat == at
                    && f.error.is_none()
                    && f.action == Action::EndTurn
                    && f.before.log.len() == after.log.len()
            );
            Some(f)
        } else {
            None
        };
        let end = fallback
            .as_ref()
            .map_or(after.as_ref(), |f| f.after.as_ref());
        let target = at == teacher && before.turn == turn;
        let prefix = target.then(|| fingerprint(&rolling, teacher));
        if at == teacher {
            apply(&mut rolling, &orders);
        } else {
            opponents[at].take_turn(&mut rolling, at);
        }
        if let Some(f) = &fallback {
            rolling.apply(at, &f.action).unwrap();
        }
        assert!(
            rolling.log.iter().eq(end.log.iter()),
            "diverged before intervention"
        );
        let native = fingerprint(end, teacher);
        let observed = fingerprint(&rolling, teacher);
        if !target {
            previous_differences += usize::from(material(&native, &observed));
            continue;
        }

        // Each local counterfactual starts at the identical native pre-order
        // snapshot. Both retain native AI notes. Neither edits the Env.
        let mut immediate = before.as_ref().clone();
        let mut deferred = immediate.clone();
        apply(&mut immediate, &orders);
        deferred.with_deferred_visibility(|g| apply(g, &orders));
        if let Some(f) = &fallback {
            immediate.apply(at, &f.action).unwrap();
            deferred.apply(at, &f.action).unwrap();
        }
        assert!(immediate.log.iter().eq(end.log.iter()) && deferred.log.iter().eq(end.log.iter()));
        // Retain serde field order for independent reconstruction of the chained log hash.
        let wire = serde_json::to_string(&orders).unwrap();
        return json!({
            "key": key, "turn":turn, "terminal":fingerprint(env.game(),teacher),
            "before":fingerprint(&before,teacher),"prefix":prefix,
            "previous_differences":previous_differences,
            "native":native,"rolling":observed,
            "immediate":fingerprint(&immediate,teacher),"deferred":fingerprint(&deferred,teacher),
            "memory":memory(&deferred,&immediate),"gameplay":gameplay(&deferred,&immediate),
            "native_only":gameplay(end,&deferred), "native_only_memory":memory(end,&deferred),
            "action_sha256":digest(&orders).unwrap(),"wire":wire,
            "fallback":fallback.is_some()
        });
    }
    panic!("no target batch");
}

fn run() {
    let args: Vec<_> = env::args().collect();
    let stamp = BuildStamp::current().unwrap();
    stamp.validate().unwrap();
    assert_eq!(stamp.profile, "release");
    assert!(stamp.rustflags.is_empty());
    if args.len() == 2 && args[1] == "--identity" {
        println!("{}", serde_json::to_string(&stamp).unwrap());
        return;
    }
    assert_eq!(args.len(), 4, "expected root, key, turn");
    let build: Value =
        serde_json::from_slice(&fs::read(Path::new(&args[1]).join("build.json")).unwrap()).unwrap();
    assert_eq!(build["stamp"], json!(stamp));
    let key: CaseKey = serde_json::from_str(&args[2]).unwrap();
    let turn = args[3].parse::<u32>().unwrap();
    authorize(Path::new(&args[1]), &key, turn);
    let mut cfg = EnvConfig {
        max_turns: key.max_turns,
        opponent_seed_salt: key.opponent_seed_salt,
        seats: vec![SeatKind::Advanced, SeatKind::Basic, SeatKind::Basic],
        opponents_fog_honest: false,
        ..EnvConfig::micro_duel()
    };
    cfg.seats.swap(0, key.seat);
    let mut env = Env::try_new(
        cfg,
        domination_profile(Default::default(), Default::default()),
    )
    .unwrap();
    env.set_trace(true);
    eprintln!("av2_boundary start {} {} {}", key.seed, key.seat, turn);
    let status = env.try_reset(key.seed).unwrap();
    assert!(status.terminated && !status.truncated && !status.refused);
    println!("{}", observe(&mut env, &key, turn));
}

fn main() {
    std::thread::Builder::new()
        .stack_size(32 << 20)
        .spawn(run)
        .unwrap()
        .join()
        .unwrap();
}
