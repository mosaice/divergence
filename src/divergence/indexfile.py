"""流式读写二进制 SCIP 索引（`index.scip`，Protobuf wire format，零外部依赖）。

SCIP 是跨语言标准（`scip-typescript` / `scip-python` / `rust-analyzer scip` 等都直接产出
同一个二进制 Protobuf schema），无需再经过 `scip print --json` 展开成膨胀的 JSON。

仅解码流水线实际消费的字段子集，跳过其余字段不分配大内存：
- `Index`: `documents = 2` (repeated `Document`)
- `Document`: `relative_path = 1`, `occurrences = 2`, `symbols = 3`, `language = 4`, `position_encoding = 6`
- `Occurrence`: `range = 1` (packed 或 unpacked int32), `symbol = 2`, `symbol_roles = 3`, `enclosing_range = 7`
- `SymbolInformation`: `symbol = 1`, `relationships = 4`
- `Relationship`: `symbol = 1`, `is_reference = 2`, `is_implementation = 3`,
  `is_type_definition = 4`, `is_definition = 5`
"""
import json
import os

# 单个 Protobuf Document 允许的最大字节数（128 MiB），防止损坏/恶意 .scip 声明超大长度导致 OOM。
MAX_DOCUMENT_BYTES = 128 * 1024 * 1024


class IndexError_(Exception):
    """索引读不了。"""


# ---------- 低层 Protobuf wire 读写 ----------

def _read_varint_stream(fh):
    """从文件流读取一个 varint；EOF 且未读任何字节返回 None。"""
    result = 0
    shift = 0
    first = True
    while True:
        chunk = fh.read(1)
        if not chunk:
            if first:
                return None
            raise IndexError_("Protobuf varint 被意外截断")
        first = False
        byte = chunk[0]
        if shift >= 64 or (shift == 63 and byte > 1):
            raise IndexError_("Protobuf varint 溢出 64 位")
        result |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return result
        shift += 7


def _read_varint_buf(buf, pos, end):
    """从内存缓冲读取一个 varint，返回 `(value, next_pos)`。"""
    result = 0
    shift = 0
    while pos < end:
        byte = buf[pos]
        pos += 1
        if shift >= 64 or (shift == 63 and byte > 1):
            raise IndexError_("Protobuf varint 溢出 64 位")
        result |= (byte & 0x7F) << shift
        if (byte & 0x80) == 0:
            return result, pos
        shift += 7
    raise IndexError_("Protobuf varint 被意外截断")


def _to_int32(val):
    v = val & 0xFFFFFFFF
    return v - 0x100000000 if v >= 0x80000000 else v


def _read_exact(fh, length):
    buf = fh.read(length)
    if len(buf) != length:
        raise IndexError_("Protobuf 字段内容被意外截断")
    return buf


def _skip_stream(fh, length):
    remaining = length
    while remaining > 0:
        chunk = fh.read(min(remaining, 65536))
        if not chunk:
            raise IndexError_("Protobuf 字段内容被意外截断")
        remaining -= len(chunk)


def _skip_buf(buf, pos, end, wire_type, field_num):
    if wire_type == 0:
        _v, pos = _read_varint_buf(buf, pos, end)
        return pos
    if wire_type == 1:
        if pos + 8 > end:
            raise IndexError_("Protobuf fixed64 被意外截断")
        return pos + 8
    if wire_type == 2:
        length, pos = _read_varint_buf(buf, pos, end)
        if pos + length > end:
            raise IndexError_("Protobuf length-delimited 字段被意外截断")
        return pos + length
    if wire_type == 5:
        if pos + 4 > end:
            raise IndexError_("Protobuf fixed32 被意外截断")
        return pos + 4
    raise IndexError_("不支持的 Protobuf wire type %d（field %d）" % (wire_type, field_num))


def _decode_packed_int32(buf, start, end):
    out = []
    pos = start
    while pos < end:
        v, pos = _read_varint_buf(buf, pos, end)
        out.append(_to_int32(v))
    return out


