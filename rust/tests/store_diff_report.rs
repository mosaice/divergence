use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::{json, Value};

use divergence::algo::GroupExtra;
use divergence::diff::{
    annotate_baseline, comparability, diff_forks, filter_by_changes, has_action,
    parse_unified_diff, DEFAULT_MATCH_OVERLAP_MIN,
};
use divergence::judge;
use divergence::layout::Layout;
use divergence::render;
use divergence::store::{self, Fork};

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

fn init_git_repo(dir: &Path) {
    for args in [
        vec!["init", "-b", "main"],
        vec!["config", "user.email", "test@example.com"],
        vec!["config", "user.name", "Test"],
        vec!["add", "."],
        vec!["commit", "-m", "initial"],
    ] {
        let st = Command::new("git")
            .arg("-C")
            .arg(dir)
            .args(&args)
            .status()
            .unwrap();
        assert!(st.success(), "git {args:?} failed");
    }
}

fn run_dv(args: &[&str]) -> (i32, String, String) {
    let out = Command::new(dv_bin()).args(args).output().unwrap();
    let code = out.status.code().unwrap_or(-1);
    (
        code,
        String::from_utf8_lossy(&out.stdout).to_string(),
        String::from_utf8_lossy(&out.stderr).to_string(),
    )
}

#[test]
fn judge_validate_and_state_of_enforce_invariants() {
    let members = vec![
        "src/rules/cart.ts:3-7:cartTax".to_string(),
        "src/rules/checkout.ts:3-7:checkoutTax".to_string(),
    ];
    let good = json!({
        "verdict": "fork",
        "consistent": "no",
        "confidence": "high",
        "severity": "high",
        "title": "美国税率不一致",
        "fact": "两处计算税率",
        "impact": "结账金额错误",
        "divergence": "subtotal=100 时 src/rules/cart.ts:6=8 / src/rules/checkout.ts:6=13",
        "diff_points": [{
            "when": "subtotal=100, region=US",
            "a": {"ref": "src/rules/cart.ts:6", "result": "8"},
            "b": {"ref": "src/rules/checkout.ts:6", "result": "13"}
        }],
        "evidence": ["src/rules/cart.ts:6 8%", "src/rules/checkout.ts:6 13%"],
        "extra_reads": 0
    });
    assert!(judge::validate(&good, &members, 15).is_ok());

    // 越界行号与 extra_reads != 0 必须被拒绝
    let mut bad = good.clone();
    bad["extra_reads"] = json!(1);
    bad["evidence"] = json!(["src/rules/cart.ts:99 out", "src/rules/checkout.ts:6 ok"]);
    let errs = judge::validate(&bad, &members, 15).unwrap_err();
    assert!(errs.iter().any(|e| e.contains("extra_reads")));
    assert!(errs.iter().any(|e| e.contains("不在材料包范围内")));

    // INV-1：人工一旦给了 verdict，一致性只听人的（不回退到 AI consistent=no）
    let human_fork_only = json!({"verdict": "fork"});
    assert_eq!(
        judge::state_of(Some(&good), Some(&human_fork_only)),
        "待复核"
    );
    let human_unrelated = json!({"verdict": "unrelated"});
    assert_eq!(
        judge::state_of(Some(&good), Some(&human_unrelated)),
        "非分叉"
    );
    assert_eq!(judge::state_of(Some(&good), None), "要处理");
}

