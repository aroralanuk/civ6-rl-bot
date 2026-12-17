//! Terminal-only rewards. A CIVVIS victory is a military win only when the
//! winner took a rival's original capital and every acquisition was military.

use civvis::game::{Action, City, Game};
use civvis_env::config::EnvConfig;
use civvis_env::plugin::{EndCause, Judge, JudgeState, Outcome};

/// Stable values of the C6 verdict column. A bootstrapped seat has no verdict.
#[repr(i8)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TerminalVerdict {
    MilitaryCapitalWin = 0,
    MilitaryCapitalLoss = 1,
    DrawTurnCap = 2,
    UnfoundedCapitalEnd = 3,
    PeacefulTransferEnd = 4,
    PolicyStall = 5,
    OpponentStall = 6,
}

#[derive(Clone, Copy, Debug, serde::Serialize, serde::Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct VerdictRewards {
    pub win: f32,
    pub loss: f32,
    pub draw_turn_cap: f32,
    pub unfounded_self: f32,
    pub unfounded_other: f32,
    pub peaceful: f32,
    pub stall: f32,
    pub stall_other: f32,
}

impl Default for VerdictRewards {
    fn default() -> Self {
        Self {
            win: 1.0,
            loss: -1.0,
            draw_turn_cap: -0.15,
            unfounded_self: -1.0,
            unfounded_other: 0.0,
            peaceful: 0.0,
            stall: -1.0,
            stall_other: 0.0,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CapitalChange {
    pub city: u32,
    pub from: usize,
    pub to: usize,
    pub military: bool,
}

#[derive(Clone, Debug)]
pub struct EpisodeFacts {
    pub winner: Option<usize>,
    pub victory_type: Option<String>,
    pub cause: EndCause,
    pub stalled: Option<usize>,
    /// Indexed by founding seat, even after the capital changes hands.
    pub original_capital_id: Vec<Option<u32>>,
    pub capital_changes: Vec<CapitalChange>,
    pub alive: Vec<bool>,
    pub major: Vec<bool>,
}

impl EpisodeFacts {
    fn eliminated(&self, seat: usize) -> bool {
        self.major[seat] && !self.alive[seat]
    }

    fn unfounded(&self, seat: usize) -> bool {
        self.major[seat] && self.original_capital_id[seat].is_none()
    }

    fn military_win(&self, seat: usize) -> bool {
        let mut captured_rival = false;
        for change in self.capital_changes.iter().filter(|c| c.to == seat) {
            if !change.military {
                return false;
            }
            captured_rival |= Some(change.city) != self.original_capital_id[seat];
        }
        captured_rival
    }
}

/// Classify a terminal seat. Continuing episodes and seats that bootstrap at
/// a decision limit have no verdict and are handled by the judge before this.
pub fn classify(seat: usize, facts: &EpisodeFacts) -> TerminalVerdict {
    use TerminalVerdict::*;
    if let EndCause::Stall(stalled) = facts.cause {
        return if seat == stalled {
            PolicyStall
        } else if facts.eliminated(seat) {
            MilitaryCapitalLoss
        } else {
            OpponentStall
        };
    }
    match facts.winner {
        Some(_) if (0..facts.major.len()).any(|p| facts.unfounded(p)) => UnfoundedCapitalEnd,
        Some(winner) if seat != winner => MilitaryCapitalLoss,
        Some(_) if facts.military_win(seat) => MilitaryCapitalWin,
        Some(_) => PeacefulTransferEnd,
        None if facts.eliminated(seat) => MilitaryCapitalLoss,
        None => DrawTurnCap,
    }
}

impl VerdictRewards {
    fn outcome(&self, seat: usize, facts: &EpisodeFacts) -> Outcome {
        use TerminalVerdict::*;
        if facts.cause == EndCause::DecisionLimit && !facts.eliminated(seat) {
            return Outcome {
                code: -1,
                reward: 0.0,
            };
        }
        let verdict = classify(seat, facts);
        let reward = match verdict {
            MilitaryCapitalWin => self.win,
            MilitaryCapitalLoss => self.loss,
            DrawTurnCap => self.draw_turn_cap,
            UnfoundedCapitalEnd if facts.unfounded(seat) => self.unfounded_self,
            UnfoundedCapitalEnd => self.unfounded_other,
            PeacefulTransferEnd => self.peaceful,
            PolicyStall => self.stall,
            OpponentStall => self.stall_other,
        };
        Outcome {
            code: verdict as i8,
            reward,
        }
    }
}

#[derive(Clone, Copy, Debug, Default)]
pub struct DominationJudge {
    pub rewards: VerdictRewards,
}

impl Judge for DominationJudge {
    fn start(&self, g: &Game, _: &EnvConfig) -> Box<dyn JudgeState> {
        Box::new(self.start_episode(g))
    }
}

impl DominationJudge {
    /// Typed entry point for callers that need the evidence behind a verdict.
    pub fn start_episode(&self, g: &Game) -> DominationState {
        let players = g.players.len();
        DominationState {
            rewards: self.rewards,
            owners: (0..players).collect(),
            facts: EpisodeFacts {
                winner: None,
                victory_type: None,
                cause: EndCause::Continuing,
                stalled: None,
                original_capital_id: vec![None; players],
                capital_changes: Vec::new(),
                alive: Vec::new(),
                major: g
                    .players
                    .iter()
                    .map(|p| !p.is_minor && !p.is_barbarian)
                    .collect(),
            },
        }
    }
}

/// One owner per founding seat. Only a change in ownership needs to consult
/// the action log, and only that observation's actions can explain the change.
#[derive(Clone)]
pub struct DominationState {
    rewards: VerdictRewards,
    owners: Vec<usize>,
    facts: EpisodeFacts,
}

impl DominationState {
    /// The evidence behind the outcomes, available once `end` returns them.
    pub fn terminal_facts(&self) -> Option<&EpisodeFacts> {
        (self.facts.cause != EndCause::Continuing).then_some(&self.facts)
    }
}

impl JudgeState for DominationState {
    fn observe(&mut self, g: &Game, applied: &[(usize, Action)]) {
        for (seat, owner) in self.owners.iter_mut().enumerate() {
            if !self.facts.major[seat] {
                continue;
            }
            // Search only until the seat founds its first capital. After
            // that the city id stays the same, including during a revolt.
            let id = &mut self.facts.original_capital_id[seat];
            let capital = match *id {
                Some(id) => g.cities.get(&id),
                None => g
                    .cities
                    .values()
                    .find(|c| c.is_capital && c.original_owner == seat),
            };
            let Some(city) = capital else { continue };
            *id = Some(city.id);
            if *owner != city.owner {
                self.facts.capital_changes.push(CapitalChange {
                    city: city.id,
                    from: *owner,
                    to: city.owner,
                    military: conquered(city, applied),
                });
                *owner = city.owner;
            }
        }
    }

    fn end(&mut self, g: &Game, cause: EndCause) -> Option<Vec<Outcome>> {
        if cause == EndCause::Continuing {
            return None;
        }
        let facts = &mut self.facts;
        facts.winner = g.winner;
        facts.victory_type.clone_from(&g.victory_type);
        facts.cause = cause;
        facts.stalled = match cause {
            EndCause::Stall(seat) => Some(seat),
            _ => None,
        };
        facts.alive = g.players.iter().map(|p| p.alive).collect();
        Some(
            (0..g.players.len())
                .map(|seat| self.rewards.outcome(seat, facts))
                .collect(),
        )
    }

    fn box_clone(&self) -> Box<dyn JudgeState> {
        Box::new(self.clone())
    }
}

// Capture changes ownership on Attack, before the learner chooses KeepCity.
// A whole AI turn can instead supply both entries in one observation.
fn conquered(capital: &City, applied: &[(usize, Action)]) -> bool {
    applied.iter().any(|(seat, action)| {
        *seat == capital.owner
            && match action {
                Action::KeepCity { city } | Action::RazeCity { city } => *city == capital.id,
                Action::Attack { target, .. } => *target == capital.pos,
                _ => false,
            }
    })
}
