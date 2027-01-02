//! Task 16 replay with the four historical view menus and optional shadow trace.
use std::collections::BTreeMap;
use std::hash::{DefaultHasher, Hasher};
use std::sync::Arc;

use civvis::action_space::kind_name;
use civvis::ai::Ai;
use civvis::game::{Action, ActionFamilies, Game};
use civvis::Pos;
use civvis_domination::encoder::production_label;
use civvis_domination::menu::{domination_profile, menu_families, DominationMenu, MENU_KINDS};
use civvis_env::config::EnvConfig;
use civvis_env::env::{Env, Status};
use civvis_env::plugin::{DecisionCtx, MenuOutcome, MenuSource};
use serde::Serialize;
use serde_json::{json, Value};

// baseline.py stages BASE's private C7 sorter beside this source.
#[allow(dead_code)]
#[path = "order.rs"]
mod order;

#[derive(Clone, Copy, PartialEq)]
pub enum Menu {
    Original,
    Purchases,
    Policies,
    Extended,
}

impl Menu {
    pub fn parse(arm: &str) -> Self {
        match arm {
            "trace" => Self::Original,
            "units+buildings+trace" => Self::Purchases,
            "units+buildings+policy+noauto+trace" => Self::Policies,
            "units+buildings+policy+noauto+routes+govs+land+formation+trace" => Self::Extended,
            _ => panic!("unregistered menu"),
        }
    }

    fn policy(self) -> bool {
        matches!(self, Self::Policies | Self::Extended)
    }

    fn extra(self, action: &Action) -> bool {
        match kind_name(action) {
            "buy" | "buy_building" => true,
            "government" | "slot_policy" | "unslot_policy" => self.policy(),
            "trade_route" | "buy_plot" | "combine_units" | "link_units" | "unlink_units"
            | "appoint_governor" | "promote_governor" | "reassign_governor" => {
                self == Self::Extended
            }
            _ => false,
        }
    }

    pub fn play(
        self,
        cfg: EnvConfig,
        seed: u64,
        seat: usize,
        witness: bool,
        detail: bool,
    ) -> Value {
        let mut base = DominationMenu::default();
        if self.policy() {
            base.autopilot.clear();
        }
        let mut profile = domination_profile(base.clone(), Default::default());
        if self != Self::Original {
            profile.menu = Arc::new(Append { base, menu: self });
        }
        let mut env = Env::try_new(cfg, profile).unwrap();
        let status = env.try_reset(seed).unwrap();
        let mut replay = Replay {
            env,
            status,
            coverage: Coverage::default(),
            counters: Counters::default(),
            menus: witness.then(DefaultHasher::new),
        };
        let mut planner = super::teacher();
        while replay.status.seat == Some(seat) {
            let mut fork = planner.fork().unwrap();
            replay.turn(fork.as_mut(), seat, detail);
            planner = fork;
        }
        assert!(replay.status.terminated && !replay.status.truncated);
        let mut row = super::outcome(
            replay.env.game(),
            seat,
            replay.status.outcomes.unwrap()[seat].code,
        );
        row["coverage"] = json!(replay.coverage);
        row["diagnostic"] = json!(replay.counters);
        if let Some(hash) = replay.menus {
            row["hashes"]["menu"] = json!(hash.finish());
        }
        row
    }
}

struct Append {
    base: DominationMenu,
    menu: Menu,
}

impl MenuSource for Append {
    fn wants_view(&self) -> bool {
        true
    }
    fn auto_single(&self) -> bool {
        self.base.auto_single()
    }

    fn auto_actions(&self, ctx: &DecisionCtx<'_>) -> Vec<Action> {
        self.base.auto_actions(ctx)
    }

    fn candidates(&self, ctx: &DecisionCtx<'_>, out: &mut Vec<Action>) -> MenuOutcome {
        let view = ctx.view.unwrap();
        let mut families = menu_families();
        if self.menu.policy() {
            families = families | ActionFamilies::EMPIRE;
        }
        if self.menu == Menu::Extended {
            families = families | ActionFamilies::FORMATIONS;
        }
        *out = view.legal_actions_within(ctx.seat, families);
        out.retain(|a| !ctx.turn.refused.contains(a));
        if ctx.turn.orders >= ctx.cfg.order_cap && out.last() == Some(&Action::EndTurn) {
            out.clear();
            out.push(Action::EndTurn);
            return MenuOutcome::Ready;
        }
        // Preserve simulator order for the suffix. Never send additions to C7.
        let mut extra = Vec::new();
        out.retain(|a| {
            if self.menu.extra(a) {
                extra.push(a.clone());
                false
            } else {
                true
            }
        });
        let allowed = |a: &Action| match a {
            Action::Produce { city, item } => {
                !ctx.turn.produced.contains(city)
                    && ctx.game.cities[city].queue.first() != Some(item)
            }
            _ => MENU_KINDS.contains(&kind_name(a)),
        };
        if out.iter().any(allowed) {
            out.retain(allowed);
        }
        order::sort(out, view.map.width);
        out.extend(extra);
        MenuOutcome::Ready
    }
}

