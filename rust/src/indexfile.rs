//! 二进制 SCIP 索引流式读写器（`.scip` Protobuf，唯一索引格式）。
//!
//! 顶层 `Index` 按 Protobuf wire format 逐字段流式读取：仅解码 tag `2`（`documents`）
//! 的单个 `Document` 字节块，跳过其余字段不分配大内存，GB 级 `index.scip` 内存恒定单文档级别。

use std::fmt;
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

use prost::Message;
use serde::Deserialize;

use crate::pathutil::{is_within_root, realpath_like};

/// 单个 Protobuf `Document` 允许的最大字节数（128 MiB），防止损坏/恶意 `.scip` 声明超大长度导致 OOM。
pub const MAX_DOCUMENT_BYTES: u64 = 128 * 1024 * 1024;
const INITIAL_DOC_RESERVE_BYTES: usize = 64 * 1024;
static MERGE_TMP_COUNTER: AtomicU64 = AtomicU64::new(0);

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

#[derive(Clone, PartialEq, Eq, Message)]
pub struct ScipRelationship {
    #[prost(string, tag = "1")]
    pub symbol: String,

    #[prost(bool, tag = "2")]
    pub is_reference: bool,

    #[prost(bool, tag = "3")]
    pub is_implementation: bool,

    #[prost(bool, tag = "4")]
    pub is_type_definition: bool,

    #[prost(bool, tag = "5")]
    pub is_definition: bool,
}

#[derive(Clone, PartialEq, Eq, Message)]
pub struct ScipSymbolInfo {
    #[prost(string, tag = "1")]
    pub symbol: String,

    #[prost(message, repeated, tag = "4")]
    pub relationships: Vec<ScipRelationship>,
}

#[derive(Clone, PartialEq, Eq, Message)]
pub struct ScipOccurrence {
    #[prost(int32, repeated, packed = "true", tag = "1")]
    pub range: Vec<i32>,

    #[prost(string, tag = "2")]
    pub symbol: String,

    #[prost(int32, tag = "3")]
    pub symbol_roles: i32,

    #[prost(int32, repeated, packed = "true", tag = "7")]
    pub enclosing_range: Vec<i32>,
}

#[derive(Clone, PartialEq, Eq, Message)]
pub struct ScipDocument {
    #[prost(string, tag = "1")]
    pub relative_path: String,

    #[prost(message, repeated, tag = "2")]
    pub occurrences: Vec<ScipOccurrence>,

    #[prost(message, repeated, tag = "3")]
    pub symbols: Vec<ScipSymbolInfo>,

    #[prost(string, tag = "4")]
    pub language: String,

    #[prost(int32, tag = "6")]
    pub position_encoding: i32,
}

#[derive(Clone, PartialEq, Eq, Message)]
pub struct ScipCallOccurrence {
    #[prost(int32, repeated, packed = "true", tag = "1")]
    pub range: Vec<i32>,

    #[prost(string, tag = "2")]
    pub symbol: String,

    #[prost(int32, tag = "3")]
    pub symbol_roles: i32,
}

#[derive(Clone, PartialEq, Eq, Message)]
pub struct ScipCallDocument {
    #[prost(string, tag = "1")]
    pub relative_path: String,

    #[prost(message, repeated, tag = "2")]
    pub occurrences: Vec<ScipCallOccurrence>,
}

#[derive(Debug, Default, Deserialize)]
struct IndexMeta {
    #[serde(default)]
    scip_files: Vec<String>,
}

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

fn read_varint_buf(buf: &[u8], mut pos: usize) -> Result<(u64, usize), IndexError> {
    let mut result = 0u64;
    let mut shift = 0u32;
    while pos < buf.len() {
        let byte = buf[pos];
        pos += 1;
        if shift >= 64 || (shift == 63 && byte > 1) {
            return Err(IndexError("Protobuf varint 溢出 64 位".to_string()));
        }
        result |= ((byte & 0x7f) as u64) << shift;
        if (byte & 0x80) == 0 {
            return Ok((result, pos));
        }
        shift += 7;
    }
    Err(IndexError("Protobuf varint 被意外截断".to_string()))
}

