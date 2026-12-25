use std::fs;
use std::io::{Read, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, Mutex};
use std::thread;

use serde_json::{json, Value};

use divergence::judge::prompt_sha;
use divergence::judge::provider::{complete, ProviderConfig};
use divergence::layout::Layout;
use divergence::protocol;

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("rust/ must live inside repo root")
        .to_path_buf()
}

fn dv_bin() -> PathBuf {
    PathBuf::from(env!("CARGO_BIN_EXE_dv"))
}

fn copy_dir(src: &Path, dst: &Path) {
    fs::create_dir_all(dst).unwrap();
    for entry in fs::read_dir(src).unwrap().flatten() {
        let p = entry.path();
        let target = dst.join(entry.file_name());
        if p.is_dir() {
            copy_dir(&p, &target);
        } else {
            fs::copy(&p, &target).unwrap();
        }
    }
}

fn read_http_request(stream: &mut std::net::TcpStream) -> String {
    let mut buf = Vec::new();
    let mut chunk = [0u8; 4096];
    let mut header_end = None;
    let mut content_len = 0usize;
    loop {
        let n = stream.read(&mut chunk).unwrap_or(0);
        if n == 0 {
            break;
        }
        buf.extend_from_slice(&chunk[..n]);
        if header_end.is_none() {
            if let Some(pos) = buf.windows(4).position(|w| w == b"\r\n\r\n") {
                header_end = Some(pos + 4);
                let head = String::from_utf8_lossy(&buf[..pos]);
                for line in head.lines() {
                    if let Some((k, v)) = line.split_once(':') {
                        if k.eq_ignore_ascii_case("content-length") {
                            content_len = v.trim().parse().unwrap_or(0);
                        }
                    }
                }
            }
        }
        if let Some(he) = header_end {
            if buf.len() >= he + content_len {
                break;
            }
        }
    }
    String::from_utf8_lossy(&buf).to_string()
}

