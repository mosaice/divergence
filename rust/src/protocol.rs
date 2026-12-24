//! 协议常量与版本的唯一加载处：编译期直接嵌入 `src/divergence/spec/protocol.json`。

use std::collections::BTreeMap;
use std::sync::LazyLock;

use serde::Deserialize;

const PROTOCOL_JSON: &str = include_str!("../../src/divergence/spec/protocol.json");

#[derive(Debug, Clone, Deserialize)]
pub struct Versions {
    pub candidates: u32,
    pub bundle: u32,
    pub judge: u32,
    pub snapshot: u32,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Standards {
    pub group_min_members: usize,
    pub min_evidence: usize,
    pub max_title: usize,
    pub max_extra_reads: usize,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Statuses {
    pub action: String,
    pub pending: String,
    pub consistent: String,
    pub not_fork: String,
    pub unjudged: String,
}

impl Statuses {
    pub fn by_key(&self, key: &str) -> Option<&str> {
        match key {
            "action" => Some(&self.action),
            "pending" => Some(&self.pending),
            "consistent" => Some(&self.consistent),
            "not_fork" => Some(&self.not_fork),
            "unjudged" => Some(&self.unjudged),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, Deserialize)]
pub struct ExitCodes {
    pub ok: i32,
    pub findings: i32,
    pub usage: i32,
    pub missing: i32,
    pub judge_fail: i32,
}

#[derive(Debug, Clone, Deserialize)]
pub struct ProtocolSpec {
    pub versions: Versions,
    pub standards: Standards,
    pub verdicts: Vec<String>,
    pub consistents: Vec<String>,
    pub severities: Vec<String>,
    pub statuses: Statuses,
    pub status_order: Vec<String>,
    pub exit_codes: ExitCodes,
}

#[allow(clippy::expect_used)] // 编译期嵌入的静态 JSON
static SPEC: LazyLock<ProtocolSpec> = LazyLock::new(|| {
    serde_json::from_str(PROTOCOL_JSON).expect("embedded spec/protocol.json must be valid JSON")
});

/// 返回编译期内嵌的协议规范单例。
pub fn spec() -> &'static ProtocolSpec {
    &SPEC
}

/// 协议规定的五态显示顺序。
pub fn statuses_in_order() -> Vec<&'static str> {
    let s = spec();
    s.status_order
        .iter()
        .filter_map(|k| s.statuses.by_key(k))
        .collect()
}

/// 按五态计数（缺省/空串归「未判断」）；只保留计数 > 0 的状态，按协议顺序输出。
pub fn count_states<'a, I>(states: I) -> Vec<(&'static str, usize)>
where
    I: IntoIterator<Item = Option<&'a str>>,
{
    let s = spec();
    let unjudged = s.statuses.unjudged.as_str();
    let mut raw: BTreeMap<&str, usize> = BTreeMap::new();
    for item in states {
        let state = match item {
            Some(v) if !v.is_empty() => v,
            _ => unjudged,
        };
        *raw.entry(state).or_insert(0) += 1;
    }
    statuses_in_order()
        .into_iter()
        .filter_map(|st| raw.get(st).copied().map(|n| (st, n)))
        .collect()
}