#[test]
fn end_to_end_scan_verdict_snapshot_diff_and_report() {
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("shop");
    copy_dir(&repo_root().join("examples/shop"), &repo);
    init_git_repo(&repo);
    let repo_s = repo.to_string_lossy().to_string();
    let idx_s = repo.join("index.scip").to_string_lossy().to_string();

    // 1) scan 生成 work/meta.json + 20-layers diagnostics + candidates + bundles
    let (rc, out, err) = run_dv(&["scan", "--repo", &repo_s, "--index", &idx_s, "--json"]);
    assert_eq!(rc, 0, "stderr: {err}");
    let scan_summary: Value = serde_json::from_str(&out).unwrap();
    assert_eq!(scan_summary["candidates"], 1);
    let layout = Layout::new(&repo, None);
    assert!(layout.work_meta().is_file());
    assert!(layout
        .layers_dir
        .join("fieldset@8/diagnostics.json")
        .is_file());
    assert!(layout
        .layers_dir
        .join("merge-overlap@8/diagnostics.json")
        .is_file());
    let wmeta = store::read_work_meta(&layout).unwrap();
    assert_eq!(wmeta["fingerprint"].as_str().unwrap_or("").len(), 12);
    assert!(!wmeta["commit"].as_str().unwrap_or("").is_empty());

    // 2) 未判断时裸 dv report 读取 work（返回 0）并在 text/md 末尾附 2 行路标，json/pr-md 不附
    assert_bare_report_signpost(&repo_s);

    // 3) 写入人工结论 fork/no -> report --work 返回 1 且显示 要处理
    let cands = store::read_candidates(&layout).unwrap();
    let key = cands[0].key.clone();
    let (rc, _out, err) = run_dv(&[
        "verdict",
        &key,
        "--repo",
        &repo_s,
        "--verdict",
        "fork",
        "--consistent",
        "no",
        "--severity",
        "high",
        "--note",
        "US tax rate differs",
    ]);
    assert_eq!(rc, 0, "stderr: {err}");
    let (rc, rep_json, err) = run_dv(&["report", "--repo", &repo_s, "--work", "--format", "json"]);
    assert_eq!(rc, 1, "stderr: {err}");
    let parsed_rep: Value = serde_json::from_str(&rep_json).unwrap();
    assert_eq!(parsed_rep["forks"][0]["state"], "要处理");

    // 4) snapshot 存档绑定 HEAD
    let (rc, snap_out, err) = run_dv(&["snapshot", "--repo", &repo_s, "--json"]);
    assert_eq!(rc, 0, "stderr: {err}");
    let snap_meta: Value = serde_json::from_str(&snap_out).unwrap();
    let snap_a = snap_meta["name"].as_str().unwrap().to_string();
    assert_eq!(snap_meta["forced"], false);

    // 5) 新提交后不带 --force 必须拒绝存档（INV-4）
    fs::write(repo.join("README.txt"), "new commit\n").unwrap();
    for args in [vec!["add", "README.txt"], vec!["commit", "-m", "second"]] {
        assert!(Command::new("git")
            .arg("-C")
            .arg(&repo)
            .args(&args)
            .status()
            .unwrap()
            .success());
    }
    let (rc, _out, _err) = run_dv(&["snapshot", "--repo", &repo_s]);
    assert_eq!(rc, 2);

    // 6) --clear 后 --force 存档，并对比两期快照
    let (rc, _out, err) = run_dv(&["verdict", &key, "--repo", &repo_s, "--clear"]);
    assert_eq!(rc, 0, "stderr: {err}");
    let (rc, snap_b_out, err) = run_dv(&["snapshot", "--repo", &repo_s, "--force", "--json"]);
    assert_eq!(rc, 0, "stderr: {err}");
    let snap_b_meta: Value = serde_json::from_str(&snap_b_out).unwrap();
    let snap_b = snap_b_meta["name"].as_str().unwrap().to_string();
    assert_eq!(snap_b_meta["forced"], true);

    let (rc, diff_out, err) = run_dv(&[
        "diff", &snap_a, &snap_b, "--repo", &repo_s, "--format", "json",
    ]);
    assert_eq!(rc, 0, "stderr: {err}");
    let diff_val: Value = serde_json::from_str(&diff_out).unwrap();
    assert_eq!(diff_val["comparable"], true);
    assert_eq!(
        diff_val["diff"]["transitioned"].as_array().unwrap().len(),
        1
    );

    // 7) 即使存在旧快照 snap_a（action=1），裸 dv report 仍优先读最新 work（unjudged=1, exit 0）
    assert_bare_report_prefers_work(&repo_s, &snap_a);
}

