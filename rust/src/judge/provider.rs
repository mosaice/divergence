//! OpenAI 兼容 `/chat/completions` 客户端（唯一网络点，纯 Rust `ureq` + `rustls`）。

use std::fmt;
use std::io::Read;
use std::time::Duration;

use serde_json::{json, Value};

const MAX_RESPONSE_BYTES: u64 = 2 * 1024 * 1024;
const MAX_ERROR_BYTES: u64 = 4096;
const MAX_ERROR_SNIPPET: usize = 500;
const MAX_REDIRECTS: usize = 5;

#[derive(Debug, Clone)]
pub struct ProviderError {
    pub message: String,
    pub retryable: bool,
}

impl ProviderError {
    fn new(msg: impl Into<String>, retryable: bool) -> Self {
        Self {
            message: msg.into(),
            retryable,
        }
    }
}

impl fmt::Display for ProviderError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.message)
    }
}

impl std::error::Error for ProviderError {}

#[derive(Debug, Clone)]
pub struct ProviderConfig {
    pub endpoint: String,
    pub model: String,
    pub api_key: Option<String>,
    pub timeout_sec: f64,
}

fn validate_endpoint(raw: &str) -> Result<String, ProviderError> {
    let trimmed = raw.trim().trim_end_matches('/');
    if trimmed.is_empty() {
        return Err(ProviderError::new("缺少 judge.endpoint", false));
    }
    let Some((scheme, rest)) = trimmed.split_once("://") else {
        return Err(ProviderError::new(
            format!("非法的 endpoint（须以 http:// 或 https:// 开头）：{trimmed}"),
            false,
        ));
    };
    if !scheme.eq_ignore_ascii_case("http") && !scheme.eq_ignore_ascii_case("https") {
        return Err(ProviderError::new(
            format!("不支持的 endpoint 协议：{scheme}（仅允许 http/https）"),
            false,
        ));
    }
    let authority = rest.split('/').next().unwrap_or("");
    if authority.is_empty() {
        return Err(ProviderError::new(
            format!("endpoint 缺少主机名：{trimmed}"),
            false,
        ));
    }
    Ok(format!("{trimmed}/chat/completions"))
}

fn origin_of(url: &str) -> Option<(String, String, u16)> {
    let (scheme, rest) = url.split_once("://")?;
    let scheme_l = scheme.to_ascii_lowercase();
    let default_port = if scheme_l == "https" { 443 } else { 80 };
    let authority = rest.split(['/', '?', '#']).next()?;
    let host_port = authority.rsplit('@').next().unwrap_or(authority);
    let (host, port) = if let Some(after) = host_port.strip_prefix('[') {
        let (ipv6, tail) = after.split_once(']')?;
        let port = tail
            .strip_prefix(':')
            .and_then(|p| p.parse::<u16>().ok())
            .unwrap_or(default_port);
        (format!("[{}]", ipv6.to_ascii_lowercase()), port)
    } else if let Some((h, p)) = host_port.rsplit_once(':') {
        let port = p.parse::<u16>().ok().unwrap_or(default_port);
        (h.to_ascii_lowercase(), port)
    } else {
        (host_port.to_ascii_lowercase(), default_port)
    };
    if host.is_empty() {
        return None;
    }
    Some((scheme_l, host, port))
}

fn resolve_redirect(base: &str, location: &str) -> Result<String, ProviderError> {
    let loc = location.trim();
    if loc.contains("://") {
        let (scheme, _) = loc
            .split_once("://")
            .ok_or_else(|| ProviderError::new("非法重定向 URL", false))?;
        if !scheme.eq_ignore_ascii_case("http") && !scheme.eq_ignore_ascii_case("https") {
            return Err(ProviderError::new(
                format!("拒绝重定向到非 http/https 协议：{scheme}"),
                false,
            ));
        }
        return Ok(loc.to_string());
    }
    if let Some(rest) = loc.strip_prefix("//") {
        let scheme = base.split_once("://").map_or("https", |(s, _)| s);
        return Ok(format!("{scheme}://{rest}"));
    }
    let (scheme, rest) = base
        .split_once("://")
        .ok_or_else(|| ProviderError::new("非法基础 URL", false))?;
    let authority = rest.split('/').next().unwrap_or("");
    let origin = format!("{scheme}://{authority}");
    if loc.starts_with('/') {
        Ok(format!("{origin}{loc}"))
    } else {
        let path = rest.find('/').map_or("/", |idx| &rest[idx..]);
        let dir = path.rfind('/').map_or("/", |idx| &path[..=idx]);
        Ok(format!("{origin}{dir}{loc}"))
    }
}

