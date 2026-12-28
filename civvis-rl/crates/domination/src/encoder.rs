//! C6 observations. The menu and encoder share a single redacted board.
//! Even CIVVIS's stock feature extractors run on that board.

use civvis::action_space::{
    acting_unit, features_with_context, target_tile, FeatureContext, FEATURE_WIDTH,
};
use civvis::game::{Action, Game, Item};
use civvis::hex::{axial_to_offset, canon, offset_to_axial};
use civvis::obs_tensor::{obs_tensor, ObsTensor, MAX_RIVALS};
use civvis::rules::UnitSpec;
use civvis::Pos;
use civvis_env::config::EnvConfig;
use civvis_env::plugin::{DecisionCtx, Encoder, ObsRowMut, ObsSpec};

mod payload;

pub use payload::production_label;

const FEAT_DIM: usize = FEATURE_WIDTH + 8;
const EMPIRE: usize = 15;
const STOCK_GLOBAL: usize = EMPIRE + 4 * MAX_RIVALS;

#[derive(Clone, Copy, Debug, Default)]
pub struct DominationEncoder;

impl Encoder for DominationEncoder {
    fn wants_view(&self) -> bool {
        true
    }

    fn spec(&self, cfg: &EnvConfig) -> ObsSpec {
        ObsSpec {
            planes: 41,
            height: cfg.height as usize,
            width: cfg.width as usize,
            global: STOCK_GLOBAL + 5,
            feat_dim: FEAT_DIM,
            cand_vocab_size: self.cand_vocab().len(),
        }
    }

    fn cand_vocab(&self) -> &[String] {
        payload::vocab()
    }

    fn encode(&self, ctx: &DecisionCtx<'_>, cands: &[Action], row: ObsRowMut<'_>) {
        let view = ctx
            .view
            .expect("DominationEncoder requires a player decision view");
        // Share CIVVIS's yield computations across all production alternatives.
        let _memo = view.query_memo();
        let stock = obs_tensor(view, ctx.seat);
        write_globals(view, ctx, &stock, row.global);
        write_spatial(view, ctx.seat, &stock, row.spatial);
        write_candidates(view, ctx.seat, cands, row);
    }
}

// Keep the native tensor's slot order, including slots we have to mask.
// DeclareWar uses these same indices.
fn rivals(view: &Game, seat: usize) -> impl Iterator<Item = usize> + '_ {
    view.players
        .iter()
        .filter(move |p| p.id != seat && !p.is_minor && !p.is_barbarian)
        .map(|p| p.id)
}

fn write_globals(view: &Game, ctx: &DecisionCtx<'_>, stock: &ObsTensor, out: &mut [f32]) {
    let seat = ctx.seat;
    out[..STOCK_GLOBAL].copy_from_slice(&stock.global);
    for (slot, other) in out[EMPIRE..STOCK_GLOBAL]
        .chunks_exact_mut(4)
        .zip(rivals(view, seat))
    {
        if !view.has_met(seat, other) {
            slot.fill(0.);
        }
    }

    let mut pending = false;
    let mut own = false;
    let mut captured = 0;
    for city in view.cities.values().filter(|city| city.owner == seat) {
        pending |= city.captured_from.is_some();
        if city.is_capital {
            if city.original_owner == seat {
                own = true;
            } else {
                captured += 1;
            }
        }
    }
    out[STOCK_GLOBAL..].copy_from_slice(&[
        ctx.turn.orders as f32 / ctx.cfg.order_cap.max(1) as f32,
        ctx.turn.refused.len() as f32 / 16.,
        f32::from(pending),
        f32::from(own),
        captured as f32 / rivals(view, seat).count().max(1) as f32,
    ]);
}

fn row_col(pos: Pos, width: i32) -> [i32; 2] {
    let (q, r) = canon(pos, width);
    let (col, row) = axial_to_offset(q, r);
    [row, col]
}

/// (own plane, enemy plane) for the three tracked military roles.
fn role_planes(spec: &UnitSpec) -> Option<(usize, usize)> {
    match spec.promotion_class.as_str() {
        "melee" | "anti_cavalry" | "light_cavalry" | "heavy_cavalry" | "naval_melee"
        | "naval_raider" => Some((25, 32)),
        "ranged" | "naval_ranged" => Some((26, 33)),
        "siege" => Some((27, 34)),
        _ if spec.class == "support" => Some((27, 34)),
        _ => None,
    }
}

/// Mirror the pin's `player_decision_view_inner` for foreign unit copies
/// outside the live roster, including projected combat results.
pub fn redact_rival(unit: &mut civvis::game::Unit) {
    unit.damage_dealt = 0;
    unit.production_cost = 0.0;
    unit.xp_bonus_pct = 0.0;
    unit.free_upkeep = false;
    unit.extra_first_promotion = false;
    unit.linked_to = None;
    unit.levied_from = None;
    unit.levied_until = 0;
}

