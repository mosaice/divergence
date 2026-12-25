//! 环境自检（`dv doctor`，只读 INV-7）。

use std::path::Path;
use std::process::Command;

use serde::Serialize;

use crate::adapters;
use crate::bundle::BundleParams;
use crate::config::Config;
use crate::i18n::Lang;
use crate::settings;
use crate::store;

#[derive(Debug, Clone, Serialize)]
pub struct CheckRow {
    pub name: String,
    /// `Some(true)` = OK，`Some(false)` = FAIL（配置/路径错误 exit 2，缺工具 exit 3，见 `failure_exit_kind`），`None` = WARN。
    pub ok: Option<bool>,
    pub detail: String,
}

pub fn install_hint_for(adapter_name: &str, lang: Lang) -> Option<&'static str> {
    match adapter_name {
        "scip-rust" => Some(lang.pick(
            "install: rustup component add rust-analyzer (or pass --index <file.scip>)",
            "安装：rustup component add rust-analyzer（或用 dv scan --index <file.scip> 直接传入已有索引）",
        )),
        "scip-python" => Some(lang.pick(
            "install: pnpm add -g @sourcegraph/scip-python or npm i -g @sourcegraph/scip-python (or --index <file.scip>)",
            "安装：pnpm add -g @sourcegraph/scip-python 或 npm i -g @sourcegraph/scip-python（或 --index <file.scip>）",
        )),
        "scip-typescript" => Some(lang.pick(
            "install: pnpm add -g @sourcegraph/scip-typescript or npm i -g @sourcegraph/scip-typescript (or --index <file.scip>)",
            "安装：pnpm add -g @sourcegraph/scip-typescript 或 npm i -g @sourcegraph/scip-typescript（或 --index <file.scip>）",
        )),
        _ => None,
    }
}

pub fn install_hint(adapter_name: &str) -> Option<&'static str> {
    install_hint_for(adapter_name, Lang::Zh)
}

fn check_git(lang: Lang) -> CheckRow {
    match Command::new("git").arg("--version").output() {
        Ok(out) if out.status.success() => {
            let line = String::from_utf8_lossy(&out.stdout)
                .lines()
                .next()
                .unwrap_or("ok")
                .trim()
                .to_string();
            CheckRow {
                name: "git".into(),
                ok: Some(true),
                detail: line,
            }
        }
        Ok(_) => CheckRow {
            name: "git".into(),
            ok: None,
            detail: lang
                .pick(
                    "git --version exited non-zero (snapshot / --changed unavailable)",
                    "git --version 退出非零（snapshot 与 --changed 不可用）",
                )
                .into(),
        },
        Err(e) => CheckRow {
            name: "git".into(),
            ok: None,
            detail: format!(
                "{}: {e}",
                lang.pick(
                    "git not found (snapshot / --changed unavailable)",
                    "找不到 git（snapshot 与 --changed 不可用）"
                )
            ),
        },
    }
}

pub fn run(repo: &Path, cfg: &Config) -> Vec<CheckRow> {
    run_with_lang(repo, cfg, Lang::Zh)
}

