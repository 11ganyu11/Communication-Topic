#!/usr/bin/env bash
# isolate_sandbox.sh - 在 IOI isolate 沙箱中执行命令（namespaces + cgroups）
#
# 用法:
#   isolate_sandbox.sh <workdir> <problem_dir> <wall_sec> <mem_mb> <max_proc> -- <cmd...>
#
# 环境变量:
#   CJ_SANDBOX=0          强制禁用沙箱
#   CJ_ISOLATE_BIN=path   指定 isolate 可执行文件
#   CJ_MAX_PROC=256       最大进程/线程数
#   CJ_FSIZE_KB=65536     最大可写文件大小（KB）
#   CJ_SECCOMP=auto       judge 子进程 seccomp：auto/0/1
#   CJ_WALL_EXTRA_SEC=0   wall-time 额外余量

set -eu

if [ "${CJ_SANDBOX:-1}" = "0" ]; then
    shift 6
    exec "$@"
fi

if [ $# -lt 6 ] || [ "${6:-}" != "--" ]; then
    echo "[isolate_sandbox] usage: isolate_sandbox.sh <workdir> <problem_dir> <wall_sec> <mem_mb> <procs> -- <cmd...>" >&2
    exit 2
fi

WORKDIR=$(realpath "$1")
PROBLEM_DIR=$(realpath "$2")
WALL_SEC=$3
MEM_MB=$4
MAX_PROC=${CJ_MAX_PROC:-$5}
shift 6

ISOLATE="${CJ_ISOLATE_BIN:-isolate}"
if ! command -v "$ISOLATE" >/dev/null 2>&1; then
    echo "[isolate_sandbox] isolate not found, running without sandbox" >&2
    cd "$WORKDIR"
    exec "$@"
fi

chmod -R a+rX "$WORKDIR" 2>/dev/null || true
chmod -R a+rX "$PROBLEM_DIR" 2>/dev/null || true

_cg_usable() {
    [ -f /run/isolate/cgroup ] || return 1
    local root
    root=$(cat /run/isolate/cgroup)
    # WSL 常把 cgroup 指到 init.scope，无法创建 box 子组
    case "$root" in *init.scope*) return 1 ;; esac
    [ -n "$root" ] && [ -d "$root" ] || return 1
    [ -w "$root/cgroup.procs" ] 2>/dev/null || return 1
    # isolate --cg 依赖 cpuset
    [ -f "$root/cpuset.cpus" ] 2>/dev/null || return 1
    return 0
}

USE_CG=0
if _cg_usable; then
    USE_CG=1
else
    echo "[isolate_sandbox] cgroup 不可用（需 sudo scripts/setup_isolate.sh）" >&2
    exit 3
fi

BOXDIR=/box
PROBBOX=/problem
BOX_ID=$(( ( $$ + $(date +%s) ) % 900 + 100 ))
META=$(mktemp)
_cleanup() {
    rm -f "$META"
    if [ "$USE_CG" -eq 1 ]; then
        "$ISOLATE" --box-id="$BOX_ID" --cg --cleanup 2>/dev/null || true
    else
        "$ISOLATE" --box-id="$BOX_ID" --cleanup 2>/dev/null || true
    fi
}
trap '_cleanup' EXIT

"$ISOLATE" --box-id="$BOX_ID" --cg --init >/dev/null

MEM_KB=$(( MEM_MB * 1024 ))
FSIZE_KB=${CJ_FSIZE_KB:-65536}
WALL_EXTRA_SEC=${CJ_WALL_EXTRA_SEC:-0}
WALL_CEIL=$(python3 -c "import math; print(max(5, math.ceil(float('$WALL_SEC') + float('$WALL_EXTRA_SEC'))))")

cd "$WORKDIR"
set +e
"$ISOLATE" --box-id="$BOX_ID" \
    --cg \
    --dir="$BOXDIR=$WORKDIR" \
    --dir="$PROBBOX=$PROBLEM_DIR" \
    --dir=/usr \
    --dir=/lib \
    --dir=/lib64 \
    --dir=/bin \
    --processes="$MAX_PROC" \
    --time="$WALL_CEIL" \
    --wall-time="$WALL_CEIL" \
    --mem="$MEM_KB" \
    --fsize="$FSIZE_KB" \
    --stderr-to-stdout \
    --run --meta="$META" -- "$@" >"$WORKDIR/isolate_stdout.txt" 2>"$WORKDIR/isolate_stderr.txt"
RC=$?
set -e

if [ -f "$META" ]; then
    cat "$META" >&2
fi
cat "$WORKDIR/isolate_stdout.txt" 2>/dev/null || true
cat "$WORKDIR/isolate_stderr.txt" >&2

if [ "$RC" -eq 2 ]; then
    echo "[isolate_sandbox] sandbox violation (box=$BOX_ID)" >&2
fi
exit "$RC"
