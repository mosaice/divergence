use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

use divergence::config::Config;
use divergence::indexfile::{
    decode_scip_binary_bytes, iter_documents, resolve_scip_paths, ScipDocument, ScipOccurrence,
    ScipRelationship, ScipSymbolInfo,
};
use divergence::langs::{
    extensions_for, fence_lang, is_common_impl_base, is_common_literal, lang_flags,
    normalize_number, parse_number_f64, parse_number_i64, rs_char_end, rs_raw_start,
    strip_num_suffix,
};
use divergence::layout::{resolve_feedback_path, safe_segment, Layout};
use divergence::model::{
    cid_of, format_member, group_key, member_key, overlap_ratio, parse_member,
};
use divergence::pathutil::{is_within_root, realpath_like};
use divergence::protocol;
use divergence::scipdesc::{
    desc_of, field_owners, is_feature_desc, is_unit_desc, method_owners, range_lines, short_name,
    split_sym, top_name, type_name,
};
use prost::Message;

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("rust/ must live inside repo root")
        .to_path_buf()
}

#[test]
fn protocol_loads_embedded_spec() {
    let spec = protocol::spec();
    assert_eq!(spec.versions.candidates, 2);
    assert_eq!(spec.versions.bundle, 3);
    assert_eq!(spec.versions.judge, 2);
    assert_eq!(spec.versions.snapshot, 3);
    assert_eq!(spec.standards.group_min_members, 2);
    assert_eq!(spec.exit_codes.ok, 0);
    assert_eq!(spec.exit_codes.findings, 1);
    assert_eq!(spec.exit_codes.missing, 3);

    let counts = protocol::count_states([
        Some(spec.statuses.unjudged.as_str()),
        None,
        Some(spec.statuses.action.as_str()),
        Some(""),
        Some(spec.statuses.consistent.as_str()),
    ]);
    assert_eq!(
        counts,
        vec![
            (spec.statuses.action.as_str(), 1),
            (spec.statuses.consistent.as_str(), 1),
            (spec.statuses.unjudged.as_str(), 3),
        ]
    );
}

#[test]
fn langs_spec_and_byte_lexers() {
    assert_eq!(fence_lang("src/rules.rs"), "rust");
    assert_eq!(fence_lang("src/rules.py"), "python");
    assert_eq!(fence_lang("src/rules.ts"), "ts");
    assert_eq!(fence_lang("README.unknown"), "");

    assert_eq!(
        extensions_for("py"),
        Some([".py".to_string(), ".pyi".to_string()].as_slice())
    );
    assert_eq!(extensions_for("rs"), Some([".rs".to_string()].as_slice()));
    assert!(lang_flags("a.py").hash_comments);
    assert!(lang_flags("a.rs").rust_lex);
    assert!(lang_flags("a.ts").regex_literals);

    assert!(is_common_literal("TRUE"));
    assert!(!is_common_literal("0.13"));
    assert!(is_common_impl_base(
        "rust-analyzer cargo x 0.1.0 core/clone/Clone#"
    ));
    assert!(!is_common_impl_base(
        "scip-python python pkg 0.1.0 mod/MyBase#"
    ));

    // rs_raw_start（字节偏移，含非 ASCII 前缀不 panic）
}