fn assert_bare_report_signpost(repo_s: &str) {
    let (rc, rep_txt, err) = run_dv(&["report", "--repo", repo_s, "--lang", "zh"]);
    assert_eq!(rc, 0, "stderr: {err}");
    assert!(rep_txt.contains("未判断"));
    assert!(rep_txt.contains("REVIEW.md"), "rep_txt: {rep_txt}");
    let (rc, rep_pr, err) = run_dv(&["report", "--repo", repo_s, "--format", "pr-md"]);
    assert_eq!(rc, 0, "stderr: {err}");
    assert!(
        rep_pr.contains("REVIEW.md"),
        "pr-md should include artifact review handoff: {rep_pr}"
    );
    assert!(
        !rep_pr.contains(repo_s),
        "pr-md must not leak local absolute host path: {rep_pr}"
    );
    let (rc, rep_raw_json, err) = run_dv(&["report", "--repo", repo_s, "--format", "json"]);
    assert_eq!(rc, 0, "stderr: {err}");
    let _: Value = serde_json::from_str(&rep_raw_json).unwrap();
    assert!(
        !rep_raw_json.contains("REVIEW.md"),
        "json must not include signpost"
    );
}

fn assert_bare_report_prefers_work(repo_s: &str, snap_a: &str) {
    let (rc, latest_rep, err) = run_dv(&["report", "--repo", repo_s, "--lang", "en"]);
    assert_eq!(rc, 0, "stderr: {err}\nstdout: {latest_rep}");
    assert!(latest_rep.contains("unjudged"), "latest_rep: {latest_rep}");
    assert!(latest_rep.contains("REVIEW.md"), "latest_rep: {latest_rep}");
    let (rc, old_snap_rep, err) = run_dv(&[
        "report",
        "--repo",
        repo_s,
        "--snapshot",
        snap_a,
        "--lang",
        "en",
    ]);
    assert_eq!(rc, 1, "stderr: {err}\nstdout: {old_snap_rep}");
    assert!(
        old_snap_rep.contains("action"),
        "old_snap_rep: {old_snap_rep}"
    );
}

#[test]
fn stale_ai_and_diff_comparability_checks() {
    let tmp = tempfile::tempdir().unwrap();
    let layout = Layout::new(tmp.path(), None);
    let cand_key = "0123456789abcdef".to_string();
    fs::create_dir_all(&layout.judge_dir).unwrap();
    // 写入 bundle_sha 不符的旧 AI 判断 -> INV-3 必须判 stale 且 ai 记空
    fs::write(
        layout.verdict_path(&cand_key).unwrap(),
        serde_json::to_string(&json!({
            "key": cand_key,
            "bundle_sha": "old-sha",
            "prompt_sha": judge::prompt_sha(),
            "verdict": "fork",
            "consistent": "no"
        }))
        .unwrap(),
    )
    .unwrap();
    let cands = vec![divergence::algo::Candidate {
        cid: "c001".into(),
        key: cand_key.clone(),
        layers: vec!["fieldset".into()],
        sources: Vec::new(),
        score: 0.9,
        size: 2,
        evidence: "fields:a,b".into(),
        members: vec!["src/a.ts:1-5:f".into(), "src/b.ts:1-5:g".into()],
        omitted: Vec::new(),
        extra: GroupExtra::default(),
    }];
    let mut bundles = std::collections::BTreeMap::new();
    bundles.insert(cand_key, "new-sha".to_string());
    let (forks, stale) = store::build_forks(
        &layout,
        &cands,
        &bundles,
        &std::collections::BTreeMap::new(),
    );
    assert_eq!(stale, 1);
    assert!(forks[0].stale);
    assert_eq!(forks[0].state, "未判断");
    assert_eq!(forks[0].ai, json!({}));

    // 写入 bundle_sha / prompt_sha 相同但 versions.judge 不符的旧判决 -> 同样必须判 stale
    let vkey = cands[0].key.clone();
    fs::write(
        layout.verdict_path(&vkey).unwrap(),
        serde_json::to_string(&json!({
            "key": vkey,
            "bundle_sha": "new-sha",
            "prompt_sha": judge::prompt_sha(),
            "versions": {"judge": 0},
            "verdict": "fork",
            "consistent": "no"
        }))
        .unwrap(),
    )
    .unwrap();
    let (forks2, stale2) = store::build_forks(
        &layout,
        &cands,
        &bundles,
        &std::collections::BTreeMap::new(),
    );
    assert_eq!(stale2, 1);
    assert!(forks2[0].stale);
    assert_eq!(forks2[0].ai, json!({}));

    // 同版本但 impl_sha 不同必须判不可比
    let ma = json!({
        "versions": {"candidates": 2, "snapshot": 3},
        "adapter": "prebuilt",
        "fingerprint": "aaa",
        "algorithms": {"layers": [{"name": "fieldset", "version": 7, "impl_sha": "111", "params": {}}], "merge": {"name": "overlap", "version": 7, "impl_sha": "mmm", "params": {}}}
    });
    let mut mb = ma.clone();
    mb["algorithms"]["layers"][0]["impl_sha"] = json!("222");
    let cmp = comparability(&ma, &mb);
    assert!(!cmp.comparable);
    assert!(cmp.reasons.iter().any(|r| r.contains("同版本实现已变")));
}

