//! 生效设置解析、运营项校验与规范口径指纹（唯一计算处，对齐 `settings.py`）。

use std::collections::BTreeMap;
use std::fmt;
use std::path::Path;

use serde::Serialize;
use serde_json::{json, Map, Value};
use sha1::{Digest, Sha1};

use crate::adapters;
use crate::bundle::BundleParams;
use crate::config::Config;
use crate::i18n::Lang;
use crate::protocol;

const VALID_PROFILES: &[&str] = &["auto", "ts", "py", "rs"];
// Explicit semantic implementation revisions so formatting/comment/test edits never invalidate `dv diff`.
const SAMENAME_IMPL_REV: &str = "samename@1:rev2";
const FIELDSET_IMPL_REV: &str = "fieldset@8:rev1";
const AST_SHAPE_IMPL_REV: &str = "ast_shape@1:rev3";
const OVERLAP_IMPL_REV: &str = "overlap@8:rev1";

#[derive(Debug, Clone)]
pub struct SettingsError(pub String);

impl fmt::Display for SettingsError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for SettingsError {}

#[derive(Debug, Clone, Serialize)]
pub struct AlgoRecord {
    pub name: String,
    pub version: u32,
    pub params: BTreeMap<String, Value>,
    pub impl_sha: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct ResolvedAlgorithms {
    pub layers: Vec<AlgoRecord>,
    pub merge: AlgoRecord,
}

#[derive(Debug, Clone, Serialize)]
pub struct ResolvedIndex {
    pub include: Vec<String>,
    pub exclude: Vec<String>,
    pub profile: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ResolvedSettings {
    pub algorithms: ResolvedAlgorithms,
    pub bundle: BTreeMap<String, Value>,
    pub index: ResolvedIndex,
    pub fingerprint: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct LayerInfo {
    pub kind: &'static str,
    pub name: &'static str,
    pub version: u32,
    pub title: &'static str,
    pub impl_sha: String,
    pub params: BTreeMap<String, Value>,
}

#[derive(Debug, Clone, Serialize)]
pub struct AdapterInfo {
    pub name: &'static str,
    pub help: &'static str,
    pub available: bool,
    pub reason: String,
    pub version: String,
}

fn sha1_12(parts: &[&str]) -> String {
    let mut h = Sha1::new();
    for p in parts {
        h.update(p.as_bytes());
        h.update(b"\n--dv--\n");
    }
    let hex = format!("{:x}", h.finalize());
    hex.chars().take(12).collect()
}

pub fn algo_version(name: &str) -> Option<u32> {
    match name {
        "samename" => Some(1),
        "fieldset" => Some(8),
        "ast_shape" => Some(1),
        "overlap" => Some(8),
        _ => None,
    }
}

pub fn algo_impl_sha(name: &str) -> Option<String> {
    match name {
        "samename" => Some(sha1_12(&[SAMENAME_IMPL_REV])),
        "fieldset" => Some(sha1_12(&[FIELDSET_IMPL_REV])),
        "ast_shape" => Some(sha1_12(&[AST_SHAPE_IMPL_REV])),
        "overlap" => Some(sha1_12(&[OVERLAP_IMPL_REV])),
        _ => None,
    }
}

fn default_layer_params(name: &str) -> BTreeMap<String, Value> {
    let mut m = BTreeMap::new();
    match name {
        "samename" => {
            m.insert("min_files".into(), json!(2));
        }
        "fieldset" => {
            m.insert("min_shared".into(), json!(2));
            m.insert("max_df".into(), json!(0.0002));
            m.insert("max_df_abs".into(), json!(500));
            m.insert("df_floor".into(), json!(8));
            m.insert("top".into(), json!(2000));
            m.insert("max_group".into(), json!(30));
            m.insert("ast_gate".into(), json!(true));
        }
        "ast_shape" => {
            m.insert("min_shingles".into(), json!(8));
            m.insert("min_sim".into(), json!(0.65));
            m.insert("max_df".into(), json!(0.05));
            m.insert("max_df_abs".into(), json!(200));
            m.insert("df_floor".into(), json!(8));
            m.insert("top".into(), json!(500));
            m.insert("max_group".into(), json!(20));
        }
        "overlap" => {
            m.insert("cross_layer_overlap_min".into(), json!(0.5));
            m.insert("max_members".into(), json!(30));
        }
        _ => {}
    }
    m
}

pub fn bundle_to_map(b: &BundleParams) -> BTreeMap<String, Value> {
    let mut m = BTreeMap::new();
    m.insert("context".into(), json!(b.context));
    m.insert("member_lines".into(), json!(b.member_lines));
    m.insert("max_members".into(), json!(b.max_members));
    m.insert("max_lines".into(), json!(b.max_lines));
    m.insert("types".into(), json!(b.types));
    m.insert("limit".into(), json!(b.limit));
    m
}

pub fn validate_ops(cfg: &Config) -> Result<(), SettingsError> {
    if cfg.adapter.node_heap_mb < 1 {
        return Err(SettingsError("adapter.node_heap_mb 必须 >= 1".to_string()));
    }
    if cfg.judge.parallel < 1 {
        return Err(SettingsError("judge.parallel 必须 >= 1".to_string()));
    }
    let max_to = crate::judge::provider::MAX_TIMEOUT_SEC;
    if !cfg.judge.timeout_sec.is_finite()
        || cfg.judge.timeout_sec <= 0.0
        || cfg.judge.timeout_sec > max_to
    {
        return Err(SettingsError(format!(
            "judge.timeout_sec 必须在 (0, {max_to}] 之间"
        )));
    }
    Ok(())
}

#[derive(Debug, Clone, Default)]
pub struct BundleCliOverrides {
    pub types: Option<bool>,
    pub limit: Option<usize>,
}

fn to_usize(v: &Value, label: &str, min: usize) -> Result<usize, SettingsError> {
    let raw = v
        .as_u64()
        .ok_or_else(|| SettingsError(format!("{label} 必须是非负整数")))?;
    let n = usize::try_from(raw).map_err(|_| SettingsError(format!("{label} 数值过大")))?;
    if n < min {
        return Err(SettingsError(format!("{label} 必须 >= {min}")));
    }
    Ok(n)
}

fn to_f64(v: &Value, label: &str, min: f64, max: Option<f64>) -> Result<f64, SettingsError> {
    let f = v
        .as_f64()
        .filter(|x| x.is_finite())
        .ok_or_else(|| SettingsError(format!("{label} 必须是有限数字")))?;
    if f < min {
        return Err(SettingsError(format!("{label} 必须 >= {min}")));
    }
    if let Some(hi) = max {
        if f > hi {
            return Err(SettingsError(format!("{label} 必须 <= {hi}")));
        }
    }
    Ok(f)
}

fn validate_algo_param(algo: &str, key: &str, val: &Value) -> Result<(), SettingsError> {
    let label = format!("{algo}.{key}");
    match (algo, key) {
        ("samename", "min_files") => {
            let _ = to_usize(val, &label, 2)?;
        }
        ("fieldset", "min_shared")
        | ("fieldset", "max_df_abs")
        | ("fieldset", "df_floor")
        | ("fieldset", "top")
        | ("ast_shape", "min_shingles")
        | ("ast_shape", "max_df_abs")
        | ("ast_shape", "df_floor")
        | ("ast_shape", "top") => {
            let _ = to_usize(val, &label, 1)?;
        }
        ("fieldset", "max_group") | ("ast_shape", "max_group") | ("overlap", "max_members") => {
            let _ = to_usize(val, &label, 2)?;
        }
        ("fieldset", "max_df") | ("ast_shape", "max_df") => {
            let _ = to_f64(val, &label, 0.0, Some(1.0))?;
        }
        ("fieldset", "ast_gate") => {
            if !val.is_boolean() {
                return Err(SettingsError(format!("{label} 必须是布尔值")));
            }
        }
        ("ast_shape", "min_sim") | ("overlap", "cross_layer_overlap_min") => {
            let _ = to_f64(val, &label, 0.0, Some(1.0))?;
        }
        _ => return Err(SettingsError(format!("{algo} 含未知参数：{key}"))),
    }
    Ok(())
}

fn parse_algo_ref(raw: &str, kind_label: &str) -> Result<(String, u32), SettingsError> {
    let trimmed = raw.trim();
    let (name, ver_opt) = match trimmed.split_once('@') {
        Some((n, v)) => (n.trim(), Some(v.trim())),
        None => (trimmed, None),
    };
    let cur =
        algo_version(name).ok_or_else(|| SettingsError(format!("未知{kind_label}：{name}")))?;
    if let Some(vs) = ver_opt {
        let parsed: u32 = vs
            .parse()
            .map_err(|_| SettingsError(format!("非法的{kind_label}版本：{raw}")))?;
        if parsed != cur {
            return Err(SettingsError(format!(
                "{kind_label} {name} 没有版本 {parsed}（当前版本：{cur}）"
            )));
        }
    }
    Ok((name.to_string(), cur))
}

/// 将 `defaults -> cfg.bundle -> cli_overrides` 按正确优先级合并。
pub fn resolve_bundle_params_with_cli(
    cfg: &Config,
    base: &BundleParams,
    cli: &BundleCliOverrides,
) -> Result<BundleParams, SettingsError> {
    let mut out = resolve_bundle_params(cfg, base)?;
    if let Some(types) = cli.types {
        out.types = types;
    }
    if let Some(limit) = cli.limit {
        out.limit = limit;
    }
    Ok(out)
}

/// 将 `BundleParams` 与配置 `cfg.bundle` 合并。
pub fn resolve_bundle_params(
    cfg: &Config,
    overrides: &BundleParams,
) -> Result<BundleParams, SettingsError> {
    let mut out = overrides.clone();
    for (k, v) in &cfg.bundle {
        match k.as_str() {
            "context" => out.context = to_usize(v, "bundle.context", 0)?,
            "member_lines" => out.member_lines = to_usize(v, "bundle.member_lines", 1)?,
            "max_members" => out.max_members = to_usize(v, "bundle.max_members", 1)?,
            "max_lines" => out.max_lines = to_usize(v, "bundle.max_lines", 1)?,
            "types" => {
                out.types = v
                    .as_bool()
                    .ok_or_else(|| SettingsError("bundle.types 必须是布尔值".into()))?;
            }
            "limit" => out.limit = to_usize(v, "bundle.limit", 0)?,
            other => {
                return Err(SettingsError(format!(
                    "bundle 含未知参数：{other}（可用：context, member_lines, max_members, max_lines, types, limit）"
                )));
            }
        }
    }
    Ok(out)
}

fn canonical_json(val: &Value) -> String {
    match val {
        Value::Object(map) => {
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            let mut parts = Vec::with_capacity(keys.len());
            for k in keys {
                let ks = serde_json::to_string(k).unwrap_or_default();
                let vs = canonical_json(&map[k]);
                parts.push(format!("{ks}:{vs}"));
            }
            format!("{{{}}}", parts.join(","))
        }
        Value::Array(items) => {
            let parts: Vec<String> = items.iter().map(canonical_json).collect();
            format!("[{}]", parts.join(","))
        }
        other => serde_json::to_string(other).unwrap_or_default(),
    }
}

fn check_unique_layers(layers: &[crate::config::LayerEntry]) -> Result<(), SettingsError> {
    let mut seen = std::collections::BTreeSet::new();
    for entry in layers {
        let cname = entry.name.trim();
        if !seen.insert(cname) {
            return Err(SettingsError(format!("layers 包含重复算法层：{cname}")));
        }
    }
    Ok(())
}

fn check_unique_selected(selected: &[String]) -> Result<Vec<(String, u32)>, SettingsError> {
    let mut seen = std::collections::BTreeSet::new();
    let mut out = Vec::with_capacity(selected.len());
    for raw in selected {
        let (name, ver) = parse_algo_ref(raw, "算法层")?;
        if !seen.insert(name.clone()) {
            return Err(SettingsError(format!("layers 包含重复算法层：{name}")));
        }
        if name == "overlap" {
            return Err(SettingsError("overlap 是 merge 算法，不是 layer".into()));
        }
        out.push((name, ver));
    }
    Ok(out)
}

pub fn resolve_settings(
    cfg: &Config,
    layers_override: Option<&[String]>,
    merge_override: Option<&str>,
    bundle: &BundleParams,
) -> Result<ResolvedSettings, SettingsError> {
    validate_ops(cfg)?;
    let profile = if bundle.types {
        if !VALID_PROFILES.contains(&cfg.index.profile.as_str()) {
            return Err(SettingsError(format!(
                "未知语言档案：{}（可用：auto, ts, py, rs）",
                cfg.index.profile
            )));
        }
        Some(cfg.index.profile.clone())
    } else {
        None
    };

    let selected_layers: Vec<String> = match layers_override {
        Some(ls) => ls.to_vec(),
        None => cfg.layers.iter().map(|l| l.name.clone()).collect(),
    };
    if selected_layers.is_empty() {
        return Err(SettingsError(
            "layers 不能为空（至少启用一个算法层）".into(),
        ));
    }
    check_unique_layers(&cfg.layers)?;
    let parsed_layers = check_unique_selected(&selected_layers)?;
    let mut layer_records = Vec::with_capacity(parsed_layers.len());
    for (name, ver) in parsed_layers {
        let sha = algo_impl_sha(&name).unwrap_or_default();
        let mut params = default_layer_params(&name);
        if let Some(entry) = cfg.layers.iter().find(|l| l.name == name) {
            if let Some(ev) = entry.version {
                if ev != ver {
                    return Err(SettingsError(format!(
                        "算法层 {name} 没有版本 {ev}（当前版本：{ver}）"
                    )));
                }
            }
            for (k, v) in &entry.params {
                validate_algo_param(&name, k, v)?;
                params.insert(k.clone(), v.clone());
            }
        }
        layer_records.push(AlgoRecord {
            name,
            version: ver,
            params,
            impl_sha: sha,
        });
    }

    let (merge_name, merge_ver) = parse_algo_ref(
        merge_override.unwrap_or(cfg.merge.name.as_str()),
        "merge 算法",
    )?;
    if merge_name != "overlap" {
        return Err(SettingsError(format!(
            "未知 merge 算法：{merge_name}（可用：overlap）"
        )));
    }
    if let Some(ev) = cfg.merge.version {
        if ev != merge_ver {
            return Err(SettingsError(format!(
                "merge 算法 {merge_name} 没有版本 {ev}（当前版本：{merge_ver}）"
            )));
        }
    }
    let mut merge_params = default_layer_params(&merge_name);
    if cfg.merge.name == merge_name {
        for (k, v) in &cfg.merge.params {
            validate_algo_param(&merge_name, k, v)?;
            merge_params.insert(k.clone(), v.clone());
        }
    }
    let merge_record = AlgoRecord {
        name: merge_name.clone(),
        version: merge_ver,
        params: merge_params,
        impl_sha: algo_impl_sha(&merge_name).unwrap_or_default(),
    };

    let bundle_map = bundle_to_map(bundle);
    let mut id_bundle = Map::new();
    for k in [
        "context",
        "member_lines",
        "max_members",
        "max_lines",
        "types",
    ] {
        if let Some(v) = bundle_map.get(k) {
            id_bundle.insert(k.to_string(), v.clone());
        }
    }
    let index = ResolvedIndex {
        include: cfg.index.include.clone(),
        exclude: cfg.index.exclude.clone(),
        profile,
    };
    let payload = json!({
        "versions": {"candidates": protocol::spec().versions.candidates},
        "layers": layer_records,
        "merge": merge_record,
        "index": index,
        "bundle": Value::Object(id_bundle),
    });
    let canon = canonical_json(&payload);
    let mut h = Sha1::new();
    h.update(canon.as_bytes());
    let fingerprint: String = format!("{:x}", h.finalize()).chars().take(12).collect();

    Ok(ResolvedSettings {
        algorithms: ResolvedAlgorithms {
            layers: layer_records,
            merge: merge_record,
        },
        bundle: bundle_map,
        index,
        fingerprint,
    })
}

pub fn describe_layers_lang(lang: Lang) -> Vec<LayerInfo> {
    vec![
        LayerInfo {
            kind: "layer",
            name: "samename",
            version: 1,
            title: lang.pick(
                "Same top-level definition name across files",
                "同名顶层定义（跨文件）",
            ),
            impl_sha: algo_impl_sha("samename").unwrap_or_default(),
            params: default_layer_params("samename"),
        },
        LayerInfo {
            kind: "layer",
            name: "fieldset",
            version: 8,
            title: lang.pick(
                "Shared fields + literals + AST rule gate + SCIP inheritance/call signals",
                "同字段 + 字面量 + AST 规则门控 + SCIP 继承/调用软信号",
            ),
            impl_sha: algo_impl_sha("fieldset").unwrap_or_default(),
            params: default_layer_params("fieldset"),
        },
        LayerInfo {
            kind: "layer",
            name: "ast_shape",
            version: 1,
            title: lang.pick(
                "Normalized AST 2-gram skeleton (opt-in, rename-resistant)",
                "归一化 AST 2-gram 结构骨架（opt-in，抗全改名）",
            ),
            impl_sha: algo_impl_sha("ast_shape").unwrap_or_default(),
            params: default_layer_params("ast_shape"),
        },
        LayerInfo {
            kind: "merge",
            name: "overlap",
            version: 8,
            title: lang.pick(
                "Cluster-level complete-link cross-layer merge (Jaccard)",
                "cluster 级 complete-link 跨层合并（Jaccard）",
            ),
            impl_sha: algo_impl_sha("overlap").unwrap_or_default(),
            params: default_layer_params("overlap"),
        },
    ]
}

pub fn describe_layers() -> Vec<LayerInfo> {
    describe_layers_lang(Lang::Zh)
}

pub fn describe_adapters_lang(repo: &Path, cfg: &Config, lang: Lang) -> Vec<AdapterInfo> {
    let items: [(&str, &str, &str, &str); 4] = [
        (
            "scip-typescript",
            lang.pick(
                "TS/JS indexer (outputs binary index.scip)",
                "TS/JS 索引器（直接产出 index.scip）",
            ),
            "scip-typescript",
            "node/node_modules/.bin/scip-typescript",
        ),
        (
            "scip-python",
            lang.pick(
                "Python indexer (outputs binary index.scip)",
                "Python 索引器（直接产出 index.scip）",
            ),
            "scip-python",
            "node/node_modules/.bin/scip-python",
        ),
        (
            "scip-rust",
            lang.pick(
                "Rust indexer (rust-analyzer scip)",
                "Rust 索引器（rust-analyzer scip）",
            ),
            "rust-analyzer",
            "bin/rust-analyzer",
        ),
        (
            "prebuilt",
            lang.pick(
                "Reuse an existing binary index.scip",
                "复用现成二进制 index.scip",
            ),
            "",
            "",
        ),
    ];
    let mut out = Vec::new();
    for (name, help, bin_name, rel) in items {
        if name == "prebuilt" {
            let p = adapters::prebuilt::resolve_source_path(repo, cfg);
            let ok = p.is_file();
            let reason = if ok {
                String::new()
            } else if lang.is_zh() {
                format!("找不到 {}", p.display())
            } else {
                format!("not found: {}", p.display())
            };
            out.push(AdapterInfo {
                name,
                help,
                available: ok,
                reason,
                version: "prebuilt".to_string(),
            });
            continue;
        }
        match adapters::find_tool(cfg, bin_name, rel) {
            Some(bin) => match adapters::probe_tool_version(&bin, cfg) {
                Ok(ver) => out.push(AdapterInfo {
                    name,
                    help,
                    available: true,
                    reason: String::new(),
                    version: format!("{bin_name}={ver}"),
                }),
                Err(err) => out.push(AdapterInfo {
                    name,
                    help,
                    available: false,
                    reason: if lang.is_zh() {
                        format!("{bin_name} 健康检查失败：{err}")
                    } else {
                        format!("{bin_name} health check failed: {err}")
                    },
                    version: "?".to_string(),
                }),
            },
            None => out.push(AdapterInfo {
                name,
                help,
                available: false,
                reason: if lang.is_zh() {
                    format!("缺工具：{bin_name}")
                } else {
                    format!("missing tool: {bin_name}")
                },
                version: "?".to_string(),
            }),
        }
    }
    out
}

pub fn describe_adapters(repo: &Path, cfg: &Config) -> Vec<AdapterInfo> {
    describe_adapters_lang(repo, cfg, Lang::Zh)
}
