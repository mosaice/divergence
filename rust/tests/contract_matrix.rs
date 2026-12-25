//! 契约矩阵与故障注入测试：钉死对外行为边界，防止回归。

use std::fs;
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::Arc;
use std::thread;

use divergence::adapters::scip_rust::discover_cargo_roots;
use divergence::algo::GroupExtra;
use divergence::i18n::Lang;
use divergence::protocol;
use divergence::render::{render_pr_md_lang, PR_AUDIT_MARKER};
use divergence::store::Fork;
use serde_json::{json, Value};

fn dv_bin() -> &'static str {
    env!("CARGO_BIN_EXE_dv")
}

fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .map_or_else(|| PathBuf::from("."), Path::to_path_buf)
}

fn run_dv(cwd: &Path, args: &[&str]) -> Output {
    let output = Command::new(dv_bin())
        .current_dir(cwd)
        .args(args)
        .env("OPENAI_API_KEY", "test-key")
        .output();
    match output {
        Ok(o) => o,
        Err(e) => panic!("failed to spawn dv {args:?}: {e}"),
    }
}

fn copy_dir_all(src: &Path, dst: &Path) {
    fs::create_dir_all(dst).unwrap_or_else(|e| panic!("mkdir {}: {e}", dst.display()));
    for entry in fs::read_dir(src).unwrap_or_else(|e| panic!("readdir {}: {e}", src.display())) {
        let entry = entry.unwrap_or_else(|e| panic!("entry: {e}"));
        let from = entry.path();
        let to = dst.join(entry.file_name());
        if from.is_dir() {
            copy_dir_all(&from, &to);
        } else {
            fs::copy(&from, &to).unwrap_or_else(|e| panic!("copy {}: {e}", from.display()));
        }
    }
}

fn has_cjk(s: &str) -> bool {
    s.chars().any(|c| ('\u{4e00}'..='\u{9fff}').contains(&c))
}

fn make_fork(key: &str, state: &str, title: &str) -> Fork {
    Fork {
        key: key.to_string(),
        cid: format!("c_{}", &key[..4]),
        layers: vec!["fieldset".to_string()],
        sources: Vec::new(),
        score: 0.9,
        size: 2,
        evidence: "tax_rate diff".to_string(),
        members: vec![
            format!("src/a_{}.py:1-10:calc", &key[..4]),
            format!("src/b_{}.py:1-10:calc", &key[..4]),
        ],
        omitted: Vec::new(),
        state: state.to_string(),
        stale: false,
        ai: if title.is_empty() {
            json!({})
        } else {
            json!({"title": title, "impact": "drift"})
        },
        human: json!({}),
        extra: GroupExtra::default(),
        baseline_status: None,
        baseline_state: None,
    }
}

