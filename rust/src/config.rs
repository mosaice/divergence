//! 强类型配置：`divergence.json` 加载、默认值、路径口径 `kept()`、脱敏环境变量。

use std::collections::BTreeMap;
use std::ffi::OsString;
use std::fmt;
use std::path::{Path, PathBuf};

use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::pathutil::expand_tilde;

const ENV_TOOLCHAIN: &[&str] = &["DIVERGENCE_TOOLCHAIN", "DV_TOOLCHAIN"];
const SECRET_EXACT_ENV: &[&str] = &[
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "AI_REVIEW_API_KEY",
    "GITHUB_TOKEN",
    "GH_TOKEN",
];
const SECRET_SUFFIX_ENV: &[&str] = &["_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD"];

#[derive(Debug, Clone)]
pub struct ConfigError(pub String);

impl fmt::Display for ConfigError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for ConfigError {}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct AdapterConfig {
    pub name: String,
    pub toolchain: String,
    pub path: String,
    pub node_heap_mb: u64,
}

impl Default for AdapterConfig {
    fn default() -> Self {
        Self {
            name: "auto".to_string(),
            toolchain: String::new(),
            path: String::new(),
            node_heap_mb: 8192,
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct IndexConfig {
    pub include: Vec<String>,
    pub exclude: Vec<String>,
    pub profile: String,
}

impl Default for IndexConfig {
    fn default() -> Self {
        Self {
            include: Vec::new(),
            exclude: vec![
                r"\.test\.".to_string(),
                r"\.spec\.".to_string(),
                r"/__tests__/".to_string(),
                r"/e2e/".to_string(),
                r"\.generated\.".to_string(),
                r"\.d\.ts$".to_string(),
                r"/node_modules/".to_string(),
                r"/dist/".to_string(),
                r"/target/".to_string(),
                r"/build/".to_string(),
                r"/__pycache__/".to_string(),
                r"/\.venv/".to_string(),
                r"/venv/".to_string(),
                r"/vendor/".to_string(),
                r"/site/".to_string(),
                r"^/fixtures/".to_string(),
                r"(^|/)test_[^/]+\.py$".to_string(),
                r"_test\.(py|go|rs)$".to_string(),
                r"\.test-support\.".to_string(),
            ],
            profile: "auto".to_string(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LayerEntry {
    pub name: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub version: Option<u32>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub params: BTreeMap<String, Value>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct MergeEntry {
    pub name: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub version: Option<u32>,
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub params: BTreeMap<String, Value>,
}

impl Default for MergeEntry {
    fn default() -> Self {
        Self {
            name: "overlap".to_string(),
            version: None,
            params: BTreeMap::new(),
        }
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct JudgeConfig {
    pub endpoint: String,
    pub model: String,
    pub api_key_env: String,
    pub parallel: usize,
    pub timeout_sec: f64,
    pub retries: usize,
}

impl Default for JudgeConfig {
    fn default() -> Self {
        Self {
            endpoint: String::new(),
            model: String::new(),
            api_key_env: "OPENAI_API_KEY".to_string(),
            parallel: 4,
            timeout_sec: 120.0,
            retries: 1,
        }
    }
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct LedgerConfig {
    pub feedback_path: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Config {
    pub adapter: AdapterConfig,
    pub index: IndexConfig,
    pub layers: Vec<LayerEntry>,
    pub merge: MergeEntry,
    pub bundle: BTreeMap<String, Value>,
    pub judge: JudgeConfig,
    pub ledger: LedgerConfig,
    #[serde(skip)]
    exclude_re: Vec<Regex>,
    #[serde(skip)]
    source_path: Option<PathBuf>,
}

impl Default for Config {
    fn default() -> Self {
        let mut cfg = Self {
            adapter: AdapterConfig::default(),
            index: IndexConfig::default(),
            layers: vec![
                LayerEntry {
                    name: "samename".to_string(),
                    version: None,
                    params: BTreeMap::new(),
                },
                LayerEntry {
                    name: "fieldset".to_string(),
                    version: None,
                    params: BTreeMap::new(),
                },
            ],
            merge: MergeEntry::default(),
            bundle: BTreeMap::new(),
            judge: JudgeConfig::default(),
            ledger: LedgerConfig::default(),
            exclude_re: Vec::new(),
            source_path: None,
        };
        let _ = cfg.compile_excludes();
        cfg
    }
}

impl Config {
    pub fn compile_excludes(&mut self) -> Result<(), ConfigError> {
        let mut compiled = Vec::with_capacity(self.index.exclude.len());
        for pat in &self.index.exclude {
            let re = Regex::new(pat)
                .map_err(|e| ConfigError(format!("index.exclude 里的正则写错了（{pat}）：{e}")))?;
            compiled.push(re);
        }
        self.exclude_re = compiled;
        Ok(())
    }

    pub fn from_json_value(value: Value, source: Option<PathBuf>) -> Result<Self, ConfigError> {
        if !value.is_object() {
            return Err(ConfigError("配置顶层必须是 JSON 对象".to_string()));
        }
        let mut cfg: Config =
            serde_json::from_value(value).map_err(|e| ConfigError(format!("配置格式错误：{e}")))?;
        cfg.compile_excludes()?;
        cfg.source_path = source;
        Ok(cfg)
    }

    /// 读配置：显式路径 -> `DIVERGENCE_CONFIG` -> `<repo>/divergence.json` -> 默认值。
    pub fn load(repo: &Path, explicit: Option<&Path>) -> Result<Self, ConfigError> {
        let env_cfg = std::env::var_os("DIVERGENCE_CONFIG")
            .filter(|v| !v.is_empty())
            .map(PathBuf::from);
        let target = if let Some(p) = explicit {
            Some(p.to_path_buf())
        } else if let Some(p) = env_cfg {
            Some(p)
        } else {
            let cand = repo.join("divergence.json");
            if cand.is_file() {
                Some(cand)
            } else {
                None
            }
        };
        let Some(path) = target else {
            return Ok(Self::default());
        };
        let text = std::fs::read_to_string(&path)
            .map_err(|e| ConfigError(format!("读不到配置 {}：{e}", path.display())))?;
        let val: Value = serde_json::from_str(&text)
            .map_err(|e| ConfigError(format!("配置不是合法 JSON {}：{e}", path.display())))?;
        Self::from_json_value(val, Some(std::fs::canonicalize(&path).unwrap_or(path)))
    }

    pub fn source_path(&self) -> Option<&Path> {
        self.source_path.as_deref()
    }

    /// 判断仓库内相对路径是否属于「手写源码」口径（统一归一化 `/` 后判定）。
    pub fn kept(&self, rel_path: &str) -> bool {
        if rel_path.is_empty() || Path::new(rel_path).is_absolute() {
            return false;
        }
        let norm = rel_path.replace('\\', "/");
        if norm.starts_with('/') || norm.split('/').any(|seg| seg == "..") {
            return false;
        }
        let probe = format!("/{}", norm.trim_start_matches('/'));
        if self.exclude_re.iter().any(|re| re.is_match(&probe)) {
            return false;
        }
        if self.index.include.is_empty() {
            return true;
        }
        self.index
            .include
            .iter()
            .any(|prefix| norm.starts_with(prefix) || norm.contains(&format!("/{prefix}")))
    }

    /// 解析工具链目录（配置项优先，其次 `DIVERGENCE_TOOLCHAIN` / `DV_TOOLCHAIN`）。
    pub fn toolchain(&self) -> Option<PathBuf> {
        let raw = if !self.adapter.toolchain.is_empty() {
            Some(self.adapter.toolchain.clone())
        } else {
            ENV_TOOLCHAIN
                .iter()
                .find_map(|name| std::env::var(name).ok().filter(|v| !v.is_empty()))
        }?;
        Some(expand_tilde(&raw))
    }

    /// 生成剥离敏感密钥后的子进程环境变量（使用 `vars_os()` 避免非 UTF-8 环境变量 panic）。
    pub fn clean_env(&self) -> Vec<(OsString, OsString)> {
        let custom_key = if self.judge.api_key_env.is_empty() {
            "OPENAI_API_KEY"
        } else {
            self.judge.api_key_env.as_str()
        };
        let mut out = Vec::new();
        let mut path_val: Option<OsString> = None;
        for (k, v) in std::env::vars_os() {
            if let Some(ks) = k.to_str() {
                let upper = ks.to_ascii_uppercase();
                if ks == custom_key
                    || SECRET_EXACT_ENV.contains(&upper.as_str())
                    || SECRET_SUFFIX_ENV.iter().any(|suf| upper.ends_with(suf))
                {
                    continue;
                }
                if upper == "PATH" {
                    path_val = Some(v);
                    continue;
                }
            }
            out.push((k, v));
        }
        if let Some(tc) = self.toolchain() {
            let mut entries = vec![
                tc.join("node").join("node_modules").join(".bin"),
                tc.join("bin"),
            ];
            if let Some(existing) = path_val {
                entries.extend(std::env::split_paths(&existing));
            }
            if let Ok(joined) = std::env::join_paths(entries) {
                out.push((OsString::from("PATH"), joined));
            }
        } else if let Some(existing) = path_val {
            out.push((OsString::from("PATH"), existing));
        }
        out
    }

    /// 从环境变量读取 judge API 密钥（密钥永不落盘）。
    pub fn judge_key(&self) -> Option<String> {
        let name = if self.judge.api_key_env.is_empty() {
            "OPENAI_API_KEY"
        } else {
            self.judge.api_key_env.as_str()
        };
        std::env::var(name).ok().filter(|v| !v.is_empty())
    }
}

#[cfg(test)]
mod tests {
    use super::Config;
    use serde_json::json;

    #[test]
    fn rejects_unknown_top_level_and_nested_fields() {
        let bad_top = json!({"unknown_section": {}});
        assert!(Config::from_json_value(bad_top, None).is_err());

        let bad_nested = json!({"judge": {"endpont": "http://localhost:11434/v1"}});
        assert!(Config::from_json_value(bad_nested, None).is_err());

        let bad_index = json!({"index": {"exlude": ["/tests/"]}});
        assert!(Config::from_json_value(bad_index, None).is_err());
    }

    #[test]
    fn clean_env_has_single_path_entry_with_toolchain_prepended() {
        let cfg = Config::from_json_value(json!({"adapter": {"toolchain": "/opt/dv-tc"}}), None);
        assert!(cfg.is_ok());
        if let Ok(cfg) = cfg {
            let env = cfg.clean_env();
            let path_entries: Vec<_> = env
                .iter()
                .filter(|(k, _)| k.to_str().is_some_and(|s| s.eq_ignore_ascii_case("PATH")))
                .collect();
            assert_eq!(path_entries.len(), 1);
            let joined = path_entries[0].1.to_string_lossy();
            assert!(joined.contains("dv-tc"));
        }
    }
}