type MockResp = (u16, Vec<(&'static str, String)>, String);

fn spawn_mock_server(
    responses: Vec<MockResp>,
) -> (String, Arc<Mutex<Vec<String>>>, thread::JoinHandle<()>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let addr = listener.local_addr().unwrap();
    let seen = Arc::new(Mutex::new(Vec::new()));
    let seen_clone = Arc::clone(&seen);
    let handle = thread::spawn(move || {
        for (status, headers, body) in responses {
            let (mut stream, _) = listener.accept().unwrap();
            let req = read_http_request(&mut stream);
            seen_clone.lock().unwrap().push(req);
            let reason = match status {
                200 => "OK",
                302 => "Found",
                _ => "Error",
            };
            let mut resp = format!(
                "HTTP/1.1 {status} {reason}\r\nContent-Length: {}\r\nConnection: close\r\n",
                body.len()
            );
            for (k, v) in headers {
                resp.push_str(&format!("{k}: {v}\r\n"));
            }
            resp.push_str("\r\n");
            resp.push_str(&body);
            stream.write_all(resp.as_bytes()).unwrap();
            stream.flush().unwrap();
        }
    });
    (format!("http://{addr}"), seen, handle)
}

fn good_fork_json() -> String {
    json!({
        "verdict": "fork",
        "consistent": "no",
        "confidence": "high",
        "severity": "high",
        "title": "US 税率不一致",
        "fact": "三处实现税额计算",
        "impact": "subtotal=100, region=US 返回 8 vs 13",
        "divergence": "src/rules/cart.ts:6=8 / src/rules/checkout.ts:6=13",
        "diff_points": [{
            "when": "subtotal=100, region=US",
            "a": {"ref": "src/rules/cart.ts:6", "result": "8"},
            "b": {"ref": "src/rules/checkout.ts:6", "result": "13"}
        }],
        "evidence": [
            "src/rules/cart.ts:6 非 CN 地区 8%",
            "src/rules/checkout.ts:6 非 CN 地区 13%"
        ],
        "extra_reads": 0
    })
    .to_string()
}

fn openai_body(content: &str) -> String {
    json!({
        "choices": [{"message": {"content": content}}]
    })
    .to_string()
}

fn run_dv(args: &[&str]) -> (i32, String, String) {
    let out = Command::new(dv_bin()).args(args).output().unwrap();
    (
        out.status.code().unwrap_or(-1),
        String::from_utf8_lossy(&out.stdout).to_string(),
        String::from_utf8_lossy(&out.stderr).to_string(),
    )
}

#[test]
fn judge_happy_path_cache_and_dry_run() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("shop");
    copy_dir(&repo_root().join("examples/shop"), &repo);
    let repo_s = repo.to_string_lossy().to_string();
    let idx_s = repo.join("index.scip").to_string_lossy().to_string();

    let (rc, _, err) = run_dv(&["scan", "--repo", &repo_s, "--index", &idx_s]);
    assert_eq!(rc, 0, "scan stderr: {err}");

    // 1) dry-run 不写 50-judge 且不发请求
    let (rc, dry_out, err) = run_dv(&["judge", "--repo", &repo_s, "--dry-run", "--json"]);
    assert_eq!(rc, 0, "dry-run stderr: {err}");
    let dry: Value = serde_json::from_str(&dry_out).unwrap();
    assert_eq!(dry["todo"], 1);
    assert!(!Layout::new(&repo, None).judge_dir.exists());

    // 2) happy path: 落 50-judge/<key>.json 并返回退出码 1（要处理）
    let (base, seen, th) = spawn_mock_server(vec![(
        200,
        vec![("Content-Type", "application/json".into())],
        openai_body(&good_fork_json()),
    )]);
    let (rc, out, err) = run_dv(&[
        "judge",
        "--repo",
        &repo_s,
        "--endpoint",
        &base,
        "--model",
        "mock-model",
        "--json",
    ]);
    th.join().unwrap();
    assert_eq!(rc, 1, "judge stderr: {err} stdout: {out}");
    assert_eq!(seen.lock().unwrap().len(), 1);
    let summary: Value = serde_json::from_str(&out).unwrap();
    assert_eq!(summary["ok"], 1);
    assert_eq!(summary["has_action"], true);

    let layout = Layout::new(&repo, None);
    let bundles: Value =
        serde_json::from_str(&fs::read_to_string(layout.bundles_json()).unwrap()).unwrap();
    let key = bundles.as_object().unwrap().keys().next().unwrap();
    let saved: Value =
        serde_json::from_str(&fs::read_to_string(layout.verdict_path(key).unwrap()).unwrap())
            .unwrap();
    assert_eq!(saved["key"], *key);
    assert_eq!(saved["bundle_sha"], bundles[key]);
    assert_eq!(saved["prompt_sha"], prompt_sha());
    assert_eq!(saved["versions"]["judge"], protocol::spec().versions.judge);
    assert!(layout.states_json().is_file());

    // 3) 再次运行命中缓存（skipped_cached = 1，不发请求）
    let (rc, cached_out, err) = run_dv(&[
        "judge",
        "--repo",
        &repo_s,
        "--endpoint",
        &base,
        "--model",
        "mock-model",
        "--json",
    ]);
    assert_eq!(rc, 1, "cached stderr: {err}");
    let cached: Value = serde_json::from_str(&cached_out).unwrap();
    assert_eq!(cached["todo"], 0);
    assert_eq!(cached["skipped_cached"], 1);
}

#[test]
fn judge_retries_invalid_reply_and_fails_with_exit4_when_exhausted() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("shop");
    copy_dir(&repo_root().join("examples/shop"), &repo);
    let repo_s = repo.to_string_lossy().to_string();
    let idx_s = repo.join("index.scip").to_string_lossy().to_string();
    assert_eq!(run_dv(&["scan", "--repo", &repo_s, "--index", &idx_s]).0, 0);

    // 第一次返回坏 JSON，第二次返回合法结果 -> 应重试并成功
    let (base, seen, th) = spawn_mock_server(vec![
        (
            200,
            vec![("Content-Type", "application/json".into())],
            openai_body("not json at all"),
        ),
        (
            200,
            vec![("Content-Type", "application/json".into())],
            openai_body(&good_fork_json()),
        ),
    ]);
    let (rc, _, err) = run_dv(&[
        "judge",
        "--repo",
        &repo_s,
        "--endpoint",
        &base,
        "--model",
        "mock-model",
        "--retries",
        "1",
    ]);
    th.join().unwrap();
    assert_eq!(rc, 1, "retry stderr: {err}");
    let reqs = seen.lock().unwrap();
    assert_eq!(reqs.len(), 2);
    assert!(
        reqs[1].contains("上次输出不符合协议"),
        "missing retry feedback: {}",
        reqs[1]
    );

    // retries=0 且始终返回非法回复 -> 退出码 4（INV-6），且确实只打 1 次
    let (base2, seen2, th2) = spawn_mock_server(vec![(
        200,
        vec![("Content-Type", "application/json".into())],
        openai_body("{\"bad\":true}"),
    )]);
    let (rc, _, _) = run_dv(&[
        "judge",
        "--repo",
        &repo_s,
        "--endpoint",
        &base2,
        "--model",
        "mock-model",
        "--force",
        "--retries",
        "0",
    ]);
    th2.join().unwrap();
    assert_eq!(rc, 4);
    assert_eq!(seen2.lock().unwrap().len(), 1);
}

