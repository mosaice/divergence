//! 索引读取器：二进制 `.scip`（流式 Protobuf，一等公民）与 `.json`（离线 fixture / 兼容）。
//!
//! 顶层 `Index` 按 Protobuf wire format 逐字段流式读取：仅解码 tag `2`（`documents`）
//! 的单个 `Document` 字节块，跳过其余字段（如 metadata / external_symbols）不分配大内存，
//! 因此 GB 级 `index.scip` 内存占用恒定为单个 `Document` 大小。

use std::fmt;
use std::fs::File;
use std::io::{self, BufRead, BufReader, Read};
use std::path::{Path, PathBuf};

use prost::Message;
use serde::Deserialize;

use crate::pathutil::{is_within_root, realpath_like};

/// 没有流式 JSON 解析器时允许整份加载 `scip.json` 的上限（256 MiB）。
/// 大仓请直接喂给二进制 `index.scip`（流式读取无此上限）。
pub const LARGE_JSON_INDEX: u64 = 256 * 1024 * 1024;

/// 单个 Protobuf `Document` 允许的最大字节数（128 MiB），防止损坏/恶意 `.scip` 声明超大长度导致 OOM。
pub const MAX_DOCUMENT_BYTES: u64 = 128 * 1024 * 1024;

#[derive(Debug)]
pub struct IndexError(pub String);

impl fmt::Display for IndexError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.0)
    }
}

impl std::error::Error for IndexError {}

impl From<io::Error> for IndexError {
    fn from(err: io::Error) -> Self {
        Self(format!("索引 IO 错误：{err}"))
    }
}

#[derive(Clone, PartialEq, Eq, Message, Deserialize)]
pub struct ScipRelationship {
    #[prost(string, tag = "1")]
    #[serde(default)]
    pub symbol: String,

    #[prost(bool, tag = "2")]
    #[serde(default, alias = "isReference")]
    pub is_reference: bool,

    #[prost(bool, tag = "3")]
    #[serde(default, alias = "isImplementation")]
    pub is_implementation: bool,

    #[prost(bool, tag = "4")]
    #[serde(default, alias = "isTypeDefinition")]
    pub is_type_definition: bool,

    #[prost(bool, tag = "5")]
    #[serde(default, alias = "isDefinition")]
    pub is_definition: bool,
}

#[derive(Clone, PartialEq, Eq, Message, Deserialize)]
pub struct ScipSymbolInfo {
    #[prost(string, tag = "1")]
    #[serde(default)]
    pub symbol: String,

    #[prost(message, repeated, tag = "4")]
    #[serde(default)]
    pub relationships: Vec<ScipRelationship>,
}

#[derive(Clone, PartialEq, Eq, Message, Deserialize)]
pub struct ScipOccurrence {
    #[prost(int32, repeated, packed = "true", tag = "1")]
    #[serde(default)]
    pub range: Vec<i32>,

    #[prost(string, tag = "2")]
    #[serde(default)]
    pub symbol: String,

    #[prost(int32, tag = "3")]
    #[serde(default, alias = "symbolRoles")]
    pub symbol_roles: i32,

    #[prost(int32, repeated, packed = "true", tag = "7")]
    #[serde(default, alias = "enclosingRange")]
    pub enclosing_range: Vec<i32>,
}

#[derive(Clone, PartialEq, Eq, Message, Deserialize)]
pub struct ScipDocument {
    #[prost(string, tag = "1")]
    #[serde(default, alias = "relativePath")]
    pub relative_path: String,

    #[prost(message, repeated, tag = "2")]
    #[serde(default)]
    pub occurrences: Vec<ScipOccurrence>,

    #[prost(message, repeated, tag = "3")]
    #[serde(default)]
    pub symbols: Vec<ScipSymbolInfo>,

    #[prost(string, tag = "4")]
    #[serde(default)]
    pub language: String,

    #[prost(int32, tag = "6")]
    #[serde(default, alias = "positionEncoding")]
    pub position_encoding: i32,
}

#[derive(Debug, Default, Deserialize)]
struct ScipJsonIndex {
    #[serde(default)]
    documents: Vec<ScipDocument>,
}

#[derive(Debug, Default, Deserialize)]
struct IndexMeta {
    #[serde(default)]
    scip_files: Vec<String>,
}

