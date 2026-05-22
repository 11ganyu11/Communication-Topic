#!/usr/bin/env bash
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
for p in relay-bit compare-two min-of-two sum-small; do
    echo "=== $p ==="
    out=$("$ROOT/scripts/run.sh" "$ROOT/problems/$p" \
        "$ROOT/problems/$p/samples/communication.cpp" \
        "$ROOT/problems/$p/samples/communication.cpp" 1)
    echo "$out" | tail -3
    if ! echo "$out" | grep -qE '^AC '; then
        echo "FAIL: $p expected AC" >&2
        exit 1
    fi
done