#[test]
fn langs_rust_raw_and_char_lexers() {
    assert_eq!(rs_raw_start(br#""plain""#, 0), None);
    assert_eq!(rs_raw_start(br#"r"hello""#, 0), Some((2, 0)));
    assert_eq!(rs_raw_start(br##"r#"hello"#"##, 0), Some((3, 1)));
    assert_eq!(rs_raw_start(br###"br##"hello"##"###, 0), Some((5, 2)));
    assert_eq!(rs_raw_start(br#"foo_r"hello""#, 4), None);
    assert_eq!(rs_raw_start(b"r#ident", 0), None);
    let utf8_line = "中文 r#\"a\"#";
    let r_pos = utf8_line.find("r#").unwrap();
    assert_eq!(
        rs_raw_start(utf8_line.as_bytes(), r_pos),
        Some((r_pos + 3, 1))
    );
    let utf8_ident = "中文r\"a\"";
    let r_pos2 = utf8_ident.find("r\"").unwrap();
    assert_eq!(rs_raw_start(utf8_ident.as_bytes(), r_pos2), None);

    // rs_char_end（区分字符字面量、转义单引号与生命周期）
    assert_eq!(rs_char_end(b"'a'", 0), Some(3));
    assert_eq!(rs_char_end(b"'{'", 0), Some(3));
    assert_eq!(rs_char_end(br"'\n'", 0), Some(4));
    assert_eq!(rs_char_end(br"'\''", 0), Some(4));
    assert_eq!(rs_char_end(br"'\u{1F600}'", 0), Some(11));
    assert_eq!(rs_char_end(br"'\x + 'a'", 0), None);
    assert_eq!(rs_char_end("'中'".as_bytes(), 0), Some(5));
    assert_eq!(rs_char_end(b"'static", 0), None);
    assert_eq!(rs_char_end(b"fn f<'a>(x: &'a str)", 5), None);

    // 数值后缀剥离与原生数值解析（含十六进制 f32/f64 不误剥与 i64::MIN）
}

#[test]
fn langs_numeric_parsing_and_suffixes() {
    assert_eq!(strip_num_suffix("0.13_f64"), "0.13");
    assert_eq!(strip_num_suffix("100u32"), "100");
    assert_eq!(strip_num_suffix("1_000_usize"), "1000");
    assert_eq!(strip_num_suffix("0xFF_u8"), "0xFF");
    assert_eq!(strip_num_suffix("0x1f32"), "0x1f32");
    assert_eq!(strip_num_suffix("0xaf64"), "0xaf64");
    assert_eq!(strip_num_suffix("f64"), "f64");

    assert_eq!(parse_number_i64("0xFF_u8"), Some(255));
    assert_eq!(parse_number_i64("0x1f32"), Some(0x1f32));
    assert_eq!(parse_number_i64("0xaf64"), Some(0xaf64));
    assert_eq!(parse_number_i64("-0xFF"), Some(-255));
    assert_eq!(parse_number_i64("-9223372036854775808"), Some(i64::MIN));
    assert_eq!(parse_number_i64("-0x8000000000000000"), Some(i64::MIN));
    assert_eq!(parse_number_i64("0b1010"), Some(10));
    assert_eq!(parse_number_i64("0o77"), Some(63));
    assert_eq!(parse_number_i64("1_000"), Some(1000));
    assert_eq!(parse_number_f64("0.13_f64"), Some(0.13));
    assert_eq!(parse_number_f64("-0.0"), Some(0.0));
    assert_eq!(parse_number_f64("NaN"), None);
    assert_eq!(parse_number_f64("inf"), None);
    assert_eq!(normalize_number("0.130"), Some("0.13".to_string()));
    assert_eq!(normalize_number("0xFF"), Some("255".to_string()));
    assert_eq!(normalize_number("bad"), None);
}

#[test]
fn scipdesc_ts_python_and_rust() {
    let ts_fn = "scip-typescript npm pkg 0.1.0 src/`src/rules.ts`/rowHeightPx().";
    assert_eq!(desc_of(ts_fn), "rowHeightPx().");
    assert_eq!(split_sym(ts_fn), Some("rowHeightPx()."));
    assert!(is_unit_desc(desc_of(ts_fn)));
    assert!(!is_feature_desc(desc_of(ts_fn)));
    assert_eq!(short_name(desc_of(ts_fn)), "rowHeightPx");
    assert_eq!(top_name(ts_fn), Some("rowHeightPx"));

    let rs_fn = "rust-analyzer cargo tiny_rs 0.1.0 rules/tax_amount().";
    assert_eq!(desc_of(rs_fn), "rules/tax_amount().");
    assert_eq!(short_name(desc_of(rs_fn)), "tax_amount");
    assert_eq!(top_name(rs_fn), Some("tax_amount"));

    let rs_type = "rust-analyzer cargo tiny_rs 0.1.0 types/Row#";
    assert_eq!(type_name(rs_type), Some("Row"));
    assert_eq!(top_name(rs_type), Some("Row"));

    let field = "scip-typescript npm pkg 0.1.0 src/`src/types.ts`/Row#heightTwips.";
    assert!(!is_unit_desc(desc_of(field)));
    assert!(is_feature_desc(desc_of(field)));
    assert_eq!(top_name(field), None);
    assert_eq!(
        field_owners(field),
        vec!["scip-typescript npm pkg 0.1.0 src/`src/types.ts`/Row#".to_string()]
    );

    let method = "scip-typescript npm pkg 0.1.0 src/`src/types.ts`/Outer#Inner#calc().";
    assert_eq!(
        method_owners(method),
        vec![
            "scip-typescript npm pkg 0.1.0 src/`src/types.ts`/Outer#Inner#".to_string(),
            "scip-typescript npm pkg 0.1.0 src/`src/types.ts`/Outer#".to_string(),
        ]
    );

    assert_eq!(desc_of("local 42"), "");
    assert_eq!(split_sym("local 42"), None);
    assert_eq!(split_sym("not-a-valid-symbol"), None);
    assert_eq!(range_lines(&[]), (0, 0));
    assert_eq!(range_lines(&[3, 0, 10]), (3, 3));
    assert_eq!(range_lines(&[3, 0, 9, 1]), (3, 9));
}

#[test]
fn model_member_and_group_key_parity() {
    let m = parse_member("src/rules.rs:10-25:calc");
    assert_eq!(m.path, "src/rules.rs");
    assert_eq!(m.start, 10);
    assert_eq!(m.end, 25);
    assert_eq!(m.name, "calc");
    assert_eq!(
        format_member(&m.path, m.start, m.end, &m.name),
        "src/rules.rs:10-25:calc"
    );
    assert_eq!(cid_of(7), "c007");

    // 顺序与行号无关：两次计算的 group_key 必须完全一致
    let k1 = group_key(&["src/b.py:20-30:foo", "src/a.py:1-5:bar"]);
    let k2 = group_key(&[
        "src/a.py:99-105:bar",
        "src/b.py:1-2:foo",
        "src/a.py:10-12:bar",
    ]);
    assert_eq!(k1, k2);
    assert_eq!(k1.len(), 16);

    let a: BTreeSet<_> = [
        member_key("src/a.py:1-2:bar"),
        member_key("src/b.py:1-2:foo"),
    ]
    .into_iter()
    .collect();
    let b: BTreeSet<_> = [member_key("src/a.py:1-2:bar")].into_iter().collect();
    assert!((overlap_ratio(&a, &b) - 1.0).abs() < 1e-12);
}

#[test]
fn config_defaults_kept_and_env_scrubbing() {
    let cfg = Config::default();
    assert_eq!(cfg.adapter.name, "auto");
    assert_eq!(cfg.index.profile, "auto");
    assert!(cfg.kept("src/rules.py"));
    assert!(cfg.kept("rust/src/main.rs"));
    assert!(!cfg.kept("src/rules.test.ts"));
    assert!(!cfg.kept("rust/target/debug/dv"));
    assert!(!cfg.kept("../outside.rs"));
    assert!(!cfg.kept("/abs/path.rs"));
    assert!(!cfg.kept("docs/guide.md"));

    let bad = serde_json::json!({
        "index": {
            "exclude": ["[invalid-regex"]
        }
    });
    assert!(Config::from_json_value(bad, None).is_err());

    let custom = serde_json::json!({
        "adapter": {"name": "scip-rust"},
        "index": {"exclude": ["^/rust/"], "include": ["src/"]}
    });
    let c2 = Config::from_json_value(custom, None).unwrap();
    assert_eq!(c2.adapter.name, "scip-rust");
    assert!(!c2.kept("rust/src/main.rs"));
    assert!(c2.kept("src/lib.rs"));

    let partial = serde_json::json!({"index": {"profile": "rs"}});
    let c3 = Config::from_json_value(partial, None).unwrap();
    assert_eq!(c3.index.profile, "rs");
    assert_eq!(c3.index.include, cfg.index.include);
    assert_eq!(c3.index.exclude, cfg.index.exclude);

    let prev_openai = std::env::var_os("OPENAI_API_KEY");
    let prev_custom = std::env::var_os("MY_CUSTOM_TOKEN");
    std::env::set_var("OPENAI_API_KEY", "sk-secret-test");
    std::env::set_var("MY_CUSTOM_TOKEN", "tok-secret-test");
    let cleaned = cfg.clean_env();
    match prev_openai {
        Some(v) => std::env::set_var("OPENAI_API_KEY", v),
        None => std::env::remove_var("OPENAI_API_KEY"),
    }
    match prev_custom {
        Some(v) => std::env::set_var("MY_CUSTOM_TOKEN", v),
        None => std::env::remove_var("MY_CUSTOM_TOKEN"),
    }
    let keys: BTreeSet<String> = cleaned
        .iter()
        .filter_map(|(k, _)| k.to_str().map(str::to_string))
        .collect();
    assert!(!keys.contains("OPENAI_API_KEY"));
    assert!(!keys.contains("MY_CUSTOM_TOKEN"));
}

#[test]
fn layout_and_pathutil_block_escape_even_for_missing_file() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("repo");
    let outside = tmp.path().join("repo2");
    fs::create_dir_all(&repo).unwrap();
    fs::create_dir_all(&outside).unwrap();

    // 不存在的子路径也能解析并判定包含关系（避免 /repo vs /repo2 前缀误判）
    let real_repo = realpath_like(&repo).unwrap();
    let real_outside = realpath_like(&outside.join("feedback.jsonl")).unwrap();
    assert!(!is_within_root(&real_repo, &real_outside));

    let valid = resolve_feedback_path(&repo, "ledger/feedback.jsonl", None)
        .unwrap()
        .unwrap();
    assert!(is_within_root(&real_repo, &valid));

    assert!(resolve_feedback_path(&repo, "../outside/feedback.jsonl", None).is_err());
    assert!(resolve_feedback_path(&repo, "/abs/feedback.jsonl", None).is_err());
    assert!(resolve_feedback_path(&repo, "~/feedback.jsonl", None).is_err());
    #[cfg(unix)]
    {
        let link = repo.join("dangling_feedback.jsonl");
        std::os::unix::fs::symlink(outside.join("nonexistent.jsonl"), &link).unwrap();
        assert!(resolve_feedback_path(&repo, "dangling_feedback.jsonl", None).is_err());
    }
    assert!(safe_segment("../bad", "key").is_err());
    assert!(safe_segment("ok_key_1", "key").is_ok());

    let layout = Layout::new(&repo, None);
    assert_eq!(
        layout.scip_bin(),
        repo.join(".divergence/work/10-index/index.scip")
    );
    assert_eq!(
        layout.scip_json(),
        repo.join(".divergence/work/10-index/scip.json")
    );
}

fn encode_varint(mut v: u64, out: &mut Vec<u8>) {
    loop {
        let mut byte = (v & 0x7f) as u8;
        v >>= 7;
        if v != 0 {
            byte |= 0x80;
        }
        out.push(byte);
        if v == 0 {
            break;
        }
    }
}

fn push_ld_field(field_num: u64, payload: &[u8], out: &mut Vec<u8>) {
    encode_varint((field_num << 3) | 2, out);
    encode_varint(payload.len() as u64, out);
    out.extend_from_slice(payload);
}

#[test]
fn indexfile_reads_json_fixtures_camelcase_and_streaming_protobuf() {
    let root = repo_root();
    let shop = root.join("examples/shop/scip.json");
    let shop_docs: Vec<ScipDocument> = iter_documents(&shop)
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap();
    assert!(!shop_docs.is_empty());

    let tiny_rs = root.join("tests/fixtures/tiny_rs/index.json");
    let rs_docs: Vec<ScipDocument> = iter_documents(&tiny_rs)
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap();
    assert_eq!(rs_docs.len(), 4);

    // camelCase JSON 兼容测试
    let tmp = tempfile::tempdir().unwrap();
    let camel_path = tmp.path().join("scip.json");
    fs::write(
        &camel_path,
        r#"{
          "documents": [{
            "relativePath": "src/a.rs",
            "language": "rust",
            "positionEncoding": 1,
            "occurrences": [{
              "range": [0, 0, 2, 1],
              "symbol": "rust-analyzer cargo x 0.1.0 a/fn().",
              "symbolRoles": 1,
              "enclosingRange": [0, 0, 4, 1]
            }],
            "symbols": [{
              "symbol": "rust-analyzer cargo x 0.1.0 a/Foo#",
              "relationships": [{
                "symbol": "rust-analyzer cargo x 0.1.0 a/Trait#",
                "isImplementation": true
              }]
            }]
          }]
        }"#,
    )
    .unwrap();
    let camel_docs: Vec<ScipDocument> = iter_documents(&camel_path)
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap();
    assert_eq!(camel_docs.len(), 1);
    assert_eq!(camel_docs[0].relative_path, "src/a.rs");
    assert_eq!(camel_docs[0].position_encoding, 1);
    assert_eq!(camel_docs[0].occurrences[0].symbol_roles, 1);
    assert_eq!(
        camel_docs[0].occurrences[0].enclosing_range,
        vec![0, 0, 4, 1]
    );
    assert!(camel_docs[0].symbols[0].relationships[0].is_implementation);

    // 流式 Protobuf：构造含未知 metadata(1)、2 个 Document(2)、未知 external_symbols(3) 与 varint/fixed 字段
    let doc1 = ScipDocument {
        relative_path: "src/one.rs".to_string(),
        occurrences: vec![ScipOccurrence {
            range: vec![1, 0, 1, 5],
            symbol: "rust-analyzer cargo x 0.1.0 one/alpha().".to_string(),
            symbol_roles: 1,
            enclosing_range: vec![1, 0, 5, 1],
        }],
        symbols: vec![ScipSymbolInfo {
            symbol: "rust-analyzer cargo x 0.1.0 one/Row#".to_string(),
            relationships: vec![ScipRelationship {
                symbol: "rust-analyzer cargo x 0.1.0 one/Calc#".to_string(),
                is_reference: false,
                is_implementation: true,
                is_type_definition: false,
                is_definition: false,
            }],
        }],
        language: "rust".to_string(),
        position_encoding: 1,
    };
    let doc2 = ScipDocument {
        relative_path: "src/two.rs".to_string(),
        occurrences: Vec::new(),
        symbols: Vec::new(),
        language: "rust".to_string(),
        position_encoding: 1,
    };

    let mut wire = Vec::new();
    push_ld_field(1, b"fake-metadata", &mut wire);
    push_ld_field(2, &doc1.encode_to_vec(), &mut wire);
    // 未知 varint field 10 (wire type 0)
    encode_varint(10 << 3, &mut wire);
    encode_varint(123456, &mut wire);
    // 未知 fixed32 field 11
    encode_varint((11 << 3) | 5, &mut wire);
    wire.extend_from_slice(&42u32.to_le_bytes());
    // 未知 fixed64 field 12
    encode_varint((12 << 3) | 1, &mut wire);
    wire.extend_from_slice(&99u64.to_le_bytes());
    push_ld_field(2, &doc2.encode_to_vec(), &mut wire);
    push_ld_field(3, b"fake-external-symbol", &mut wire);

    let decoded = decode_scip_binary_bytes(&wire).unwrap();
    assert_eq!(decoded, vec![doc1, doc2]);

    // resolve_scip_paths 优先 index.scip，且拒绝逃逸
    let idx_dir = tmp.path().join("10-index");
    fs::create_dir_all(&idx_dir).unwrap();
    fs::write(idx_dir.join("index.scip"), &wire).unwrap();
    fs::write(idx_dir.join("scip.json"), r#"{"documents":[]}"#).unwrap();
    let found = resolve_scip_paths(&idx_dir).unwrap();
    assert_eq!(found, vec![idx_dir.join("index.scip")]);

    fs::write(
        idx_dir.join("meta.json"),
        r#"{"scip_files":["../scip.json"]}"#,
    )
    .unwrap();
    assert!(resolve_scip_paths(&idx_dir).is_err());

    fs::write(idx_dir.join("meta.json"), r#"{invalid json"#).unwrap();
    assert!(resolve_scip_paths(&idx_dir).is_err());

    // 声明 200MB 长度的损坏二进制 protobuf 必须返回 Err 而非 OOM
    let mut huge = Vec::new();
    encode_varint((2 << 3) | 2, &mut huge);
    encode_varint(200 * 1024 * 1024, &mut huge);
    assert!(decode_scip_binary_bytes(&huge).is_err());
}

#[test]
fn real_rust_analyzer_scip_binary_matches_json() {
    let (Some(bin_path), Some(json_path)) = (
        std::env::var_os("DV_TEST_SCIP_BIN"),
        std::env::var_os("DV_TEST_SCIP_JSON"),
    ) else {
        return;
    };
    let bin_docs: Vec<ScipDocument> = iter_documents(Path::new(&bin_path))
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap();
    let json_docs: Vec<ScipDocument> = iter_documents(Path::new(&json_path))
        .unwrap()
        .collect::<Result<_, _>>()
        .unwrap();
    assert_eq!(bin_docs.len(), json_docs.len());
    assert_eq!(bin_docs, json_docs);
}