// Keep original coverage separate for exact equality with every legacy field.
#[derive(Default, Serialize)]
struct Coverage {
    requested: BTreeMap<&'static str, u32>,
    covered: BTreeMap<&'static str, u32>,
    produce: BTreeMap<&'static str, u32>,
    move_to_progress: u32,
    refusals: Vec<(u32, Action)>,
    decisions: u32,
    turns: u32,
    capture_fallbacks: u32,
}

#[derive(Default, Serialize)]
struct Counters {
    why: BTreeMap<String, u32>,
    atcap: u32,
    over: u32,
    max_len: usize,
    tails: u32,
    synthetic_ends: u32,
}

struct Replay {
    env: Env,
    status: Status,
    coverage: Coverage,
    counters: Counters,
    menus: Option<DefaultHasher>,
}

impl Replay {
    fn menu(&self, turn: u32) -> &[Action] {
        match self.env.decision() {
            Some(ctx) if ctx.turn.turn == turn => {
                let candidates = self.env.candidates();
                &candidates[..candidates.len().min(ctx.cfg.k_max)]
            }
            _ => &[],
        }
    }

    fn step(&mut self, index: usize) -> bool {
        let ctx = self.env.decision().unwrap();
        let turn = ctx.turn.turn;
        let candidates = self.env.candidates();
        self.counters.max_len = self.counters.max_len.max(candidates.len());
        self.counters.over += u32::from(candidates.len() > ctx.cfg.k_max);
        self.counters.atcap += u32::from(ctx.turn.orders + 1 == ctx.cfg.order_cap);
        if let Some(hash) = &mut self.menus {
            hash.write(&serde_json::to_vec(&(turn, index, candidates)).unwrap());
        }
        let action = candidates[index].clone();
        self.status = self.env.step(index).unwrap();
        self.coverage.decisions += 1;
        if self.status.refused {
            self.coverage.refusals.push((turn, action));
        }
        !self.status.refused
    }

    fn expand(&mut self, turn: u32, unit: u32, target: Pos) -> bool {
        let mut moved = false;
        loop {
            let game = self.env.game();
            let Some(piece) = game.units.get(&unit) else {
                break;
            };
            let distance = game.wdist(piece.pos, target);
            let next = self
                .menu(turn)
                .iter()
                .enumerate()
                .filter_map(|(index, a)| match *a {
                    Action::Move { unit: id, to } if id == unit => {
                        Some((game.wdist(to, target), index))
                    }
                    _ => None,
                })
                .min();
            let Some((_, index)) = next.filter(|(d, _)| *d < distance) else {
                break;
            };
            if !self.step(index) {
                break;
            }
            moved = true;
            if self
                .env
                .game()
                .units
                .get(&unit)
                .is_some_and(|u| u.pos == target)
            {
                self.coverage.move_to_progress += 1;
                return true;
            }
        }
        self.coverage.move_to_progress += u32::from(moved);
        false
    }