#[test]
fn pr_diff_anchoring_baseline_and_pr_md() {
    let diff_text = "\
diff --git a/src/a.ts b/src/a.ts
+++ b/src/a.ts
@@ -10,0 +11,2 @@
diff --git a/src/deleted.ts b/src/deleted.ts
+++ /dev/null
@@ -1,5 +0,0 @@
";
    let ranges = parse_unified_diff(diff_text);
    assert_eq!(ranges.get("src/a.ts"), Some(&vec![(11, 12)]));
    assert!(!ranges.contains_key("src/deleted.ts"));

    let mut forks = vec![
        Fork {
            key: "aaaaaaaaaaaaaaaa".into(),
            cid: "c001".into(),
            layers: vec!["fieldset".into()],
            sources: Vec::new(),
            score: 0.9,
            size: 2,
            evidence: "fields:rate".into(),
            members: vec!["src/a.ts:10-15:tax".into(), "src/b.ts:10-15:tax2".into()],
            omitted: Vec::new(),
            extra: GroupExtra {
                numeric_diff: Some(true),
                diff_numbers: vec!["0.08".into(), "0.13".into()],
                ..Default::default()
            },
            state: "未判断".into(),
            stale: false,
            ai: json!({}),
            human: json!({}),
            baseline_status: None,
            baseline_state: None,
        },
        Fork {
            key: "bbbbbbbbbbbbbbbb".into(),
            cid: "c002".into(),
            layers: vec!["fieldset".into()],
            sources: Vec::new(),
            score: 0.8,
            size: 2,
            evidence: "fields:x".into(),
            members: vec!["src/c.ts:1-5:w".into(), "src/d.ts:1-5:r".into()],
            omitted: Vec::new(),
            extra: GroupExtra {
                producer_consumer: Some(true),
                ..Default::default()
            },
            state: "未判断".into(),
            stale: false,
            ai: json!({}),
            human: json!({}),
            baseline_status: None,
            baseline_state: None,
        },
    ];
    let filtered = filter_by_changes(&forks, &ranges);
    assert_eq!(filtered.len(), 1);
    assert_eq!(filtered[0].key, "aaaaaaaaaaaaaaaa");

    annotate_baseline(&mut forks, &[], DEFAULT_MATCH_OVERLAP_MIN);
    assert_eq!(forks[0].baseline_status.as_deref(), Some("new"));
    let pr_md = render::render_pr_md(&forks);
    assert!(pr_md.contains(render::PR_AUDIT_MARKER));
    assert!(pr_md.contains("numeric_diff(0.08, 0.13)"));
    assert!(pr_md.contains("producer_consumer"));

    // has_action 对 new 中的 要处理 返回 true
    let mut b = forks[0].clone();
    b.state = "要处理".into();
    let dsum = diff_forks(&[], &[b], DEFAULT_MATCH_OVERLAP_MIN);
    assert!(has_action(&dsum));
}

#[test]
fn readonly_commands_create_no_workdir() {
    let tmp = tempfile::tempdir().unwrap();
    let repo_s = tmp.path().to_string_lossy().to_string();
    assert_eq!(run_dv(&["config", "show", "--repo", &repo_s]).0, 0);
    assert_eq!(run_dv(&["layers"]).0, 0);
    assert_eq!(run_dv(&["adapters", "--repo", &repo_s]).0, 0);
    assert!(!tmp.path().join(".divergence").exists());
}