fn start_mock_openai(
    verdict: &str,
    consistent: &str,
) -> (String, Arc<AtomicUsize>, Arc<AtomicBool>) {
    let listener = TcpListener::bind("127.0.0.1:0").unwrap_or_else(|e| panic!("bind: {e}"));
    listener
        .set_nonblocking(true)
        .unwrap_or_else(|e| panic!("nonblocking: {e}"));
    let addr = listener
        .local_addr()
        .unwrap_or_else(|e| panic!("local_addr: {e}"));
    let hits = Arc::new(AtomicUsize::new(0));
    let stop = Arc::new(AtomicBool::new(false));
    let hits_c = Arc::clone(&hits);
    let stop_c = Arc::clone(&stop);
    let content = json!({
        "verdict": verdict,
        "consistent": consistent,
        "severity": "high",
        "title": "Tax rule mismatch",
        "fact": "Calculates order tax from subtotal and region",
        "impact": "wrong total",
        "confidence": "high",
        "diff_points": [{
            "when": "region != CN",
            "a": {"ref": "cart_tax", "result": "0.08"},
            "b": {"ref": "checkout_tax", "result": "0.13"}
        }],
        "divergence": "When region != CN, cart applies 0.08 while checkout applies 0.13",
        "evidence": ["src/a.py: cart_tax uses 0.08", "src/b.py: checkout_tax uses 0.13"],
        "reason": "different fallback tax rate"
    })
    .to_string();

    thread::spawn(move || {
        while !stop_c.load(Ordering::Relaxed) {
            match listener.accept() {
                Ok((mut stream, _)) => {
                    let _ = stream.set_nonblocking(false);
                    let mut reader = BufReader::new(
                        stream
                            .try_clone()
                            .unwrap_or_else(|e| panic!("try_clone: {e}")),
                    );
                    let mut request_line = String::new();
                    let _ = reader.read_line(&mut request_line);
                    assert!(
                        request_line.starts_with("POST /v1/chat/completions "),
                        "unexpected request line: {request_line:?}"
                    );
                    let mut content_len = 0usize;
                    let mut saw_auth = false;
                    let mut line = String::new();
                    loop {
                        line.clear();
                        if reader.read_line(&mut line).unwrap_or(0) == 0 || line == "\r\n" {
                            break;
                        }
                        let low = line.to_ascii_lowercase();
                        if let Some(rest) = low.strip_prefix("content-length:") {
                            content_len = rest.trim().parse().unwrap_or(0);
                        }
                        if low.starts_with("authorization: bearer test-key") {
                            saw_auth = true;
                        }
                    }
                    assert!(saw_auth, "missing expected Authorization bearer header");
                    if content_len > 0 {
                        let mut body = vec![0u8; content_len];
                        let _ = reader.read_exact(&mut body);
                        let req_json: Value = serde_json::from_slice(&body)
                            .unwrap_or_else(|e| panic!("invalid request JSON: {e}"));
                        assert!(
                            req_json["model"].as_str().is_some_and(|s| !s.is_empty()),
                            "missing model in request JSON"
                        );
                        assert!(
                            req_json["messages"]
                                .as_array()
                                .is_some_and(|a| !a.is_empty()),
                            "missing messages in request JSON"
                        );
                    }
                    hits_c.fetch_add(1, Ordering::Relaxed);
                    let resp_body = json!({
                        "choices": [{"message": {"content": content}}]
                    })
                    .to_string();
                    let resp = format!(
                        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                        resp_body.len(),
                        resp_body
                    );
                    let _ = stream.write_all(resp.as_bytes());
                    let _ = stream.flush();
                }
                Err(ref e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    thread::sleep(std::time::Duration::from_millis(10));
                }
                Err(_) => break,
            }
        }
    });

    (format!("http://{addr}/v1"), hits, stop)
}

fn prepare_shop_repo(dst: &Path, with_subdir_index: bool) {
    let src = repo_root().join("examples/shop");
    copy_dir_all(&src.join("src"), &dst.join("src"));
    if with_subdir_index {
        fs::create_dir_all(dst.join("idx")).unwrap_or_else(|e| panic!("mkdir idx: {e}"));
        fs::copy(src.join("index.scip"), dst.join("idx/index.scip"))
            .unwrap_or_else(|e| panic!("copy index: {e}"));
    } else {
        fs::copy(src.join("index.scip"), dst.join("index.scip"))
            .unwrap_or_else(|e| panic!("copy index: {e}"));
    }
}

