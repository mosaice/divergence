//! 紧凑整型 ID 数据集（流式读 `.scip` 索引，服务所有候选层、调用边与类型定义）+ 线程安全源码缓存。

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::{Arc, RwLock};

use crate::config::Config;
use crate::indexfile::{for_each_call_document, iter_documents, IndexError, ScipCallDocument};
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
    pub call_edges: HashSet<(u32, u32)>,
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

    /// 供离线 `bench` 注入合成源码行（不写盘）。
    pub fn insert_synthetic(&self, rel: &str, lines: Vec<String>) {
        let key = self.repo.join(rel.replace('\\', "/"));
        if let Ok(mut guard) = self.cache.write() {
            guard.insert(key, Some(Arc::new(lines)));
        }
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

struct DatasetBuilder {
    files: Vec<String>,
    file_ids: HashMap<String, FileId>,
    units: Vec<Unit>,
    sym_desc: Vec<String>,
    sym_full: Vec<String>,
    sym_ids: HashMap<String, SymId>,
    ref_u: Vec<UnitId>,
    ref_s: Vec<SymId>,
    defined: HashSet<String>,
    impl_bases: HashMap<String, BTreeSet<String>>,
    samename_seen: HashSet<(FileId, String)>,
    samename_entries: Vec<SamenameEntry>,
    ndocs: usize,
}

impl DatasetBuilder {
    fn new() -> Self {
        Self {
            files: Vec::new(),
            file_ids: HashMap::new(),
            units: Vec::new(),
            sym_desc: Vec::new(),
            sym_full: Vec::new(),
            sym_ids: HashMap::new(),
            ref_u: Vec::new(),
            ref_s: Vec::new(),
            defined: HashSet::new(),
            impl_bases: HashMap::new(),
            samename_seen: HashSet::new(),
            samename_entries: Vec::new(),
            ndocs: 0,
        }
    }

    fn intern_file(&mut self, path_rel: &str) -> FileId {
        if let Some(&id) = self.file_ids.get(path_rel) {
            return id;
        }
        let id = FileId(self.files.len() as u32);
        self.files.push(path_rel.to_string());
        self.file_ids.insert(path_rel.to_string(), id);
        id
    }

    fn intern_sym(&mut self, symbol: &str, desc: &str) -> SymId {
        if let Some(&id) = self.sym_ids.get(symbol) {
            return id;
        }
        let id = SymId(self.sym_desc.len() as u32);
        self.sym_desc.push(desc.to_string());
        self.sym_full.push(symbol.to_string());
        self.sym_ids.insert(symbol.to_string(), id);
        id
    }

    fn ingest_document(&mut self, doc: &crate::indexfile::ScipDocument, cfg: &Config) {
        self.ndocs += 1;
        for sym_info in &doc.symbols {
            if sym_info.symbol.is_empty() {
                continue;
            }
            for rel in &sym_info.relationships {
                if rel.is_implementation
                    && !rel.symbol.is_empty()
                    && !langs::is_common_impl_base(&rel.symbol)
                {
                    self.impl_bases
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
                self.defined.insert(occ.symbol.clone());
            }
        }
        let path_rel = doc.relative_path.as_str();
        if !cfg.kept(path_rel) || doc.occurrences.is_empty() {
            return;
        }

        let fid = self.intern_file(path_rel);
        self.collect_samename(fid, doc);
        let local_units = self.collect_local_units(fid, doc);
        if !local_units.is_empty() {
            self.assign_feature_refs(doc, local_units);
        }
    }

    fn collect_samename(&mut self, fid: FileId, doc: &crate::indexfile::ScipDocument) {
        for occ in &doc.occurrences {
            if !is_def(occ.symbol_roles) {
                continue;
            }
            let Some(tname) = top_name(&occ.symbol) else {
                continue;
            };
            let rng = if !occ.enclosing_range.is_empty() {
                &occ.enclosing_range
            } else if !occ.range.is_empty() {
                &occ.range
            } else {
                continue;
            };
            if !self.samename_seen.insert((fid, tname.to_string())) {
                continue;
            }
            let (s0, e0) = range_lines(rng);
            self.samename_entries.push(SamenameEntry {
                file: fid,
                start1: (s0.max(0) as u32) + 1,
                end1: (e0.max(s0).max(0) as u32) + 1,
                name: tname.to_string(),
            });
        }
    }

    fn collect_local_units(
        &mut self,
        fid: FileId,
        doc: &crate::indexfile::ScipDocument,
    ) -> Vec<(i32, i32, UnitId)> {
        let mut local_units = Vec::new();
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
            let uid = UnitId(self.units.len() as u32);
            local_units.push((s0, e0, uid));
            self.units.push(Unit {
                file: fid,
                start0: s0.max(0) as u32,
                end0: e0.max(s0).max(0) as u32,
                name: short_name(desc).to_string(),
                desc: desc.to_string(),
                full_sym: occ.symbol.clone(),
            });
        }
        local_units
    }

    fn assign_feature_refs(
        &mut self,
        doc: &crate::indexfile::ScipDocument,
        mut local_units: Vec<(i32, i32, UnitId)>,
    ) {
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
                while stack.last().is_some_and(|top| top.1 < u.0) {
                    stack.pop();
                }
                stack.push(u);
                ui += 1;
            }
            while stack.last().is_some_and(|top| top.1 < line) {
                stack.pop();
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
            let sid = self.intern_sym(&occ.symbol, desc);
            self.ref_u.push(owner_u);
            self.ref_s.push(sid);
        }
    }
}

