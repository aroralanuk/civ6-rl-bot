//! Two fixed historical requests. This test never runs as part of the default
//! fixture suite. One fresh M reset supplies every control and treatment.
#![cfg(feature = "v2-lab")]
#![forbid(unsafe_code)]

use civvis::game::{Action, Game};
use civvis::name::Name;
use civvis_domination::menu::domination_profile;
use civvis_env::{
    config::{EnvConfig, SeatKind::Basic},
    env::Env,
    hash::{gameplay_hash, log_hash},
    plugin::{DecisionCtx, TurnState},
    trace::Event,
};
use civvis_ttm::lab::{
    attribution::{design, reachable, strike_witness, tensor_sha256},
    executor::{Settings, Teacher},
    faith,
    native::Fingerprint,
    protocol::{BuildStamp, CaseKey, Split, Study},
    reference::state,
    Result,
};
use serde_json::{json, Value};
use std::{env, fs, io::Write, path::PathBuf};

const SPLIT: &str = "b27ea41f81635dc7efaed82a86c68cacec6029724af9918773729c7bd318aa75";
const RUN: &str = "078e38dd0d4b7e6f75cf9895aefc80d150e035016bff340d072428ddcb152092";
const SEAT: usize = 1;
const SEED: u64 = 10028;
const FIRST: u32 = 1361;
const LAST: u32 = 1364;

fn reserved(entry: &Value, binary: &str) -> bool {
    entry["event"] == "plan"
        && entry["id"] == format!("faith-attack/{RUN}/{binary}/{SEED}/{SEAT}")
        && entry["uses"]
            == json!([{"role":"dev","kind":"game","seed":SEED,"row":null,"episode":null}])
}

#[test]
fn single_historical_use_is_bound_to_the_binary() {
    let mut entry = json!({"event":"plan","id":format!("faith-attack/{RUN}/x/10028/1"),
        "uses":[{"role":"dev","kind":"game","seed":10028,"row":null,"episode":null}]});
    assert!(reserved(&entry, "x"));
    assert!(!reserved(&entry, "y"));
    for field in ["role", "kind", "seed", "row", "episode"] {
        let mut bad = entry.clone();
        bad["uses"][0][field] = json!("changed");
        assert!(!reserved(&bad, "x"));
    }
    entry["event"] = json!("actual");
    assert!(!reserved(&entry, "x"));
}

fn stamp(g: &Game) -> Value {
    json!({"game":format!("fnv1a64:{:016x}",gameplay_hash(g)),
        "log":format!("fnv1a64:{:016x}",log_hash(g)), "log_len":g.log.len()})
}

struct Cut {
    game: Box<Game>,
    turn: TurnState,
    menu: Vec<Action>,
    tensors: String,
}

impl Cut {
    fn capture(event: &Event, cfg: &EnvConfig, cuts: &mut Vec<Self>) -> Result<()> {
        let Event::Advance {
            decision,
            cause: None,
            game,
            offer: Some(offer),
        } = event
        else {
            return Ok(());
        };
        if !(FIRST..=LAST).contains(decision) {
            return Ok(());
        }
        assert_eq!(
            (*decision, game.turn, game.current),
            (FIRST + cuts.len() as u32, 137, SEAT)
        );
        let menu = reachable(game, &offer.turn, cfg);
        assert_eq!(menu, offer.menu[..offer.menu.len().min(cfg.k_max)]);
        let ctx = DecisionCtx {
            game,
            seat: SEAT,
            view: offer.view.as_deref(),
            turn: &offer.turn,
            cfg,
        };
        let tensors = tensor_sha256(&ctx, &menu)?;
        cuts.push(Self {
            game: game.clone(),
            turn: offer.turn.clone(),
            menu,
            tensors,
        });
        Ok(())
    }

    fn witness(&self) -> Value {
        json!({"state":state(&Fingerprint::of(&self.game,SEAT)),"turn":self.turn,
            "prefix_len":self.menu.len(),"tensor_sha256":self.tensors})
    }
}

// One manual, direct order. Membership in V1 is measured separately. No
// autonomous choices, turn transitions or policy calls run on a fork.
struct Branch<'a> {
    game: Game,
    turn: TurnState,
    cfg: &'a EnvConfig,
}

