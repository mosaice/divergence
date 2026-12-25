//! OpenAI 兼容 `/chat/completions` 客户端（唯一网络点，纯 Rust `ureq` + `rustls`）。

use std::fmt;
use std::io::Read;
use std::time::Duration;

use serde_json::{json, Value};

const MAX_RESPONSE_BYTES: u64 = 2 * 1024 * 1024;
const MAX_ERROR_BYTES: u64 = 4096;
const MAX_ERROR_SNIPPET: usize = 500;
const MAX_REDIRECTS: usize = 5;
pub const MAX_TIMEOUT_SEC: f64 = 3600.0;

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

fn validate_timeout(timeout_sec: f64) -> Result<Duration, ProviderError> {
    if !timeout_sec.is_finite() || timeout_sec <= 0.0 || timeout_sec > MAX_TIMEOUT_SEC {
        return Err(ProviderError::new(
            format!("非法的 judge.timeout_sec：{timeout_sec}（须在 (0, {MAX_TIMEOUT_SEC}] 之间）"),
            false,
        ));
    }
    Ok(Duration::from_secs_f64(timeout_sec))
}

fn validate_endpoint(raw: &str) -> Result<String, ProviderError> {
    let trimmed = raw.trim().trim_end_matches('/');
    if trimmed.is_empty() {
        return Err(ProviderError::new("缺少 judge.endpoint", false));
    }
    if trimmed
        .chars()
        .any(|c| c.is_ascii_control() || c.is_whitespace())
    {
        return Err(ProviderError::new(
            format!("endpoint 包含非法控制字符或空白：{trimmed:?}"),
            false,
        ));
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
    if trimmed.contains('?') || trimmed.contains('#') {
        return Err(ProviderError::new(
            format!("endpoint 不能包含 query 或 fragment：{trimmed}"),
            false,
        ));
    }
    let authority = rest.split('/').next().unwrap_or("");
    if authority.is_empty()
        || authority.contains('@')
        || authority.contains('\\')
        || origin_of(trimmed).is_none()
    {
        return Err(ProviderError::new(
            format!("endpoint 主机名非法或包含 userinfo：{trimmed}"),
            false,
        ));
    }
    if trimmed.ends_with("/chat/completions") {
        Ok(trimmed.to_string())
    } else {
        Ok(format!("{trimmed}/chat/completions"))
    }
}

fn origin_of(url: &str) -> Option<(String, String, u16)> {
    let (scheme, rest) = url.split_once("://")?;
    let scheme_l = scheme.to_ascii_lowercase();
    let default_port = if scheme_l == "https" { 443 } else { 80 };
    let authority = rest.split(['/', '?', '#']).next()?;
    let host_port = authority.rsplit('@').next().unwrap_or(authority);
    let (host, port) = if let Some(after) = host_port.strip_prefix('[') {
        let (ipv6, tail) = after.split_once(']')?;
        let port = if let Some(p) = tail.strip_prefix(':') {
            p.parse::<u16>().ok()?
        } else if tail.is_empty() {
            default_port
        } else {
            return None;
        };
        (format!("[{}]", ipv6.to_ascii_lowercase()), port)
    } else if let Some((h, p)) = host_port.rsplit_once(':') {
        if h.contains(':') {
            return None;
        }
        let port = p.parse::<u16>().ok()?;
        (h.to_ascii_lowercase(), port)
    } else {
        (host_port.to_ascii_lowercase(), default_port)
    };
    if host.is_empty() {
        return None;
    }
    Some((scheme_l, host, port))
}

fn is_absolute_url(loc: &str) -> bool {
    let Some((scheme, _)) = loc.split_once("://") else {
        return false;
    };
    let mut chars = scheme.chars();
    let Some(first) = chars.next() else {
        return false;
    };
    first.is_ascii_alphabetic()
        && chars.all(|c| c.is_ascii_alphanumeric() || matches!(c, '+' | '-' | '.'))
}

fn validate_redirect_url(url: &str) -> Result<String, ProviderError> {
    if url
        .chars()
        .any(|c| c.is_ascii_control() || c.is_whitespace())
    {
        return Err(ProviderError::new(
            format!("重定向 URL 包含非法控制字符或空白：{url:?}"),
            false,
        ));
    }
    let Some((scheme, rest)) = url.split_once("://") else {
        return Err(ProviderError::new("非法重定向 URL", false));
    };
    if !scheme.eq_ignore_ascii_case("http") && !scheme.eq_ignore_ascii_case("https") {
        return Err(ProviderError::new(
            format!("拒绝重定向到非 http/https 协议：{scheme}"),
            false,
        ));
    }
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    if authority.is_empty()
        || authority.contains('@')
        || authority.contains('\\')
        || origin_of(url).is_none()
    {
        return Err(ProviderError::new(
            format!("非法重定向主机名或包含 userinfo：{url}"),
            false,
        ));
    }
    Ok(url.to_string())
}

fn resolve_redirect(base: &str, location: &str) -> Result<String, ProviderError> {
    let loc = location.trim();
    if is_absolute_url(loc) {
        return validate_redirect_url(loc);
    }
    let (scheme, rest) = base
        .split_once("://")
        .ok_or_else(|| ProviderError::new("非法基础 URL", false))?;
    if let Some(rel) = loc.strip_prefix("//") {
        return validate_redirect_url(&format!("{scheme}://{rel}"));
    }
    let authority = rest.split(['/', '?', '#']).next().unwrap_or("");
    let origin = format!("{scheme}://{authority}");
    let resolved = if loc.starts_with('/') {
        format!("{origin}{loc}")
    } else {
        let path_part = rest.split(['?', '#']).next().unwrap_or(rest);
        let path = path_part.find('/').map_or("/", |idx| &path_part[idx..]);
        let dir = path.rfind('/').map_or("/", |idx| &path[..=idx]);
        format!("{origin}{dir}{loc}")
    };
    validate_redirect_url(&resolved)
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

fn read_truncated(resp: ureq::Response, limit: u64) -> Vec<u8> {
    let mut reader = resp.into_reader().take(limit);
    let mut buf = Vec::new();
    let _ = reader.read_to_end(&mut buf);
    buf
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

/// 构建可复用的 `ureq::Agent`（禁用自动重定向，由 `complete_with_agent` 严格校验）。
pub fn build_agent(timeout_sec: f64) -> Result<ureq::Agent, ProviderError> {
    let timeout = validate_timeout(timeout_sec)?;
    Ok(ureq::AgentBuilder::new()
        .redirects(0)
        .timeout(timeout)
        .build())
}

fn is_retryable_status(code: u16) -> bool {
    code == 408 || code == 429 || (500..=599).contains(&code) && !matches!(code, 501 | 505)
}

fn is_retryable_transport(kind: ureq::ErrorKind) -> bool {
    matches!(
        kind,
        ureq::ErrorKind::Dns | ureq::ErrorKind::ConnectionFailed | ureq::ErrorKind::Io
    )
}

/// 调用 OpenAI 兼容 `/chat/completions`，跨源重定向自动剥离 `Authorization` 并拒绝 HTTPS 降级。
pub fn complete(cfg: &ProviderConfig, system: &str, user: &str) -> Result<String, ProviderError> {
    let agent = build_agent(cfg.timeout_sec)?;
    complete_with_agent(&agent, cfg, system, user)
}

/// 使用外部复用的 `ureq::Agent` 调用 `/chat/completions`。
pub fn complete_with_agent(
    agent: &ureq::Agent,
    cfg: &ProviderConfig,
    system: &str,
    user: &str,
) -> Result<String, ProviderError> {
    if cfg.model.trim().is_empty() {
        return Err(ProviderError::new("缺少 judge.model", false));
    }
    let start_url = validate_endpoint(&cfg.endpoint)?;
    let payload = json!({
        "model": cfg.model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
    });

    let trimmed_key = cfg
        .api_key
        .as_deref()
        .map(str::trim)
        .filter(|k| !k.is_empty());
    let mut url = start_url.clone();
    let mut send_auth = trimmed_key.is_some();
    let start_origin = origin_of(&start_url);

    let mut ever_https = matches!(&start_origin, Some((s, _, _)) if s == "https");
    for hop in 0..=MAX_REDIRECTS {
        let mut req = agent.post(&url).set("Content-Type", "application/json");
        if send_auth {
            if let Some(key) = trimmed_key {
                req = req.set("Authorization", &format!("Bearer {key}"));
            }
        }
        let result = req.send_json(&payload);
        match result {
            Ok(resp) => {
                let status = resp.status();
                if matches!(status, 301 | 302 | 303 | 307 | 308) {
                    if hop >= MAX_REDIRECTS {
                        return Err(ProviderError::new("重定向次数过多", false));
                    }
                    let loc = resp
                        .header("Location")
                        .ok_or_else(|| ProviderError::new("重定向响应缺少 Location 头", false))?;
                    let next_url = resolve_redirect(&url, loc)?;
                    let next_origin = origin_of(&next_url);
                    if let Some((ref n_scheme, _, _)) = next_origin {
                        if ever_https && n_scheme == "http" {
                            return Err(ProviderError::new(
                                "拒绝从 https 降级重定向到 http",
                                false,
                            ));
                        }
                        if n_scheme == "https" {
                            ever_https = true;
                        }
                    }
                    let same_origin = matches!(
                        (&start_origin, &next_origin),
                        (Some(a), Some(b)) if a == b
                    );
                    if !same_origin {
                        send_auth = false;
                    }
                    url = next_url;
                    continue;
                }
                if (300..400).contains(&status) {
                    return Err(ProviderError::new(
                        format!("不支持的重定向状态码：HTTP {status}"),
                        false,
                    ));
                }
                let bytes = read_capped(resp, MAX_RESPONSE_BYTES)?;
                return extract_content(&bytes);
            }
            Err(ureq::Error::Status(code, resp)) => {
                let err_bytes = read_truncated(resp, MAX_ERROR_BYTES);
                let snippet = sanitize_snippet(&err_bytes, trimmed_key);
                return Err(ProviderError::new(
                    format!("HTTP {code}：{snippet}"),
                    is_retryable_status(code),
                ));
            }
            Err(ureq::Error::Transport(t)) => {
                let retryable = is_retryable_transport(t.kind());
                let msg = sanitize_snippet(t.to_string().as_bytes(), trimmed_key);
                return Err(ProviderError::new(
                    format!("网络/超时错误：{msg}"),
                    retryable,
                ));
            }
        }
    }
    Err(ProviderError::new("重定向次数过多", false))
}
