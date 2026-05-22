#!/usr/bin/env bash
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=/tmp/cj-lim-test
rm -rf "$WORK"
mkdir -p "$WORK"
"$ROOT/scripts/compile.sh" "$ROOT/problems/guess-number/samples/Communication.java" "$WORK/alice"

echo "=== no limit ==="
printf '8 5\n' | "$WORK/alice"

echo "=== as=512MB nproc=512 (like judge after fix) ==="
"$ROOT/scripts/compile.sh" "$ROOT/problems/guess-number/samples/Communication.java" "$WORK/alice"
prlimit --as=536870912 --nproc=512 -- bash -c "printf '8 5\n' | '$WORK/alice'" || echo "FAILED"
