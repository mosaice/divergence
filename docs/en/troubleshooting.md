# Troubleshooting

## macOS blocks `dv` ("cannot be opened / developer cannot be verified")

Prebuilt macOS binaries are currently unsigned. Remove the quarantine attribute after downloading via a browser:

```sh
xattr -d com.apple.quarantine /path/to/dv
```

Installs via `scripts/install.sh` typically do not trigger browser quarantine.

## `dv scan` exits with code 3 (missing indexer)

Run `dv doctor` to see which indexer is missing and its exact install command:

```sh
dv doctor
```

Typical fixes:

- Rust: `rustup component add rust-analyzer`
- Python: `pnpm add -g @sourcegraph/scip-python`
- TypeScript / JS: `pnpm add -g @sourcegraph/scip-typescript`

If you already have a binary `.scip` file, skip indexer invocation with `dv scan --index index.scip`.

## `dv` exits with code 2 (unknown config field)

`divergence.json` strictly checks field names and rejects typos or unknown keys. Check the exact field names in the [Configuration Reference](reference/config.md) and run `dv config show`.

## `dv judge` times out on large review docs

The default `judge.timeout_sec` is `120`. Very large candidates (~40 KB+) can exceed 120 seconds on slower endpoints. Increase it in `divergence.json`:

```json
{
  "judge": {
    "timeout_sec": 600
  }
}
```

## `dv snapshot` refuses to run (HEAD mismatch)

Snapshots are bound to the commit recorded at scan time. Either re-run `dv scan` at the current `HEAD`, or pass `--force` if you intentionally want to snapshot the mismatch.

## AI judgments show as `stale`

A judgment becomes `stale` when `bundle_sha` or `prompt_sha` changes (for example, source code changed, bundle settings changed, or the built-in review prompt was updated). Re-run `dv judge` to refresh only stale and missing items.

## `dv scan` warns `indexed N documents but kept 0 units`

Run `dv config show` to inspect `index.include` and `index.exclude`. If you set a custom `index.include` (or your files match a default exclude rule such as `/build/`, `/vendor/`, or `test_*.py`), adjust `divergence.json` so your source directories are kept.

## `dv judge` exits with code 4 (judge failure)

`dv judge` returns exit code `4` when the HTTP endpoint fails or the model reply still fails validation after retries (such as non-JSON output, missing `diff_points`, or a `file:line` citation outside the code shown in the review doc). Inspect stderr for the exact message, check your `--endpoint`/`--model`/`OPENAI_API_KEY`, or increase `judge.timeout_sec`.

## `dv report --changed <ref>` fails in CI or shallow clones

`--changed <ref>` runs `git diff -U0` against `<ref>`. In GitHub Actions, set `fetch-depth: 0` on `actions/checkout@v4` so `origin/<base>` exists locally. In non-git directories, use `--files a,b` instead.

## `dv diff` reports snapshots are not comparable

Check the mismatch printed by `dv diff`. Snapshots cannot be compared across different format versions, algorithm implementations, or scan settings. Re-scan both commits with the same `dv` version and `divergence.json` if you need a clean comparison.
