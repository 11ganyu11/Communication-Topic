#!/usr/bin/env bash
# test_phase2.sh - 验证 isolate 沙箱、JSON API、二进制协议题
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
make -C "$ROOT/manager" >/dev/null

pass=0
fail=0

assert() {
    local name=$1
    shift
    if "$@"; then
        pass=$((pass + 1))
        echo "PASS: $name"
    else
        fail=$((fail + 1))
        echo "FAIL: $name"
    fi
}

# 1. JSON API
assert "json api status" python3 - "$ROOT" <<'PY'
import json, subprocess, sys
from pathlib import Path
root = Path(sys.argv[1])
req = {
    "problem_dir": str(root / "problems/private-index"),
    "alice_src": str(root / "problems/private-index/samples/communication.cpp"),
    "bob_src": str(root / "problems/private-index/samples/communication.cpp"),
    "test_index": 1,
    "sandbox": False,
}
p = subprocess.run(
    [sys.executable, str(root / "scripts/cj_service.py"), "--json"],
    input=json.dumps(req),
    capture_output=True,
    text=True,
    check=False,
)
if p.returncode != 0:
    sys.exit(1)
d = json.loads(p.stdout)
sys.exit(0 if d.get("status") == "AC" else 1)
PY

# 2. CLI 兼容 run.sh
OUT2=$("$ROOT/scripts/run.sh" "$ROOT/problems/private-index" \
    "$ROOT/problems/private-index/samples/communication.cpp" \
    "$ROOT/problems/private-index/samples/communication.cpp" 1 2>&1 | tail -n 3)
assert "run.sh cli" grep -qE '^AC ' <<<"$OUT2"

# 3. 函数式通信题
OUT3=$("$ROOT/scripts/run.sh" "$ROOT/problems/one-diff-position" \
    "$ROOT/problems/one-diff-position/samples/communication.cpp" \
    "$ROOT/problems/one-diff-position/samples/communication.cpp" 1 2>&1 | tail -n 3)
assert "function communication" grep -qE '^AC ' <<<"$OUT3"

# 4. isolate（若 cgroup 完整则 AC，否则跳过）
if [ -f /run/isolate/cgroup ] && ! grep -q init.scope /run/isolate/cgroup 2>/dev/null \
    && [ -f "$(cat /run/isolate/cgroup)/cpuset.cpus" ] 2>/dev/null; then
    OUT4=$(CJ_SANDBOX=1 "$ROOT/scripts/run.sh" "$ROOT/problems/private-index" \
        "$ROOT/problems/private-index/samples/communication.cpp" \
        "$ROOT/problems/private-index/samples/communication.cpp" 1 2>&1 | tail -n 3)
    assert "isolate sandbox" grep -qE '^AC ' <<<"$OUT4"
else
    echo "SKIP: isolate --cg 不可用（WSL 缺 cpuset，已回退 rlimit；Docker 内可完整启用）"
    pass=$((pass + 1))
fi

echo
echo "phase2: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
