//! Read-only engineering observer. It runs on the driver's recorded attempts,
//! never on the decision path or the teacher's private planning copy.
use super::{
    fingerprint, Action, CaseKey, Design, Event, Game, Report, Result, SeatKind, Study, View,
    HORIZON, SEEDS,
};
use civvis::Pos;
use serde_json::{json, Value};
use std::{fs::File, io::Write, path::PathBuf};

pub fn founding_case(key: &CaseKey, d: &Design) -> bool {
    d.study == Study::Engineering
        && d.variant == "M-V-0-checkpoint"
        && d.config.max_turns == HORIZON
        && d.executor == "V"
        && key.study == Study::Engineering
        && key.max_turns == HORIZON
        && SEEDS.contains(&key.seed)
        && key.seat < 2
        && key.fog_honest
        && key.opp == SeatKind::Basic
        && key.free_cities == SeatKind::Basic
        && key.replicate == 0
        && key.opponent_seed_salt == 0
}

pub(super) struct Founding {
    output: PathBuf,
    path: Vec<Value>,
    projection: Option<Box<Game>>,
    panels: Option<Value>,
    wrap: Option<Value>,
    closing: Option<Value>,
}

impl Founding {
    pub(super) fn requested(key: &CaseKey, d: &Design) -> Option<Self> {
        if !founding_case(key, d) {
            return None;
        }
        let root = PathBuf::from(std::env::var_os("AV2_FOUNDING_DIR")?);
        Some(Self {
            output: root.join(format!("{}-{}.jsonl", key.seed, key.seat)),
            path: Vec::new(),
            projection: None,
            panels: None,
            wrap: None,
            closing: None,
        })
    }

    pub(super) fn observe(&mut self, event: &Event, before: &Game, after: &Game) -> Result<()> {
        if self.panels.is_some() || event.index.is_none() {
            return Ok(());
        }
        let seat = event.key.seat;
        if event.seat != seat
            || before.max_turns != HORIZON
            || after.max_turns != HORIZON
            || event.refused != Some(false)
            || event.plan != Some(1)
        {
            return Err("unexpected three-turn opening".into());
        }
        let action = event.action.as_ref().ok_or("missing indexed order")?;
        let menu = &event
            .resources
            .iter()
            .find(|r| r.field == "offered_prefix")
            .ok_or("missing founding menu")?
            .before;
        self.path.push(
            json!({"turn":event.turn, "action":action, "index":event.index,
            "prefix_len":event.prefix_len, "source":event.source, "menu":menu,
            "before":event.before, "after":event.after}),
        );
        if *action == Action::EndTurn {
            self.projection = None;
            if (event.key.seed, seat, before.turn) == (100_123, 1, 1) {
                self.wrap = Some(first_wrap(before, after)?);
            }
        } else {
            let projected = self
                .projection
                .get_or_insert_with(|| Box::new(View::observe(before, seat).game().clone()));
            if projected.turn != before.turn {
                return Err("missing indexed opening closure".into());
            }
            projected.apply(seat, action)?;
            if matches!(action, Action::FoundCity { .. }) {
                self.panels = Some(founding_panels(after, projected, seat));
                self.projection = None;
            }
        }
        Ok(())
    }

    pub(super) fn report(&mut self, report: &Report) {
        if self.panels.is_some() && self.closing.is_none() {
            self.closing = Some(json!({"path":self.path,"panels":self.panels,
                "closing":report.ledger,"rollbacks":report.rollbacks,"commits":report.commits}));
        }
    }

    pub(super) fn write(self, key: &CaseKey) -> Result<()> {
        let record = json!({"seed":key.seed, "seat":key.seat, "max_turns":key.max_turns,
            "evidence":self.closing.ok_or("missing three-turn founding")?, "wrap":self.wrap});
        let mut file = File::create_new(self.output)?;
        writeln!(file, "av2_horizon case {record}")?;
        file.sync_all()?;
        Ok(())
    }
}

fn sites(game: &Game) -> Vec<Pos> {
    let mut pos: Vec<_> = game
        .map
        .tiles
        .iter()
        .filter_map(|(&p, t)| {
            t.improvement
                .is_some_and(|i| i.as_str() == "meteor_goody")
                .then_some(p)
        })
        .collect();
    pos.sort();
    pos
}

fn state(g: &Game) -> Value {
    json!({"turn":g.turn,"seat":g.current,"cap":g.max_turns,"stamp":fingerprint(g,1),
           "strikes":g.meteor_strikes,"sites":sites(g)})
}

// Replay only the existing T1 close. Retain the raw results before making
// either the normalization or the meteor-only intervention on a scratch copy.
fn first_wrap(before: &Game, after: &Game) -> Result<Value> {
    let mut control = before.clone();
    control.apply(1, &Action::EndTurn)?;
    let mut long = before.clone();
    long.max_turns = 250;
    let long_before = state(&long);
    long.apply(1, &Action::EndTurn)?;
    let long_after = state(&long);
    long.max_turns = HORIZON;
    let normalized = state(&long);
    long.meteor_strikes = after.meteor_strikes;
    // Only add a missing meteor on a previously empty tile. Other
    // environmental changes remain visible as residual disagreements.
    for p in sites(after) {
        let tile = long.map.tiles.get_mut(&p).ok_or("absent meteor tile")?;
        if tile.improvement.is_none() {
            tile.improvement = after.map.tiles[&p].improvement;
        }
    }
    Ok(
        json!({"before":state(before), "actual":state(after),"replay":state(&control),
        "long_before":long_before,"long_after":long_after,"normalized":normalized,
        "meteor":state(&long)}),
    )
}

fn yields(g: &Game, id: u32) -> Value {
    json!({"city":id, "pos":g.cities[&id].pos, "total":g.city_yields(id),
           "model":g.city_yields_model(id), "ledger":g.city_yield_ledger(id),
           "adjustment":g.observed_city_yield_adjustments.get(&id)})
}

fn compare(g: &Game, seat: usize, id: u32) -> Value {
    let view = View::observe(g, seat);
    json!({"native":yields(g,id), "public":yields(view.game(),id)})
}

pub fn founding_panels(g: &Game, projection: &Game, seat: usize) -> Value {
    let [city]: [u32; 1] = g.player_city_ids(seat).try_into().unwrap();
    let [handle]: [u32; 1] = projection.player_city_ids(seat).try_into().unwrap();
    let view = View::observe(g, seat);
    let mut candidates = vec![];
    let mut cleared = g.clone();
    for &pos in &g.cities[&city].owned_tiles {
        let Some(resource) = g.map.tiles[&pos].resource else {
            continue;
        };
        if g.resource_visible_to(seat, resource.as_str()) {
            continue;
        }
        assert_eq!(view.game().map.tiles[&pos].resource, None);
        cleared.map.tiles.get_mut(&pos).unwrap().resource = None;
        candidates.push((pos, resource));
    }
    candidates.sort();
    let mut restored = Vec::new();
    for &(pos, resource) in &candidates {
        let mut alone = cleared.clone();
        alone.map.tiles.get_mut(&pos).unwrap().resource = Some(resource);
        let mut without = g.clone();
        without.map.tiles.get_mut(&pos).unwrap().resource = None;
        restored.push(json!({"pos":pos,"resource":resource,
          "tile":g.modeled_tile_yields(pos), "bare_tile":cleared.modeled_tile_yields(pos),
          "alone":compare(&alone,seat,city), "without":compare(&without,seat,city)}));
    }
    json!({"projected":yields(projection,handle), "baseline":compare(g,seat,city),
           "cleared":compare(&cleared,seat,city), "candidates":restored})
}
