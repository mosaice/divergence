//! 候选与合并算法公共数据结构（`samename@1` / `fieldset@7` / `ast_shape@1` / `overlap@7`）。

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

pub fn round4(val: f64) -> f64 {
    let v = (val * 10_000.0).round() / 10_000.0;
    if v == 0.0 {
        0.0
    } else {
        v
    }
}
