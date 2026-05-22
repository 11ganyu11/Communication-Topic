#!/usr/bin/env bash
# smoke_test.sh - 跑合并版样例 + 故意错误代码，验证 judge 行为
#
# 期望：所有「正确组合」返回 AC；协议错误返回 WA；吃 CPU 超限返回 TLE。

set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PROBLEM="$ROOT/problems/guess-number"
SAMPLES="$PROBLEM/samples"

# 先确保 judge 已编译
make -C "$ROOT/manager" >/dev/null

SOURCES=( "$SAMPLES/communication.cpp" "$SAMPLES/communication.py" "$SAMPLES/Communication.java" )

total=0
pass=0

run_case() {
    local label=$1 alice=$2 bob=$3 expect=$4
    total=$((total + 1))
    echo
    echo "------- $label -------"
    out=$("$ROOT/scripts/run.sh" "$PROBLEM" "$alice" "$bob" 1 2>&1 | tail -n 5)
    echo "$out"
    if echo "$out" | grep -qE "^($expect) "; then
        pass=$((pass + 1))
        echo ">> PASS ($label expected $expect)"
    else
        echo ">> FAIL ($label expected $expect)"
    fi
}

# 1. 合并版单文件样例，应全部 AC
for src in "${SOURCES[@]}"; do
    label="merged sample: $(basename "$src")"
    run_case "$label" "$src" "$src" "AC"
done

# 2. 故意错误：写一个会输出错答案的 Bob
WRONG_BOB=$(mktemp --suffix=.cpp)
cat > "$WRONG_BOB" <<'EOF'
#include <iostream>
#include <string>
int main() {
    long long N; int max_bits;
    std::cin >> N >> max_bits; std::cin.ignore();
    std::string line;
    while (std::getline(std::cin, line)) if (line == "DONE") break;
    std::cout << "GUESS 999999999\n" << std::flush;
}
EOF
run_case "wrong-answer-bob" "$SAMPLES/communication.cpp" "$WRONG_BOB" "WA"
rm -f "$WRONG_BOB"

# 3. 故意错误：协议错误 Alice（发非法消息）
BAD_ALICE=$(mktemp --suffix=.cpp)
cat > "$BAD_ALICE" <<'EOF'
#include <iostream>
int main() {
    long long N, x;
    std::cin >> N >> x;
    std::cout << "HELLO\n" << std::flush;
}
EOF
run_case "protocol-error-alice" "$BAD_ALICE" "$SAMPLES/communication.cpp" "WA"
rm -f "$BAD_ALICE"

# 4. 故意错误：Alice 段错误
RE_ALICE=$(mktemp --suffix=.cpp)
cat > "$RE_ALICE" <<'EOF'
#include <iostream>
int main() {
    long long N, x;
    std::cin >> N >> x;
    int* p = nullptr; *p = 42;   // 主动段错误
}
EOF
run_case "runtime-error-alice" "$RE_ALICE" "$SAMPLES/communication.cpp" "WA|RE"
# 注：Alice 崩溃后多为 WA（协议未完成）或外层判 RE。
rm -f "$RE_ALICE"

# 5. 故意错误：Alice 读了输入但一直不输出，属于协议未完成，应该 WA 而非 TLE。
NO_OUTPUT_ALICE=$(mktemp --suffix=.py)
cat > "$NO_OUTPUT_ALICE" <<'EOF'
#!/usr/bin/env python3
import time
input()
time.sleep(10)
EOF
run_case "protocol-timeout-alice" "$NO_OUTPUT_ALICE" "$SAMPLES/communication.py" "WA"
rm -f "$NO_OUTPUT_ALICE"

# 6. 故意错误：Alice 忙等吃 CPU，应该 TLE。
BUSY_ALICE=$(mktemp --suffix=.py)
cat > "$BUSY_ALICE" <<'EOF'
#!/usr/bin/env python3
while True:
    pass
EOF
run_case "cpu-timeout-alice" "$BUSY_ALICE" "$SAMPLES/communication.py" "TLE"
rm -f "$BUSY_ALICE"

echo
echo "==================================="
echo "  smoke_test result: $pass / $total"
echo "==================================="
[ "$pass" = "$total" ]
