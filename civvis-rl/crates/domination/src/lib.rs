//! Domination-specific plugins for the generic CIVVIS environment.
#![forbid(unsafe_code)]

pub const VERSION: &str = env!("CARGO_PKG_VERSION");

pub mod encoder;
pub mod menu;
pub mod probes;
pub mod verdict;

#[cfg(feature = "testing")]
pub mod testing;
