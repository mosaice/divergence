//! 材料包渲染与落盘：`<key>.md`（不含 `cid`，守住 INV-2）+ `bundles.json`（`key -> sha1`）。

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io;
use std::path::Path;
use std::sync::atomic::{AtomicUsize, Ordering};

use rayon::prelude::*;
use sha1::{Digest, Sha1};

use crate::algo::Candidate;
use crate::dataset::SourceCache;
use crate::langs::fence_lang;
use crate::model::parse_member;
use crate::typedecl::TypeIndex;

#[derive(Debug, Clone)]
pub struct BundleParams {
    pub context: usize,
    pub member_lines: usize,
    pub max_members: usize,
    pub max_lines: usize,
    pub types: bool,
    pub limit: usize,
}

impl Default for BundleParams {
    fn default() -> Self {
        Self {
            context: 15,
            member_lines: 120,
            max_members: 16,
            max_lines: 900,
            types: true,
            limit: 0,
        }
    }
}

fn body_range(start: usize, end: usize, line_count: usize) -> (usize, usize) {
    let n = line_count.max(1);
    let lo = start.max(1).min(n);
    let hi = end.min(n).max(lo);
    (lo, hi)
}

fn longest_backtick_run(lines: &[String]) -> usize {
    let mut best = 0usize;
    for line in lines {
        let mut cur = 0usize;
        for b in line.bytes() {
            if b == b'`' {
                cur += 1;
                best = best.max(cur);
            } else {
                cur = 0;
            }
        }
    }
    best
}

fn sha1_hex(text: &str) -> String {
    let digest = Sha1::digest(text.as_bytes());
    let mut out = String::with_capacity(40);
    for b in digest {
        use std::fmt::Write;
        let _ = write!(&mut out, "{b:02x}");
    }
    out
}

static TMP_SEQ: AtomicUsize = AtomicUsize::new(0);

/// 原子写文本文件（写同目录唯一临时文件后 rename，并发安全且兼容无父目录路径）。
pub fn atomic_write_text(path: &Path, text: &str) -> io::Result<()> {
    let parent = path.parent();
    if let Some(p) = parent {
        if !p.as_os_str().is_empty() {
            fs::create_dir_all(p)?;
        }
    }
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("file");
    let seq = TMP_SEQ.fetch_add(1, Ordering::Relaxed);
    let tmp_name = format!(".{name}.tmp.{}.{seq}", std::process::id());
    let tmp = match parent {
        Some(p) if !p.as_os_str().is_empty() => p.join(tmp_name),
        _ => Path::new(&tmp_name).to_path_buf(),
    };
    fs::write(&tmp, text)?;
    fs::rename(&tmp, path)?;
    Ok(())
}

fn render_header(cand: &Candidate, params: &BundleParams) -> Vec<String> {
    let layer_labels = if !cand.sources.is_empty() {
        cand.sources
            .iter()
            .map(|s| format!("{}@{}", s.name, s.version))
            .collect::<Vec<_>>()
            .join(", ")
    } else {
        cand.layers.join(", ")
    };

    let mut sig_parts = Vec::new();
    if cand.extra.numeric_diff == Some(true) {
        if cand.extra.diff_numbers.is_empty() {
            sig_parts.push("numeric_diff".to_string());
        } else {
            let shown: Vec<&str> = cand
                .extra
                .diff_numbers
                .iter()
                .take(4)
                .map(String::as_str)
                .collect();
            sig_parts.push(format!("numeric_diff({})", shown.join(", ")));
        }
    }
    if let Some(sim) = cand.extra.ast_skel_sim {
        sig_parts.push(format!("ast_skel={sim:.2}"));
    }
    if cand.extra.same_base_impl == Some(true) {
        sig_parts.push("same_base_impl(可能为多态并行)".to_string());
    }
    if cand.extra.producer_consumer == Some(true) {
        sig_parts.push("producer_consumer(可能为写方→读方)".to_string());
    }

    let mut head = vec![
        format!("# 分叉候选 {}", cand.key),
        String::new(),
        format!("- key: {}", cand.key),
        format!("- layers: {layer_labels}"),
        format!("- score: {:.4}", cand.score),
        format!("- size: {}", cand.members.len()),
        format!(
            "- evidence: {}",
            if cand.evidence.is_empty() {
                "(无)"
            } else {
                cand.evidence.as_str()
            }
        ),
    ];
    if !sig_parts.is_empty() {
        head.push(format!("- signals: {}", sig_parts.join(" · ")));
    }
    head.push(format!(
        "- 片段行号：> 成员本体（标题 文件:起-止），| 本体前后各 {} 行上下文",
        params.context
    ));
    head.push(String::new());
    head
}