impl<'a> Branch<'a> {
    fn new(cut: &Cut, cfg: &'a EnvConfig) -> Self {
        Self {
            game: (*cut.game).clone(),
            turn: cut.turn.clone(),
            cfg,
        }
    }
    fn order(&mut self, action: &Action) -> Value {
        assert_eq!((self.game.current, self.game.turn), (SEAT, 137));
        assert!(!self.game.is_finished() && self.turn.orders < self.cfg.order_cap);
        let before = stamp(&self.game);
        let view = self.game.player_decision_view(SEAT).legal_actions(SEAT);
        let menu = reachable(&self.game, &self.turn, self.cfg);
        let pos = self.game.log.len();
        let error = self.game.apply(SEAT, action).err();
        self.turn.orders += 1;
        if error.is_some() {
            self.turn.refused.push(action.clone());
        } else if let Action::Produce { city, .. } = action {
            self.turn.produced.push(*city);
        }
        let logged = self.game.log.since(pos).next();
        let after = stamp(&self.game);
        if error.is_none() {
            assert_eq!(self.game.log.len(), pos + 1);
            assert_eq!(logged, Some(&(SEAT, action.clone())));
        } else {
            assert_eq!(before, after);
        }
        // Preserve the typed serde order before going through json! (which sorts keys).
        let wire = logged.map(|entry| serde_json::to_string(entry).unwrap());
        json!({"action":action,"before":before,"after":after,"error":error,"logged":logged,"wire":wire,
               "view":view,"menu":menu})
    }
    fn stale(&self, action: &Action) -> Value {
        let Action::Attack { unit, .. } = action else {
            unreachable!()
        };
        assert!(!self.game.units.contains_key(unit));
        let mut fork = Self {
            game: self.game.clone(),
            turn: self.turn.clone(),
            cfg: self.cfg,
        };
        let attempt = fork.order(action);
        assert!(attempt["error"].is_string());
        attempt
    }
    fn strike(&mut self, actor: u32, projected: &Action, defender: u32) -> Value {
        let Action::Attack { target, .. } = *projected else {
            unreachable!()
        };
        let participants = |g: &Game| {
            let unit = |id| {
                g.units
                    .get(&id)
                    .map(|u| json!([u.id, u.owner, u.kind, u.pos, u.hp]))
            };
            json!({"attacker":unit(actor),"defender":unit(defender)})
        };
        let before = participants(&self.game);
        let occupants = self.game.unit_ids_at(target).to_vec();
        let visible = self.game.player_visibility(SEAT).contains(&target);
        let action = Action::Attack {
            unit: actor,
            target,
        };
        let strike = strike_witness(&self.game, SEAT, &action).unwrap();
        let mut result = self.order(&action);
        result["strike"] = strike;
        result["units_before"] = before;
        result["units_after"] = participants(&self.game);
        result["visible"] = json!(visible);
        result["occupants"] = json!(occupants);
        result
    }
}

// Reproduce the original M orders, including the three successes between
// the city 16 requests. Record a blocked intervention without substituting a
// different continuation. The city 41 purchase and attack have the same cut.
fn trial(cuts: &[Cut], cfg: &EnvConfig, buy: &Action, attack: &Action, defender: u32) -> Value {
    let first = cuts.first().unwrap();
    let last = cuts.last().unwrap();
    let historic = faith::probe(&first.game, SEAT, buy).unwrap();
    let mut baseline = Branch::new(first, cfg);
    let mut enabled = Branch::new(first, cfg);
    let adopt = enabled.order(&Action::Government {
        government: Name::new("theocracy"),
    });
    assert!(adopt["error"].is_null());
    let prior = enabled.game.units.clone();
    let balance = enabled.game.players[SEAT].faith;
    let purchase = enabled.order(buy);
    let paid = balance - enabled.game.players[SEAT].faith;
    assert!(purchase["error"].is_null());
    let births: Vec<_> = enabled
        .game
        .player_unit_ids(SEAT)
        .into_iter()
        .filter(|id| !prior.contains_key(id))
        .collect();
    let [id] = births[..] else {
        panic!("no unique owned birth")
    };
    let born = &enabled.game.units[&id];
    let birth = json!({"id":id,"kind":born.kind,"formation":born.formation,"owner":born.owner,
                     "pos":born.pos,"moves":born.moves_left});
    assert_eq!(birth, historic["enabled"]["births"][0]);
    assert_eq!(json!(paid), historic["enabled"]["paid"]);
    let mut bridge = Vec::new();
    let mut blocked = false;
    for pair in cuts.windows(2) {
        let (here, next) = (&pair[0], &pair[1]);
        assert_eq!(next.game.log.len(), here.game.log.len() + 1);
        let (seat, action) = next.game.log.since(here.game.log.len()).next().unwrap();
        assert_eq!(*seat, SEAT);
        let index = here.menu.iter().position(|a| a == action).unwrap();
        let original = baseline.order(action);
        assert!(original["error"].is_null());
        assert_eq!(original["menu"], json!(here.menu));
        assert_eq!(
            state(&Fingerprint::of(&baseline.game, SEAT)),
            next.witness()["state"]
        );
        assert_eq!(baseline.turn, next.turn);
        let alternative = if blocked {
            Value::Null
        } else {
            let record = enabled.order(action);
            blocked = record["error"].is_string();
            record
        };
        bridge.push(json!({"index":index,"original":original,"alternative":alternative}));
    }
    let control = baseline.stale(attack);
    let (stale, actual) = if blocked {
        (Value::Null, Value::Null)
    } else {
        (enabled.stale(attack), enabled.strike(id, attack, defender))
    };
    json!({"historic":historic,"buy":buy,"planned":attack,"adopt":adopt,"purchase":purchase,
           "paid":paid,"birth":birth,"bridge":bridge,"control":control,"stale":stale,
           "actual":actual,"baseline_end":last.witness()})
}

