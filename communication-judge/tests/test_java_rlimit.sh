#!/usr/bin/env bash
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=/tmp/cj-lim-test
rm -rf "$WORK"
mkdir -p "$WORK"
JAVA_SRC="$WORK/Communication.java"
cat > "$JAVA_SRC" <<'EOF'
public class Communication {
    public static void main(String[] args) throws Exception {
        java.io.BufferedReader br = new java.io.BufferedReader(new java.io.InputStreamReader(System.in));
        String line = br.readLine();
        if (line != null) System.out.println(line.trim());
    }
}
EOF
"$ROOT/scripts/compile.sh" "$JAVA_SRC" "$WORK/alice"

echo "=== no limit ==="
printf '8 5\n' | "$WORK/alice"

echo "=== as=512MB nproc=512 (like judge after fix) ==="
"$ROOT/scripts/compile.sh" "$JAVA_SRC" "$WORK/alice"
prlimit --as=536870912 --nproc=512 -- bash -c "printf '8 5\n' | '$WORK/alice'" || echo "FAILED"