fn list_candidate_keys(repo: &Path) -> Vec<String> {
    let out = run_dv(
        repo,
        &["--lang", "en", "report", "--repo", ".", "--format", "json"],
    );
    assert_eq!(
        out.status.code(),
        Some(0),
        "report json failed: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    let val: Value =
        serde_json::from_slice(&out.stdout).unwrap_or_else(|e| panic!("json parse: {e}"));
    let forks = val["forks"]
        .as_array()
        .unwrap_or_else(|| panic!("forks missing"));
    forks
        .iter()
        .filter_map(|f| f["key"].as_str().map(str::to_string))
        .collect()
}

#[test]
fn pr_md_state_by_lang_matrix() {
    let st = &protocol::spec().statuses;
    let k_active = "1111111111111111";
    let k_muted = "2222222222222222";
    let k_other = "3333333333333333";

    for lang in [Lang::En, Lang::Zh] {
        // 1. Empty
        let empty = render_pr_md_lang(&[], lang);
        assert!(empty.contains(PR_AUDIT_MARKER));
        if !lang.is_zh() {
            assert!(!has_cjk(&empty), "CJK leaked in EN empty: {empty}");
        }

        // 2. All unjudged -> scan-only
        let all_u = render_pr_md_lang(&[make_fork(k_active, &st.unjudged, "")], lang);
        assert!(all_u.contains("REVIEW.md"), "missing REVIEW.md: {all_u}");
        assert!(all_u.contains(k_active));
        if !lang.is_zh() {
            assert!(!has_cjk(&all_u), "CJK leaked in EN scan-only: {all_u}");
        }

        // 3. Mixed unjudged + not_fork -> stays scan-only and hides muted key
        let mixed = render_pr_md_lang(
            &[
                make_fork(k_active, &st.unjudged, ""),
                make_fork(k_muted, &st.not_fork, ""),
            ],
            lang,
        );
        assert!(
            mixed.contains("REVIEW.md"),
            "partial mute broke scan-only mode: {mixed}"
        );
        assert!(mixed.contains(k_active), "active key dropped: {mixed}");
        assert!(!mixed.contains(k_muted), "muted key leaked: {mixed}");
        let expected_muted = if lang.is_zh() { "静音 1" } else { "Muted 1" };
        assert!(
            mixed.contains(expected_muted),
            "expected muted note {expected_muted:?} in output: {mixed}"
        );
        if !lang.is_zh() {
            assert!(!has_cjk(&mixed), "CJK leaked in EN mixed: {mixed}");
        }

        // 4. All not_fork -> concise all-muted message
        let all_m = render_pr_md_lang(&[make_fork(k_muted, &st.not_fork, "")], lang);
        assert!(all_m.contains(PR_AUDIT_MARKER));
        assert!(!all_m.contains(k_muted), "muted key leaked: {all_m}");
        assert!(
            !all_m.contains("REVIEW.md"),
            "unexpected REVIEW.md: {all_m}"
        );
        if !lang.is_zh() {
            assert!(!has_cjk(&all_m), "CJK leaked in EN all-muted: {all_m}");
        }

        // 5. Judged action + not_fork -> hides muted key
        let judged = render_pr_md_lang(
            &[
                make_fork(k_active, &st.action, "Tax mismatch"),
                make_fork(k_muted, &st.not_fork, "Noise"),
            ],
            lang,
        );
        assert!(judged.contains(k_active));
        assert!(
            !judged.contains(k_muted),
            "muted key leaked in judged: {judged}"
        );
        if !lang.is_zh() {
            assert!(!has_cjk(&judged), "CJK leaked in EN judged: {judged}");
        }

        // 6. Human consistent + unjudged -> judged mode
        let cons = render_pr_md_lang(
            &[
                make_fork(k_other, &st.consistent, ""),
                make_fork(k_active, &st.unjudged, ""),
            ],
            lang,
        );
        assert!(!cons.contains("REVIEW.md"), "expected judged mode: {cons}");
        if !lang.is_zh() {
            assert!(!has_cjk(&cons), "CJK leaked in EN consistent: {cons}");
        }
    }
}

fn prepare_tiny_repo(dst: &Path) {
    let src = repo_root().join("fixtures/tiny");
    copy_dir_all(&src.join("src"), &dst.join("src"));
    fs::copy(src.join("index.scip"), dst.join("index.scip"))
        .unwrap_or_else(|e| panic!("copy index: {e}"));
}

fn run_judge_only(repo: &Path, key: &str, endpoint: &str) -> Output {
    run_dv(
        repo,
        &[
            "--lang",
            "en",
            "judge",
            "--repo",
            ".",
            "--only",
            key,
            "--endpoint",
            endpoint,
            "--model",
            "mock-model",
        ],
    )
}

#[test]
fn judge_cache_scope_case_insensitive_and_human_skip() {
    let tmp = tempfile::tempdir().unwrap_or_else(|e| panic!("tempdir: {e}"));
    let repo = tmp.path();
    prepare_tiny_repo(repo);

    let scan = run_dv(
        repo,
        &[
            "--lang",
            "en",
            "scan",
            "--repo",
            ".",
            "--index",
            "index.scip",
        ],
    );
    assert_eq!(scan.status.code(), Some(0));
    let keys = list_candidate_keys(repo);
    assert!(!keys.is_empty(), "expected >=1 key, got {keys:?}");
    let k1 = keys[0].clone();
    let k1_upper = k1.to_ascii_uppercase();

    let (endpoint, hits, stop) = start_mock_openai("fork", "no");

    // Cold run with uppercase hex key -> exits 1 (action), 1 HTTP request
    let j1 = run_judge_only(repo, &k1_upper, &endpoint);
    assert_eq!(
        j1.status.code(),
        Some(1),
        "{}",
        String::from_utf8_lossy(&j1.stderr)
    );
    assert_eq!(hits.load(Ordering::Relaxed), 1);

    // Cached re-run with same --only -> 0 new HTTP requests, STILL exits 1!
    let j2 = run_judge_only(repo, &k1_upper, &endpoint);
    assert_eq!(j2.status.code(), Some(1), "cached action lost exit code 1");
    assert_eq!(hits.load(Ordering::Relaxed), 1, "expected cached skip");

    // Human-resolved fork verdict MUST be skipped by judge (0 new HTTP requests)
    let v_fork = run_dv(
        repo,
        &[
            "--lang",
            "en",
            "verdict",
            "--repo",
            ".",
            &k1,
            "--verdict",
            "fork",
            "--consistent",
            "yes",
            "--note",
            "ok",
        ],
    );
    assert_eq!(v_fork.status.code(), Some(0));
    assert_eq!(
        run_judge_only(repo, &k1_upper, &endpoint).status.code(),
        Some(0)
    );
    assert_eq!(
        hits.load(Ordering::Relaxed),
        1,
        "human-resolved fork was re-judged"
    );

    // Also verify unrelated human verdict is skipped with 0 HTTP requests
    let v_unrel = run_dv(
        repo,
        &[
            "--lang",
            "en",
            "verdict",
            "--repo",
            ".",
            &k1,
            "--verdict",
            "unrelated",
            "--note",
            "noise",
        ],
    );
    assert_eq!(v_unrel.status.code(), Some(0));
    assert_eq!(
        run_judge_only(repo, &k1_upper, &endpoint).status.code(),
        Some(0)
    );
    assert_eq!(
        hits.load(Ordering::Relaxed),
        1,
        "human unrelated was re-judged"
    );

    stop.store(true, Ordering::Relaxed);
}

#[test]
fn cross_cwd_repo_isolation_with_relative_paths() {
    let repo_tmp = tempfile::tempdir().unwrap_or_else(|e| panic!("tempdir: {e}"));
    let other_tmp = tempfile::tempdir().unwrap_or_else(|e| panic!("tempdir: {e}"));
    let repo = repo_tmp.path();
    let other = other_tmp.path();
    let repo_str = repo.to_string_lossy().to_string();

    prepare_shop_repo(repo, true);
    fs::write(
        repo.join("divergence.json"),
        json!({
            "adapter": { "path": "idx/index.scip" },
            "ledger": { "feedback_path": ".dv-fb.jsonl" }
        })
        .to_string(),
    )
    .unwrap_or_else(|e| panic!("write cfg: {e}"));

    let doc = run_dv(
        other,
        &["--lang", "en", "doctor", "--repo", &repo_str, "--json"],
    );
    assert_eq!(
        doc.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&doc.stderr)
    );

    let scan = run_dv(other, &["--lang", "en", "scan", "--repo", &repo_str]);
    assert_eq!(
        scan.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&scan.stderr)
    );

    let rep = run_dv(
        other,
        &[
            "--lang", "en", "report", "--repo", &repo_str, "--format", "json",
        ],
    );
    assert_eq!(
        rep.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&rep.stderr)
    );
    let val: Value = serde_json::from_slice(&rep.stdout).unwrap_or_else(|e| panic!("json: {e}"));
    let key = val["forks"][0]["key"]
        .as_str()
        .unwrap_or_else(|| panic!("missing key"));

    let ver = run_dv(
        other,
        &[
            "--lang",
            "en",
            "verdict",
            "--repo",
            &repo_str,
            key,
            "--verdict",
            "unrelated",
            "--note",
            "cross cwd",
        ],
    );
    assert_eq!(
        ver.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&ver.stderr)
    );
    assert!(
        repo.join(".dv-fb.jsonl").is_file(),
        "feedback not written inside --repo"
    );
    assert!(
        !other.join(".dv-fb.jsonl").exists(),
        "feedback leaked into CWD"
    );
}

