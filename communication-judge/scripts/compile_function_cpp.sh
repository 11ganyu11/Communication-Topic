#!/usr/bin/env bash
# compile_function_cpp.sh - 编译洛谷/IOI 风格的“只实现函数、不写 main”的 C++ 提交
#
# 用法：
#   compile_function_cpp.sh alice <source.cpp> <out_executable>
#   compile_function_cpp.sh bob   <source.cpp> <out_executable>
#
# 当前支持的函数签名：
#   int Alice(std::string S);
#   int Bob(std::string T, int X);
#
# 生成的 wrapper main 会通过 stdin/stdout 和本项目 manager 通信；
# 选手代码本身不需要、也不应该操作 stdin/stdout。

set -eu

if [ $# -lt 3 ]; then
    echo "Usage: compile_function_cpp.sh <alice|bob> <source.cpp> <out>" >&2
    exit 64
fi

ROLE=$1
SRC=$2
OUT=$3

case "$SRC" in
    *.cpp|*.cc|*.cxx) ;;
    *)
        echo "function-style problems only support C++ source files" >&2
        exit 65
        ;;
esac

SRC_ABS=$(realpath "$SRC")
OUT_ABS=$(realpath -m "$OUT")
OUT_DIR=$(dirname "$OUT_ABS")
WRAP="$OUT_DIR/${ROLE}_wrapper.cpp"
mkdir -p "$OUT_DIR"

if [ "$ROLE" = "alice" ]; then
    cat > "$WRAP" <<'EOF'
#include <bits/stdc++.h>
int Alice(std::string S);

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);

    std::string S;
    if (!(std::cin >> S)) return 1;

    int X = Alice(S);
    std::cout << "X " << X << "\n" << std::flush;
    return 0;
}
EOF
elif [ "$ROLE" = "bob" ]; then
    cat > "$WRAP" <<'EOF'
#include <bits/stdc++.h>
int Bob(std::string T, int X);

int main() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);

    std::string T;
    int X;
    if (!(std::cin >> T >> X)) return 1;

    int P = Bob(T, X);
    std::cout << "P " << P << "\n" << std::flush;
    return 0;
}
EOF
else
    echo "unknown role: $ROLE" >&2
    exit 64
fi

g++ -O2 -std=c++17 -Wall -static-libstdc++ -o "$OUT_ABS" "$SRC_ABS" "$WRAP"
echo "[compile_function_cpp.sh] built: $OUT_ABS (role=$ROLE, from=$SRC)" >&2
