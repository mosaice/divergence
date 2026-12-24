//! SCIP 符号描述符语法的唯一实现（纯函数，跨语言统一）。

/// SCIP 符号 -> 短描述符（去掉包/文件路径前缀）；`local` 或空返回 `""`。
pub fn desc_of(sym: &str) -> &str {
    if sym.is_empty() || sym.starts_with("local ") {
        return "";
    }
    if let Some((_, tail)) = sym.split_once("`/") {
        return tail;
    }
    let mut parts = sym.splitn(5, ' ');
    let p0 = parts.next();
    let p1 = parts.next();
    let p2 = parts.next();
    let p3 = parts.next();
    let p4 = parts.next();
    if p0.is_some() && p1.is_some() && p2.is_some() && p3.is_some() {
        if let Some(desc) = p4 {
            return desc;
        }
    }
    sym.rsplit(' ').next().unwrap_or("")
}

/// 类 SCIP 符号 -> 短描述符；格式异常（不是 5 段式且不含 `` `/ ``，或 `local`）返回 `None`。
pub fn split_sym(sym: &str) -> Option<&str> {
    if sym.is_empty() || sym.starts_with("local ") {
        return None;
    }
    let has_backtick_slash = sym.contains("`/");
    if !has_backtick_slash && sym.splitn(5, ' ').count() != 5 {
        return None;
    }
    let desc = desc_of(sym);
    if desc.is_empty() {
        None
    } else {
        Some(desc)
    }
}

/// 定义单元：函数/方法（`().`）或顶层 term（`.`，不含类型成员 `#` 与 `).`）。
pub fn is_unit_desc(desc: &str) -> bool {
    if desc.ends_with("().") {
        return true;
    }
    if !desc.ends_with('.') || desc.ends_with(").") {
        return false;
    }
    !desc.contains('#')
}

/// 特征：字段/属性、枚举成员、模块级常量（以 `.` 结尾且不含 `).` 与 `:`）。
pub fn is_feature_desc(desc: &str) -> bool {
    desc.ends_with('.') && !desc.ends_with(").") && !desc.contains(':')
}

/// 短描述符 -> 名字（去掉路径与 `#` 前缀、尾部 `.` / `()` 及反引号）。
pub fn short_name(desc: &str) -> &str {
    let body = desc.strip_suffix('.').unwrap_or(desc);
    let body = body.strip_suffix("()").unwrap_or(body);
    let tok = body.rsplit('/').next().unwrap_or(body);
    let tok = tok.rsplit('#').next().unwrap_or(tok);
    let stripped = tok.trim_matches('`');
    if stripped.is_empty() {
        body
    } else {
        stripped
    }
}

/// SCIP range -> `(start_line, end_line)`（0 基）。
pub fn range_lines(rng: &[i32]) -> (i32, i32) {
    if rng.is_empty() {
        (0, 0)
    } else if rng.len() >= 4 {
        (rng[0], rng[2])
    } else {
        (rng[0], rng[0])
    }
}

fn is_member_char(ch: char) -> bool {
    matches!(ch, '#' | '.' | ':' | '/' | '(' | ')')
}

fn split_leaf_parts(leaf: &str) -> Vec<&str> {
    let mut parts = Vec::new();
    let bytes = leaf.as_bytes();
    let mut i = 0;
    let mut start = 0;
    while i < bytes.len() {
        let ch = bytes[i];
        if matches!(ch, b'#' | b'.' | b':' | b'/') {
            if i > start {
                parts.push(&leaf[start..i]);
            }
            i += 1;
            start = i;
        } else if ch == b'(' && i + 1 < bytes.len() && bytes[i + 1] == b')' {
            if i > start {
                parts.push(&leaf[start..i]);
            }
            i += 2;
            if i < bytes.len() && bytes[i] == b'.' {
                i += 1;
            }
            start = i;
        } else {
            i += 1;
        }
    }
    if start < bytes.len() {
        parts.push(&leaf[start..]);
    }
    parts
}

/// 顶层定义的短名；允许无反引号模块命名空间前缀（如 Rust `mod_a/my_fn().` -> `my_fn`），
/// 拒绝类型成员（`Row#member.` / `Row#method().`）与模块/meta 描述符（`/` 或 `:` 结尾）。
pub fn top_name(sym: &str) -> Option<&str> {
    if sym.is_empty() || sym.starts_with("local ") {
        return None;
    }
    let desc = desc_of(sym);
    if desc.is_empty() || desc.ends_with('/') || desc.ends_with(':') {
        return None;
    }
    let leaf = desc.rsplit('/').next().unwrap_or(desc);
    let parts = split_leaf_parts(leaf);
    if parts.len() != 1 {
        return None;
    }
    let name = parts[0].trim_matches('`');
    if name.is_empty() {
        None
    } else {
        Some(name)
    }
}

/// 模块/文件下第一层的类型定义短名（描述符以 `#` 结尾）；否则 `None`。
pub fn type_name(sym: &str) -> Option<&str> {
    if sym.is_empty() || sym.starts_with("local ") {
        return None;
    }
    let desc = desc_of(sym);
    let without_hash = desc.strip_suffix('#')?;
    let leaf = without_hash.rsplit('/').next().unwrap_or(without_hash);
    if leaf.is_empty() || leaf.ends_with('/') {
        return None;
    }
    if leaf.chars().any(|c| is_member_char(c) || c.is_whitespace()) {
        return None;
    }
    let name = leaf.trim_matches('`');
    if name.is_empty() {
        None
    } else {
        Some(name)
    }
}

/// 字段/属性符号 -> 可能声明它的类型符号（由内到外，保留完整前缀）。
pub fn field_owners(sym: &str) -> Vec<String> {
    if sym.is_empty() || sym.starts_with("local ") {
        return Vec::new();
    }
    let desc = desc_of(sym);
    if !desc.ends_with('.') || desc.ends_with(").") || !desc.contains('#') {
        return Vec::new();
    }
    let Some(prefix) = sym.strip_suffix(desc) else {
        return Vec::new();
    };
    let mut body = &desc[..desc.len() - 1];
    let mut owners = Vec::new();
    while let Some((head, _)) = body.rsplit_once('#') {
        body = head;
        owners.push(format!("{prefix}{body}#"));
    }
    owners
}

/// 方法符号 -> 可能声明它的类型符号（由内到外，保留完整前缀）。
pub fn method_owners(sym: &str) -> Vec<String> {
    if sym.is_empty() || sym.starts_with("local ") {
        return Vec::new();
    }
    let desc = desc_of(sym);
    if !desc.ends_with("().") || !desc.contains('#') {
        return Vec::new();
    }
    let Some(prefix) = sym.strip_suffix(desc) else {
        return Vec::new();
    };
    let mut body = &desc[..desc.len() - 3];
    let mut owners = Vec::new();
    while let Some((head, _)) = body.rsplit_once('#') {
        body = head;
        owners.push(format!("{prefix}{body}#"));
    }
    owners
}