fn assert_corrupt_feedback_safe(repo: &Path, key: &str) {
    let fb_path = repo.join(".divergence/work/50-judge/feedback.jsonl");
    let states_path = repo.join(".divergence/work/50-judge/states.json");
    if let Some(parent) = fb_path.parent() {
        fs::create_dir_all(parent).unwrap_or_else(|e| panic!("mkdir judge dir: {e}"));
    }
    let bad_fb = b"<<<<<<< HEAD\nbroken\n=======\n>>>>>>> main\n";
    fs::write(&fb_path, bad_fb).unwrap_or_else(|e| panic!("write bad fb: {e}"));
    let states_before = fs::read(&states_path).ok();

    assert_eq!(
        run_dv(repo, &["--lang", "en", "report", "--repo", "."])
            .status
            .code(),
        Some(2),
        "report swallowed corrupt feedback.jsonl"
    );
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "verdict",
                "--repo",
                ".",
                key,
                "--verdict",
                "unrelated",
                "--note",
                "x"
            ],
        )
        .status
        .code(),
        Some(2),
        "verdict swallowed corrupt feedback.jsonl"
    );
    assert_eq!(fs::read(&fb_path).unwrap_or_default(), bad_fb);
    assert_eq!(fs::read(&states_path).ok(), states_before);
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "judge",
                "--repo",
                ".",
                "--dry-run",
                "--endpoint",
                "http://127.0.0.1:1/v1",
                "--model",
                "m"
            ],
        )
        .status
        .code(),
        Some(2),
        "judge swallowed corrupt feedback.jsonl"
    );
    fs::remove_file(&fb_path).unwrap_or_else(|e| panic!("rm fb: {e}"));
}

