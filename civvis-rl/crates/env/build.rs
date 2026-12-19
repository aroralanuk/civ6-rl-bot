//! Record the compiler and resolved dependencies when building the wrapper.
//! A worker installing a wheel need not have Cargo or rustc installed.
use std::{env, process::Command};

fn main() {
    println!("cargo:rerun-if-changed=build.rs");
    println!("cargo:rerun-if-changed=../../Cargo.lock");
    let rustc = Command::new(env::var_os("RUSTC").unwrap())
        .arg("-V")
        .output()
        .expect("query build compiler");
    assert!(rustc.status.success(), "rustc -V failed");
    println!(
        "cargo:rustc-env=BUILD_RUSTC={}",
        String::from_utf8(rustc.stdout).unwrap().trim()
    );

    let lock = include_str!("../../Cargo.lock");
    for name in ["civvis", "rayon"] {
        let package = format!("name = \"{name}\"\nversion = \"");
        let (_, rest) = lock
            .split_once(&package)
            .unwrap_or_else(|| panic!("{name} absent from Cargo.lock"));
        let (version, _) = rest
            .split_once('"')
            .expect("unterminated Cargo.lock version");
        println!(
            "cargo:rustc-env=BUILD_{}_VERSION={version}",
            name.to_uppercase()
        );
    }
}
