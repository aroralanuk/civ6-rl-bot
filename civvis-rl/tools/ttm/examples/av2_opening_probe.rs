//! Task 29 engineering rehearsal. Only the public projection crosses into
//! scripts.av2.opening_probe. No state editing, order injection or study maps.
#![forbid(unsafe_code)]
use civvis::{
    game::{Action, Game, Item},
    hex::{axial_to_offset, offset_to_axial},
    name::Name,
    Pos,
};
use civvis_env::{
    config::{EnvConfig, SeatKind::Basic, SeatKind::Learner},
    env::Env,
};
use civvis_ttm::lab::{
    native::Fingerprint,
    protocol::{CaseKey, Split, Study},
    supplements::Offers,
};
use serde_json::{json, Value};
use std::{
    env, fs,
    io::{self, Write},
    path::Path,
};

fn authorize(root: &Path, seed: u64, seat: usize) {
    assert!(matches!(seed, 100123 | 100139) && seat < 2);
    assert!(!env::vars_os().any(|(k, _)| k.as_encoded_bytes().starts_with(b"CIVVIS_")));
    let key = CaseKey {
        study: Study::Engineering,
        seed,
        seat,
        fog_honest: true,
        replicate: 0,
        opponent_seed_salt: 0,
        opp: Basic,
        free_cities: Basic,
        max_turns: 250,
    };
    let split = Split::load_campaign(root).unwrap();
    assert_eq!(
        split.commitment().unwrap(),
        "b27ea41f81635dc7efaed82a86c68cacec6029724af9918773729c7bd318aa75"
    );
    key.authorize(&split).unwrap();
    let ledger = fs::read_to_string(root.join("ledger.jsonl")).unwrap();
    let row: Value = serde_json::from_str(ledger.lines().last().unwrap()).unwrap();
    assert_eq!(row["event"], "plan");
    assert_eq!(row["id"], format!("opening/{seed}/{seat}"));
    assert_eq!(
        row["uses"],
        json!([{"role":"engineering","kind":"game","seed":seed,"episode":null,"row":null}])
    );
}

fn pos((q, r): Pos) -> [i32; 2] {
    let (col, row) = axial_to_offset(q, r);
    [row, col]
}

fn kind(g: &Game, name: Name) -> Value {
    let rule = &g.rules.units[name];
    json!([name, rule.class, rule.domain])
}

fn item(g: &Game, i: &Item) -> (Value, Option<[i32; 2]>, u8) {
    match *i {
        Item::Unit { unit } => (kind(g, unit), None, 0),
        Item::Formation { unit, formation } => (kind(g, unit), None, formation),
        Item::Building { building: x } => (json!(format!("building:{x}")), None, 0),
        Item::District {
            district: x,
            pos: p,
        } => (json!(format!("district:{x}")), Some(pos(p)), 0),
        Item::Repair { repair: x, pos: p } => (json!(format!("repair:{x}")), Some(pos(p)), 0),
        Item::Wonder { wonder: x, pos: p } => (json!(format!("wonder:{x}")), Some(pos(p)), 0),
        Item::Project { project: x } => (json!(format!("project:{x}")), None, 0),
        Item::Product { product: x } => (json!(format!("product:{x}")), None, 0),
    }
}