pub fn run_with_lang(repo: &Path, cfg: &Config, lang: Lang) -> Vec<CheckRow> {
    let mut rows = Vec::new();
    match settings::resolve_bundle_params(cfg, &BundleParams::default())
        .and_then(|b| settings::resolve_settings(cfg, None, None, &b))
    {
        Ok(resolved) => rows.push(CheckRow {
            name: "config".into(),
            ok: Some(true),
            detail: format!("fingerprint={}", resolved.fingerprint),
        }),
        Err(e) => rows.push(CheckRow {
            name: "config".into(),
            ok: Some(false),
            detail: e.to_string(),
        }),
    }

    rows.push(check_git(lang));
    rows.push(CheckRow {
        name: "tree-sitter".into(),
        ok: Some(true),
        detail: lang
            .pick(
                "statically compiled (py/js/ts/tsx/rs)",
                "内置静态编译（py/js/ts/tsx/rs）",
            )
            .into(),
    });

    if repo.is_dir() {
        rows.push(CheckRow {
            name: "repo".into(),
            ok: Some(true),
            detail: repo.display().to_string(),
        });
        match store::commit_info(repo, "HEAD") {
            Ok(info) => rows.push(CheckRow {
                name: "repo.git".into(),
                ok: Some(true),
                detail: format!("HEAD={} ({})", info.short, info.branch),
            }),
            Err(_) => rows.push(CheckRow {
                name: "repo.git".into(),
                ok: None,
                detail: lang
                    .pick(
                        "not a git repo (snapshot / --changed unavailable)",
                        "不是 git 仓库（snapshot 与 --changed 不可用）",
                    )
                    .into(),
            }),
        }
    } else {
        rows.push(CheckRow {
            name: "repo".into(),
            ok: Some(false),
            detail: format!("目录不存在：{}", repo.display()),
        });
    }

    if repo.is_dir() {
        match adapters::resolve_names(repo, cfg, None) {
            Ok(names) => {
                for info in settings::describe_adapters_lang(repo, cfg, lang) {
                    if !names.iter().any(|n| n == info.name) {
                        continue;
                    }
                    let detail = if info.available {
                        info.version
                    } else if let Some(hint) = install_hint_for(info.name, lang) {
                        format!("{} | {hint}", info.reason)
                    } else {
                        info.reason
                    };
                    rows.push(CheckRow {
                        name: format!("adapter.{}", info.name),
                        ok: Some(info.available),
                        detail,
                    });
                }
            }
            Err(e) => {
                let is_auto_empty = (cfg.adapter.name.is_empty() || cfg.adapter.name == "auto")
                    && e.no_supported_files;
                let detail = if is_auto_empty {
                    lang.pick(
                        "auto detected no supported source files (py/ts/js/rs) under index.include/exclude; check config or pass --index / --adapter",
                        &e.message,
                    )
                    .to_string()
                } else {
                    e.message
                };
                rows.push(CheckRow {
                    name: "adapter".into(),
                    ok: if is_auto_empty { None } else { Some(false) },
                    detail,
                });
            }
        }
    }
    rows
}

pub fn has_failure(rows: &[CheckRow]) -> bool {
    rows.iter().any(|r| r.ok == Some(false))
}

/// 按 `INV-6` 区分配置/路径错误（`usage`=2）与缺外部索引器（`missing`=3）。
pub fn failure_exit_kind(rows: &[CheckRow]) -> &'static str {
    if rows
        .iter()
        .any(|r| r.ok == Some(false) && matches!(r.name.as_str(), "config" | "repo" | "adapter"))
    {
        "usage"
    } else if has_failure(rows) {
        "missing"
    } else {
        "ok"
    }
}

pub fn render_text(rows: &[CheckRow]) -> String {
    let mut lines = Vec::with_capacity(rows.len());
    for r in rows {
        let tag = match r.ok {
            Some(true) => "OK  ",
            Some(false) => "FAIL",
            None => "WARN",
        };
        lines.push(format!("[{tag}] {:<24} {}", r.name, r.detail));
    }
    lines.join("\n") + "\n"
}

#[cfg(test)]
mod tests {
    use super::{has_failure, install_hint, CheckRow};

    #[test]
    fn install_hint_covers_known_adapters() {
        assert!(install_hint("scip-rust").is_some_and(|s| s.contains("rust-analyzer")));
        assert!(install_hint("scip-python").is_some_and(|s| s.contains("@sourcegraph/scip-python")));
        assert!(install_hint("scip-typescript")
            .is_some_and(|s| s.contains("@sourcegraph/scip-typescript")));
        assert!(install_hint("prebuilt").is_none());
        assert!(install_hint("unknown").is_none());
    }

    #[test]
    fn warn_git_does_not_fail_doctor() {
        let rows = vec![CheckRow {
            name: "git".into(),
            ok: None,
            detail: "git not found".into(),
        }];
        assert!(!has_failure(&rows));
    }
}
