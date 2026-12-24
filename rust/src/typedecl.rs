//! 材料包末尾 `## 类型定义` 一节（支持 Rust `#[derive(...)]` 与文档注释定位）。

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::PathBuf;

use crate::algo::Candidate;
use crate::config::Config;
use crate::dataset::SourceCache;
use crate::indexfile::iter_documents;
use crate::langs::fence_lang;
use crate::model::parse_member;
use crate::profiles::ProfileKind;
use crate::scipdesc::{field_owners, range_lines, type_name};

const MAX_DEF_LINES: usize = 60;
const MAX_SECTION_LINES: usize = 400;

#[derive(Debug, Clone)]
pub struct TypeDef {
    pub sym: String,
    pub path: String,
    pub start0: usize,
    pub end0_excl: usize,
    pub name: String,
}

pub struct TypeIndex {
    defs: HashMap<String, TypeDef>,
    member_types: HashMap<(String, String), BTreeSet<String>>,
    profile: ProfileKind,
}

fn match_decl(
    profile: ProfileKind,
    path: &str,
    lines: &[String],
    lo: usize,
    hi: usize,
) -> Option<(usize, String, String)> {
    let limit = hi.min(lines.len()).min(lo + 8);
    for (idx, line) in lines.iter().enumerate().take(limit).skip(lo) {
        let stripped = line.trim();
        if stripped.is_empty()
            || stripped.starts_with("#[")
            || stripped.starts_with("#![")
            || stripped.starts_with("///")
            || stripped.starts_with("//!")
            || stripped.starts_with("//")
        {
            continue;
        }
        if let Some((kind, name)) = profile.type_decl(path, line) {
            return Some((idx, kind, name));
        }
    }
    None
}

impl TypeIndex {
    pub fn build(
        index_paths: &[PathBuf],
        cfg: &Config,
        candidates: &[Candidate],
        sources: &SourceCache,
    ) -> Self {
        let profile = ProfileKind::from_name(&cfg.index.profile);
        let mut defs: HashMap<String, TypeDef> = HashMap::new();
        let mut member_types: HashMap<(String, String), BTreeSet<String>> = HashMap::new();

        if profile == ProfileKind::None || candidates.is_empty() {
            return Self {
                defs,
                member_types,
                profile,
            };
        }

        // 只跟踪候选成员涉及的文件
        let mut wanted_members: BTreeMap<String, Vec<(u32, u32, String)>> = BTreeMap::new();
        for c in candidates {
            for m in &c.members {
                let parsed = parse_member(m);
                wanted_members.entry(parsed.path).or_default().push((
                    parsed.start,
                    parsed.end,
                    parsed.name,
                ));
            }
        }

        // 单趟收集 kept 仓库内的类型定义 + 候选成员引用的字段/类型符号
        for idx_path in index_paths {
            let Ok(iter) = iter_documents(idx_path) else {
                continue;
            };
            for doc_res in iter {
                let Ok(doc) = doc_res else {
                    continue;
                };
                let rel = doc.relative_path.as_str();
                if !cfg.kept(rel) {
                    continue;
                }
                let wanted_in_file = wanted_members.get(rel);
                for occ in &doc.occurrences {
                    let is_def = (occ.symbol_roles & 1) != 0;
                    if is_def {
                        if let Some(tname) = type_name(&occ.symbol) {
                            let rng = if !occ.enclosing_range.is_empty() {
                                &occ.enclosing_range
                            } else {
                                &occ.range
                            };
                            if !rng.is_empty() {
                                let (s0, e0) = range_lines(rng);
                                defs.entry(occ.symbol.clone()).or_insert_with(|| TypeDef {
                                    sym: occ.symbol.clone(),
                                    path: rel.to_string(),
                                    start0: s0.max(0) as usize,
                                    end0_excl: (e0.max(s0).max(0) as usize) + 1,
                                    name: tname.to_string(),
                                });
                            }
                        }
                        continue;
                    }
                    let Some(members) = wanted_in_file else {
                        continue;
                    };
                    if occ.range.is_empty() {
                        continue;
                    }
                    let line1 = (occ.range[0].max(0) as u32) + 1;
                    let owners = field_owners(&occ.symbol);
                    let direct_type = if type_name(&occ.symbol).is_some() {
                        Some(occ.symbol.clone())
                    } else {
                        None
                    };
                    if owners.is_empty() && direct_type.is_none() {
                        continue;
                    }
                    for (ms, me, mname) in members {
                        if line1 >= *ms && line1 <= *me {
                            let set = member_types
                                .entry((rel.to_string(), mname.clone()))
                                .or_default();
                            for o in &owners {
                                set.insert(o.clone());
                            }
                            if let Some(dt) = &direct_type {
                                set.insert(dt.clone());
                            }
                        }
                    }
                }
            }
        }

        // 过滤：只保留声明行匹配的类型定义
        defs.retain(|_, td| {
            let Some(lines) = sources.lines(&td.path) else {
                return false;
            };
            match_decl(profile, &td.path, &lines, td.start0, td.end0_excl).is_some()
        });

        Self {
            defs,
            member_types,
            profile,
        }
    }

    pub fn section_for(&self, cand: &Candidate, sources: &SourceCache) -> Vec<String> {
        if self.profile == ProfileKind::None || self.defs.is_empty() {
            return Vec::new();
        }
        let mut syms: BTreeSet<String> = BTreeSet::new();
        for m in &cand.members {
            let parsed = parse_member(m);
            if let Some(found) = self.member_types.get(&(parsed.path, parsed.name)) {
                for s in found {
                    if self.defs.contains_key(s) {
                        syms.insert(s.clone());
                    }
                }
            }
        }
        if syms.is_empty() {
            return Vec::new();
        }

        let mut picked: Vec<&TypeDef> = syms.iter().filter_map(|s| self.defs.get(s)).collect();
        picked.sort_by(|a, b| a.path.cmp(&b.path).then_with(|| a.start0.cmp(&b.start0)));

        let mut out = vec!["## 类型定义".to_string(), String::new()];
        let mut used_lines = 0usize;
        let mut seen = HashSet::new();
        for td in picked {
            if !seen.insert(&td.sym) {
                continue;
            }
            let Some(lines) = sources.lines(&td.path) else {
                continue;
            };
            if lines.is_empty() {
                continue;
            }
            let lo = td.start0.min(lines.len().saturating_sub(1));
            let hi = td.end0_excl.min(lines.len()).max(lo + 1);
            let show_hi = hi.min(lo + MAX_DEF_LINES);
            if used_lines + (show_hi - lo) > MAX_SECTION_LINES {
                out.push("…（类型定义超出上限，已截断）".to_string());
                out.push(String::new());
                break;
            }
            let fence = "```";
            out.push(format!("### `{}:{}-{}` {}", td.path, lo + 1, hi, td.name));
            out.push(format!("{fence}{}", fence_lang(&td.path)));
            for (i, text) in lines.iter().enumerate().take(show_hi).skip(lo) {
                out.push(format!("{:5}|{text}", i + 1));
            }
            out.push(fence.to_string());
            if hi > show_hi {
                out.push(format!("…（截断，原行 {}-{}）", lo + 1, hi));
            }
            out.push(String::new());
            used_lines += show_hi - lo;
        }
        if out.len() <= 2 {
            Vec::new()
        } else {
            out
        }
    }
}