// Use current sight, no memory, IDs, hidden occupants or full action records.
// Keep exactly one element per candidate, null for irrelevant alternatives.
fn view(env: &Env) -> Value {
    let ctx = env.decision().unwrap();
    let g = ctx.view.unwrap();
    let seat = ctx.seat;
    let visible = |p| g.player_can_see(seat, p);
    let mut sight = vec![];
    for row in 0..g.map.height {
        for col in 0..g.map.width {
            let at = offset_to_axial(col, row);
            if visible(at) {
                let t = g.map.get(at).unwrap();
                sight.push(json!([
                    [row, col],
                    t.hills,
                    g.rules.is_water(t),
                    g.rules.is_passable(t),
                    t.improvement,
                    g.barb_camps.contains_key(&at)
                ]));
            }
        }
    }
    let mut cities = vec![];
    for c in g.cities.values().filter(|c| visible(c.pos)) {
        let head = if c.owner == seat {
            c.queue.first().map(|i| {
                let (x, _, tier) = item(g, i);
                if x.is_string() {
                    x
                } else {
                    json!([x, tier])
                }
            })
        } else {
            None
        };
        cities.push(json!([c.owner, pos(c.pos), head]));
    }
    cities.sort_by_cached_key(Value::to_string);
    let mut units: Vec<_> = g
        .units
        .values()
        .filter(|u| visible(u.pos))
        .map(|u| {
            (
                u.id,
                json!([
                    u.owner,
                    pos(u.pos),
                    kind(g, u.kind),
                    u.moves_left,
                    u.linked_to.is_some()
                ]),
            )
        })
        .collect();
    units.sort_by_cached_key(|(_, record)| record.to_string());
    let rank = |actor| units.iter().position(|(id, _)| *id == actor).unwrap();
    let center = |city: u32| {
        let c = &g.cities[&city];
        assert_eq!(c.owner, seat);
        pos(c.pos)
    };
    let offers: Vec<_> = env
        .candidates()
        .iter()
        .take(ctx.cfg.k_max)
        .map(|a| match a {
            Action::EndTurn => json!("end_turn"),
            Action::FoundCity { unit } => json!(["found", rank(*unit)]),
            Action::Move { unit, to } => json!(["move", rank(*unit), pos(*to)]),
            Action::Civic { civic } => json!(["civic", civic]),
            Action::Research { tech } => json!(["research", tech]),
            Action::Produce { city, item: i } => {
                let (x, site, tier) = item(g, i);
                json!(["produce", center(*city), x, site, tier])
            }
            Action::Buy {
                city,
                unit,
                formation,
                currency,
            } => json!([
                "buy",
                center(*city),
                kind(g, *unit),
                currency,
                formation,
                g.purchase_quote(seat, a)
            ]),
            _ => Value::Null,
        })
        .collect();
    let rows: Vec<_> = units.into_iter().map(|(_, x)| x).collect();
    json!({"turn":g.turn,"orders":ctx.turn.orders,"seat":seat,"gold":g.players[seat].gold,
        "width":g.map.width,"height":g.map.height,"cities":cities,"sight":sight,"units":rows,"offers":offers})
}

type Stop = &'static str;
fn ask(stage: &str, envs: &[&Env]) -> Result<(String, Vec<usize>), Stop> {
    let views: Vec<_> = envs.iter().map(|env| view(env)).collect();
    println!("{}", json!({"stage":stage,"views":views}));
    io::stdout().flush().unwrap();
    let mut line = String::new();
    io::stdin().read_line(&mut line).unwrap();
    let answer: (String, Vec<usize>) = serde_json::from_str(&line).unwrap();
    if answer.0 == "reject" {
        return Err("script_rejected");
    }
    Ok(answer)
}

fn step(env: &mut Env, i: usize) -> Result<(), Stop> {
    let ctx = env.decision().unwrap();
    let before = (ctx.seat, ctx.turn.turn, ctx.turn.orders);
    assert!(i < ctx.cfg.k_max);
    let action = env.candidates()[i].clone();
    let status = env.step(i).unwrap();
    if status.refused {
        return Err("refused");
    }
    if status.truncated || status.terminated {
        return Err("ended");
    }
    if action != Action::EndTurn {
        let c = env.decision().unwrap();
        if (c.seat, c.turn.turn, c.turn.orders) != (before.0, before.1, before.2 + 1) {
            return Err("advanced");
        }
    }
    if let Action::Move { unit, to } = action {
        if !env.game().units.get(&unit).is_some_and(|u| u.pos == to) {
            return Err("short_move");
        }
    }
    Ok(())
}

fn buy(env: &mut Env, index: usize, seat: usize) -> Result<(u32, f64), Stop> {
    let board = env.game();
    let action = &env.candidates()[index];
    let Action::Buy {
        city,
        unit,
        formation: 0,
        currency,
    } = action
    else {
        return Err("expected_purchase");
    };
    let center = board.cities[city].pos;
    let kind = *unit;
    let before = board.players[seat].gold;
    let quote = board.purchase_quote(seat, action).ok_or("no_quote")?;
    if currency != "gold"
        || quote <= 0.
        || Some(quote)
            != env
                .decision()
                .unwrap()
                .view
                .unwrap()
                .purchase_quote(seat, action)
    {
        return Err("wrong_quote");
    }
    let old = board.player_unit_ids(seat);
    step(env, index)?;
    let g = env.game();
    let born: Vec<_> = g
        .player_unit_ids(seat)
        .into_iter()
        .filter(|u| !old.contains(u))
        .collect();
    let [id] = born[..] else {
        return Err("ambiguous_birth");
    };
    let u = &g.units[&id];
    if u.pos != center
        || u.kind != kind
        || u.formation != 0
        || u.moves_left <= 0.
        || (before - g.players[seat].gold - quote).abs() > 1e-8
    {
        return Err("wrong_birth_or_debit");
    }
    Ok((id, quote))
}