#[test]
fn fault_injection_corrupt_inputs_and_flags() {
    let tmp = tempfile::tempdir().unwrap_or_else(|e| panic!("tempdir: {e}"));
    let repo = tmp.path();
    prepare_shop_repo(repo, false);

    // 1. Empty layers: [] must fail exit 2
    let empty_cfg = repo.join("empty-layers.json");
    fs::write(&empty_cfg, r#"{"layers": []}"#).unwrap_or_else(|e| panic!("write: {e}"));
    let r_empty = run_dv(
        repo,
        &[
            "--lang",
            "en",
            "scan",
            "--repo",
            ".",
            "--index",
            "index.scip",
            "--config",
            "empty-layers.json",
        ],
    );
    assert_eq!(r_empty.status.code(), Some(2), "empty layers should exit 2");

    // Baseline valid scan
    let scan = run_dv(
        repo,
        &[
            "--lang",
            "en",
            "scan",
            "--repo",
            ".",
            "--index",
            "index.scip",
        ],
    );
    assert_eq!(scan.status.code(), Some(0));
    let keys = list_candidate_keys(repo);
    let key = &keys[0];

    // 2. --snapshot + --work mutually exclusive -> exit 2
    let r_mut = run_dv(
        repo,
        &[
            "--lang",
            "en",
            "report",
            "--repo",
            ".",
            "--snapshot",
            "s1",
            "--work",
        ],
    );
    assert_eq!(
        r_mut.status.code(),
        Some(2),
        "--snapshot + --work should exit 2"
    );

    // 3. Corrupt feedback.jsonl (git conflict marker) -> exit 2 without mutating files
    assert_corrupt_feedback_safe(repo, key);

    // 4. Corrupt bundles.json -> report & verdict exit 2 without appending feedback
    let fb_path = repo.join(".divergence/work/50-judge/feedback.jsonl");
    let bpath = repo.join(".divergence/work/40-bundles/bundles.json");
    fs::write(&bpath, b"{broken").unwrap_or_else(|e| panic!("write bad bundles: {e}"));
    assert_eq!(
        run_dv(repo, &["--lang", "en", "report", "--repo", "."])
            .status
            .code(),
        Some(2)
    );
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "verdict",
                "--repo",
                ".",
                key,
                "--verdict",
                "unrelated",
                "--note",
                "x"
            ],
        )
        .status
        .code(),
        Some(2)
    );
    assert!(
        !fb_path.exists(),
        "verdict appended feedback before catching corrupt bundles.json"
    );
}

