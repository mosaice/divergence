//! 候选与成员的数据口径：成员地址、稳定 `key`、重叠率、`cid`。

use std::collections::BTreeSet;

use serde::{Deserialize, Serialize};
use sha1::{Digest, Sha1};

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub struct Member {
    pub path: String,
    pub start: u32,
    pub end: u32,
    pub name: String,
}

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub struct MemberKey {
    pub path: String,
    pub name: String,
}

/// 成员串 `<相对路径>:<起始行>-<结束行>:<名字>` -> `Member`。
pub fn parse_member(member: &str) -> Member {
    let (head, name) = member.rsplit_once(':').unwrap_or(("", member));
    let (path, rng) = match head.rsplit_once(':') {
        Some((p, r)) if !p.is_empty() => (p, r),
        _ => (head, ""),
    };
    let (start_s, end_s) = rng.split_once('-').unwrap_or((rng, ""));
    let start = start_s.trim().parse::<u32>().unwrap_or(1);
    let end = if end_s.is_empty() {
        start
    } else {
        end_s.trim().parse::<u32>().unwrap_or(start)
    };
    Member {
        path: path.to_string(),
        start,
        end: end.max(start),
        name: name.to_string(),
    }
}

pub fn format_member(path: &str, start: u32, end: u32, name: &str) -> String {
    format!("{path}:{start}-{end}:{name}")
}

pub fn member_key(member: &str) -> MemberKey {
    let m = parse_member(member);
    MemberKey {
        path: m.path,
        name: m.name,
    }
}

/// 一组候选的稳定身份：成员 `文件:名字` 去重排序后 `\n` 拼接的 SHA-1 前 16 位 hex。
pub fn group_key<S: AsRef<str>>(members: &[S]) -> String {
    let keys: BTreeSet<String> = members
        .iter()
        .map(|m| {
            let k = member_key(m.as_ref());
            format!("{}:{}", k.path, k.name)
        })
        .collect();
    let joined = keys.into_iter().collect::<Vec<_>>().join("\n");
    let digest = Sha1::digest(joined.as_bytes());
    let mut hex = String::with_capacity(16);
    for b in &digest[..8] {
        use std::fmt::Write;
        let _ = write!(&mut hex, "{b:02x}");
    }
    hex
}

/// 两组成员重叠率：`|A ∩ B| / min(|A|, |B|)`。
pub fn overlap_ratio(a: &BTreeSet<MemberKey>, b: &BTreeSet<MemberKey>) -> f64 {
    if a.is_empty() || b.is_empty() {
        return 0.0;
    }
    let inter = a.intersection(b).count();
    inter as f64 / (a.len().min(b.len()) as f64)
}

/// 候选号：`c001` 起。
pub fn cid_of(index: usize) -> String {
    format!("c{index:03}")
}
