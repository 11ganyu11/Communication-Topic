#!/usr/bin/env bash
# compile.sh - 把任意支持语言的源文件编译为可直接 exec 的「单文件」可执行体
#
# 用法:
#   compile.sh <source_path> <out_executable>
#
# 设计要点：
#   - 输出 <out_executable> 必须能被 execl(<out>, <out>, NULL) 直接执行
#   - Python / Java 通过生成 shell 包装脚本统一接口
#   - Java 强制类名 = 文件名（不含 .java），且是 public class
#   - 出错以非 0 退出，并把编译错误打到 stderr

set -eu

if [ $# -lt 2 ]; then
    echo "Usage: compile.sh <source> <out>" >&2
    exit 64
fi

SRC=$1
OUT=$2
SRC_ABS=$(realpath "$SRC")
OUT_ABS=$(realpath -m "$OUT")
OUT_DIR=$(dirname "$OUT_ABS")
mkdir -p "$OUT_DIR"

EXT="${SRC##*.}"
BASE_NO_EXT=$(basename "$SRC" ".$EXT")

case "$EXT" in
    cpp|cc|cxx)
        g++ -O2 -std=c++17 -Wall -static-libstdc++ \
            -o "$OUT_ABS" "$SRC_ABS"
        ;;
    c)
        gcc -O2 -std=c11 -Wall \
            -o "$OUT_ABS" "$SRC_ABS"
        ;;
    py)
        # 拷贝源码到 <out>.py，再写一个 shell 包装做入口
        cp "$SRC_ABS" "${OUT_ABS}.py"
        cat > "$OUT_ABS" <<EOF
#!/usr/bin/env bash
exec python3 -u "${OUT_ABS}.py" "\$@"
EOF
        chmod +x "$OUT_ABS"
        ;;
    java)
        # Java: 在 <out_dir>/<base>_jcls/ 下编译，再生成 shell 包装
        JCLS_DIR="${OUT_ABS}_jcls"
        rm -rf "$JCLS_DIR"
        mkdir -p "$JCLS_DIR"
        # 拷贝到 <ClassName>.java，确保文件名与 public class 一致
        cp "$SRC_ABS" "${JCLS_DIR}/${BASE_NO_EXT}.java"
        ( cd "$JCLS_DIR" && javac "${BASE_NO_EXT}.java" )
        cat > "$OUT_ABS" <<EOF
#!/usr/bin/env bash
exec java -XX:+UseSerialGC -Xss256k -Xms8m -Xmx32m \
  -XX:CompressedClassSpaceSize=16m -XX:MaxMetaspaceSize=32m -XX:ReservedCodeCacheSize=8m \
  -cp "$JCLS_DIR" "$BASE_NO_EXT" "\$(basename "$OUT_ABS")" "\$@"
EOF
        chmod +x "$OUT_ABS"
        ;;
    *)
        echo "compile.sh: unsupported extension '$EXT' (got file: $SRC)" >&2
        exit 65
        ;;
esac

echo "[compile.sh] built: $OUT_ABS  (from $SRC, lang=$EXT)" >&2
