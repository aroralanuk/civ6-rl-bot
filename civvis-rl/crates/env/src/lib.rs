//! Generic core of the civvis-rl wrapper over CIVVIS @ `0e087d42`.
//!
//! It owns config, seat controllers, the step/auto-advance state machine,
//! refusals, hashing, seeding, the batched pool and the buffer layout, and it
//! knows nothing about Domination. `civvis-rl/CONTRACT.md` is the spec.
#![forbid(unsafe_code)]

pub mod config;
mod controller;
pub mod env;
pub mod hash;
pub mod layout;
pub mod manifest;
pub mod plugin;
pub mod raw;
pub mod seed;
pub mod vec;
