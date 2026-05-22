#!/usr/bin/env bash
# run.sh - 一键测评：编译 manager + alice + bob，跑遍 problem.json 中所有测试点
#
# 用法:
#   普通双进程题:
#     run.sh <problem_dir> <alice_src> <bob_src> [test_index]
#   洛谷/IOI 风格函数题（同一份源码里包含 Alice 和 Bob）:
#     run.sh <problem_dir> <communication_src> [test_index]
#
# 示例:
#   ./scripts/run.sh problems/guess-number \
#       problems/guess-number/samples/communication.cpp \
#       problems/guess-number/samples/communication.cpp

set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PROBLEM=${1:?missing problem dir}
ALICE_SRC=${2:?missing alice source}
THIRD_ARG=${3:-}
FOURTH_ARG=${4:-}

PROBLEM_ABS=$(realpath "$PROBLEM")
PROBLEM_NAME=$(basename "$PROBLEM_ABS")
PJSON="$PROBLEM_ABS/problem.json"
[ -f "$PJSON" ] || { echo "missing $PJSON" >&2; exit 1; }

SUBMISSION_MODEL=$(python3 - "$PJSON" <<'PYEOF'
import json, sys
with open(sys.argv[1]) as f:
    d = json.load(f)
print(d.get("submission_model", "process_io"))
PYEOF
)
FUNCTION_HEADER=$(python3 - "$PJSON" <<'PYEOF'
import json, sys
with open(sys.argv[1]) as f:
    d = json.load(f)
print(d.get("function_header", {}).get("filename", ""))
PYEOF
)

if [ "$SUBMISSION_MODEL" = "cpp_functions" ]; then
    # 新接口：第三个参数可省略；也允许第三个参数直接写测试点编号。
    if [ -z "$THIRD_ARG" ]; then
        BOB_SRC="$ALICE_SRC"
        ONLY_INDEX=""
    elif [ -z "$FOURTH_ARG" ] && [[ "$THIRD_ARG" =~ ^[0-9]+$ ]]; then
        BOB_SRC="$ALICE_SRC"
        ONLY_INDEX="$THIRD_ARG"
    else
        # 兼容旧调用：run.sh problem alice.cpp bob.cpp [idx]
        BOB_SRC="$THIRD_ARG"
        ONLY_INDEX="$FOURTH_ARG"
    fi
else
    BOB_SRC=${THIRD_ARG:?missing bob source}
    ONLY_INDEX="$FOURTH_ARG"
fi

WORK=$(mktemp -d "/tmp/cj-${PROBLEM_NAME}-XXXX")
trap 'rm -rf "$WORK"' EXIT

echo "[run.sh] root=$ROOT"
echo "[run.sh] problem=$PROBLEM_ABS"
echo "[run.sh] workdir=$WORK"

# 1. 确保 judge 已编译
JUDGE_BIN="$ROOT/bin/judge"
if [ ! -x "$JUDGE_BIN" ]; then
    echo "[run.sh] building judge..."
    make -C "$ROOT/manager"
fi

# 2. 编译 manager（题目自带 checker.cpp）
MGR_SRC="$PROBLEM_ABS/checker.cpp"
[ -f "$MGR_SRC" ] || { echo "missing $MGR_SRC" >&2; exit 1; }
MGR_BIN="$WORK/manager"
echo "[run.sh] compiling manager..."
g++ -O2 -std=c++17 -Wall -I"$ROOT/manager" -o "$MGR_BIN" "$MGR_SRC"

# 3. 编译 alice / bob
ALICE_BIN="$WORK/alice"
BOB_BIN="$WORK/bob"
echo "[run.sh] compiling alice ($ALICE_SRC)..."
set +e
if [ "$SUBMISSION_MODEL" = "cpp_functions" ]; then
    "$ROOT/scripts/compile_function_cpp.sh" alice "$ALICE_SRC" "$ALICE_BIN" "$PROBLEM_ABS" "$FUNCTION_HEADER"
else
    "$ROOT/scripts/compile.sh" "$ALICE_SRC" "$ALICE_BIN"
fi
compile_rc=$?
set -e
if [ "$compile_rc" -ne 0 ]; then
    echo "CE 0.000000 Alice compile failed"
    exit 0
fi

echo "[run.sh] compiling bob   ($BOB_SRC)..."
set +e
if [ "$SUBMISSION_MODEL" = "cpp_functions" ]; then
    "$ROOT/scripts/compile_function_cpp.sh" bob "$BOB_SRC" "$BOB_BIN" "$PROBLEM_ABS" "$FUNCTION_HEADER"
else
    "$ROOT/scripts/compile.sh" "$BOB_SRC" "$BOB_BIN"
fi
compile_rc=$?
set -e
if [ "$compile_rc" -ne 0 ]; then
    echo "CE 0.000000 Bob compile failed"
    exit 0