#[test]
#[ignore = "one new dev use on the historical case, coordinator reservation required"]
fn matched_historical_attack() -> Result<()> {
    let root = PathBuf::from(env::var_os("AV2_FAITH_ROOT").ok_or("missing campaign")?);
    let build = BuildStamp::current()?;
    build.validate()?;
    let split = Split::load_campaign(&root)?;
    assert_eq!(split.confirmation.state, "HOLD");
    assert_eq!(split.commitment()?, SPLIT);
    assert_eq!(build.profile, "release");
    let ledger = fs::read_to_string(root.join("ledger.jsonl"))?;
    let entry: Value = serde_json::from_str(ledger.lines().last().ok_or("missing reservation")?)?;
    assert!(reserved(&entry, &build.binary_sha256));
    let key = CaseKey {
        study: Study::C,
        seed: SEED,
        seat: SEAT,
        fog_honest: true,
        replicate: 0,
        opponent_seed_salt: 0,
        opp: Basic,
        free_cities: Basic,
        max_turns: 250,
    };
    key.authorize(&split)?;
    let cfg = key.config(&design(Study::C, 250))?;
    let mut teacher = Teacher::new(SEAT, true, Settings::legacy())?;
    let mut env = Env::try_new(
        cfg.clone(),
        domination_profile(Default::default(), Default::default()),
    )?;
    env.set_trace(true);
    let mut cuts = Vec::new();
    let mut trials = Vec::new();
    let mut out = fs::File::create_new(root.join("attack.json"))?;
    eprintln!("av2_faith_attack start {SEED} {SEAT}");
    let mut status = env.try_reset(SEED)?;
    while status.seat == Some(SEAT) {
        let start = teacher.coverage.decisions;
        let report = teacher.play_turn(&mut env, &mut status, |_, events| {
            for event in events {
                Cut::capture(event, &cfg, &mut cuts)?;
            }
            Ok(())
        })?;
        if report.turn == 137 {
            assert_eq!(cuts.len(), 4);
            assert_eq!(report.plans, 1);
            let request = |offset, decision: u32| {
                let d = report.ledger.iter().find(|r| r.offset == offset).unwrap();
                assert_eq!(d.status, "unoffered");
                // Expansions and refusals each consume one decision per submitted index.
                let n = report
                    .attempts
                    .iter()
                    .filter(|a| a.selection.offset < offset)
                    .count();
                assert_eq!(start + n as u64, u64::from(decision));
                &d.action
            };
            for (start, buy, attack, defender) in [(0, 16, 28, 36), (3, 31, 35, 37)] {
                trials.push(trial(
                    &cuts[start..],
                    &cfg,
                    request(buy, FIRST + start as u32),
                    request(attack, LAST),
                    defender,
                ));
            }
        }
    }
    assert!(status.terminated && !status.truncated);
    assert_eq!(trials.len(), 2);
    let terminal = stamp(env.game());
    assert_eq!(terminal["game"], "fnv1a64:ebee03e3abb1cacd");
    assert_eq!(terminal["log"], "fnv1a64:04ac4f23b61c6397");
    let evidence = json!({"schema":"task29.faith-attack/1","build":build,"key":key,
        "reference":RUN,"reservation":entry["id"],"split_sha256":SPLIT,"terminal":terminal,
        "cuts":cuts.iter().map(Cut::witness).collect::<Vec<_>>(),"trials":trials});
    serde_json::to_writer(&mut out, &evidence)?;
    out.write_all(b"\n")?;
    out.sync_all()?;
    Ok(())
}
