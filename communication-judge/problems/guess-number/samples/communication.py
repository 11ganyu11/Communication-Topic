#!/usr/bin/env python3
# communication.py - 合并版示例选手代码（Python）
import math
import os
import sys


def alice_main() -> None:
    n, x = map(int, sys.stdin.readline().split())
    max_bits = 0 if n <= 1 else math.ceil(math.log2(n))
    for i in range(max_bits - 1, -1, -1):
        print("BIT", (x >> i) & 1, flush=True)
    print("DONE", flush=True)


def bob_main() -> None:
    _n, _max_bits = map(int, sys.stdin.readline().split())
    x = 0
    for raw in sys.stdin:
        s = raw.rstrip("\r\n")
        if s == "DONE":
            break
        if s.startswith("BIT ") and len(s) == 5 and s[4] in "01":
            x = (x << 1) | int(s[4])
    print("GUESS", x, flush=True)


if __name__ == "__main__":
    exe = os.path.basename(sys.argv[0]).lower()
    if "bob" in exe:
        bob_main()
    else:
        alice_main()