#[test]
fn cargo_root_discovery_workspace_vs_standalone() {
    let ws_tmp = tempfile::tempdir().unwrap_or_else(|e| panic!("tempdir: {e}"));
    let non_ws = ws_tmp.path().join("non_ws");
    fs::create_dir_all(non_ws.join("src")).unwrap_or_else(|e| panic!("mkdir: {e}"));
    fs::create_dir_all(non_ws.join("tools/src")).unwrap_or_else(|e| panic!("mkdir: {e}"));
    fs::write(
        non_ws.join("Cargo.toml"),
        "[package]\nname = \"root\"\nversion = \"0.1.0\"\n",
    )
    .unwrap_or_else(|e| panic!("write: {e}"));
    fs::write(non_ws.join("src/lib.rs"), "pub fn a() {}\n")
        .unwrap_or_else(|e| panic!("write: {e}"));
    fs::write(
        non_ws.join("tools/Cargo.toml"),
        "[package]\nname = \"tools\"\nversion = \"0.1.0\"\n",
    )
    .unwrap_or_else(|e| panic!("write: {e}"));
    fs::write(non_ws.join("tools/src/lib.rs"), "pub fn b() {}\n")
        .unwrap_or_else(|e| panic!("write: {e}"));
    let kept = vec!["src/lib.rs".to_string(), "tools/src/lib.rs".to_string()];
    let roots = discover_cargo_roots(&non_ws, &kept);
    assert_eq!(
        roots.len(),
        2,
        "expected root + nested tools crate, got {roots:?}"
    );

    // Workspace root returns ONLY [root]
    let real_ws = ws_tmp.path().join("real_ws");
    fs::create_dir_all(real_ws.join("tools/src")).unwrap_or_else(|e| panic!("mkdir: {e}"));
    fs::write(
        real_ws.join("Cargo.toml"),
        "[workspace]\nmembers = [\"tools\"]\n",
    )
    .unwrap_or_else(|e| panic!("write: {e}"));
    fs::write(
        real_ws.join("tools/Cargo.toml"),
        "[package]\nname = \"tools\"\nversion = \"0.1.0\"\n",
    )
    .unwrap_or_else(|e| panic!("write: {e}"));
    fs::write(real_ws.join("tools/src/lib.rs"), "pub fn b() {}\n")
        .unwrap_or_else(|e| panic!("write: {e}"));
    let ws_roots = discover_cargo_roots(&real_ws, &["tools/src/lib.rs".to_string()]);
    assert_eq!(
        ws_roots.len(),
        1,
        "expected single workspace root, got {ws_roots:?}"
    );
}

fn init_git_repo(repo: &Path) {
    for args in [
        &["init", "-b", "main"][..],
        &["config", "user.email", "t@example.com"],
        &["config", "user.name", "Tester"],
        &["add", "."],
        &["commit", "-m", "init"],
    ] {
        let st = Command::new("git")
            .current_dir(repo)
            .args(args)
            .status()
            .unwrap_or_else(|e| panic!("git {args:?}: {e}"));
        assert!(st.success(), "git {args:?} failed");
    }
}

#[test]
fn locale_safe_git_and_snapshot_meta_guards() {
    let tmp = tempfile::tempdir().unwrap_or_else(|e| panic!("tempdir: {e}"));
    let repo = tmp.path();
    prepare_shop_repo(repo, false);

    // 1. Non-git scan + snapshot under non-English locale must still report actionable message
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "scan",
                "--repo",
                ".",
                "--index",
                "index.scip"
            ]
        )
        .status
        .code(),
        Some(0)
    );
    let out_loc = Command::new(dv_bin())
        .current_dir(repo)
        .args(["--lang", "en", "snapshot", "--repo", "."])
        .env("LC_ALL", "zh_CN.UTF-8")
        .env("LANG", "zh_CN.UTF-8")
        .output()
        .unwrap_or_else(|e| panic!("spawn dv: {e}"));
    assert_eq!(out_loc.status.code(), Some(2));
    let stderr = String::from_utf8_lossy(&out_loc.stderr).to_ascii_lowercase();
    assert!(
        stderr.contains("not a git repository"),
        "locale broke non-git detection: {stderr}"
    );

    // 2. Scan and test corrupt work/meta.json in report
    init_git_repo(repo);
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "scan",
                "--repo",
                ".",
                "--index",
                "index.scip"
            ]
        )
        .status
        .code(),
        Some(0)
    );
    let meta_path = repo.join(".divergence/work/meta.json");
    let meta_backup = fs::read_to_string(&meta_path).unwrap_or_default();
    fs::write(&meta_path, b"{broken").unwrap_or_else(|e| panic!("write: {e}"));
    assert_eq!(
        run_dv(repo, &["--lang", "en", "report", "--repo", "."])
            .status
            .code(),
        Some(2),
        "report swallowed corrupt work/meta.json"
    );

    // 3. Empty scanned commit must be rejected by snapshot without --force (INV-4)
    let mut meta_val: Value =
        serde_json::from_str(&meta_backup).unwrap_or_else(|e| panic!("meta json: {e}"));
    meta_val["commit"] = json!("");
    fs::write(&meta_path, meta_val.to_string()).unwrap_or_else(|e| panic!("write: {e}"));
    assert_eq!(
        run_dv(repo, &["--lang", "en", "snapshot", "--repo", "."])
            .status
            .code(),
        Some(2),
        "snapshot bypassed HEAD check on empty scanned commit"
    );
    assert_eq!(
        run_dv(
            repo,
            &["--lang", "en", "snapshot", "--repo", ".", "--force"]
        )
        .status
        .code(),
        Some(0),
        "snapshot --force should succeed"
    );

    assert_snapshot_rollback_on_corrupt_index(repo);
}