def _decode_relationship(buf, start, end):
    rel: dict[str, object] = {"symbol": ""}
    pos = start
    while pos < end:
        key, pos = _read_varint_buf(buf, pos, end)
        field_num = key >> 3
        wire_type = key & 0x07
        if field_num == 0:
            raise IndexError_("非法的 Protobuf field number 0")
        if field_num == 1 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("Relationship.symbol 被截断")
            rel["symbol"] = buf[pos:pos + length].decode("utf-8", "replace")
            pos += length
        elif field_num in (2, 3, 4, 5) and wire_type == 0:
            v, pos = _read_varint_buf(buf, pos, end)
            if v:
                if field_num == 2:
                    rel["is_reference"] = True
                elif field_num == 3:
                    rel["is_implementation"] = True
                elif field_num == 4:
                    rel["is_type_definition"] = True
                elif field_num == 5:
                    rel["is_definition"] = True
        else:
            pos = _skip_buf(buf, pos, end, wire_type, field_num)
    return rel


def _decode_symbol_info(buf, start, end):
    sym = {"symbol": "", "relationships": []}
    pos = start
    while pos < end:
        key, pos = _read_varint_buf(buf, pos, end)
        field_num = key >> 3
        wire_type = key & 0x07
        if field_num == 0:
            raise IndexError_("非法的 Protobuf field number 0")
        if field_num == 1 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("SymbolInformation.symbol 被截断")
            sym["symbol"] = buf[pos:pos + length].decode("utf-8", "replace")
            pos += length
        elif field_num == 4 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("SymbolInformation.relationships 被截断")
            sym["relationships"].append(_decode_relationship(buf, pos, pos + length))
            pos += length
        else:
            pos = _skip_buf(buf, pos, end, wire_type, field_num)
    return sym


def _decode_occurrence(buf, start, end):
    occ = {"range": [], "symbol": "", "symbol_roles": 0, "enclosing_range": []}
    pos = start
    while pos < end:
        key, pos = _read_varint_buf(buf, pos, end)
        field_num = key >> 3
        wire_type = key & 0x07
        if field_num == 0:
            raise IndexError_("非法的 Protobuf field number 0")
        if field_num == 1 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("Occurrence.range 被截断")
            occ["range"].extend(_decode_packed_int32(buf, pos, pos + length))
            pos += length
        elif field_num == 1 and wire_type == 0:
            v, pos = _read_varint_buf(buf, pos, end)
            occ["range"].append(_to_int32(v))
        elif field_num == 2 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("Occurrence.symbol 被截断")
            occ["symbol"] = buf[pos:pos + length].decode("utf-8", "replace")
            pos += length
        elif field_num == 3 and wire_type == 0:
            v, pos = _read_varint_buf(buf, pos, end)
            occ["symbol_roles"] = _to_int32(v)
        elif field_num == 7 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("Occurrence.enclosing_range 被截断")
            occ["enclosing_range"].extend(_decode_packed_int32(buf, pos, pos + length))
            pos += length
        elif field_num == 7 and wire_type == 0:
            v, pos = _read_varint_buf(buf, pos, end)
            occ["enclosing_range"].append(_to_int32(v))
        else:
            pos = _skip_buf(buf, pos, end, wire_type, field_num)
    return occ


def _decode_document(buf):
    doc = {
        "relative_path": "",
        "occurrences": [],
        "symbols": [],
        "language": "",
        "position_encoding": 0,
    }
    pos = 0
    end = len(buf)
    while pos < end:
        key, pos = _read_varint_buf(buf, pos, end)
        field_num = key >> 3
        wire_type = key & 0x07
        if field_num == 0:
            raise IndexError_("非法的 Protobuf field number 0")
        if field_num == 1 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("Document.relative_path 被截断")
            doc["relative_path"] = buf[pos:pos + length].decode("utf-8", "replace")
            pos += length
        elif field_num == 2 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("Document.occurrences 被截断")
            doc["occurrences"].append(_decode_occurrence(buf, pos, pos + length))
            pos += length
        elif field_num == 3 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("Document.symbols 被截断")
            doc["symbols"].append(_decode_symbol_info(buf, pos, pos + length))
            pos += length
        elif field_num == 4 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("Document.language 被截断")
            doc["language"] = buf[pos:pos + length].decode("utf-8", "replace")
            pos += length
        elif field_num == 6 and wire_type == 0:
            v, pos = _read_varint_buf(buf, pos, end)
            doc["position_encoding"] = _to_int32(v)
        else:
            pos = _skip_buf(buf, pos, end, wire_type, field_num)
    return doc