    // Preserve the archive's precedence, including "omitted" for non-base kinds.
    fn missing(&self, turn: u32, action: &Action) -> &'static str {
        let kind = kind_name(action);
        if !MENU_KINDS.contains(&kind) && kind != "move_to" {
            return "omitted";
        }
        if self.menu(turn).is_empty() {
            return "ended";
        }
        if self.env.candidates().contains(action) {
            return "past_k";
        }
        let ctx = self.env.decision().unwrap();
        match action {
            Action::Produce { city, item }
                if ctx
                    .game
                    .cities
                    .get(city)
                    .is_some_and(|c| c.queue.first() == Some(item)) =>
            {
                "already_queued"
            }
            Action::Produce { city, .. } if ctx.turn.produced.contains(city) => "second_production",
            Action::Move { unit, .. }
            | Action::MoveTo { unit, .. }
            | Action::Attack { unit, .. }
            | Action::Ranged { unit, .. }
            | Action::Fortify { unit }
            | Action::Improve { unit, .. }
            | Action::UpgradeUnit { unit } => match ctx.game.units.get(unit) {
                Some(u) if u.owner == ctx.seat => {
                    if u.moves_left <= 0.0 && kind != "upgrade_unit" {
                        "no_moves"
                    } else {
                        "other"
                    }
                }
                _ => "unit_missing",
            },
            _ => "other",
        }
    }

    fn replay(&mut self, turn: u32, action: &Action) {
        let kind = kind_name(action);
        *self.coverage.requested.entry(kind).or_default() += 1;
        if let Action::Produce { item, .. } = action {
            *self
                .coverage
                .produce
                .entry(production_label(item))
                .or_default() += 1;
        }
        let menu = self.menu(turn);
        let index = menu.iter().position(|a| a == action);
        self.counters.tails += u32::from(menu.is_empty());
        let (covered, why) = if let Some(index) = index {
            (self.step(index), "refused")
        } else {
            let why = self.missing(turn, action);
            let ok = matches!(*action, Action::MoveTo { unit, to } if self.expand(turn, unit, to));
            (ok, why)
        };
        if covered {
            *self.coverage.covered.entry(kind).or_default() += 1;
        } else {
            *self
                .counters
                .why
                .entry(format!("{kind}:{why}"))
                .or_default() += 1;
        }
    }

    fn turn(&mut self, teacher: &mut dyn Ai, seat: usize, detail: bool) {
        let mut proposal = self.env.game().clone();
        let turn = proposal.turn;
        let start = proposal.log.len();
        teacher.take_turn(&mut proposal, seat);
        self.coverage.turns += 1;
        let mut shadow = (detail && turn == 137).then(|| Shadow {
            game: self.env.game().clone(),
            purchases: BTreeMap::new(),
        });
        let mut requested_end = false;
        for (offset, (actor, action)) in proposal.log.since(start).enumerate() {
            if *actor != seat {
                continue;
            }
            if *action == Action::EndTurn {
                requested_end = true;
                break;
            }
            if let Some(trace) = &mut shadow {
                trace.observe(self, seat, offset, action);
            }
            // Still count the tail if an earlier step auto-advanced.
            self.replay(turn, action);
        }
        if let Some(first) = self.menu(turn).first() {
            if *first != Action::EndTurn {
                assert!(matches!(
                    first,
                    Action::KeepCity { .. } | Action::RazeCity { .. }
                ));
                self.coverage.capture_fallbacks += 1;
                assert!(self.step(0));
            }
        }
        if requested_end {
            self.replay(turn, &Action::EndTurn);
        } else if !self.menu(turn).is_empty() {
            assert_eq!(self.menu(turn)[0], Action::EndTurn);
            self.counters.synthetic_ends += 1;
            self.step(0);
        }
        assert!(self.menu(turn).is_empty());
    }
}

// Trace diagnostics never affect selection. The projection applies *logged*
// actions to a clone of the actual turn entry, not the planner's private state.
struct Shadow {
    game: Game,
    purchases: BTreeMap<u32, (&'static str, u32)>,
}

impl Shadow {
    fn observe(&mut self, replay: &Replay, seat: usize, offset: usize, action: &Action) {
        let real = replay.env.game();
        let before = self.game.player_unit_ids(seat);
        self.game
            .apply(seat, action)
            .expect("shadow prefix diverged");
        assert_eq!((real.turn, real.current), (137, seat), "stale trace board");
        let offered = replay.menu(137).contains(action);
        let mut event = json!({
            "seed": real.seed, "seat": seat, "turn": 137, "offset": offset,
            "request": action, "offered": offered, "actual_turn": real.turn,
            "projected_government": self.game.players[seat].government,
            "actual_government": real.players[seat].government,
        });
        let line = match action {
            Action::Buy {
                unit,
                city,
                currency,
                ..
            } => {
                let test = real.clone().apply(seat, action);
                let ids: Vec<_> = self
                    .game
                    .player_unit_ids(seat)
                    .into_iter()
                    .filter(|id| !before.contains(id) && self.game.units[id].kind == *unit)
                    .collect();
                for id in &ids {
                    self.purchases.insert(*id, (unit.as_str(), *city));
                }
                event["projected_births"] = json!(ids);
                event["actual_probe"] = json!(test);
                format!("T137: buy {} in {city} with {currency}, shadow government {:?}, real {:?}, legal on real board {test:?}, menu includes order {offered}",
                    unit.as_str(), self.game.players[seat].government, real.players[seat].government)
            }
            Action::Move { unit, .. }
            | Action::Attack { unit, .. }
            | Action::Ranged { unit, .. }
            | Action::Improve { unit, .. }
            | Action::Fortify { unit }
                if !real.units.contains_key(unit) =>
            {
                let Some((kind, city)) = self.purchases.get(unit) else {
                    return;
                };
                assert!(!offered, "missing actor was offered in the menu");
                event["actual_actor_present"] = json!(false);
                format!("T137 bought {kind} id {unit} city {city}, then {action:?} absent in menu")
            }
            _ => return,
        };
        event["line"] = json!(line);
        eprintln!("{event}");
    }
}
