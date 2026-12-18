//! The manifest's element at index i describes candidate ID i + 1.
//! Placement is encoded by cand_tiles and never changes the payload ID.

use std::sync::LazyLock;

use civvis::game::{Action, City, Game, Item};
use civvis::name::Name;
use civvis::rules::Rules;

use super::{placement, rivals};

// Derived order groups payloads by variant, then by Name's lexical Ord.
// Never assign IDs by the order in which the engine interned names.
#[derive(Clone, Copy, Debug, Eq, Ord, PartialEq, PartialOrd)]
enum Payload {
    Unit(Name),
    Formation(Name, u8),
    Building(Name),
    District(Name),
    Wonder(Name),
    Repair(Name),
    Project(Name),
    Product(Name),
    Research(Name),
    Civic(Name),
    Improve(Name),
    Promote(Name),
    DeclareWar(usize),
}

impl Payload {
    fn index(self) -> usize {
        VOCAB
            .keys
            .binary_search(&self)
            .unwrap_or_else(|_| panic!("payload outside the C6 vocabulary: {self:?}"))
    }

    fn item(item: &Item) -> Self {
        match *item {
            Item::Unit { unit } => Self::Unit(unit),
            Item::Formation { unit, formation } => Self::Formation(unit, formation),
            Item::Building { building } => Self::Building(building),
            Item::District { district, .. } => Self::District(district),
            Item::Wonder { wonder, .. } => Self::Wonder(wonder),
            Item::Repair { repair, .. } => Self::Repair(repair),
            Item::Project { project } => Self::Project(project),
            Item::Product { product } => Self::Product(product),
        }
    }

    // Reuse CIVVIS's item_progress_key prefixes for production.
    fn label(&self) -> String {
        match self {
            Self::Unit(n) => format!("unit:{n}"),
            Self::Formation(n, tier) => format!("formation:{n}:{tier}"),
            Self::Building(n) => format!("building:{n}"),
            Self::District(n) => format!("district:{n}"),
            Self::Wonder(n) => format!("wonder:{n}"),
            Self::Repair(n) => format!("repair:{n}"),
            Self::Project(n) => format!("project:{n}"),
            Self::Product(n) => format!("product:{n}"),
            Self::Research(n) => format!("research:{n}"),
            Self::Civic(n) => format!("civic:{n}"),
            Self::Improve(n) => format!("improve:{n}"),
            Self::Promote(n) => format!("promote:{n}"),
            Self::DeclareWar(slot) => format!("declare_war:{slot}"),
        }
    }
}

struct Vocabulary {
    keys: Vec<Payload>,
    labels: Vec<String>,
}

static VOCAB: LazyLock<Vocabulary> = LazyLock::new(|| {
    use Payload::*;
    let rules = Rules::shared();
    let mut keys = Vec::new();
    for &unit in rules.units.keys() {
        keys.extend([Unit(unit), Formation(unit, 1), Formation(unit, 2)]);
    }
    keys.extend(rules.buildings.keys().copied().map(Building));
    keys.extend(rules.districts.keys().copied().map(District));
    keys.extend(rules.wonders.keys().copied().map(Wonder));
    keys.extend(rules.buildings.keys().copied().map(Repair));
    keys.push(Repair(Name::new("district")));
    keys.extend(rules.projects.keys().copied().map(Project));
    keys.extend(rules.resources.keys().copied().map(Product));
    keys.extend(rules.techs.keys().copied().map(Research));
    keys.extend(rules.civics.keys().copied().map(Civic));
    keys.extend(rules.improvements.keys().copied().map(Improve));
    let operations = [
        "chop_rainforest",
        "chop_woods",
        "clear_marsh",
        "harvest_resource",
        "plant_woods",
    ];
    keys.extend(operations.map(Name::new).map(Improve));
    keys.extend(rules.promotions.keys().copied().map(Promote));
    // First seven slots match the major-rival globals. Reserve further slots
    // for larger rosters up to C6's 128 nonnegative int8 seats minus oneself.
    keys.extend((0..i8::MAX as usize).map(DeclareWar));
    keys.sort_unstable();
    keys.dedup();
    let labels = keys.iter().map(Payload::label).collect();
    Vocabulary { keys, labels }
});

pub(super) fn vocab() -> &'static [String] {
    &VOCAB.labels
}

/// The manifest label for a ruleset item, independent of its placement.
/// Teacher statistics use the same names as the learner's vocabulary.
pub fn production_label(item: &Item) -> &'static str {
    &VOCAB.labels[Payload::item(item).index()]
}

fn rival_slot(view: &Game, seat: usize, player: usize) -> usize {
    let minors = view
        .players
        .iter()
        .filter(|p| p.id != seat && p.is_minor && !p.is_barbarian)
        .map(|p| p.id);
    rivals(view, seat)
        .chain(minors)
        .position(|id| id == player)
        .expect("DeclareWar requires a rival major or city-state")
}

// The native item_remaining_cost_for_city helper is private. Progress keys
// for placed items have a ":q,r" suffix. Compare without allocating a String.
fn invested(city: &City, item: &Item, label: &str) -> f64 {
    let saved = &city.production_progress;
    let paused = if let Some((q, r)) = placement(item) {
        saved.iter().find_map(|(key, value)| {
            let site = key.strip_prefix(label)?.strip_prefix(':')?;
            let (x, y) = site.split_once(',')?;
            (x.parse::<i32>().ok()? == q && y.parse::<i32>().ok()? == r).then_some(*value)
        })
    } else {
        saved.get(label).copied()
    };
    let active = if city.queue.first().is_none_or(|front| front == item) {
        city.production
    } else {
        0.0
    };
    active + paused.unwrap_or_default()
}

pub(super) fn encode(view: &Game, seat: usize, action: &Action) -> (i32, [f32; 8]) {
    let mut summary = [0.0; 8];
    let key = match *action {
        Action::Produce { ref item, .. } => Payload::item(item),
        Action::Research { tech } => {
            summary[7] = view.tech_cost(&tech) as f32 / 500.;
            Payload::Research(tech)
        }
        Action::Civic { civic } => {
            summary[7] = view.civic_cost(&civic) as f32 / 500.;
            Payload::Civic(civic)
        }
        Action::Improve { improvement, .. } => Payload::Improve(improvement),
        Action::Promote { promotion, .. } => Payload::Promote(promotion),
        Action::DeclareWar { player } => Payload::DeclareWar(rival_slot(view, seat, player)),
        _ => return (0, summary),
    };
    let index = key.index();
    if let Action::Produce { city, item } = action {
        let cost = view.item_cost_for_city(seat, *city, item);
        let progress = invested(&view.cities[city], item, &vocab()[index]);
        let rate =
            view.city_yields(*city).production * view.item_prod_mult(seat, *city, Some(item));
        summary[0] = cost as f32 / 500.;
        summary[1] = ((cost - progress).max(0.) / rate.max(1.)).ceil() as f32 / 50.;
        match key {
            Payload::Unit(unit) | Payload::Formation(unit, _) => {
                let spec = &view.rules.units[unit];
                summary[2] = spec.strength as f32 / 100.;
                summary[3] = spec.ranged_attack_strength() as f32 / 100.;
                summary[4] = f32::from(spec.class == "military");
                summary[5] = f32::from(spec.class == "civilian");
            }
            Payload::Building(_) | Payload::District(_) | Payload::Wonder(_) => summary[6] = 1.,
            _ => {}
        }
    }
    ((index + 1) as i32, summary)
}
