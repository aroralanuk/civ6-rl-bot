//! Generic core of the civvis-rl wrapper over CIVVIS @ `0e087d42`.
//!
//! It owns config, seat controllers, the step/auto-advance state machine,
//! refusals, hashing, seeding, the batched pool and the buffer layout, and it
//! knows nothing about Domination. `civvis-rl/CONTRACT.md` is the spec.
#![forbid(unsafe_code)]

pub mod layout;

// CIVVIS links the C allocator even if no test calls the simulator. Miri
// can exercise the real layout code by itself. Keep ordinary builds intact,
// including the library built as a dependency of the test fixtures.
cfg_if::cfg_if! {
    if #[cfg(not(all(miri, test)))] {
        pub mod config;
        mod controller;
        pub mod env;
        pub mod hash;
        pub mod manifest;
        pub mod plugin;
        pub mod raw;
        pub mod seed;
        #[cfg(feature = "trace")]
        pub mod trace;
        pub mod vec;
    }
}
