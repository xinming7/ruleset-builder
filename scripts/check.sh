#!/usr/bin/env bash
# 本地与 CI 共用的只读校验入口。
# 用法: bash scripts/check.sh（需先安装 requirements.txt）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON_BIN="${PYTHON:-}"
if [ -z "$PYTHON_BIN" ] && [ -x "$ROOT/.venv/bin/python" ]; then
  PYTHON_BIN="$ROOT/.venv/bin/python"
fi
PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! "$PYTHON_BIN" -c 'import yaml' >/dev/null 2>&1; then
  echo "缺少 PyYAML；请先运行: $PYTHON_BIN -m pip install -r requirements.txt" >&2
  exit 1
fi

"$PYTHON_BIN" scripts/check_repo_contract.py
"$PYTHON_BIN" scripts/validate_rules.py -v
"$PYTHON_BIN" scripts/validate_manual_rules.py -v
"$PYTHON_BIN" -m unittest discover -s tests -v