fn encode_varint(mut val: u64, out: &mut Vec<u8>) {
    loop {
        let mut byte = (val & 0x7f) as u8;
        val >>= 7;
        if val != 0 {
            byte |= 0x80;
        }
        out.push(byte);
        if val == 0 {
            break;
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

fn skip_buf(buf: &[u8], pos: usize, wire_type: u64, field_num: u64) -> Result<usize, IndexError> {
    match wire_type {
        0 => read_varint_buf(buf, pos).map(|(_, next)| next),
        1 => pos
            .checked_add(8)
            .filter(|&n| n <= buf.len())
            .ok_or_else(|| IndexError("Protobuf fixed64 被截断".to_string())),
        2 => {
            let (len, next) = read_varint_buf(buf, pos)?;
            let len_u = usize::try_from(len)
                .map_err(|_| IndexError(format!("Protobuf 长度过大：{len}")))?;
            next.checked_add(len_u)
                .filter(|&n| n <= buf.len())
                .ok_or_else(|| IndexError("Protobuf bytes 字段被截断".to_string()))
        }
        5 => pos
            .checked_add(4)
            .filter(|&n| n <= buf.len())
            .ok_or_else(|| IndexError("Protobuf fixed32 被截断".to_string())),
        wt => Err(IndexError(format!(
            "不支持的 Protobuf wire type {wt}（field {field_num}）"
        ))),
    }
}

/// 流式二进制 `index.scip` 逐 `Document` 迭代器。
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

    fn next_doc_bytes(&mut self) -> Result<Option<&[u8]>, IndexError> {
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
                        .try_reserve_exact(cap.min(INITIAL_DOC_RESERVE_BYTES))
                        .map_err(|e| IndexError(format!("Document 缓冲分配失败：{e}")))?;
                    let read_n = (&mut self.reader)
                        .take(len)
                        .read_to_end(&mut self.doc_buf)?;
                    if (read_n as u64) != len {
                        return Err(IndexError("Protobuf Document 内容被意外截断".to_string()));
                    }
                    return Ok(Some(self.doc_buf.as_slice()));
                }
                (_, 0) => {
                    if read_varint(&mut self.reader)?.is_none() {
                        return Err(IndexError("Protobuf varint 字段被截断".to_string()));
                    }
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

    fn next_doc(&mut self) -> Result<Option<ScipDocument>, IndexError> {
        let Some(bytes) = self.next_doc_bytes()? else {
            return Ok(None);
        };
        let doc = ScipDocument::decode(bytes)
            .map_err(|e| IndexError(format!("Protobuf Document 解码失败：{e}")))?;
        Ok(Some(doc))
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

/// 从内存二进制字节流逐 `Document` 解析。
pub fn decode_scip_binary_bytes(bytes: &[u8]) -> Result<Vec<ScipDocument>, IndexError> {
    ScipBinaryDocIter::new(BufReader::new(bytes)).collect()
}

/// 逐个产出单个二进制 `.scip` 索引中的 `ScipDocument`。
pub fn iter_documents(path: &Path) -> Result<ScipBinaryDocIter<BufReader<File>>, IndexError> {
    if !path.is_file() {
        return Err(IndexError(format!("索引不存在：{}", path.display())));
    }
    let file = File::open(path)?;
    Ok(ScipBinaryDocIter::new(BufReader::new(file)))
}

fn peek_doc_relative_path(buf: &[u8]) -> Result<Option<&str>, IndexError> {
    let mut pos = 0usize;
    while pos < buf.len() {
        let (key, after_key) = read_varint_buf(buf, pos)?;
        let field_num = key >> 3;
        let wire_type = key & 0x07;
        if field_num == 1 && wire_type == 2 {
            let (len, content_start) = read_varint_buf(buf, after_key)?;
            let len_u = usize::try_from(len)
                .map_err(|_| IndexError(format!("relative_path 长度过大：{len}")))?;
            let content_end = content_start
                .checked_add(len_u)
                .filter(|&n| n <= buf.len())
                .ok_or_else(|| IndexError("Document.relative_path 被截断".to_string()))?;
            let rp = std::str::from_utf8(&buf[content_start..content_end])
                .map_err(|_| IndexError("Document.relative_path 不是合法 UTF-8".to_string()))?;
            return Ok(Some(rp));
        }
        pos = skip_buf(buf, after_key, wire_type, field_num)?;
    }
    Ok(None)
}

/// 轻量流式遍历 `.scip` 文档的 `relative_path` 与 `occurrences`（跳过 `symbols` 与非匹配文件）。
pub fn for_each_call_document<F, P>(
    path: &Path,
    mut keep_path: P,
    mut on_doc: F,
) -> Result<(), IndexError>
where
    P: FnMut(&str) -> bool,
    F: FnMut(ScipCallDocument),
{
    if !path.is_file() {
        return Err(IndexError(format!("索引不存在：{}", path.display())));
    }
    let mut iter = ScipBinaryDocIter::new(BufReader::new(File::open(path)?));
    while let Some(bytes) = iter.next_doc_bytes()? {
        if let Some(rp) = peek_doc_relative_path(bytes)? {
            if !keep_path(rp) {
                continue;
            }
        }
        let doc = ScipCallDocument::decode(bytes)
            .map_err(|e| IndexError(format!("Protobuf Document 解码失败：{e}")))?;
        if keep_path(&doc.relative_path) {
            on_doc(doc);
        }
    }
    Ok(())
}

fn rewrite_doc_relative_path(buf: &[u8], prefix: &str) -> Result<Vec<u8>, IndexError> {
    let norm = prefix.replace('\\', "/");
    let norm = norm.trim_matches('/');
    if norm.is_empty() {
        return Ok(buf.to_vec());
    }
    let mut out = Vec::with_capacity(buf.len() + norm.len() + 4);
    let mut pos = 0usize;
    let mut saw_rp = false;
    while pos < buf.len() {
        let start = pos;
        let (key, after_key) = read_varint_buf(buf, pos)?;
        let field_num = key >> 3;
        let wire_type = key & 0x07;
        if field_num == 1 && wire_type == 2 {
            let (len, content_start) = read_varint_buf(buf, after_key)?;
            let len_u = usize::try_from(len)
                .map_err(|_| IndexError(format!("relative_path 长度过大：{len}")))?;
            let content_end = content_start
                .checked_add(len_u)
                .filter(|&n| n <= buf.len())
                .ok_or_else(|| IndexError("Document.relative_path 被截断".to_string()))?;
            let rp = std::str::from_utf8(&buf[content_start..content_end])
                .map_err(|_| IndexError("Document.relative_path 不是合法 UTF-8".to_string()))?
                .trim_start_matches('/');
            let new_rp = if rp.is_empty() {
                norm.to_string()
            } else {
                format!("{norm}/{rp}")
            };
            encode_varint((1 << 3) | 2, &mut out);
            encode_varint(new_rp.len() as u64, &mut out);
            out.extend_from_slice(new_rp.as_bytes());
            pos = content_end;
            saw_rp = true;
        } else {
            let next = skip_buf(buf, after_key, wire_type, field_num)?;
            out.extend_from_slice(&buf[start..next]);
            pos = next;
        }
    }
    if !saw_rp {
        encode_varint((1 << 3) | 2, &mut out);
        encode_varint(norm.len() as u64, &mut out);
        out.extend_from_slice(norm.as_bytes());
    }
    Ok(out)
}

/// 流式合并一个或多个 `(scip_path, rel_prefix)` 到单个二进制 `.scip` 文件（原子写入，拒绝自覆盖）。
pub fn merge_scip_files(entries: &[(PathBuf, String)], out_path: &Path) -> Result<(), IndexError> {
    let real_out = realpath_like(out_path)?;
    for (src_path, _) in entries {
        if !src_path.is_file() {
            return Err(IndexError(format!("索引不存在：{}", src_path.display())));
        }
        let real_src = realpath_like(src_path)?;
        if real_src == real_out {
            return Err(IndexError(format!(
                "merge_scip_files 拒绝自覆盖输入文件：{}",
                src_path.display()
            )));
        }
    }
    let parent = match out_path.parent() {
        Some(p) if !p.as_os_str().is_empty() => p,
        _ => Path::new("."),
    };
    fs::create_dir_all(parent)?;
    let seq = MERGE_TMP_COUNTER.fetch_add(1, Ordering::Relaxed);
    let tmp_path = parent.join(format!(".merge-scip-{}-{seq}.tmp", std::process::id()));
    let res = write_merged_scip(entries, &tmp_path);
    if res.is_ok() {
        fs::rename(&tmp_path, out_path)?;
        Ok(())
    } else {
        let _ = fs::remove_file(&tmp_path);
        res
    }
}

fn write_merged_scip(entries: &[(PathBuf, String)], tmp_path: &Path) -> Result<(), IndexError> {
    let mut dst = File::create(tmp_path)?;
    let mut header = Vec::with_capacity(16);
    for (src_path, prefix) in entries {
        let mut iter = ScipBinaryDocIter::new(BufReader::new(File::open(src_path)?));
        while let Some(doc_bytes) = iter.next_doc_bytes()? {
            let rewritten = rewrite_doc_relative_path(doc_bytes, prefix)?;
            header.clear();
            encode_varint((2 << 3) | 2, &mut header);
            encode_varint(rewritten.len() as u64, &mut header);
            dst.write_all(&header)?;
            dst.write_all(&rewritten)?;
        }
    }
    dst.flush()?;
    Ok(())
}

/// 解析 `10-index/` 下的一个或多个 `.scip` 路径：
/// 优先 `meta.json[scip_files]` -> `index.scip`，严格校验不逃逸出 `index_dir`。
pub fn resolve_scip_paths(index_dir: &Path) -> Result<Vec<PathBuf>, IndexError> {
    let meta_path = index_dir.join("meta.json");
    if meta_path.is_file() {
        let text = fs::read_to_string(&meta_path)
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
    if bin.exists() || bin.is_symlink() {
        let real_root = realpath_like(index_dir)?;
        let real_bin = realpath_like(&bin)?;
        if !is_within_root(&real_root, &real_bin) {
            return Err(IndexError(format!(
                "index.scip 软链越界出索引目录：{}",
                bin.display()
            )));
        }
        if real_bin.is_file() {
            return Ok(vec![real_bin]);
        }
    }
    Ok(Vec::new())
}
