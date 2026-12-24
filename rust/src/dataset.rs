//! 紧凑整型 ID 数据集（单趟流式读 `.scip` / `.json`，服务所有候选层与类型定义）+ 线程安全源码缓存。

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::{Arc, RwLock};

use crate::config::Config;
use crate::indexfile::{iter_documents, IndexError};
use crate::langs;
use crate::scipdesc::{
    is_feature_desc, is_unit_desc, range_lines, short_name, split_sym, top_name,
};

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct FileId(pub u32);

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct UnitId(pub u32);

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct SymId(pub u32);

#[derive(Debug, Clone)]
pub struct Unit {
    pub file: FileId,
    /// 0 基起始行
    pub start0: u32,
    /// 0 基结束行（含）
    pub end0: u32,
    pub name: String,
    pub desc: String,
    pub full_sym: String,
}

#[derive(Debug, Clone)]
pub struct SamenameEntry {
    pub file: FileId,
    pub start1: u32,
    pub end1: u32,
    pub name: String,
}

pub struct Dataset {
    pub files: Vec<String>,
    pub file_ids: HashMap<String, FileId>,
    pub units: Vec<Unit>,
    pub sym_desc: Vec<String>,
    pub sym_full: Vec<String>,
    pub sym_ids: HashMap<String, SymId>,
    pub ref_u: Vec<UnitId>,
    pub ref_s: Vec<SymId>,
    pub defined: HashSet<String>,
    pub impl_bases: HashMap<String, BTreeSet<String>>,
    pub samename_entries: Vec<SamenameEntry>,
    pub ndocs: usize,
    pub sources: SourceCache,
}

pub struct SourceCache {
    repo: PathBuf,
    repo_canon: PathBuf,
    cache: RwLock<HashMap<PathBuf, Option<Arc<Vec<String>>>>>,
    raw_cache: RwLock<HashMap<PathBuf, Option<Arc<Vec<u8>>>>>,
}

impl SourceCache {
    pub fn new(repo: &Path) -> Self {
        let repo_canon =
            crate::pathutil::realpath_like(repo).unwrap_or_else(|_| repo.to_path_buf());
        Self {
            repo: repo.to_path_buf(),
            repo_canon,
            cache: RwLock::new(HashMap::new()),
            raw_cache: RwLock::new(HashMap::new()),
        }
    }

    pub fn repo(&self) -> &Path {
        &self.repo
    }

    fn safe_join(&self, rel: &str) -> Option<PathBuf> {
        if rel.is_empty() || Path::new(rel).is_absolute() {
            return None;
        }
        let norm = rel.replace('\\', "/");
        if norm.starts_with('/') || norm.split('/').any(|s| s == "..") {
            return None;
        }
        let candidate = self.repo.join(norm);
        let resolved = crate::pathutil::realpath_like(&candidate).ok()?;
        if !crate::pathutil::is_within_root(&self.repo_canon, &resolved) {
            return None;
        }
        Some(resolved)
    }

    pub fn lines(&self, rel: &str) -> Option<Arc<Vec<String>>> {
        let full = self.safe_join(rel)?;
        if let Ok(guard) = self.cache.read() {
            if let Some(hit) = guard.get(&full) {
                return hit.clone();
            }
        }
        let loaded = std::fs::read_to_string(&full).ok().map(|text| {
            let lines: Vec<String> = text.lines().map(str::to_string).collect();
            Arc::new(lines)
        });
        if let Ok(mut guard) = self.cache.write() {
            guard.insert(full, loaded.clone());
        }
        loaded
    }

    pub fn bytes(&self, rel: &str) -> Option<Arc<Vec<u8>>> {
        let full = self.safe_join(rel)?;
        if let Ok(guard) = self.raw_cache.read() {
            if let Some(hit) = guard.get(&full) {
                return hit.clone();
            }
        }
        let loaded = std::fs::read(&full).ok().map(Arc::new);
        if let Ok(mut guard) = self.raw_cache.write() {
            guard.insert(full, loaded.clone());
        }
        loaded
    }
}

fn is_def(symbol_roles: i32) -> bool {
    (symbol_roles & 1) != 0
}