fn assert_snapshot_rollback_on_corrupt_index(repo: &Path) {
    // 4. Corrupt index.json must fail snapshot AND roll back newly created snapshot files
    let idx_path = repo.join(".divergence").join("index.json");
    let snaps_dir = repo.join(".divergence").join("snapshots");
    let before_entries: std::collections::BTreeSet<_> = fs::read_dir(&snaps_dir)
        .unwrap_or_else(|e| panic!("read_dir: {e}"))
        .filter_map(Result::ok)
        .map(|e| e.file_name())
        .collect();
    let idx_backup = fs::read_to_string(&idx_path).unwrap_or_else(|e| panic!("read index: {e}"));
    // Move to a fresh commit so the snapshot directory doesn't exist yet
    fs::write(repo.join("README.md"), "bump\n").unwrap_or_else(|e| panic!("write: {e}"));
    assert!(Command::new("git")
        .args(["add", "README.md"])
        .current_dir(repo)
        .status()
        .is_ok_and(|s| s.success()));
    assert!(Command::new("git")
        .args(["commit", "-m", "bump"])
        .current_dir(repo)
        .status()
        .is_ok_and(|s| s.success()));
    fs::write(&idx_path, "{not-json").unwrap_or_else(|e| panic!("corrupt index: {e}"));
    assert_eq!(
        run_dv(
            repo,
            &["--lang", "en", "snapshot", "--repo", ".", "--force"]
        )
        .status
        .code(),
        Some(2),
        "snapshot should fail on corrupt index.json"
    );
    for entry in fs::read_dir(&snaps_dir)
        .unwrap_or_else(|e| panic!("read_dir: {e}"))
        .filter_map(Result::ok)
    {
        if !before_entries.contains(&entry.file_name()) {
            assert!(
                !entry.path().join("meta.json").exists()
                    && !entry.path().join("forks.json.gz").exists(),
                "rollback left new snapshot files behind in {}",
                entry.path().display()
            );
        }
    }
    fs::write(&idx_path, idx_backup).unwrap_or_else(|e| panic!("restore index: {e}"));
}

#[test]
fn doctor_exit_codes_and_settings_validation_parity() {
    let tmp = tempfile::tempdir().unwrap_or_else(|e| panic!("tempdir: {e}"));
    let repo = tmp.path();

    // Missing repo directory -> exit 2 (usage), NOT 3 (missing tool)
    let missing_dir = repo.join("does-not-exist");
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "doctor",
                "--repo",
                &missing_dir.to_string_lossy()
            ]
        )
        .status
        .code(),
        Some(2),
        "doctor missing repo dir should exit 2"
    );

    // Invalid config -> exit 2 (usage), NOT 3 (missing tool)
    let bad_cfg = repo.join("empty-layers.json");
    fs::write(&bad_cfg, r#"{"layers": []}"#).unwrap_or_else(|e| panic!("write: {e}"));
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "doctor",
                "--repo",
                ".",
                "--config",
                "empty-layers.json"
            ]
        )
        .status
        .code(),
        Some(2),
        "doctor invalid config should exit 2"
    );

    // Settings parity checks
    for (fname, content, label) in [
        (
            "bad-timeout.json",
            r#"{"judge": {"timeout_sec": 5000}}"#,
            "timeout_sec > MAX_TIMEOUT_SEC",
        ),
        (
            "bad-maxdf.json",
            r#"{"layers": [{"name": "fieldset", "params": {"max_df": 1.5}}]}"#,
            "max_df > 1.0",
        ),
        (
            "dup-layers.json",
            r#"{"layers": [{"name": "samename"}, {"name": "samename"}]}"#,
            "duplicate layers",
        ),
    ] {
        fs::write(repo.join(fname), content).unwrap_or_else(|e| panic!("write: {e}"));
        assert_eq!(
            run_dv(
                repo,
                &["--lang", "en", "config", "show", "--repo", ".", "--config", fname]
            )
            .status
            .code(),
            Some(2),
            "config show failed to reject {label}"
        );
    }

    // Duplicate --layers override must also be rejected
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "scan",
                "--repo",
                ".",
                "--layers",
                "samename,samename",
            ]
        )
        .status
        .code(),
        Some(2),
        "scan failed to reject duplicate --layers override"
    );
}