/// 从 `BufRead` 读取一个 Protobuf varint（EOF 且未读任何字节返回 `Ok(None)`）。
fn read_varint<R: BufRead>(reader: &mut R) -> Result<Option<u64>, IndexError> {
    let mut result = 0u64;
    let mut shift = 0u32;
    let mut first = true;
    loop {
        let mut buf = [0u8; 1];
        match reader.read(&mut buf)? {
            0 => {
                if first {
                    return Ok(None);
                }
                return Err(IndexError("Protobuf varint 被意外截断".to_string()));
            }
            1 => {
                first = false;
                let byte = buf[0];
                if shift >= 64 || (shift == 63 && byte > 1) {
                    return Err(IndexError("Protobuf varint 溢出 64 位".to_string()));
                }
                result |= ((byte & 0x7f) as u64) << shift;
                if (byte & 0x80) == 0 {
                    return Ok(Some(result));
                }
                shift += 7;
            }
            _ => unreachable!(),
        }
    }
}

fn skip_exact<R: BufRead>(reader: &mut R, mut remaining: u64) -> Result<(), IndexError> {
    while remaining > 0 {
        let avail = reader.fill_buf()?;
        if avail.is_empty() {
            return Err(IndexError("Protobuf 字段内容被意外截断".to_string()));
        }
        let take = remaining.min(avail.len() as u64) as usize;
        reader.consume(take);
        remaining -= take as u64;
    }
    Ok(())
}

/// 流式二进制 `index.scip`（SCIP Protobuf `Index`）逐 `Document` 迭代器。
pub struct ScipBinaryDocIter<R: BufRead> {
    reader: R,
    doc_buf: Vec<u8>,
    finished: bool,
}

impl<R: BufRead> ScipBinaryDocIter<R> {
    pub fn new(reader: R) -> Self {
        Self {
            reader,
            doc_buf: Vec::new(),
            finished: false,
        }
    }

    fn next_doc(&mut self) -> Result<Option<ScipDocument>, IndexError> {
        loop {
            let Some(key) = read_varint(&mut self.reader)? else {
                self.finished = true;
                return Ok(None);
            };
            let field_num = key >> 3;
            let wire_type = key & 0x07;
            if field_num == 0 {
                return Err(IndexError("非法的 Protobuf field number 0".to_string()));
            }
            match (field_num, wire_type) {
                // Index.documents = 2 (repeated message Document, length-delimited)
                (2, 2) => {
                    let Some(len) = read_varint(&mut self.reader)? else {
                        return Err(IndexError("Protobuf Document 长度被截断".to_string()));
                    };
                    if len > MAX_DOCUMENT_BYTES {
                        return Err(IndexError(format!(
                            "Protobuf Document 长度 {len} 超过安全上限 {MAX_DOCUMENT_BYTES} 字节"
                        )));
                    }
                    let cap = usize::try_from(len)
                        .map_err(|_| IndexError(format!("Document 长度过大：{len}")))?;
                    self.doc_buf.clear();
                    self.doc_buf
                        .try_reserve_exact(cap)
                        .map_err(|e| IndexError(format!("Document 缓冲分配失败：{e}")))?;
                    let read_n = (&mut self.reader)
                        .take(len)
                        .read_to_end(&mut self.doc_buf)?;
                    if (read_n as u64) != len {
                        return Err(IndexError("Protobuf Document 内容被意外截断".to_string()));
                    }
                    let doc = ScipDocument::decode(self.doc_buf.as_slice())
                        .map_err(|e| IndexError(format!("Protobuf Document 解码失败：{e}")))?;
                    return Ok(Some(doc));
                }
                (_, 0) => {
                    let Some(_) = read_varint(&mut self.reader)? else {
                        return Err(IndexError("Protobuf varint 字段被截断".to_string()));
                    };
                }
                (_, 1) => skip_exact(&mut self.reader, 8)?,
                (_, 2) => {
                    let Some(len) = read_varint(&mut self.reader)? else {
                        return Err(IndexError("Protobuf bytes 字段长度被截断".to_string()));
                    };
                    skip_exact(&mut self.reader, len)?;
                }
                (_, 5) => skip_exact(&mut self.reader, 4)?,
                (_, wt) => {
                    return Err(IndexError(format!(
                        "不支持的 Protobuf wire type {wt}（field {field_num}）"
                    )));
                }
            }
        }
    }
}

impl<R: BufRead> Iterator for ScipBinaryDocIter<R> {
    type Item = Result<ScipDocument, IndexError>;

    fn next(&mut self) -> Option<Self::Item> {
        if self.finished {
            return None;
        }
        match self.next_doc() {
            Ok(Some(doc)) => Some(Ok(doc)),
            Ok(None) => None,
            Err(err) => {
                self.finished = true;
                Some(Err(err))
            }
        }
    }
}