#[test]
fn provider_strips_authorization_on_cross_origin_redirect() {
    let (dest_base, dest_seen, dest_th) = spawn_mock_server(vec![(
        200,
        vec![("Content-Type", "application/json".into())],
        openai_body("ok-after-redirect"),
    )]);
    let (src_base, src_seen, src_th) = spawn_mock_server(vec![(
        302,
        vec![("Location", format!("{dest_base}/chat/completions"))],
        String::new(),
    )]);

    let cfg = ProviderConfig {
        endpoint: src_base,
        model: "m".into(),
        api_key: Some("secret-token-xyz".into()),
        timeout_sec: 10.0,
    };
    let reply = complete(&cfg, "sys", "usr").unwrap();
    src_th.join().unwrap();
    dest_th.join().unwrap();

    assert_eq!(reply, "ok-after-redirect");
    let src_req = &src_seen.lock().unwrap()[0];
    let dest_req = &dest_seen.lock().unwrap()[0];
    assert!(src_req
        .to_ascii_lowercase()
        .contains("authorization: bearer secret-token-xyz"));
    assert!(!dest_req.to_ascii_lowercase().contains("authorization:"));
    assert!(!dest_req.contains("secret-token-xyz"));
}

#[test]
fn provider_rejects_bad_timeout_and_url_and_truncates_large_error() {
    // 超大/非有限 timeout 不得 panic，必须命中校验错误
    let bad_timeout = ProviderConfig {
        endpoint: "http://127.0.0.1:9".into(),
        model: "m".into(),
        api_key: None,
        timeout_sec: 1e30,
    };
    let e_to = complete(&bad_timeout, "s", "u").unwrap_err();
    assert!(
        e_to.message.contains("timeout_sec"),
        "expected timeout_sec validation error, got: {}",
        e_to.message
    );

    // 拒绝 query / userinfo / malformed empty host
    let bad_url = ProviderConfig {
        endpoint: "https://user@example.com/v1?foo=1".into(),
        model: "m".into(),
        api_key: None,
        timeout_sec: 5.0,
    };
    let e_url = complete(&bad_url, "s", "u").unwrap_err();
    assert!(
        e_url.message.contains("query") || e_url.message.contains("userinfo"),
        "unexpected bad_url error: {}",
        e_url.message
    );
    let empty_host = ProviderConfig {
        endpoint: "http://:8080/v1".into(),
        model: "m".into(),
        api_key: None,
        timeout_sec: 5.0,
    };
    let e_host = complete(&empty_host, "s", "u").unwrap_err();
    assert!(
        e_host.message.contains("主机名非法"),
        "expected empty host rejection, got: {}",
        e_host.message
    );

    // 拒绝重定向 Location 含 userinfo 或反斜杠
    for bad_loc in [
        "http://user@127.0.0.1:1/x",
        "http://127.0.0.1\\evil.example/x",
    ] {
        let (rbase, _, rth) = spawn_mock_server(vec![(
            302,
            vec![("Location", bad_loc.into())],
            String::new(),
        )]);
        let rcfg = ProviderConfig {
            endpoint: rbase,
            model: "m".into(),
            api_key: None,
            timeout_sec: 5.0,
        };
        let rerr = complete(&rcfg, "s", "u").unwrap_err();
        rth.join().unwrap();
        assert!(
            rerr.message.contains("重定向") || rerr.message.contains("非法"),
            "bad Location {bad_loc:?} was not rejected cleanly: {}",
            rerr.message
        );
    }

    // HTTP 401 不可重试
    let (auth_base, auth_seen, auth_th) = spawn_mock_server(vec![(
        401,
        vec![("Content-Type", "application/json".into())],
        "{\"error\":\"unauthorized\"}".into(),
    )]);
    let auth_cfg = ProviderConfig {
        endpoint: auth_base,
        model: "m".into(),
        api_key: Some("bad-key".into()),
        timeout_sec: 5.0,
    };
    let auth_err = complete(&auth_cfg, "s", "u").unwrap_err();
    auth_th.join().unwrap();
    assert!(!auth_err.retryable, "401 must not be retryable");
    assert_eq!(auth_seen.lock().unwrap().len(), 1);

    // 真实读取超时：server sleep 0.8s, timeout_sec = 0.2s
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    let addr = listener.local_addr().unwrap();
    let slow_th = thread::spawn(move || {
        if let Ok((_stream, _)) = listener.accept() {
            thread::sleep(std::time::Duration::from_millis(800));
        }
    });
    let slow_cfg = ProviderConfig {
        endpoint: format!("http://{addr}/v1"),
        model: "m".into(),
        api_key: None,
        timeout_sec: 0.2,
    };
    let slow_err = complete(&slow_cfg, "s", "u").unwrap_err();
    let _ = slow_th.join();
    assert!(slow_err.retryable, "read timeout should be retryable");
    assert!(
        slow_err.message.contains("超时")
            || slow_err.message.to_ascii_lowercase().contains("timed out"),
        "unexpected timeout error: {}",
        slow_err.message
    );

    // >4KB 错误响应必须保留摘录并脱敏密钥
    let big_err = format!("gateway failed secret-key-123 {}", "x".repeat(5000));
    let (base, _seen, th) = spawn_mock_server(vec![(502, vec![], big_err)]);
    let cfg = ProviderConfig {
        endpoint: base,
        model: "m".into(),
        api_key: Some("secret-key-123".into()),
        timeout_sec: 10.0,
    };
    let err = complete(&cfg, "s", "u").unwrap_err();
    th.join().unwrap();
    assert!(err.retryable);
    assert!(err.message.contains("HTTP 502"));
    assert!(err.message.contains("gateway failed"));
    assert!(!err.message.contains("secret-key-123"));
}