def _iter_one(path):
    """流式逐个产出单个二进制 `.scip` 文件里的 Document dict。"""
    if not os.path.exists(path):
        raise IndexError_("索引不存在：%s" % path)
    with open(path, "rb") as fh:
        while True:
            key = _read_varint_stream(fh)
            if key is None:
                return
            field_num = key >> 3
            wire_type = key & 0x07
            if field_num == 0:
                raise IndexError_("非法的 Protobuf field number 0")
            if field_num == 2 and wire_type == 2:
                length = _read_varint_stream(fh)
                if length is None:
                    raise IndexError_("Protobuf Document 长度被截断")
                if length > MAX_DOCUMENT_BYTES:
                    raise IndexError_(
                        "Protobuf Document 长度 %d 超过安全上限 %d 字节"
                        % (length, MAX_DOCUMENT_BYTES)
                    )
                payload = _read_exact(fh, length)
                yield _decode_document(payload)
            elif wire_type == 0:
                if _read_varint_stream(fh) is None:
                    raise IndexError_("Protobuf varint 字段被截断")
            elif wire_type == 1:
                _skip_stream(fh, 8)
            elif wire_type == 2:
                length = _read_varint_stream(fh)
                if length is None:
                    raise IndexError_("Protobuf bytes 字段长度被截断")
                _skip_stream(fh, length)
            elif wire_type == 5:
                _skip_stream(fh, 4)
            else:
                raise IndexError_("不支持的 Protobuf wire type %d（field %d）" % (wire_type, field_num))


def iter_documents(path):
    """逐个产出单个或多个二进制 `.scip` 索引中的 documents dict。"""
    if isinstance(path, (list, tuple)):
        for item in path:
            yield from _iter_one(item)
        return
    yield from _iter_one(path)


