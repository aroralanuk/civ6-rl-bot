//! Provisional Task 29 groups from the 88-kind coverage table. These
//! projections describe individual requests without changing any offers.
use civvis::game::Action;
use serde::{Deserialize, Serialize};

pub mod batch;
pub mod controls;
pub mod deployment;
pub mod episode;
pub mod menu;
pub mod paired;
pub mod replay;
pub mod teacher;

pub const HANDLER: super::Handler = super::Handler::Pending(29);

/// Bind one replay filter to its pinned contrast and exact matchup before
/// execution. This validates the design, never authorizes a map or starts it.
pub fn replay_configuration(
    key: &super::protocol::CaseKey,
    design: &super::protocol::Design,
) -> super::Result<replay::ReplayFilter> {
    if design.profile != "U" || design.executor != "U" {
        return Err("only U supports unrestricted replay controls".into());
    }
    super::native::screen_configs(key, design)?;
    Ok(serde_json::from_value(
        design.settings["treatment"].clone(),
    )?)
}

/// Only the ten Section 5.3 switches can be selected for exclusion.
#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Serialize)]
pub enum Switch {
    G,
    P,
    Q,
    Mv,
    Gv,
    T,
    Bp,
    Fm,
    Dp,
    O,
}

/// The wire value is the coverage CSV's group column, including for switches.
#[derive(Clone, Copy, Debug, Deserialize, Eq, PartialEq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Group {
    FixedTactical,
    End,
    Mandatory,
    #[serde(untagged)]
    Strategic(Switch),
}

pub fn classify(action: &Action) -> Group {
    use Action::*;
    use Group::*;
    use Switch::*;

    match action {
        Government { .. } | SlotPolicy { .. } | UnslotPolicy { .. } => Strategic(G),
        Buy { .. } | BuyBuilding { .. } | BuyDistrict { .. } => Strategic(P),
        Produce { .. } => Strategic(Q),
        Move { .. } | MoveTo { .. } => Strategic(Mv),
        AppointGovernor { .. }
        | AssignGovernor { .. }
        | PromoteGovernor { .. }
        | ReassignGovernor { .. } => Strategic(Gv),
        TradeRoute { .. } => Strategic(T),
        BuyPlot { .. } => Strategic(Bp),
        CombineUnits { .. } | LinkUnits { .. } | UnlinkUnits { .. } => Strategic(Fm),
        AcceptDeal { .. }
        | DeclareWarWithCasusBelli { .. }
        | DemandGold { .. }
        | Denounce { .. }
        | LevyMilitary { .. }
        | MakePeace { .. }
        | ProposeDeal { .. }
        | ProposeDefensivePact { .. }
        | ProposeJointWar { .. }
        | RejectDeal { .. }
        | RequestPromise { .. }
        | SendDelegation { .. }
        | SendEmbassy { .. }
        | SendEnvoy { .. }
        | Trade { .. } => Strategic(Dp),
        AimMassDriver { .. }
        | AirPatrol { .. }
        | AirPillage { .. }
        | AirRebase { .. }
        | AirStrike { .. }
        | AssignSpy { .. }
        | BuildRailroad { .. }
        | ChooseDedication { .. }
        | ChoosePantheon { .. }
        | ChooseSecretSociety { .. }
        | CoastalRaid { .. }
        | CondemnHeretic { .. }
        | CongressVote { .. }
        | ContributeDistrict { .. }
        | ContributeProject { .. }
        | ConvertBarbarians { .. }
        | DisbandUnit { .. }
        | DistrictStrike { .. }
        | EncampmentStrike { .. }
        | EvangelizeBelief { .. }
        | FoundCorporation { .. }
        | FoundReligion { .. }
        | HealReligious { .. }
        | LaunchInquisition { .. }
        | MassDriverStrike { .. }
        | MoveProduct { .. }
        | PatronizeGreatPerson { .. }
        | PerformConcert { .. }
        | PriorityTarget { .. }
        | PromoteSpy { .. }
        | RecruitGreatPerson { .. }
        | RemoveHeresy { .. }
        | RepairImprovement { .. }
        | Spread { .. }
        | SpyMission { .. }
        | Swap { .. }
        | TheologicalAttack { .. }
        | Upgrade { .. }
        | WmdStrike { .. } => Strategic(O),
        Attack { .. }
        | CityStrike { .. }
        | Civic { .. }
        | DeclareWar { .. }
        | Fortify { .. }
        | FoundCity { .. }
        | Improve { .. }
        | Pillage { .. }
        | Promote { .. }
        | Ranged { .. }
        | Research { .. }
        | UpgradeUnit { .. } => FixedTactical,
        EndTurn => End,
        KeepCity { .. } | LiberateCity { .. } | RazeCity { .. } => Mandatory,
    }
}

/// The archived purchase restriction predates the full P contrast.
pub fn historical_purchase_excludes(action: &Action) -> bool {
    matches!(action, Action::Buy { .. } | Action::BuyBuilding { .. })
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Projection {
    Keep,
    Exclude,
    /// Q needs separate membership, site and queue checks.
    CheckProduction,
    /// Mv replaces a native endpoint with a choice of offered local steps.
    OfferedSteps,
}

impl Switch {
    pub const ALL: [Self; 10] = {
        use Switch::*;
        [G, P, Q, Mv, Gv, T, Bp, Fm, Dp, O]
    };

    pub fn project_exclusion(self, action: &Action) -> Projection {
        use Projection::*;
        use Switch::*;

        if classify(action) != Group::Strategic(self) {
            return Keep;
        }
        match self {
            Q => CheckProduction,
            Mv if matches!(action, Action::MoveTo { .. }) => OfferedSteps,
            Mv => Keep,
            G | P | Gv | T | Bp | Fm | Dp | O => Exclude,
        }
    }
}