impl Dataset {
    /// 单趟流式读取一个或多个 `.scip` / `.json` 索引构建数据集（供 `samename` + `fieldset` + `ast_shape` 共用）。
    pub fn build(index_paths: &[PathBuf], repo: &Path, cfg: &Config) -> Result<Self, IndexError> {
        let mut files: Vec<String> = Vec::new();
        let mut file_ids: HashMap<String, FileId> = HashMap::new();
        let mut units: Vec<Unit> = Vec::new();
        let mut sym_desc: Vec<String> = Vec::new();
        let mut sym_full: Vec<String> = Vec::new();
        let mut sym_ids: HashMap<String, SymId> = HashMap::new();
        let mut ref_u: Vec<UnitId> = Vec::new();
        let mut ref_s: Vec<SymId> = Vec::new();
        let mut defined: HashSet<String> = HashSet::new();
        let mut impl_bases: HashMap<String, BTreeSet<String>> = HashMap::new();
        let mut samename_seen: HashSet<(FileId, String)> = HashSet::new();
        let mut samename_entries: Vec<SamenameEntry> = Vec::new();
        let mut ndocs = 0usize;

        for idx_path in index_paths {
            for doc_res in iter_documents(idx_path)? {
                let doc = doc_res?;
                ndocs += 1;
                let path_rel = doc.relative_path.as_str();

                for sym_info in &doc.symbols {
                    if sym_info.symbol.is_empty() {
                        continue;
                    }
                    for rel in &sym_info.relationships {
                        if rel.is_implementation
                            && !rel.symbol.is_empty()
                            && !langs::is_common_impl_base(&rel.symbol)
                        {
                            impl_bases
                                .entry(sym_info.symbol.clone())
                                .or_default()
                                .insert(rel.symbol.clone());
                        }
                    }
                }

                for occ in &doc.occurrences {
                    if is_def(occ.symbol_roles)
                        && !occ.symbol.is_empty()
                        && !occ.symbol.starts_with("local ")
                    {
                        defined.insert(occ.symbol.clone());
                    }
                }

                if !cfg.kept(path_rel) || doc.occurrences.is_empty() {
                    continue;
                }

                let fid = match file_ids.get(path_rel).copied() {
                    Some(id) => id,
                    None => {
                        let id = FileId(files.len() as u32);
                        files.push(path_rel.to_string());
                        file_ids.insert(path_rel.to_string(), id);
                        id
                    }
                };

                // samename 顶层定义收集（按 (file, name) 去重）
                for occ in &doc.occurrences {
                    if !is_def(occ.symbol_roles) {
                        continue;
                    }
                    let Some(tname) = top_name(&occ.symbol) else {
                        continue;
                    };
                    if !samename_seen.insert((fid, tname.to_string())) {
                        continue;
                    }
                    let rng = if !occ.enclosing_range.is_empty() {
                        &occ.enclosing_range
                    } else {
                        &occ.range
                    };
                    let (s0, e0) = range_lines(rng);
                    let start1 = (s0.max(0) as u32) + 1;
                    let end1 = (e0.max(s0).max(0) as u32) + 1;
                    samename_entries.push(SamenameEntry {
                        file: fid,
                        start1,
                        end1,
                        name: tname.to_string(),
                    });
                }

                // fieldset 定义单元收集
                let mut local_units: Vec<(i32, i32, UnitId)> = Vec::new();
                for occ in &doc.occurrences {
                    if !is_def(occ.symbol_roles) {
                        continue;
                    }
                    let Some(desc) = split_sym(&occ.symbol) else {
                        continue;
                    };
                    if !is_unit_desc(desc) || occ.enclosing_range.is_empty() {
                        continue;
                    }
                    let (s0, e0) = range_lines(&occ.enclosing_range);
                    let uid = UnitId(units.len() as u32);
                    local_units.push((s0, e0, uid));
                    units.push(Unit {
                        file: fid,
                        start0: s0.max(0) as u32,
                        end0: e0.max(s0).max(0) as u32,
                        name: short_name(desc).to_string(),
                        desc: desc.to_string(),
                        full_sym: occ.symbol.clone(),
                    });
                }

                if local_units.is_empty() {
                    continue;
                }

                // 嵌套栈把非定义特征引用归属到最内层定义单元
                local_units.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| b.1.cmp(&a.1)));
                let mut order: Vec<usize> = doc
                    .occurrences
                    .iter()
                    .enumerate()
                    .filter(|(_, o)| !o.range.is_empty())
                    .map(|(i, _)| i)
                    .collect();
                order.sort_by_key(|&i| {
                    let r = &doc.occurrences[i].range;
                    (r[0], r.get(1).copied().unwrap_or(0))
                });

                let mut stack: Vec<(i32, i32, UnitId)> = Vec::new();
                let mut ui = 0usize;
                for i in order {
                    let occ = &doc.occurrences[i];
                    let line = occ.range[0];
                    while ui < local_units.len() && local_units[ui].0 <= line {
                        let u = local_units[ui];
                        while let Some(top) = stack.last() {
                            if top.1 < u.0 {
                                stack.pop();
                            } else {
                                break;
                            }
                        }
                        stack.push(u);
                        ui += 1;
                    }
                    while let Some(top) = stack.last() {
                        if top.1 < line {
                            stack.pop();
                        } else {
                            break;
                        }
                    }
                    let Some(&(_, _, owner_u)) = stack.last() else {
                        continue;
                    };
                    if is_def(occ.symbol_roles) {
                        continue;
                    }
                    let Some(desc) = split_sym(&occ.symbol) else {
                        continue;
                    };
                    if !is_feature_desc(desc) {
                        continue;
                    }
                    let sid = match sym_ids.get(&occ.symbol).copied() {
                        Some(id) => id,
                        None => {
                            let id = SymId(sym_desc.len() as u32);
                            sym_desc.push(desc.to_string());
                            sym_full.push(occ.symbol.clone());
                            sym_ids.insert(occ.symbol.clone(), id);
                            id
                        }
                    };
                    ref_u.push(owner_u);
                    ref_s.push(sid);
                }
            }
        }

        // 确定性排序 samename 条目
        samename_entries.sort_by(|a, b| {
            a.name
                .cmp(&b.name)
                .then_with(|| files[a.file.0 as usize].cmp(&files[b.file.0 as usize]))
                .then_with(|| a.start1.cmp(&b.start1))
        });

        Ok(Self {
            files,
            file_ids,
            units,
            sym_desc,
            sym_full,
            sym_ids,
            ref_u,
            ref_s,
            defined,
            impl_bases,
            samename_entries,
            ndocs,
            sources: SourceCache::new(repo),
        })
    }

    pub fn units_by_file(&self) -> BTreeMap<FileId, Vec<UnitId>> {
        let mut map: BTreeMap<FileId, Vec<UnitId>> = BTreeMap::new();
        for (i, u) in self.units.iter().enumerate() {
            map.entry(u.file).or_default().push(UnitId(i as u32));
        }
        map
    }
}