def resolve_scip_paths(index_dir):
    """读取 `10-index/` 下的一个或多个 `.scip` 路径（严格校验不逃逸出 `index_dir`）。"""
    meta_path = os.path.join(index_dir, "meta.json")
    meta = {}
    if os.path.exists(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as fh:
                loaded = json.load(fh)
        except (OSError, ValueError) as exc:
            raise IndexError_("读取或解析 meta.json 失败：%s（%s）" % (meta_path, exc))
        if isinstance(loaded, dict):
            meta = loaded
    scip_files = meta.get("scip_files")
    if isinstance(scip_files, list) and scip_files:
        real_root = os.path.realpath(index_dir)
        out = []
        for rel in scip_files:
            if not isinstance(rel, str) or not rel or os.path.isabs(rel):
                return []
            full = os.path.join(index_dir, rel)
            real_full = os.path.realpath(full)
            if os.path.commonpath([real_root, real_full]) != real_root or not os.path.exists(full):
                return []
            out.append(full)
        return out
    single = os.path.join(index_dir, "index.scip")
    return [single] if os.path.exists(single) else []


# ---------- Protobuf 编码与路径前缀重写（供多子目录 Cargo 合并与测试使用） ----------

def _enc_varint(val):
    if val < 0:
        val &= 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while True:
        byte = val & 0x7F
        val >>= 7
        if val:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _enc_ld(field_num, payload):
    return _enc_varint((field_num << 3) | 2) + _enc_varint(len(payload)) + payload


def _enc_str(field_num, text):
    return _enc_ld(field_num, text.encode("utf-8"))


def _enc_varint_field(field_num, val):
    return _enc_varint(field_num << 3) + _enc_varint(val)


def _enc_packed_int32(field_num, vals):
    body = b"".join(_enc_varint(int(v)) for v in vals)
    return _enc_ld(field_num, body)


def encode_scip_index(docs):
    """把 SCIP document dict 列表编码为标准二进制 `.scip` Protobuf 字节串。"""
    chunks = []
    for doc in docs or ():
        parts = []
        rp = doc.get("relative_path") or ""
        if rp:
            parts.append(_enc_str(1, rp))
        for occ in doc.get("occurrences") or ():
            oparts = []
            rng = occ.get("range") or ()
            if rng:
                oparts.append(_enc_packed_int32(1, rng))
            sym = occ.get("symbol") or ""
            if sym:
                oparts.append(_enc_str(2, sym))
            roles = int(occ.get("symbol_roles") or 0)
            if roles:
                oparts.append(_enc_varint_field(3, roles))
            er = occ.get("enclosing_range") or ()
            if er:
                oparts.append(_enc_packed_int32(7, er))
            parts.append(_enc_ld(2, b"".join(oparts)))
        for sym_info in doc.get("symbols") or ():
            sparts = []
            ssym = sym_info.get("symbol") or ""
            if ssym:
                sparts.append(_enc_str(1, ssym))
            for rel in sym_info.get("relationships") or ():
                rparts = []
                rsym = rel.get("symbol") or ""
                if rsym:
                    rparts.append(_enc_str(1, rsym))
                if rel.get("is_reference"):
                    rparts.append(_enc_varint_field(2, 1))
                if rel.get("is_implementation"):
                    rparts.append(_enc_varint_field(3, 1))
                if rel.get("is_type_definition"):
                    rparts.append(_enc_varint_field(4, 1))
                if rel.get("is_definition"):
                    rparts.append(_enc_varint_field(5, 1))
                sparts.append(_enc_ld(4, b"".join(rparts)))
            parts.append(_enc_ld(3, b"".join(sparts)))
        lang = doc.get("language") or ""
        if lang:
            parts.append(_enc_str(4, lang))
        pos_enc = int(doc.get("position_encoding") or 0)
        if pos_enc:
            parts.append(_enc_varint_field(6, pos_enc))
        chunks.append(_enc_ld(2, b"".join(parts)))
    return b"".join(chunks)


def _rewrite_doc_relative_path(buf, prefix):
    """只重写单个 Document 的 field 1 (`relative_path`)，其余字段原样拷贝字节。"""
    if not prefix:
        return buf
    norm_prefix = prefix.replace("\\", "/").strip("/")
    if not norm_prefix:
        return buf
    out = bytearray()
    pos = 0
    end = len(buf)
    saw_rp = False
    while pos < end:
        field_start = pos
        key, pos = _read_varint_buf(buf, pos, end)
        field_num = key >> 3
        wire_type = key & 0x07
        if field_num == 1 and wire_type == 2:
            length, pos = _read_varint_buf(buf, pos, end)
            if pos + length > end:
                raise IndexError_("Document.relative_path 被截断")
            rp = buf[pos:pos + length].decode("utf-8", "replace").lstrip("/")
            pos += length
            new_rp = (norm_prefix + "/" + rp) if rp else norm_prefix
            out.extend(_enc_str(1, new_rp))
            saw_rp = True
        else:
            pos = _skip_buf(buf, pos, end, wire_type, field_num)
            out.extend(buf[field_start:pos])
    if not saw_rp:
        out.extend(_enc_str(1, norm_prefix))
    return bytes(out)


def merge_scip_files(entries, out_path):
    """流式合并一个或多个 `(scip_path, rel_prefix)` 到单个二进制 `out_path`。"""
    with open(out_path, "wb") as dst:
        for src_path, prefix in entries:
            if not os.path.exists(src_path):
                raise IndexError_("索引不存在：%s" % src_path)
            with open(src_path, "rb") as src:
                while True:
                    key = _read_varint_stream(src)
                    if key is None:
                        break
                    field_num = key >> 3
                    wire_type = key & 0x07
                    if field_num == 0:
                        raise IndexError_("非法的 Protobuf field number 0")
                    if field_num == 2 and wire_type == 2:
                        length = _read_varint_stream(src)
                        if length is None:
                            raise IndexError_("Protobuf Document 长度被截断")
                        if length > MAX_DOCUMENT_BYTES:
                            raise IndexError_(
                                "Protobuf Document 长度 %d 超过安全上限 %d 字节"
                                % (length, MAX_DOCUMENT_BYTES)
                            )
                        payload = _read_exact(src, length)
                        rewritten = _rewrite_doc_relative_path(payload, prefix)
                        dst.write(_enc_ld(2, rewritten))
                    elif wire_type == 0:
                        if _read_varint_stream(src) is None:
                            raise IndexError_("Protobuf varint 字段被截断")
                    elif wire_type == 1:
                        _skip_stream(src, 8)
                    elif wire_type == 2:
                        length = _read_varint_stream(src)
                        if length is None:
                            raise IndexError_("Protobuf bytes 字段长度被截断")
                        _skip_stream(src, length)
                    elif wire_type == 5:
                        _skip_stream(src, 4)
                    else:
                        raise IndexError_(
                            "不支持的 Protobuf wire type %d（field %d）" % (wire_type, field_num)
                        )
