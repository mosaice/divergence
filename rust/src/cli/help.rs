use divergence::i18n::Lang;

/// Return bilingual help text and practical examples for each subcommand.
pub fn subcommand_help(cmd: &str, lang: Lang) -> Option<&'static str> {
    if lang.is_zh() {
        subcommand_help_zh(cmd)
    } else {
        subcommand_help_en(cmd)
    }
}

fn subcommand_help_en(cmd: &str) -> Option<&'static str> {
    let text = match cmd {
        "scan" => {
            "dv scan — Build or read binary SCIP indexes, run candidate layers, and emit evidence packs

Usage:
  dv scan [--repo <dir>] [--index <path.scip|dir>]
          [--adapter <auto|scip-rust|scip-python|scip-typescript|prebuilt>]
          [--skip-index] [--config <file>] [--out <dir>]
          [--layers <samename,fieldset,ast_shape>] [--bundles <N>] [--no-types] [--quiet] [--json]

Examples:
  dv scan                                # Auto-detect language indexers and scan current repo
  dv scan --index ./index.scip           # Reuse an existing binary SCIP index
  dv scan --layers samename,fieldset     # Run only specific candidate layers"
        }
        "judge" => {
            "dv judge — Evaluate evidence packs via an OpenAI-compatible endpoint (never reads repo files)

Usage:
  dv judge [--repo <dir>] [--config <file>] [--feedback <path>]
           [--endpoint <url>] [--model <name>] [--only <c001,key>]
           [--changed <ref>] [--files <a,b>] [--parallel <N>] [--timeout <sec>]
           [--retries <N>] [--force] [--dry-run] [--quiet] [--json]

Examples:
  dv judge --endpoint http://localhost:11434/v1 --model qwen2.5-coder:7b
  dv judge --changed origin/main --dry-run   # Preview candidates touched by PR diff
  dv judge --only c001,c002 --force          # Force re-evaluation for specific candidates"
        }
        "verdict" => {
            "dv verdict — Record or clear a human review verdict (keyed by stable key; overrides AI)

Usage:
  dv verdict <cid|key> [--repo <dir>] [--config <file>] [--feedback <path>]
             [--verdict <fork|shared-shape|unrelated|unsure>]
             [--consistent <yes|no|unknown>] [--severity <high|medium|low>]
             [--note <text>] [--author <name>] [--clear] [--json]

Examples:
  dv verdict c001 --verdict fork --consistent no --note \"US tax rate differs\"
  dv verdict c002 --verdict shared-shape --note \"Parallel implementation\"
  dv verdict c001 --clear"
        }
        "snapshot" => {
            "dv snapshot — Freeze current findings into an immutable snapshot bound to HEAD

Usage:
  dv snapshot [--repo <dir>] [--config <file>] [--feedback <path>] [--force] [--json]

Examples:
  dv snapshot                # Verify workdir commit matches HEAD and save snapshot
  dv snapshot --force --json # Save even if HEAD moved and print JSON metadata"
        }
        "diff" => {
            "dv diff — Compare two snapshots after checking comparability (versions/params/fingerprint)

Usage:
  dv diff <A> <B> [--repo <dir>] [--config <file>] [--feedback <path>]
          [--match-overlap-min <f>] [--format <text|md|json>]

Examples:
  dv diff prev latest
  dv diff --repo . prev latest --format md"
        }
        "report" => {
            "dv report — Render the latest scan (work/) or an archived snapshot report (read-only)

Reads the latest scan in work/ by default when present; pass --snapshot <name> for an archive.

Usage:
  dv report [--repo <dir>] [--config <file>] [--feedback <path>]
            [--snapshot <name> | --work] [--changed <ref>] [--files <a,b>]
            [--baseline <ref>] [--format <text|md|json|pr-md>]

Examples:
  dv report
  dv report --changed origin/main --format pr-md
  dv report --snapshot 20261224-a1b2c3d4e5 --format json"
        }
        "config" => {
            "dv config — Inspect merged configuration and fingerprint (read-only)

Usage:
  dv config show [--repo <dir>] [--config <file>] [--json]

Examples:
  dv config show
  dv config show --config divergence.json --json"
        }
        "layers" => {
            "dv layers — List built-in candidate layers, merge algorithms, and parameter specs (read-only)

Usage:
  dv layers [--json]

Examples:
  dv layers
  dv layers --json"
        }
        "adapters" => {
            "dv adapters — List SCIP index adapters and local availability (read-only)

Usage:
  dv adapters [--repo <dir>] [--config <file>] [--json]

Examples:
  dv adapters --repo .
  dv adapters --json"
        }
        "doctor" => {
            "dv doctor — Check git, built-in tree-sitter, config, repo, and SCIP indexers (read-only)

Usage:
  dv doctor [--repo <dir>] [--config <file>] [--json]

Examples:
  dv doctor
  dv doctor --repo /path/to/repo --json"
        }
        "eval" => {
            "dv eval — Evaluate snapshot precision and Cohen's kappa against labeled JSONL (read-only)

Usage:
  dv eval [--repo <dir>] [--config <file>] [--snapshot <name>]
          [--labels <path>] [--second-labels <path>] [--json]

Examples:
  dv eval --labels labels.jsonl
  dv eval --snapshot latest --labels a.jsonl --second-labels b.jsonl --json"
        }
        "bench" => {
            "dv bench — Inject 5 synthetic mutation families on an index to measure recall offline

Usage:
  dv bench [--repo <dir>] [--config <file>] [--index <path.scip>]
           [--layers <l1,l2>] [--clones <N>] [--seed <N>] [--out <file>] [--json]

Examples:
  dv bench --repo examples/shop --index examples/shop/index.scip --clones 24 --seed 0
  dv bench --layers samename,fieldset --out bench.json --json"
        }
        _ => return None,
    };
    Some(text)
}

