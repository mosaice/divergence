//! `divergence` Rust 主干核心库（Phase 2：L0 内核 + 流式原生 SCIP + 静态 Tree-sitter 扫描引擎）。

#![warn(
    clippy::unwrap_used,
    clippy::expect_used,
    clippy::print_stdout,
    clippy::print_stderr
)]

pub mod adapters;
pub mod algo;
pub mod ast_engine;
pub mod bench;
pub mod bundle;
pub mod config;
pub mod dataset;
pub mod demo;
pub mod diff;
pub mod doctor;
pub mod eval;
pub mod indexfile;
pub mod judge;
pub mod langs;
pub mod layout;
pub mod model;
pub mod pathutil;
pub mod profiles;
pub mod protocol;
pub mod render;
pub mod scan;
pub mod scipdesc;
pub mod settings;
pub mod store;
pub mod timefmt;
pub mod typedecl;