fn write_spatial(view: &Game, seat: usize, stock: &ObsTensor, out: &mut [f32]) {
    let width = stock.width as usize;
    let area = width * stock.height as usize;
    out[..stock.data.len()].copy_from_slice(&stock.data);
    out[18 * area..19 * area].fill(0.);
    out[stock.data.len()..].fill(0.);

    let index = |pos| {
        let [row, col] = row_col(pos, stock.width);
        row as usize * width + col as usize
    };
    // The first two stock planes already contain the exact visibility
    // and exploration masks. Reuse them without a second visibility sweep.
    let visible = |i: usize| stock.data[i] != 0.;
    let mut put = |plane: usize, i: usize, value: f32| {
        let cell = &mut out[plane * area + i];
        *cell = cell.max(value);
    };
    for city in view.cities.values() {
        let i = index(city.pos);
        put(18, i, (city.hp as f32 / 200.).clamp(0., 1.));
        put(
            35,
            i,
            city.wall_hp as f32 / view.city_max_wall_hp(city).max(1) as f32,
        );
        put(36, i, f32::from(city.is_capital));
    }

    for unit in view.units.values() {
        let i = index(unit.pos);
        let spec = &view.rules.units[unit.kind];
        let mine = unit.owner == seat;
        if mine {
            match unit.kind.as_str() {
                "settler" => put(28, i, 1.),
                "builder" => put(29, i, 1.),
                _ => {}
            }
            // CIVVIS's dynamic unit_max_moves is crate-private. Use the
            // ruleset's full allowance, saturating temporary movement bonuses.
            put(
                30,
                i,
                (unit.moves_left / spec.moves.max(1.)).clamp(0., 1.) as f32,
            );
        } else if !visible(i)
            || !view.is_at_war(seat, unit.owner)
            || !view.unit_visible_to(unit.id, seat)
        {
            continue;
        }
        if let Some((own, enemy)) = role_planes(spec) {
            put(
                if mine { own } else { enemy },
                i,
                view.unit_strength(unit, false) as f32 / 100.,
            );
        }
    }

    let player = &view.players[seat];
    let age = |seen| view.turn.saturating_sub(seen).min(20) as f32 / 20.;
    for (i, &explored) in stock.data[area..2 * area].iter().enumerate() {
        if explored != 0. && !visible(i) {
            let pos = offset_to_axial((i % width) as i32, (i / width) as i32);
            put(37, i, age(player.remembered_tiles.seen_turn(&pos)));
        }
    }
    for &pos in &player.turn_visible {
        let i = index(pos);
        if !visible(i) {
            put(38, i, 1.);
        }
    }
    for city in player.remembered_cities.values() {
        let i = index(city.pos);
        if !visible(i) {
            put(39, i, age(city.seen_turn));
        }
    }
    for unit in player.turn_units.values() {
        let i = index(unit.pos);
        if !visible(i)
            && view.rules.units[unit.kind].class == "military"
            && view.is_at_war(seat, unit.owner)
        {
            // The live roster is redacted by CIVVIS. Its remembered
            // sightings are complete clones, including private levy
            // metadata that can alter combat strength. Never mutate the
            // stored sighting or consult the rival's current unit.
            let mut public = unit.clone();
            redact_rival(&mut public);
            put(40, i, view.unit_strength(&public, false) as f32 / 100.);
        }
    }
}

fn placement(item: &Item) -> Option<Pos> {
    match *item {
        Item::District { pos, .. } | Item::Wonder { pos, .. } | Item::Repair { pos, .. } => {
            Some(pos)
        }
        _ => None,
    }
}

fn source(view: &Game, action: &Action) -> Option<Pos> {
    match *action {
        Action::Produce { city, .. }
        | Action::CityStrike { city, .. }
        | Action::KeepCity { city }
        | Action::RazeCity { city }
        | Action::LiberateCity { city } => Some(view.cities[&city].pos),
        _ => acting_unit(action).map(|unit| view.units[&unit].pos),
    }
}

fn write_candidates(view: &Game, seat: usize, cands: &[Action], row: ObsRowMut<'_>) {
    let count = cands.len();
    row.cand_id[count..].fill(-1);
    row.cand_feats[count * FEAT_DIM..].fill(0.);
    row.cand_tiles[count * 4..].fill(-1);
    if count == 0 {
        return;
    }
    let width = view.map.width;
    let area = (view.map.height * width) as usize;
    let context = FeatureContext::new(view, seat, &[]);
    let coords = |pos: Option<Pos>| pos.map_or([-1; 2], |p| row_col(p, width));
    for (i, action) in cands.iter().enumerate() {
        let (id, summary) = payload::encode(view, seat, action);
        row.cand_id[i] = id;
        let feats = &mut row.cand_feats[i * FEAT_DIM..(i + 1) * FEAT_DIM];
        feats[..FEATURE_WIDTH]
            .copy_from_slice(&features_with_context(view, seat, action, &context));
        feats[FEATURE_WIDTH..].copy_from_slice(&summary);

        let src = coords(source(view, action));
        let dst = match action {
            Action::Produce { item, .. } => placement(item),
            _ => None,
        }
        .or_else(|| target_tile(view, action));
        let tiles = &mut row.cand_tiles[i * 4..(i + 1) * 4];
        tiles[..2].copy_from_slice(&src);
        tiles[2..].copy_from_slice(&coords(dst));
        // Only attacks that survived filtering and truncation count.
        if matches!(
            action,
            Action::Attack { .. } | Action::Ranged { .. } | Action::CityStrike { .. }
        ) {
            let [r, c] = src;
            row.spatial[31 * area + r as usize * width as usize + c as usize] = 1.;
        }
    }
}