fn record_doc_call_edges(
    doc: &ScipCallDocument,
    local_units: &[(i32, i32, UnitId)],
    unit_by_sym: &HashMap<&str, UnitId>,
    call_edges: &mut HashSet<(u32, u32)>,
) {
    let mut order: Vec<usize> = doc
        .occurrences
        .iter()
        .enumerate()
        .filter(|(_, o)| !o.range.is_empty() && !is_def(o.symbol_roles))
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
            while stack.last().is_some_and(|top| top.1 < u.0) {
                stack.pop();
            }
            stack.push(u);
            ui += 1;
        }
        while stack.last().is_some_and(|top| top.1 < line) {
            stack.pop();
        }
        let Some(&(_, _, caller_u)) = stack.last() else {
            continue;
        };
        if let Some(&callee_u) = unit_by_sym.get(occ.symbol.as_str()) {
            if callee_u != caller_u {
                call_edges.insert((caller_u.0, callee_u.0));
            }
        }
    }
}

fn collect_direct_call_edges(
    index_paths: &[PathBuf],
    file_ids: &HashMap<String, FileId>,
    units: &[Unit],
    n_files: usize,
) -> Result<HashSet<(u32, u32)>, IndexError> {
    if units.is_empty() {
        return Ok(HashSet::new());
    }
    let mut unit_by_sym: HashMap<&str, UnitId> = HashMap::with_capacity(units.len());
    let mut units_by_file: Vec<Vec<(i32, i32, UnitId)>> = vec![Vec::new(); n_files];
    for (idx, u) in units.iter().enumerate() {
        let uid = UnitId(idx as u32);
        unit_by_sym.entry(u.full_sym.as_str()).or_insert(uid);
        units_by_file[u.file.0 as usize].push((u.start0 as i32, u.end0 as i32, uid));
    }
    for local in &mut units_by_file {
        local.sort_by(|a, b| a.0.cmp(&b.0).then_with(|| b.1.cmp(&a.1)));
    }

    let mut call_edges = HashSet::new();
    for idx_path in index_paths {
        for_each_call_document(
            idx_path,
            |rp| {
                file_ids
                    .get(rp)
                    .is_some_and(|fid| !units_by_file[fid.0 as usize].is_empty())
            },
            |doc| {
                if let Some(&fid) = file_ids.get(&doc.relative_path) {
                    let local_units = &units_by_file[fid.0 as usize];
                    if !local_units.is_empty() {
                        record_doc_call_edges(&doc, local_units, &unit_by_sym, &mut call_edges);
                    }
                }
            },
        )?;
    }
    Ok(call_edges)
}

impl Dataset {
    /// 流式读取一个或多个 `.scip` / `.json` 索引构建数据集（含已分析单元间的直接调用边，供 `samename` + `fieldset` + `ast_shape` 共用）。
    pub fn build(index_paths: &[PathBuf], repo: &Path, cfg: &Config) -> Result<Self, IndexError> {
        let mut b = DatasetBuilder::new();
        for idx_path in index_paths {
            for doc_res in iter_documents(idx_path)? {
                let doc = doc_res?;
                b.ingest_document(&doc, cfg);
            }
        }
        b.samename_entries.sort_by(|x, y| {
            x.name
                .cmp(&y.name)
                .then_with(|| b.files[x.file.0 as usize].cmp(&b.files[y.file.0 as usize]))
                .then_with(|| x.start1.cmp(&y.start1))
        });
        let call_edges =
            collect_direct_call_edges(index_paths, &b.file_ids, &b.units, b.files.len())?;

        Ok(Self {
            files: b.files,
            file_ids: b.file_ids,
            units: b.units,
            sym_desc: b.sym_desc,
            sym_full: b.sym_full,
            sym_ids: b.sym_ids,
            ref_u: b.ref_u,
            ref_s: b.ref_s,
            defined: b.defined,
            impl_bases: b.impl_bases,
            samename_entries: b.samename_entries,
            call_edges,
            ndocs: b.ndocs,
            sources: SourceCache::new(repo),
        })
    }

    /// 克隆基础数据集，供 `bench` 逐个注入单个合成克隆单元（避免互相拉高 `df` 阈值）。
    pub fn clone_for_bench(&self) -> Self {
        Self {
            files: self.files.clone(),
            file_ids: self.file_ids.clone(),
            units: self.units.clone(),
            sym_desc: self.sym_desc.clone(),
            sym_full: self.sym_full.clone(),
            sym_ids: self.sym_ids.clone(),
            ref_u: self.ref_u.clone(),
            ref_s: self.ref_s.clone(),
            defined: self.defined.clone(),
            impl_bases: self.impl_bases.clone(),
            samename_entries: self.samename_entries.clone(),
            call_edges: self.call_edges.clone(),
            ndocs: self.ndocs,
            sources: SourceCache::new(self.sources.repo()),
        }
    }

    pub fn units_by_file(&self) -> BTreeMap<FileId, Vec<UnitId>> {
        let mut map: BTreeMap<FileId, Vec<UnitId>> = BTreeMap::new();
        for (i, u) in self.units.iter().enumerate() {
            map.entry(u.file).or_default().push(UnitId(i as u32));
        }
        map
    }
}
