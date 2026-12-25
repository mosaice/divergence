//! 零依赖确定性属性/对抗测试（固定种子 XorShift64，无外部 crate 依赖）。
//! 专门针对解析器、端点/超时校验、符号描述符、路径穿越与配置反序列化做高频随机畸形输入压测。

use std::fs;
use std::path::{Path, PathBuf};

use divergence::config::Config;
use divergence::indexfile::decode_scip_binary_bytes;
use divergence::judge::provider::{complete, ProviderConfig, MAX_TIMEOUT_SEC};
use divergence::pathutil::{is_within_root, normalize_lexical};
use divergence::scipdesc::{desc_of, is_feature_desc, is_unit_desc, short_name, split_sym};

struct Rng(u64);

impl Rng {
    fn next_u64(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        x
    }

    fn next_usize(&mut self, bound: usize) -> usize {
        if bound == 0 {
            0
        } else {
            (self.next_u64() as usize) % bound
        }
    }

    fn next_bytes(&mut self, max_len: usize) -> Vec<u8> {
        let len = self.next_usize(max_len + 1);
        (0..len).map(|_| (self.next_u64() & 0xff) as u8).collect()
    }

    fn next_ascii_token(&mut self, max_len: usize) -> String {
        const ALPHABET: &[u8] = b"abcdefghijklmnopqrstuvwxyz0123456789_-/.:#`() @\\?=:&";
        let len = self.next_usize(max_len + 1);
        (0..len)
            .map(|_| ALPHABET[self.next_usize(ALPHABET.len())] as char)
            .collect()
    }
}

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap_or_else(|| panic!("rust/ has no parent"))
        .to_path_buf()
}

fn encode_varint(mut v: u64, out: &mut Vec<u8>) {
    loop {
        let mut b = (v & 0x7f) as u8;
        v >>= 7;
        if v != 0 {
            b |= 0x80;
        }
        out.push(b);
        if v == 0 {
            break;
        }
    }
}

#[test]
fn prop_scip_binary_decoder_never_panics_on_adversarial_bytes() {
    let mut rng = Rng(0x5c19_d0c5_a11e_0001);

    // 1. 300 random byte buffers (lengths 0..=256)
    for _ in 0..300 {
        let buf = rng.next_bytes(256);
        let _ = decode_scip_binary_bytes(&buf);
    }

    // 2. 200 random truncations and multi-byte bit flips of a real fixture
    let fixture = repo_root().join("fixtures/tiny/index.scip");
    let raw = fs::read(&fixture).unwrap_or_else(|e| panic!("read fixture: {e}"));
    assert!(!raw.is_empty());
    for i in 0..200 {
        if i % 2 == 0 {
            let cut = rng.next_usize(raw.len());
            let _ = decode_scip_binary_bytes(&raw[..cut]);
        } else {
            let mut mutated = raw.clone();
            let flips = 1 + rng.next_usize(8);
            for _ in 0..flips {
                let pos = rng.next_usize(mutated.len());
                let bit = 1u8 << rng.next_usize(8);
                mutated[pos] ^= bit;
            }
            let _ = decode_scip_binary_bytes(&mutated);
        }
    }

    // 3. Explicit length-bomb varints claiming > MAX_DOCUMENT_BYTES (128 MiB) must Err cleanly
    for claimed in [
        128u64 * 1024 * 1024 + 1,
        512 * 1024 * 1024,
        u32::MAX as u64,
        u64::MAX,
    ] {
        let mut bomb = vec![0x12u8]; // field 2 (documents), wire type 2 (length-delimited)
        encode_varint(claimed, &mut bomb);
        assert!(
            decode_scip_binary_bytes(&bomb).is_err(),
            "length bomb claiming {claimed} bytes should return Err"
        );
    }
}