#[test]
fn judge_localhost_no_key_and_retries_429() {
    let root = repo_root();
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("shop");
    copy_dir(&root.join("examples/shop"), &repo);
    let repo_s = repo.to_string_lossy().to_string();
    let scip_s = repo.join("index.scip").to_string_lossy().to_string();

    let (rc, _, err) = run_dv(&["scan", "--repo", &repo_s, "--index", &scip_s, "--quiet"]);
    assert_eq!(rc, 0, "scan failed: {err}");

    let (base, seen, th) = spawn_mock_server(vec![
        (429, vec![], "rate limited".to_string()),
        (
            200,
            vec![("Content-Type", "application/json".into())],
            openai_body(&good_fork_json()),
        ),
    ]);
    let (rc, out, err) = run_dv(&[
        "--lang",
        "en",
        "judge",
        "--repo",
        &repo_s,
        "--endpoint",
        &base,
        "--model",
        "local-model",
        "--retries",
        "1",
        "--json",
    ]);
    th.join().unwrap();
    assert_eq!(
        rc, 1,
        "expected exit 1 (actionable fork), stdout={out} stderr={err}"
    );
    let j: Value = serde_json::from_str(&out).unwrap();
    assert_eq!(j["ok"], 1);
    assert_eq!(j["failed"], 0);
    assert_eq!(j["has_action"], true);
    assert_eq!(seen.lock().unwrap().len(), 2, "expected 429 retry");
}
