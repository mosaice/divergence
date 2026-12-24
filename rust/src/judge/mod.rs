//! 判断协议：冻结 prompt 哈希、回复 JSON 解析、格式/窗口校验 `validate`、五态推导 `state_of`。

pub mod provider;
pub mod run;

use std::collections::BTreeMap;
use std::sync::OnceLock;

use regex::Regex;
use serde_json::Value;
use sha1::{Digest, Sha1};

use crate::model::parse_member;
use crate::protocol;

pub const PROMPT_MD: &str = include_str!("../../../src/divergence/judge/prompt.md");

static PROMPT_SHA: OnceLock<String> = OnceLock::new();
static RANGE_RE: OnceLock<Option<Regex>> = OnceLock::new();

pub fn prompt_sha() -> &'static str {
    PROMPT_SHA
        .get_or_init(|| {
            let mut h = Sha1::new();
            h.update(PROMPT_MD.as_bytes());
            format!("{:x}", h.finalize())
        })
        .as_str()
}

fn range_re() -> Option<&'static Regex> {
    RANGE_RE
        .get_or_init(|| Regex::new(r#"([^\s`'"()\[\]（）【】，,；;、：]+):(\d+)(?:-(\d+))?"#).ok())
        .as_ref()
}

/// 从模型回复里提取单个 JSON 对象（允许包在 ```` ```json ... ``` ```` 围栏里）。
pub fn parse_json_reply(text: &str) -> Result<Value, String> {
    let mut s = text.trim();
    if let Some(start_fence) = s.find("```") {
        let after = &s[start_fence + 3..];
        let after = if after.len() >= 4 && after[..4].eq_ignore_ascii_case("json") {
            &after[4..]
        } else {
            after
        };
        let after = after.trim_start_matches(['\r', '\n']);
        if let Some(end_fence) = after.find("```") {
            s = after[..end_fence].trim();
        }
    }
    let start = s
        .find('{')
        .ok_or_else(|| "回复里没有 JSON 对象".to_string())?;
    let end = s
        .rfind('}')
        .ok_or_else(|| "回复里没有 JSON 对象".to_string())?;
    if end < start {
        return Err("回复里没有 JSON 对象".to_string());
    }
    let val: Value =
        serde_json::from_str(&s[start..=end]).map_err(|e| format!("回复 JSON 解析失败：{e}"))?;
    if !val.is_object() {
        return Err("回复必须是 JSON 对象".to_string());
    }
    Ok(val)
}

fn member_windows(members: &[String], context: usize) -> BTreeMap<String, Vec<(usize, usize)>> {
    let mut out: BTreeMap<String, Vec<(usize, usize)>> = BTreeMap::new();
    for m in members {
        let parsed = parse_member(m);
        let lo = (parsed.start as usize).saturating_sub(context).max(1);
        let hi = (parsed.end as usize).saturating_add(context);
        out.entry(parsed.path).or_default().push((lo, hi));
    }
    out
}

fn check_refs(text: &str, windows: &BTreeMap<String, Vec<(usize, usize)>>) -> Result<(), String> {
    let Some(re) = range_re() else {
        return Ok(());
    };
    for cap in re.captures_iter(text) {
        let path = &cap[1];
        let Some(spans) = windows.get(path) else {
            continue;
        };
        let line: usize = cap[2]
            .parse()
            .map_err(|_| format!("证据行号非法：{path}:{}", &cap[2]))?;
        let end_line: usize = match cap.get(3) {
            Some(m) => m
                .as_str()
                .parse()
                .map_err(|_| format!("证据结束行号非法：{path}:{}", m.as_str()))?,
            None => line,
        };
        if end_line < line {
            return Err(format!("证据行范围非法：{path}:{line}-{end_line}"));
        }
        if !spans.iter().any(|&(lo, hi)| lo <= line && line <= hi) {
            return Err(format!("证据行号不在材料包范围内：{path}:{line}"));
        }
        if !spans
            .iter()
            .any(|&(lo, hi)| lo <= end_line && end_line <= hi)
        {
            return Err(format!(
                "证据结束行号不在材料包范围内：{path}:{line}-{end_line}"
            ));
        }
    }
    Ok(())
}

fn non_empty_str(val: Option<&Value>) -> Option<&str> {
    val.and_then(Value::as_str).filter(|s| !s.trim().is_empty())
}

fn validate_diff_points(
    doc: &Value,
    windows: &BTreeMap<String, Vec<(usize, usize)>>,
    problems: &mut Vec<String>,
) {
    let Some(points) = doc.get("diff_points").and_then(Value::as_array) else {
        problems.push("consistent=no 必须给 diff_points（同一个输入下两边各算出什么）".into());
        return;
    };
    if points.is_empty() {
        problems.push("consistent=no 必须给 diff_points（同一个输入下两边各算出什么）".into());
        return;
    }
    for (i, p) in points.iter().enumerate() {
        if non_empty_str(p.get("when")).is_none() {
            problems.push(format!("diff_points[{i}] 缺非空 when"));
            continue;
        }
        for side in ["a", "b"] {
            let sd = p.get(side);
            let rf = non_empty_str(sd.and_then(|v| v.get("ref")));
            let res = non_empty_str(sd.and_then(|v| v.get("result")));
            let (Some(rf), Some(_)) = (rf, res) else {
                problems.push(format!("diff_points[{i}].{side} 需要非空 ref 与 result"));
                continue;
            };
            if let Err(msg) = check_refs(rf, windows) {
                problems.push(format!("diff_points[{i}].{side}.ref {msg}"));
            }
        }
    }
}

fn validate_evidence_and_refs(
    doc: &Value,
    windows: &BTreeMap<String, Vec<(usize, usize)>>,
    problems: &mut Vec<String>,
) {
    let min_ev = protocol::spec().standards.min_evidence;
    let Some(ev_arr) = doc.get("evidence").and_then(Value::as_array) else {
        problems.push(format!("evidence 至少 {min_ev} 项"));
        return;
    };
    if ev_arr.len() < min_ev {
        problems.push(format!("evidence 至少 {min_ev} 项"));
        return;
    }
    for (i, ev) in ev_arr.iter().enumerate() {
        let Some(s) = non_empty_str(Some(ev)) else {
            problems.push(format!("evidence[{i}] 必须是非空字符串"));
            continue;
        };
        if let Err(msg) = check_refs(s, windows) {
            problems.push(format!("evidence[{i}] {msg}"));
        }
    }
    for field in ["divergence", "fact", "impact", "canonical"] {
        if let Some(s) = non_empty_str(doc.get(field)) {
            if let Err(msg) = check_refs(s, windows) {
                problems.push(format!("{field} {msg}"));
            }
        }
    }
}

/// 校验判断 JSON 是否符合协议；不合规返回全部问题列表。
pub fn validate(doc: &Value, members: &[String], context: usize) -> Result<(), Vec<String>> {
    if !doc.is_object() {
        return Err(vec!["判断必须是 JSON 对象".to_string()]);
    }
    let spec = protocol::spec();
    let mut problems = Vec::new();

    let verdict = doc.get("verdict").and_then(Value::as_str).unwrap_or("");
    if !spec.verdicts.iter().any(|v| v == verdict) {
        problems.push(format!("verdict 必须是 {} 之一", spec.verdicts.join("/")));
    }
    let consistent = doc
        .get("consistent")
        .and_then(Value::as_str)
        .unwrap_or("unknown");
    if !spec.consistents.iter().any(|c| c == consistent) {
        problems.push(format!(
            "consistent 必须是 {} 之一",
            spec.consistents.join("/")
        ));
    }
    let confidence = doc.get("confidence").and_then(Value::as_str).unwrap_or("");
    if !spec.severities.iter().any(|s| s == confidence) {
        problems.push(format!(
            "confidence 必须是 {} 之一",
            spec.severities.join("/")
        ));
    }
    if non_empty_str(doc.get("fact")).is_none() {
        problems.push("fact 必填：这组在算什么（非分叉写为什么不算同一规则）".into());
    }
    let max_er = spec.standards.max_extra_reads as u64;
    if let Some(er) = doc.get("extra_reads") {
        if !er.is_null() && er.as_u64() != Some(max_er) {
            problems.push(format!("extra_reads 必须为 {max_er}：只凭材料包判断"));
        }
    }

    let windows = member_windows(members, context);
    if verdict == "fork" {
        match non_empty_str(doc.get("title")) {
            None => problems.push("fork 必填 title".into()),
            Some(t) if t.chars().count() > spec.standards.max_title => {
                problems.push(format!("title 超过 {} 字", spec.standards.max_title));
            }
            Some(_) => {}
        }
        if non_empty_str(doc.get("impact")).is_none() {
            problems.push("fork 必填 impact（一句话：什么情况会不同、可能什么后果）".into());
        }
        let sev = doc.get("severity").and_then(Value::as_str).unwrap_or("");
        if !spec.severities.iter().any(|s| s == sev) {
            problems.push(format!(
                "fork 必填 severity（{}）",
                spec.severities.join("/")
            ));
        }
        if consistent == "no" {
            validate_diff_points(doc, &windows, &mut problems);
            if non_empty_str(doc.get("divergence")).is_none() {
                problems.push("consistent=no 必须给 divergence（哪两处、什么输入下不同）".into());
            }
        }
    }
    validate_evidence_and_refs(doc, &windows, &mut problems);
    if problems.is_empty() {
        Ok(())
    } else {
        Err(problems)
    }
}

/// 由 `(ai, human)` 推导五态（INV-1：人工一旦给了 `verdict`，一致性也只听人的）。
pub fn state_of(ai: Option<&Value>, human: Option<&Value>) -> &'static str {
    let st = &protocol::spec().statuses;
    let h_verdict = human.and_then(|v| non_empty_str(v.get("verdict")));
    let (verdict, consistent) = if let Some(hv) = h_verdict {
        let hc = human
            .and_then(|v| non_empty_str(v.get("consistent")))
            .unwrap_or("unknown");
        (Some(hv), hc)
    } else {
        let av = ai.and_then(|v| non_empty_str(v.get("verdict")));
        let ac = ai
            .and_then(|v| non_empty_str(v.get("consistent")))
            .unwrap_or("unknown");
        (av, ac)
    };
    match verdict {
        Some("fork") => match consistent {
            "no" => st.action.as_str(),
            "yes" => st.consistent.as_str(),
            _ => st.pending.as_str(),
        },
        Some("shared-shape") | Some("unrelated") => st.not_fork.as_str(),
        _ => st.unjudged.as_str(),
    }
}