#[test]
fn eval_corrupt_labels_and_diff_incompatible_cli() {
    let tmp = tempfile::tempdir().unwrap_or_else(|e| panic!("tempdir: {e}"));
    let repo = tmp.path();
    prepare_shop_repo(repo, false);
    init_git_repo(repo);
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "scan",
                "--repo",
                ".",
                "--index",
                "index.scip"
            ]
        )
        .status
        .code(),
        Some(0)
    );
    let s1 = run_dv(repo, &["--lang", "en", "snapshot", "--repo", ".", "--json"]);
    assert_eq!(s1.status.code(), Some(0));
    let snap_a: Value = serde_json::from_slice(&s1.stdout).unwrap_or_else(|e| panic!("json: {e}"));
    let name_a = snap_a["name"].as_str().unwrap_or_default().to_string();

    // Corrupt labels.jsonl -> eval exits 2
    let bad_labels = repo.join("bad-labels.jsonl");
    fs::write(&bad_labels, b"<<<<<<< HEAD\n").unwrap_or_else(|e| panic!("write: {e}"));
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "eval",
                "--repo",
                ".",
                "--snapshot",
                &name_a,
                "--labels",
                "bad-labels.jsonl"
            ]
        )
        .status
        .code(),
        Some(2),
        "eval should exit 2 on corrupt labels"
    );

    // Second snapshot with tampered impl_sha -> diff CLI reports comparable=false
    fs::write(repo.join("README.md"), "bump\n").unwrap_or_else(|e| panic!("write: {e}"));
    for args in [&["add", "README.md"][..], &["commit", "-m", "second"]] {
        assert!(Command::new("git")
            .current_dir(repo)
            .args(args)
            .status()
            .unwrap_or_else(|e| panic!("git: {e}"))
            .success());
    }
    assert_eq!(
        run_dv(
            repo,
            &[
                "--lang",
                "en",
                "scan",
                "--repo",
                ".",
                "--index",
                "index.scip"
            ]
        )
        .status
        .code(),
        Some(0)
    );
    let s2 = run_dv(repo, &["--lang", "en", "snapshot", "--repo", ".", "--json"]);
    assert_eq!(s2.status.code(), Some(0));
    let snap_b: Value = serde_json::from_slice(&s2.stdout).unwrap_or_else(|e| panic!("json: {e}"));
    let name_b = snap_b["name"].as_str().unwrap_or_default().to_string();

    let mb_path = repo.join(format!(".divergence/snapshots/{name_b}/meta.json"));
    let mut mb: Value = serde_json::from_str(&fs::read_to_string(&mb_path).unwrap_or_default())
        .unwrap_or_else(|e| panic!("meta: {e}"));
    mb["algorithms"]["layers"][0]["impl_sha"] = json!("deadbeef");
    fs::write(&mb_path, mb.to_string()).unwrap_or_else(|e| panic!("write: {e}"));

    let diff_out = run_dv(
        repo,
        &[
            "--lang", "en", "diff", &name_a, &name_b, "--repo", ".", "--format", "json",
        ],
    );
    let dj: Value =
        serde_json::from_slice(&diff_out.stdout).unwrap_or_else(|e| panic!("diff json: {e}"));
    assert_eq!(
        dj["comparable"],
        json!(false),
        "expected incompatible diff: {dj}"
    );
    assert!(
        dj["reasons"].as_array().is_some_and(|a| !a.is_empty()),
        "expected non-empty reasons: {dj}"
    );
}
