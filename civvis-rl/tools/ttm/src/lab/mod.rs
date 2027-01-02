//! The registry is fixed. Each owner replaces only its own plan factory.
pub mod attribution;
pub mod contrasts;
pub mod controls;
mod custody;
pub mod executor;
pub mod faith;
pub mod interventions;
pub mod memory;
pub mod native;
pub mod observed;
pub mod path_choice;
pub mod production_audit;
pub mod protocol;
pub mod reference;
pub mod runner;
pub mod samples;
pub mod scenarios;
pub mod screen;
pub mod studies;
pub mod supplements;

pub type Result<T> = std::result::Result<T, Box<dyn std::error::Error + Send + Sync>>;
pub type Factory = fn(&runner::Inputs) -> Result<Vec<runner::Plan>>;

/// Each owner opts in by replacing its constant with Handler::Ready(plans).
#[derive(Clone, Copy)]
pub enum Handler {
    Pending(u8),
    Ready(Factory),
}

impl Handler {
    pub fn require(self) -> Result<Factory> {
        match self {
            Self::Pending(task) => Err(Unavailable(task).into()),
            Self::Ready(plans) => Ok(plans),
        }
    }
}

#[derive(Debug)]
pub struct Unavailable(pub u8);

impl std::fmt::Display for Unavailable {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "command unavailable pending Task {}", self.0)
    }
}

impl std::error::Error for Unavailable {}

pub const COMMANDS: &[(&str, Handler)] = &[
    ("controls", controls::HANDLER),
    ("reference", reference::HANDLER),
    ("causes", attribution::HANDLER),
    ("executor", executor::HANDLER),
    ("interventions", interventions::HANDLER),
    ("screen", screen::HANDLER),
    ("samples", samples::HANDLER),
    ("samples-final", samples::HANDLER),
    ("scenarios", scenarios::HANDLER),
    ("scenarios-final", scenarios::HANDLER),
    ("registered", studies::HANDLER),
    ("pilot", studies::HANDLER),
    ("confirm", studies::HANDLER),
];

pub fn handler(command: &str) -> Result<Handler> {
    COMMANDS
        .iter()
        .find(|(name, _)| *name == command)
        .map(|(_, handler)| *handler)
        .ok_or_else(|| format!("unknown lab command {command}").into())
}
