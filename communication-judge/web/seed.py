"""
seed.py - 把仓库自带题目批量录入 SQLite
====================================
用法（在 web/ 目录、已激活 venv）：
    python seed.py
"""
from __future__ import annotations

from pathlib import Path

from app import create_app
from models import open_db


# 旧演示题太弱，保留文件但从网页题库中移除。
LEGACY_PROBLEM_DIRS = {"relay-bit", "compare-two", "min-of-two", "sum-small"}

PROBLEM_TAGS = {
    "guess-number": ("二进制", "基础通信"),
    "one-diff-position": ("函数式", "哈希"),
    "private-index": ("信息传递", "位运算"),
    "hamming-distance": ("位运算", "计数"),
    "set-intersection": ("集合", "计数"),
    "threshold-sum": ("二进制", "比较"),
}


# (problem_dir, title, statement, time_limit, memory_limit)
# 题面统一五个 ## 标题；进程题共用提交与通信说明

_NOTE_IO = """- 提交一份源码，实现 Alice、Bob 两端；按运行文件名区分 `alice` / `bob`。
- 通信：每行 `BIT 0` 或 `BIT 1`，结束发 `DONE`；**每条消息后 flush**。"""

PROBLEMS = [
    (
        "guess-number",
        "猜数字",
        """## 题目背景

Alice 知道秘密数 x，Bob 只知道上限 N。两人通信后，Bob 需猜出 x。

## 题目描述

Alice 将 x 传给 Bob，Bob 输出 y。通过当且仅当 y = x。

数据范围：2 ≤ N ≤ 10^6，0 ≤ x < N。通信上限 max_bits = ⌈log₂ N⌉ 条 BIT。

## 输入格式

**Alice**（一行）：`N x`

**Bob**：首行 `N max_bits`，随后读 Alice 的 BIT 流至 `DONE`

## 输出格式

**Alice**：按 x 二进制高位在前发送 BIT，最后 `DONE`

**Bob**（一行）：`GUESS y`

## 说明

""" + _NOTE_IO + """
- 超量通信、格式错误或 y ≠ x 判错。""",
        1.0,
        512,
    ),
    (
        "one-diff-position",
        "唯一不同位置",
        """## 题目背景

给定等长 01 串 S、T（下标从 1 开始），至多有一处不同。Alice 只知 S，Bob 只知 T。

## 题目描述

Alice 传整数 X（0 ≤ X < 2^20）给 Bob。Bob 返回 P：S = T 时 P = 0，否则 P 为唯一差异位置。

数据范围：1 ≤ |S| ≤ 10^6，字符仅 `0`/`1`。

## 输入格式

评测器调用函数，无标准输入输出：

- `Alice(S)`：参数为串 S
- `Bob(T, X)`：参数为串 T 与 X

## 输出格式

- Alice 返回 X ∈ [0, 2^20)
- Bob 返回 P ∈ [0, |T|]（P = 0 表示相等，否则为 1-indexed 差异下标）

## 说明

- 仅 **C++**，一份源码实现 `int Alice(std::string S)` 与 `int Bob(std::string T, int X)`，**不写 main**。
- 两进程运行，禁止用全局变量等方式传信息。
- 返回值越界或 P 错误判错。""",
        2.0,
        512,
    ),
    (
        "private-index",
        "私有下标查询",
        """## 题目背景

Alice 持有 01 串 s，Bob 只知下标 k，看不到整串 s。

## 题目描述

Alice 通信后，Bob 输出 s[k]（0 或 1）。

数据范围：1 ≤ n ≤ 32，0 ≤ k < n。至多 n 条 BIT + `DONE`。

## 输入格式

**Alice**（一行）：`n s`

**Bob**：首行 `n k max_bits`（本题 max_bits = n），随后 BIT 流至 `DONE`

## 输出格式

**Alice**：按 s[0]…s[n−1] 发 BIT，最后 `DONE`

**Bob**（一行）：`ANSWER v`，v ∈ {0, 1}

## 说明

""" + _NOTE_IO + """
- v ≠ s[k]、格式错误或超量通信判错。""",
        1.0,
        512,
    ),
    (
        "hamming-distance",
        "两串汉明距离",
        """## 题目背景

Alice 持有 01 串 a，Bob 持有等长串 b，互不知对方串。

## 题目描述

**汉明距离**为对应位不同的个数。Bob 输出 a 与 b 的汉明距离 d。

数据范围：1 ≤ n ≤ 32。至多 n 条 BIT + `DONE`。

## 输入格式

**Alice**（一行）：`n a`

**Bob**：首行 `n b max_bits`，随后 BIT 流至 `DONE`

## 输出格式

**Alice**：按 a 各位发 BIT，最后 `DONE`

**Bob**（一行）：`DIST d`

## 说明

""" + _NOTE_IO + """
- d 错误、格式错误或超量通信判错。""",
        1.0,
        512,
    ),
    (
        "set-intersection",
        "集合交集大小",
        """## 题目背景

01 串表示集合：s[i]=1 表示元素 i 在集合中（下标从 0）。Alice 持 a，Bob 持 b。

## 题目描述

Bob 输出两集合交集大小 |A ∩ B|。

数据范围：1 ≤ n ≤ 32。至多 n 条 BIT + `DONE`。

## 输入格式

**Alice**（一行）：`n a`

**Bob**：首行 `n b max_bits`，随后 BIT 流至 `DONE`

## 输出格式

**Alice**：按 a 各位发 BIT，最后 `DONE`

**Bob**（一行）：`INTER c`

## 说明

""" + _NOTE_IO + """
- c 错误、格式错误或超量通信判错。""",
        1.0,
        512,
    ),
    (
        "threshold-sum",
        "阈值求和判断",
        """## 题目背景

Alice 知 x，Bob 知 y 与阈值 T，互不知对方数值。

## 题目描述

Bob 判断 x + y ≥ T：成立输出 `GE 1`，否则 `GE 0`。

数据范围：0 ≤ max_value ≤ 1023，0 ≤ x, y ≤ max_value，0 ≤ T ≤ 2·max_value。通信位数由 max_value 决定。

## 输入格式

**Alice**（一行）：`max_value x`

**Bob**：首行 `max_value y threshold max_bits`，随后 BIT 流至 `DONE`

## 输出格式

**Alice**：按 x 二进制高位在前发 BIT，最后 `DONE`

**Bob**（一行）：`GE 0` 或 `GE 1`

## 说明

""" + _NOTE_IO + """
- 答案与 x+y、T 关系不符、格式错误或超量通信判错。""",
        1.0,
        512,
    ),
]