#[test]
fn redteam_regressions_settings_judge_and_cli() {
    // 1) 无效 @ver 与未知参数必须报错
    let mut cfg = divergence::config::Config::default();
    cfg.bundle.insert("types".into(), json!(true));
    assert!(divergence::settings::resolve_settings(
        &cfg,
        Some(&["fieldset@6".to_string()]),
        None,
        &divergence::bundle::BundleParams::default(),
    )
    .is_err());
    assert!(divergence::settings::resolve_settings(
        &cfg,
        Some(&["fieldset@7".to_string()]),
        None,
        &divergence::bundle::BundleParams::default(),
    )
    .is_err());

    // 2) CLI --no-types 必须覆盖 cfg.bundle.types = true
    let cli = divergence::settings::BundleCliOverrides {
        types: Some(false),
        limit: Some(5),
    };
    let eff = divergence::settings::resolve_bundle_params_with_cli(
        &cfg,
        &divergence::bundle::BundleParams::default(),
        &cli,
    )
    .unwrap();
    assert!(!eff.types);
    assert_eq!(eff.limit, 5);

    // 3) parse_json_reply 在回复包含多个代码块时只取第一个 JSON 块
    let reply = "```JSON\n{\"verdict\":\"unrelated\"}\n```\n说明：\n```text\nextra\n```";
    let parsed = judge::parse_json_reply(reply).unwrap();
    assert_eq!(parsed["verdict"], "unrelated");

    // 4) 方括号包裹的越界引用不能绕过 check_refs
    let members = vec!["src/a.rs:1-5:f".to_string()];
    let bad = json!({
        "verdict": "unrelated",
        "consistent": "unknown",
        "confidence": "high",
        "fact": "无关",
        "evidence": ["[src/a.rs:999] out", "src/a.rs:2 ok"],
        "extra_reads": 0
    });
    assert!(judge::validate(&bad, &members, 15).is_err());
}

#[test]
fn non_git_repo_doctor_warns_and_git_commands_fail_cleanly() {
    let root = repo_root();
    let tmp = tempfile::tempdir().unwrap();
    let repo = tmp.path().join("shop");
    copy_dir(&root.join("examples/shop"), &repo);
    assert!(!repo.join(".git").exists());
    let repo_s = repo.to_string_lossy().to_string();
    let scip_s = repo.join("index.scip").to_string_lossy().to_string();

    let empty_dir = tempfile::tempdir().unwrap();
    let empty_s = empty_dir.path().to_string_lossy().to_string();
    let (drc, dout, _) = run_dv(&["--lang", "en", "doctor", "--repo", &empty_s, "--json"]);
    assert_eq!(drc, 0, "doctor should succeed in non-git dir: {dout}");
    let dj: Value = serde_json::from_str(&dout).unwrap();
    let repo_git = dj
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "repo.git")
        .unwrap();
    assert!(
        repo_git["ok"].is_null(),
        "expected WARN (null), got: {repo_git}"
    );

    // On shop copy (TS files without tsconfig.json), doctor must flag missing tsconfig.json clearly (exit 2 per INV-6)
    let (src_drc, src_dout, _) = run_dv(&["--lang", "en", "doctor", "--repo", &repo_s, "--json"]);
    assert_eq!(
        src_drc, 2,
        "expected exit 2 on missing tsconfig.json: {src_dout}"
    );
    assert!(
        src_dout.contains("tsconfig.json"),
        "expected tsconfig.json hint in doctor output: {src_dout}"
    );

    let (scan_rc, _, scan_err) = run_dv(&[
        "--lang", "en", "scan", "--repo", &repo_s, "--index", &scip_s, "--quiet",
    ]);
    assert_eq!(scan_rc, 0, "scan failed in non-git dir: {scan_err}");

    let (src, _, serr) = run_dv(&["--lang", "en", "snapshot", "--repo", &repo_s]);
    assert_eq!(src, 2);
    assert!(
        serr.to_ascii_lowercase().contains("not a git repository"),
        "stderr={serr}"
    );
    assert!(
        !serr.contains("--format=%H"),
        "should not dump raw git format flags: {serr}"
    );

    let (rrc, _, rerr) = run_dv(&[
        "--lang",
        "en",
        "report",
        "--repo",
        &repo_s,
        "--changed",
        "HEAD",
    ]);
    assert_eq!(rrc, 2);
    assert!(
        rerr.to_ascii_lowercase().contains("not a git repository"),
        "stderr={rerr}"
    );
}