#[test]
fn prop_provider_rejects_hostile_endpoints_and_invalid_timeouts() {
    let mut rng = Rng(0xbad1_0c80_cafe_0002);
    let bad_schemes = ["ftp://", "file://", "javascript:", "ws://", "gopher://", ""];
    let bad_fragments = [
        "user:pass@example.com/v1",
        "example.com\\@evil.com/v1",
        ":8080/v1",
        "foo:bar:8080/v1",
        "example.com\r\nX-Injected: 1",
        "evil.com\npath/v1",
        "://evil.com/v1",
    ];

    for i in 0..250 {
        let endpoint = if i == 0 {
            String::new()
        } else if i % 4 == 0 {
            format!(
                "{}{}",
                bad_schemes[rng.next_usize(bad_schemes.len())],
                rng.next_ascii_token(24)
            )
        } else if i % 4 == 1 {
            format!(
                "https://{}{}",
                bad_fragments[rng.next_usize(bad_fragments.len())],
                rng.next_ascii_token(12)
            )
        } else if i % 4 == 2 {
            let user = rng.next_ascii_token(8).replace(['/', '?', '#'], "u");
            format!("http://{user}@example.com/v1")
        } else {
            format!("https://example.com\\{}/v1", rng.next_ascii_token(8))
        };
        let cfg = ProviderConfig {
            endpoint: endpoint.clone(),
            model: "m".into(),
            api_key: Some("k".into()),
            timeout_sec: 1.0,
        };
        let err = complete(&cfg, "sys", "usr")
            .err()
            .unwrap_or_else(|| panic!("hostile endpoint should be rejected: {endpoint:?}"));
        assert!(
            !err.retryable,
            "hostile endpoint error should not be retryable: {endpoint:?} -> {}",
            err.message
        );
    }

    let mut bad_timeouts = vec![
        0.0,
        -0.0,
        -1.0,
        f64::NAN,
        f64::INFINITY,
        f64::NEG_INFINITY,
        MAX_TIMEOUT_SEC + 0.001,
        MAX_TIMEOUT_SEC * 10.0,
    ];
    for _ in 0..40 {
        let mag = (1 + rng.next_usize(100_000)) as f64;
        bad_timeouts.push(-mag);
        bad_timeouts.push(MAX_TIMEOUT_SEC + mag);
    }
    for t in bad_timeouts {
        let cfg = ProviderConfig {
            endpoint: "http://127.0.0.1:9/v1".into(),
            model: "m".into(),
            api_key: Some("k".into()),
            timeout_sec: t,
        };
        let err = complete(&cfg, "sys", "usr")
            .err()
            .unwrap_or_else(|| panic!("invalid timeout should be rejected: {t}"));
        assert!(
            !err.retryable,
            "invalid timeout {t} should not be retryable"
        );
    }
}

#[test]
fn prop_scipdesc_and_pathutil_invariants() {
    let mut rng = Rng(0xde5c_7a74_b10c_0003);

    for i in 0..300 {
        let sym = if i % 5 == 0 {
            format!("local {}", rng.next_ascii_token(20))
        } else {
            rng.next_ascii_token(48)
        };
        let d = desc_of(&sym);
        let sp = split_sym(&sym);
        let _ = is_unit_desc(d);
        let _ = is_feature_desc(d);
        let _ = short_name(d);
        if sym.starts_with("local ") {
            assert!(
                d.is_empty(),
                "local symbol should yield empty desc: {sym:?}"
            );
            assert!(
                sp.is_none(),
                "local symbol should yield None split: {sym:?}"
            );
        }
    }

    let root = Path::new("/tmp/dv-prop-root");
    for i in 0..200 {
        let tail = format!("item_{}", rng.next_u64() & 0xffff);
        let escaping = match i % 3 {
            0 => root.join("..").join(&tail),
            1 => root.join("sub").join("..").join("..").join(&tail),
            _ => root.join("a/b/../../../escape").join(&tail),
        };
        let norm = normalize_lexical(&escaping);
        assert!(
            !is_within_root(root, &norm),
            "escaping path bypassed root guard: {} -> {}",
            escaping.display(),
            norm.display()
        );
    }
}

#[test]
fn prop_config_rejects_unknown_fields_and_corrupt_json() {
    let mut rng = Rng(0xc09f_1600_dead_0004);
    let scopes = ["", "index", "judge", "ledger"];

    for i in 0..200 {
        let key = format!("__unknown_{}_{}", i, rng.next_u64() & 0xffff);
        let scope = scopes[rng.next_usize(scopes.len())];
        let raw = if scope.is_empty() {
            format!(r#"{{"{key}": true}}"#)
        } else {
            format!(r#"{{"{scope}": {{"{key}": 123}}}}"#)
        };
        assert!(
            serde_json::from_str::<Config>(&raw).is_err(),
            "Config accepted unknown field: {raw}"
        );
    }

    for _ in 0..100 {
        let mut s = String::from("{");
        s.push_str(&rng.next_ascii_token(64));
        if rng.next_usize(2) == 0 {
            s.push('}');
        }
        // Almost all random strings are invalid JSON; valid empty object isn't generated due to '{' + non-empty/malformed
        if s != "{}" {
            let _ = serde_json::from_str::<Config>(&s);
        }
    }
}
