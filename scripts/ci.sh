#!/bin/sh
# 唯一门禁入口：本地 hook、手动检查、GitHub Actions 共用这一份。
# 具体分层与风险判断在 scripts/gate.py（fast/full/deep）；只用标准库，不装依赖。
set -eu
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
exec "$PY" scripts/gate.py "$@"