def main() -> None:
    app = create_app()
    db_path = app.config["DB_PATH"]
    problems_dir = Path(app.config["PROBLEMS_DIR"])

    added = 0
    updated = 0
    skipped = 0
    removed = 0
    with open_db(db_path) as conn:
        for problem_dir in sorted(LEGACY_PROBLEM_DIRS):
            cur = conn.execute("DELETE FROM problems WHERE problem_dir = ?", (problem_dir,))
            if cur.rowcount:
                print(f"[移除旧题] {problem_dir}")
                removed += cur.rowcount

        for problem_dir, title, statement, tl, ml in PROBLEMS:
            if not (problems_dir / problem_dir).is_dir():
                print(f"[跳过] 目录不存在: {problem_dir}")
                skipped += 1
                continue
            row = conn.execute(
                "SELECT id FROM problems WHERE problem_dir = ?", (problem_dir,)
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE problems SET title = ?, statement = ?, protocol_doc = ?, "
                    "time_limit = ?, memory_limit = ?, tags = ?, visibility = 'published' "
                    "WHERE problem_dir = ?",
                    (
                        title, statement, "", tl, ml,
                        ", ".join(PROBLEM_TAGS.get(problem_dir, ())),
                        problem_dir,
                    ),
                )
                print(f"[更新] {title} (id={row['id']})")
                updated += 1
                continue
            cur = conn.execute(
                "INSERT INTO problems (title, statement, protocol_doc, problem_dir, "
                "time_limit, memory_limit, tags, visibility) VALUES (?, ?, ?, ?, ?, ?, ?, 'published')",
                (
                    title, statement, "", problem_dir, tl, ml,
                    ", ".join(PROBLEM_TAGS.get(problem_dir, ())),
                ),
            )
            print(f"[新增] {title} (id={cur.lastrowid})")
            added += 1

    print(f"\n完成：新增 {added} 道，更新 {updated} 道，跳过 {skipped} 道，移除旧题 {removed} 道。")


if __name__ == "__main__":
    main()