/// 从内存二进制字节流逐 `Document` 解析（供测试与小缓冲使用）。
pub fn decode_scip_binary_bytes(bytes: &[u8]) -> Result<Vec<ScipDocument>, IndexError> {
    ScipBinaryDocIter::new(BufReader::new(bytes)).collect()
}

/// 统一 `Document` 迭代器（二进制 `.scip` 流式 / JSON 离线 fixture）。
pub enum ScipDocIter {
    Binary(ScipBinaryDocIter<BufReader<File>>),
    Json(std::vec::IntoIter<ScipDocument>),
}

impl Iterator for ScipDocIter {
    type Item = Result<ScipDocument, IndexError>;

    fn next(&mut self) -> Option<Self::Item> {
        match self {
            Self::Binary(it) => it.next(),
            Self::Json(it) => it.next().map(Ok),
        }
    }
}

fn is_json_file(path: &Path) -> Result<bool, IndexError> {
    if let Some(ext) = path.extension().and_then(|e| e.to_str()) {
        if ext.eq_ignore_ascii_case("json") {
            return Ok(true);
        }
        if ext.eq_ignore_ascii_case("scip") {
            return Ok(false);
        }
    }
    let mut f = File::open(path)?;
    let mut buf = [0u8; 64];
    let n = f.read(&mut buf)?;
    let first = buf[..n].iter().copied().find(|b| !b.is_ascii_whitespace());
    Ok(matches!(first, Some(b'{' | b'[')))
}

/// 逐个产出单个 `.scip`（流式 Protobuf）或 `.json` 索引中的 `ScipDocument`。
pub fn iter_documents(path: &Path) -> Result<ScipDocIter, IndexError> {
    if !path.is_file() {
        return Err(IndexError(format!("索引不存在：{}", path.display())));
    }
    if is_json_file(path)? {
        let size = std::fs::metadata(path)?.len();
        if size > LARGE_JSON_INDEX {
            return Err(IndexError(format!(
                "JSON 索引 {:.1} MB 超过上限；大仓库请直接传入二进制 index.scip",
                size as f64 / (1024.0 * 1024.0)
            )));
        }
        let file = File::open(path)?;
        let parsed: ScipJsonIndex = serde_json::from_reader(BufReader::new(file))
            .map_err(|e| IndexError(format!("索引不是合法 JSON：{}（{e}）", path.display())))?;
        Ok(ScipDocIter::Json(parsed.documents.into_iter()))
    } else {
        let file = File::open(path)?;
        Ok(ScipDocIter::Binary(ScipBinaryDocIter::new(BufReader::new(
            file,
        ))))
    }
}

/// 解析 `10-index/` 下的一个或多个索引路径：
/// 优先 `meta.json[scip_files]` -> `index.scip` -> `scip.json`，严格校验不逃逸出 `index_dir`。
pub fn resolve_scip_paths(index_dir: &Path) -> Result<Vec<PathBuf>, IndexError> {
    let meta_path = index_dir.join("meta.json");
    if meta_path.is_file() {
        let text = std::fs::read_to_string(&meta_path)
            .map_err(|e| IndexError(format!("读不到 {}：{e}", meta_path.display())))?;
        let meta: IndexMeta = serde_json::from_str(&text).map_err(|e| {
            IndexError(format!(
                "meta.json 不是合法 JSON：{}（{e}）",
                meta_path.display()
            ))
        })?;
        if !meta.scip_files.is_empty() {
            let real_root = realpath_like(index_dir)?;
            let mut out = Vec::with_capacity(meta.scip_files.len());
            for rel in meta.scip_files {
                if rel.is_empty() || Path::new(&rel).is_absolute() {
                    return Err(IndexError(format!(
                        "meta.json 中的 scip_files 含非法路径：{rel:?}"
                    )));
                }
                let full = index_dir.join(&rel);
                let real_full = realpath_like(&full)?;
                if !is_within_root(&real_root, &real_full) || !real_full.is_file() {
                    return Err(IndexError(format!(
                        "meta.json 中的 scip_files 越界或不存在：{rel:?}"
                    )));
                }
                out.push(real_full);
            }
            return Ok(out);
        }
    }
    let bin = index_dir.join("index.scip");
    if bin.is_file() {
        return Ok(vec![bin]);
    }
    let json = index_dir.join("scip.json");
    if json.is_file() {
        return Ok(vec![json]);
    }
    Ok(Vec::new())
}