fn render_member_block(
    idx: usize,
    total: usize,
    member: &str,
    params: &BundleParams,
    sources: &SourceCache,
) -> (Vec<String>, usize) {
    let m = parse_member(member);
    let mut block = vec![format!(
        "## {}/{total} `{}:{}-{}`:{}",
        idx + 1,
        m.path,
        m.start,
        m.end,
        m.name
    )];
    let Some(lines) = sources.lines(&m.path) else {
        block.push("（读不到源码）".to_string());
        block.push(String::new());
        return (block, 0);
    };
    let n = lines.len();
    if n == 0 {
        block.push("（空文件）".to_string());
        block.push(String::new());
        return (block, 0);
    }
    let (body_lo, body_hi) = body_range(m.start as usize, m.end as usize, n);
    let shown_hi = body_hi.min(body_lo + params.member_lines.max(1) - 1);
    let lo = body_lo.saturating_sub(params.context).max(1);
    let hi = (shown_hi + params.context).min(n);

    let mut snippet = Vec::with_capacity(hi - lo + 1);
    for line_no in lo..=hi {
        let mark = if line_no >= body_lo && line_no <= shown_hi {
            ">"
        } else {
            "|"
        };
        snippet.push(format!("{line_no:5}{mark}{}", lines[line_no - 1]));
    }
    let snippet_len = snippet.len();
    let fence = "`".repeat(3.max(longest_backtick_run(&snippet) + 1));
    block.push(format!("{fence}{}", fence_lang(&m.path)));
    block.extend(snippet);
    block.push(fence);
    if body_hi > shown_hi {
        block.push(format!(
            "…（片段截断，本体原行 {body_lo}-{body_hi}，名字 {}）",
            m.name
        ));
    }
    block.push(String::new());
    (block, snippet_len)
}

pub fn render(
    cand: &Candidate,
    params: &BundleParams,
    sources: &SourceCache,
    type_index: Option<&TypeIndex>,
) -> String {
    let mut out = render_header(cand, params);
    let shown_count = cand.members.len().min(params.max_members);
    let mut body_lines = 0usize;
    for (i, member) in cand.members.iter().take(shown_count).enumerate() {
        let (block, snippet_len) =
            render_member_block(i, cand.members.len(), member, params, sources);
        if snippet_len > 0 && body_lines + snippet_len > params.max_lines && i > 0 {
            out.push(block[0].clone());
            out.push("…（整包行数达到上限，后续成员省略）".to_string());
            out.push(String::new());
            break;
        }
        body_lines += snippet_len;
        out.extend(block);
    }

    if cand.members.len() > shown_count || !cand.omitted.is_empty() {
        out.push("## 被省略成员".to_string());
        for m in cand.members.iter().skip(shown_count) {
            out.push(format!("- `{m}`"));
        }
        for m in &cand.omitted {
            out.push(format!("- `{m}`"));
        }
        out.push(String::new());
    }

    if params.types {
        if let Some(ti) = type_index {
            let sec = ti.section_for(cand, sources);
            if !sec.is_empty() {
                out.extend(sec);
            }
        }
    }

    let mut text = out.join("\n");
    if !text.ends_with('\n') {
        text.push('\n');
    }
    text
}

/// 并行渲染并写入 `<bundles_dir>/<key>.md` 与 `bundles.json`（返回 `key -> sha1_hex`）。
pub fn write_bundles(
    bundles_dir: &Path,
    candidates: &[Candidate],
    params: &BundleParams,
    sources: &SourceCache,
    type_index: Option<&TypeIndex>,
) -> io::Result<BTreeMap<String, String>> {
    fs::create_dir_all(bundles_dir)?;
    let selected = if params.limit > 0 && params.limit < candidates.len() {
        &candidates[..params.limit]
    } else {
        candidates
    };
    let rendered: Vec<(String, String, String)> = selected
        .par_iter()
        .map(|cand| {
            let text = render(cand, params, sources, type_index);
            let sha = sha1_hex(&text);
            (cand.key.clone(), text, sha)
        })
        .collect();

    let mut hashes: BTreeMap<String, String> = BTreeMap::new();
    let mut keep_files: BTreeSet<String> = BTreeSet::new();
    for (key, text, sha) in rendered {
        let filename = format!("{key}.md");
        atomic_write_text(&bundles_dir.join(&filename), &text)?;
        keep_files.insert(filename);
        hashes.insert(key, sha);
    }

    // 清理旧的过期材料包
    if let Ok(entries) = fs::read_dir(bundles_dir) {
        for entry in entries.flatten() {
            let name = entry.file_name();
            let s = name.to_string_lossy();
            if s.ends_with(".md") && !keep_files.contains(s.as_ref()) {
                let _ = fs::remove_file(entry.path());
            }
        }
    }

    let json = serde_json::to_string_pretty(&hashes)
        .map_err(|e| io::Error::new(io::ErrorKind::InvalidData, e))?;
    atomic_write_text(&bundles_dir.join("bundles.json"), &(json + "\n"))?;
    Ok(hashes)
}