fi

# 4. 解析 problem.json 取出测试点（极简 jq 替代，仅取 testcases.input/score）
read_limits() {
    local key=$1 default=$2
    python3 - "$PJSON" "$key" "$default" <<'PYEOF'
import json, sys
with open(sys.argv[1]) as f: d = json.load(f)
val = d.get("limits", {}).get(sys.argv[2], None)
print(val if val is not None else sys.argv[3])
PYEOF
}
TL_A=$(read_limits tl_alice_sec   1.0)
TL_B=$(read_limits tl_bob_sec     1.0)
TL_M=$(read_limits tl_manager_sec 5.0)
ML_A=$(read_limits ml_alice_mb    256)
ML_B=$(read_limits ml_bob_mb      256)
ML_M=$(read_limits ml_manager_mb  256)

# 取测试点列表（input 路径相对 problem dir）
TESTCASES=$(python3 - "$PJSON" <<'PYEOF'
import json, sys
with open(sys.argv[1]) as f: d = json.load(f)
for tc in d.get("testcases", []):
    print(f'{tc["input"]}|{tc.get("score", 0)}')
PYEOF
)

# 5. 逐个测试点跑 judge
total=0
got=0
idx=0
ran=0
first_fail_status=""
first_fail_score="0"
first_fail_detail=""
echo
echo "================ start judging ================"
while IFS='|' read -r in_rel score; do
    idx=$((idx + 1))
    if [ -n "$ONLY_INDEX" ] && [ "$ONLY_INDEX" != "$idx" ]; then
        continue
    fi
    ran=1
    in_abs="$PROBLEM_ABS/$in_rel"
    echo
    echo "[Test $idx]  input=$in_rel  full_score=$score"
    LOG="$WORK/test_${idx}.log"
    set +e
    "$JUDGE_BIN" \
        --alice   "$ALICE_BIN" \
        --bob     "$BOB_BIN" \
        --manager "$MGR_BIN" \
        --input   "$in_abs" \
        --tl-alice "$TL_A" --tl-bob "$TL_B" --tl-manager "$TL_M" \
        --ml-alice "$ML_A" --ml-bob "$ML_B" --ml-manager "$ML_M" \
        --workdir "$WORK" >"$LOG" 2>&1
    rc=$?
    set -e
    cat "$LOG"

    if [ "$rc" -ne 0 ]; then
        echo "RE 0.000000 judge exited with code $rc"
        first_fail_status="RE"
        first_fail_score="$got"
        first_fail_detail="judge exited with code $rc at test $idx"
        break
    fi
    total=$(python3 -c "print(float('${total}') + float('${score}'))")
    parsed=$(python3 - "$LOG" <<'PYEOF'
import re, sys
pat = re.compile(r"^(AC|WA|CE|PE|TLE|MLE|RE|IE)\s+([\d.]+)?\s*(.*)$")
last = None
with open(sys.argv[1]) as f:
    for line in f:
        m = pat.match(line.strip())
        if m:
            last = m
if last is None:
    print("0\tRE\tno verdict line")
else:
    sc = float(last.group(2) or 0)
    detail = last.group(3) or ""
    print(f"{sc}\t{last.group(1)}\t{detail}")
PYEOF
    )
    IFS=$'\t' read -r test_pct test_status test_detail <<< "$parsed"
    # manager 给出的分为 0–100 百分比，按本题该测试点满分折算
    got=$(python3 -c "print(float('${got}') + float('${score}') * float('${test_pct}') / 100.0)")
    echo "${test_status} ${test_pct} test ${idx}"
    if [ "$test_status" != "AC" ]; then
        first_fail_status="$test_status"
        # 通信题按全局协议判定：初始视为 100 分，首个错误点扣 100 分。
        # 前面已 AC 的测试点仍保留在日志中，详情页显示为 +100；错误点显示为 -100。
        first_fail_score="0"
        first_fail_detail="test ${idx}: ${test_detail:-${test_status}}"
        break
    fi
done <<< "$TESTCASES"

echo
echo "================ done ================"
if [ "$ran" -eq 0 ]; then
    echo "RE 0.000000 no testcases"
elif [ -n "$first_fail_status" ]; then
    python3 - "$first_fail_status" "$first_fail_score" "$first_fail_detail" <<'PYEOF'
import sys
status, score, detail = sys.argv[1], float(sys.argv[2]), sys.argv[3]
print(f"{status} {score:.6f} {detail}")
PYEOF
else
    python3 - "$got" "$total" <<'PYEOF'
import sys
got, total = float(sys.argv[1]), float(sys.argv[2])
if total > 0 and abs(got - total) < 1e-6:
    print("AC 100.000000 all tests passed")
else:
    print("WA 0.000000 scored 0/100")
PYEOF
fi
