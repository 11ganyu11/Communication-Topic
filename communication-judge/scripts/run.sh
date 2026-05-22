#!/usr/bin/env bash
# run.sh - 通信题评测入口（CLI 兼容层，核心逻辑在 cj_service.py）
#
# 用法:
#   run.sh <problem_dir> <alice_src> <bob_src> [test_index]
#   run.sh --json < request.json          # JSON 输入/输出（上层 OJ）
#   run.sh --json-file request.json
#
# 环境变量:
#   CJ_SANDBOX=0   禁用 isolate 沙箱（仅 setrlimit）

set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SERVICE="$ROOT/scripts/cj_service.py"

if [ ! -f "$SERVICE" ]; then
    echo "missing $SERVICE" >&2
    exit 1
fi

if [ "${1:-}" = "--json" ]; then
    exec python3 "$SERVICE" --json
fi

if [ "${1:-}" = "--json-file" ]; then
    exec python3 "$SERVICE" --json-file "${2:?missing json file}"
fi

exec python3 "$SERVICE" "$@"