fn run(mut parent: Env, seat: usize) -> Result<Value, Stop> {
    for _ in 0..(250 * 65) {
        let (answer, proposal) = ask("opening", &[&parent])?;
        if let ("opening", [i]) = (answer.as_str(), &proposal[..]) {
            step(&mut parent, *i)?;
            continue;
        }
        let ("compare", [a, b]) = (answer.as_str(), &proposal[..]) else {
            return Err("bad_fork");
        };
        let (mut blocked, mut open) = (parent.fork(), parent.fork());
        step(&mut blocked, *a)?;
        step(&mut open, *b)?;
        let (next, indices) = ask("compare", &[&blocked, &open])?;
        let [index] = indices[..] else {
            return Err("bad_branch");
        };
        if next == "opening" {
            step(&mut parent, index)?;
            continue;
        }
        assert_eq!(next, "cleared");
        let mut cleared = blocked.fork();
        step(&mut cleared, index)?;
        let (next, indices) = ask("cleared", &[&cleared])?;
        let ("births", [left, right]) = (next.as_str(), &indices[..]) else {
            return Err("bad_pair");
        };
        let purchase = &cleared.candidates()[*left];
        if &open.candidates()[*right] != purchase
            || blocked.candidates().contains(purchase)
            || parent.candidates().contains(purchase)
        {
            return Err("unmatched_purchase");
        }
        for waiting in [&parent, &blocked] {
            let mut clone = waiting.game().clone();
            let stamp = Fingerprint::of(&clone, seat);
            if clone.apply(seat, purchase).is_ok() || Fingerprint::of(&clone, seat) != stamp {
                return Err("ineffective_block");
            }
        }
        let (one, q1) = buy(&mut cleared, *left, seat)?;
        let (two, q2) = buy(&mut open, *right, seat)?;
        if q1 != q2 {
            return Err("price_changed");
        }
        let (next, deploy) = ask("births", &[&cleared, &open])?;
        let ("done", [first, second]) = (next.as_str(), &deploy[..]) else {
            return Err("bad_deployment");
        };
        let mut goals = vec![];
        for (env, id, index) in [(&mut cleared, one, *first), (&mut open, two, *second)] {
            let Action::Move { unit, to } = env.candidates()[index] else {
                return Err("no_deployment");
            };
            let initial = parent.decision().unwrap().view.unwrap();
            if unit != id
                || !initial.player_can_see(seat, to)
                || !initial.map.get(to).is_some_and(|t| t.hills)
            {
                return Err("wrong_actor_or_goal");
            }
            step(env, index)?;
            goals.push(pos(to));
        }
        return Ok(json!({"turn":parent.game().turn,"quote":q1,"arrivals":goals}));
    }
    Err("budget")
}

fn main() {
    let args: Vec<_> = env::args().collect();
    assert_eq!(args.len(), 4);
    let (seed, seat) = (args[2].parse().unwrap(), args[3].parse().unwrap());
    authorize(Path::new(&args[1]), seed, seat);
    let mut cfg = EnvConfig {
        seats: vec![Learner, Basic, Basic],
        max_turns: 250,
        opponents_fog_honest: true,
        ..EnvConfig::micro_duel()
    };
    cfg.seats.swap(0, seat);
    let mut env = Env::try_new(cfg, Offers::F.profile()).unwrap();
    eprintln!("av2_opening_probe start {seed} seat={seat}");
    assert_eq!(env.try_reset(seed).unwrap().seat, Some(seat));
    let end = match run(env, seat) {
        Ok(witness) => json!({"status":"witness","effect":witness}),
        Err(reason) => json!({"status":"stopped","reason":reason}),
    };
    println!("{end}");
}
