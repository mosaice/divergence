//! 候选与合并算法公共数据结构（`samename@1` / `fieldset@8` / `ast_shape@1` / `overlap@8`）。

pub mod ast_shape;
pub mod fieldset;
pub mod overlap;
pub mod samename;

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub struct LayerSource {
    pub name: String,
    pub version: u32,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct GroupExtra {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub numeric_diff: Option<bool>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub diff_numbers: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub same_base_impl: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub producer_consumer: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ast_skel_sim: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ast_dec_shared: Option<usize>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ast_num_diff: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub literal_diff: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub has_literals: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub single_lit_only: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub direct_call: Option<bool>,
}

#[derive(Debug, Clone)]
pub struct Group {
    pub source: LayerSource,
    pub members: Vec<String>,
    pub score: f64,
    pub evidence: String,
    pub extra: GroupExtra,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Candidate {
    pub cid: String,
    pub key: String,
    pub layers: Vec<String>,
    pub sources: Vec<LayerSource>,
    pub score: f64,
    pub size: usize,
    pub evidence: String,
    pub members: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub omitted: Vec<String>,
    #[serde(default)]
    pub extra: GroupExtra,
}

#[derive(Debug, Clone, Default, Serialize)]
pub struct LayerDiagnostics {
    pub name: String,
    pub version: u32,
    pub units: usize,
    pub groups: usize,
    pub ast_gate_dropped: usize,
    pub ast_parsed_groups: usize,
    pub same_base_groups: usize,
    pub pc_groups: usize,
}

/// Exact-decimal round-half-to-even to 4 fractional digits (matching Python `round(x, 4)`).
pub fn round4(val: f64) -> f64 {
    if !val.is_finite() || val.abs() >= 4_503_599_627_370_496.0 {
        return val;
    }
    let rounded = format!("{val:.4}").parse::<f64>().unwrap_or(val);
    if rounded == 0.0 {
        0.0
    } else {
        rounded
    }
}

/// Canonical formatting for AST numeric diff values:
/// `-0.0 -> "0"`, exact int (`|v| < 1e15`) -> integer string,
/// `1e-6 <= |v| < 1e15` -> fixed 6-decimal trimmed of trailing `0`/`.`,
/// else scientific with 2-digit signed exponent (e.g. `1e+16`, `1e-07`) trimmed in mantissa.
pub fn fmt_diff_num(v: f64) -> String {
    if v == 0.0 {
        return "0".to_string();
    }
    if !v.is_finite() {
        return format!("{v}");
    }
    let abs = v.abs();
    if abs < 1e15 && v.fract() == 0.0 {
        return format!("{}", v as i64);
    }
    if (1e-6..1e15).contains(&abs) {
        let s = format!("{v:.6}");
        let trimmed = s.trim_end_matches('0').trim_end_matches('.');
        return if trimmed == "-0" || trimmed.is_empty() {
            "0".to_string()
        } else {
            trimmed.to_string()
        };
    }
    let raw = format!("{v:.5e}");
    let Some((mant, exp_str)) = raw.split_once('e') else {
        return raw;
    };
    let mant_trimmed = if mant.contains('.') {
        mant.trim_end_matches('0').trim_end_matches('.')
    } else {
        mant
    };
    let exp_val: i32 = exp_str.parse().unwrap_or(0);
    let sign = if exp_val < 0 { '-' } else { '+' };
    format!("{mant_trimmed}e{sign}{:02}", exp_val.unsigned_abs())
}