fn read_capped(resp: ureq::Response, limit: u64) -> Result<Vec<u8>, ProviderError> {
    let mut reader = resp.into_reader().take(limit + 1);
    let mut buf = Vec::new();
    reader
        .read_to_end(&mut buf)
        .map_err(|e| ProviderError::new(format!("读取响应失败：{e}"), true))?;
    if (buf.len() as u64) > limit {
        return Err(ProviderError::new(
            format!("响应体超过上限（>{limit} 字节）"),
            false,
        ));
    }
    Ok(buf)
}

fn sanitize_snippet(bytes: &[u8], api_key: Option<&str>) -> String {
    let mut s = String::from_utf8_lossy(bytes)
        .replace(['\r', '\n'], " ")
        .trim()
        .to_string();
    if let Some(k) = api_key.filter(|v| !v.is_empty()) {
        s = s.replace(k, "***");
    }
    s.chars().take(MAX_ERROR_SNIPPET).collect()
}

fn extract_content(body: &[u8]) -> Result<String, ProviderError> {
    let val: Value = serde_json::from_slice(body)
        .map_err(|e| ProviderError::new(format!("模型响应不是合法 JSON：{e}"), false))?;
    val.get("choices")
        .and_then(Value::as_array)
        .and_then(|arr| arr.first())
        .and_then(|c| c.get("message"))
        .and_then(|m| m.get("content"))
        .and_then(Value::as_str)
        .map(str::to_string)
        .ok_or_else(|| ProviderError::new("模型响应缺少 choices[0].message.content", false))
}

/// 调用 OpenAI 兼容 `/chat/completions`，跨源重定向自动剥离 `Authorization`。
pub fn complete(cfg: &ProviderConfig, system: &str, user: &str) -> Result<String, ProviderError> {
    if cfg.model.trim().is_empty() {
        return Err(ProviderError::new("缺少 judge.model", false));
    }
    let start_url = validate_endpoint(&cfg.endpoint)?;
    let timeout = Duration::from_secs_f64(cfg.timeout_sec.max(1.0));
    let agent = ureq::AgentBuilder::new()
        .redirects(0)
        .timeout(timeout)
        .build();
    let payload = json!({
        "model": cfg.model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
    });

    let mut url = start_url.clone();
    let mut send_auth = cfg.api_key.as_deref().is_some_and(|k| !k.is_empty());
    let start_origin = origin_of(&start_url);

    for hop in 0..=MAX_REDIRECTS {
        let mut req = agent.post(&url).set("Content-Type", "application/json");
        if send_auth {
            if let Some(key) = cfg.api_key.as_deref() {
                req = req.set("Authorization", &format!("Bearer {key}"));
            }
        }
        let result = req.send_json(&payload);
        match result {
            Ok(resp) => {
                let status = resp.status();
                if (300..400).contains(&status) {
                    if hop >= MAX_REDIRECTS {
                        return Err(ProviderError::new("重定向次数过多", false));
                    }
                    let loc = resp
                        .header("Location")
                        .ok_or_else(|| ProviderError::new("重定向响应缺少 Location 头", false))?;
                    let next_url = resolve_redirect(&url, loc)?;
                    if origin_of(&next_url) != start_origin {
                        send_auth = false;
                    }
                    url = next_url;
                    continue;
                }
                let bytes = read_capped(resp, MAX_RESPONSE_BYTES)?;
                return extract_content(&bytes);
            }
            Err(ureq::Error::Status(code, resp)) => {
                let err_bytes = read_capped(resp, MAX_ERROR_BYTES).unwrap_or_default();
                let snippet = sanitize_snippet(&err_bytes, cfg.api_key.as_deref());
                let retryable = code >= 500 || code == 429;
                return Err(ProviderError::new(
                    format!("HTTP {code}：{snippet}"),
                    retryable,
                ));
            }
            Err(ureq::Error::Transport(t)) => {
                let msg = sanitize_snippet(t.to_string().as_bytes(), cfg.api_key.as_deref());
                return Err(ProviderError::new(format!("网络/超时错误：{msg}"), true));
            }
        }
    }
    Err(ProviderError::new("重定向次数过多", false))
}