fn subcommand_help_zh(cmd: &str) -> Option<&'static str> {
    let text = match cmd {
        "scan" => {
            "dv scan — 构建/读取 SCIP 二进制索引，运行候选算法并生成自包含材料包

用法：
  dv scan [--repo <dir>] [--index <path.scip|dir>]
          [--adapter <auto|scip-rust|scip-python|scip-typescript|prebuilt>]
          [--skip-index] [--config <file>] [--out <dir>]
          [--layers <samename,fieldset,ast_shape>] [--bundles <N>] [--no-types] [--quiet] [--json]

示例：
  dv scan                                # 自动探测语言索引器并扫描当前仓库
  dv scan --index ./index.scip           # 跳过建索引，直接复用已有二进制索引
  dv scan --layers samename,fieldset     # 仅运行指定候选层"
        }
        "judge" => {
            "dv judge — 读取材料包，调用兼容 OpenAI 的模型接口输出结构化判断（不读仓库）

用法：
  dv judge [--repo <dir>] [--config <file>] [--feedback <path>]
           [--endpoint <url>] [--model <name>] [--only <c001,key>]
           [--changed <ref>] [--files <a,b>] [--parallel <N>] [--timeout <sec>]
           [--retries <N>] [--force] [--dry-run] [--quiet] [--json]

示例：
  dv judge --endpoint http://localhost:11434/v1 --model qwen2.5-coder:7b
  dv judge --changed origin/main --dry-run   # 仅预览 PR 范围内待判断候选
  dv judge --only c001,c002 --force          # 强制重跑指定候选"
        }
        "verdict" => {
            "dv verdict — 记录或清除人工复核结论（按稳定 key 存储，优先于 AI）

用法：
  dv verdict <cid|key> [--repo <dir>] [--config <file>] [--feedback <path>]
             [--verdict <fork|shared-shape|unrelated|unsure>]
             [--consistent <yes|no|unknown>] [--severity <high|medium|low>]
             [--note <text>] [--author <name>] [--clear] [--json]

示例：
  dv verdict c001 --verdict fork --consistent no --note \"US 税率不一致\"
  dv verdict c002 --verdict shared-shape --note \"并行实现，非同一规则\"
  dv verdict c001 --clear"
        }
        "snapshot" => {
            "dv snapshot — 将当前工作区结论冻结为绑定 HEAD 提交的不可变快照

用法：
  dv snapshot [--repo <dir>] [--config <file>] [--feedback <path>] [--force] [--json]

示例：
  dv snapshot                # 校验工作区与 HEAD 一致后写入快照
  dv snapshot --force --json # 忽略 HEAD 偏移强制存档并输出 JSON"
        }
        "diff" => {
            "dv diff — 对比两期快照（先检查协议/算法/实现指纹可比性）

用法：
  dv diff <A> <B> [--repo <dir>] [--config <file>] [--feedback <path>]
          [--match-overlap-min <f>] [--format <text|md|json>]

示例：
  dv diff prev latest
  dv diff --repo . prev latest --format md"
        }
        "report" => {
            "dv report — 输出最近一次扫描（work/）或指定快照的报告（只读，不创建 .divergence/）

存在 work/ 扫描结果时默认直接读取最新结果；查看历史快照请显式传 --snapshot <name>。

用法：
  dv report [--repo <dir>] [--config <file>] [--feedback <path>]
            [--snapshot <name> | --work] [--changed <ref>] [--files <a,b>]
            [--baseline <ref>] [--format <text|md|json|pr-md>]

示例：
  dv report
  dv report --changed origin/main --format pr-md   # 生成 PR 增量审计评论
  dv report --snapshot 20261224-a1b2c3d4e5 --format json"
        }
        "config" => {
            "dv config — 查看合并后的生效配置与口径指纹（只读）

用法：
  dv config show [--repo <dir>] [--config <file>] [--json]

示例：
  dv config show
  dv config show --config divergence.json --json"
        }
        "layers" => {
            "dv layers — 列出内置候选层与 merge 算法及其版本、参数定义（只读）

用法：
  dv layers [--json]

示例：
  dv layers
  dv layers --json"
        }
        "adapters" => {
            "dv adapters — 列出 SCIP 索引适配器及其本机可用性（只读）

用法：
  dv adapters [--repo <dir>] [--config <file>] [--json]

示例：
  dv adapters --repo .
  dv adapters --json"
        }
        "doctor" => {
            "dv doctor — 自检 git、内置 tree-sitter、配置、仓库与 SCIP 索引器（只读）

用法：
  dv doctor [--repo <dir>] [--config <file>] [--json]

示例：
  dv doctor
  dv doctor --repo /path/to/repo --json"
        }
        "eval" => {
            "dv eval — 用真实标注文件评估快照精度与双标一致性 Cohen's kappa（只读）

用法：
  dv eval [--repo <dir>] [--config <file>] [--snapshot <name>]
          [--labels <path>] [--second-labels <path>] [--json]

示例：
  dv eval --labels labels.jsonl
  dv eval --snapshot latest --labels a.jsonl --second-labels b.jsonl --json"
        }
        "bench" => {
            "dv bench — 在既有索引上注入 5 族合成变异，离线度量候选算法召回（只读，除 --out）

用法：
  dv bench [--repo <dir>] [--config <file>] [--index <path.scip>]
           [--layers <l1,l2>] [--clones <N>] [--seed <N>] [--out <file>] [--json]

示例：
  dv bench --repo examples/shop --index examples/shop/index.scip --clones 24 --seed 0
  dv bench --layers samename,fieldset --out bench.json --json"
        }
        _ => return None,
    };
    Some(text)
}
