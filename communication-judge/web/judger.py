"""
judger.py - 包装 scripts/run.sh，把它当作"评测库"调用
=====================================================

【B 的核心模块】
- 输入：问题目录、选手 alice/bob 源码路径
- 输出：结构化的评测结果 dict
- 实现：subprocess 跑 run.sh，解析最后一行的 verdict

【为什么不直接调 judge 二进制？】
- run.sh 已经处理了编译语言和函数式提交这一层
- 这样 B 不需要知道 compile.sh 的细节

【WSL 用户注意】
- 本模块只能在 Linux/WSL 下工作（要 fork/pipe）
- Windows 直接跑 python app.py 是可以的，但提交评测时会失败并报错
"""
from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Optional
import sys

from oj_util import _VERDICT_RE, normalize_status, parse_resource_maxima


@dataclass
class JudgeResult:
    status: str         # AC / WA / CE / PE / TLE / MLE / RE / ENV
    score: float
    detail: str
    raw_output: str
    elapsed_sec: float
    time_used: float | None = None      # 各测试点用时最大值（秒）
    memory_used_kb: int | None = None   # 各测试点内存最大值（KB）
    sandbox: str = ""                   # isolate / rlimit-only

    def to_dict(self) -> dict:
        return asdict(self)


def _parse_verdict(stdout: str) -> tuple[str, float, str]:
    """从 run.sh 的输出里找最后一行匹配 verdict 的行。"""
    last = None
    for line in stdout.splitlines():
        line = line.strip()
        m = _VERDICT_RE.match(line)
        if m:
            last = m
    if last is None:
        return "RE", 0.0, "no verdict line found in judge output"
    status = normalize_status(last.group(1), float(last.group(2) or 0))
    score = float(last.group(2)) if last.group(2) else 0.0
    detail = last.group(3).strip()
    return status, score, detail


def judge(
    *,
    run_sh: str,
    problem_dir: str,
    alice_src: str,
    bob_src: str,
    test_index: Optional[int] = None,
    timeout_sec: float = 300.0,
    sandbox: bool = True,
    use_json: bool = True,
) -> JudgeResult:
    """
    跑一次评测。注意全部用绝对路径，避免 cwd 歧义。

    参数：
        run_sh       : scripts/run.sh 的绝对路径
        problem_dir  : 题目目录（含 problem.json/checker.cpp/testdata）
        alice_src    : 选手 Alice 源码绝对路径
        bob_src      : 选手 Bob 源码绝对路径
        test_index   : 只跑某一个测试点（1-based），None 表示全部
        timeout_sec  : run.sh 整体超时；超过则杀掉
    """
    root = Path(run_sh).resolve().parent.parent
    service_py = root / "scripts" / "cj_service.py"
    t0 = time.monotonic()
    try:
        if use_json and service_py.is_file():
            import json as _json

            req = {
                "problem_dir": str(Path(problem_dir).resolve()),
                "alice_src": str(Path(alice_src).resolve()),
                "bob_src": str(Path(bob_src).resolve()),
                "test_index": test_index,
                "sandbox": sandbox,
            }
            env = os.environ.copy()
            if not sandbox:
                env["CJ_SANDBOX"] = "0"
            proc = subprocess.run(
                [sys.executable, str(service_py), "--json"],
                input=_json.dumps(req),
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                check=False,
                env=env,
            )
            elapsed = time.monotonic() - t0
            if proc.returncode == 0 and proc.stdout.strip():
                try:
                    data = _json.loads(proc.stdout)
                    max_time, max_mem = None, None
                    for tc in data.get("testcases") or []:
                        if tc.get("time_sec") is not None:
                            max_time = (
                                tc["time_sec"]
                                if max_time is None
                                else max(max_time, tc["time_sec"])
                            )
                        if tc.get("memory_kb") is not None:
                            max_mem = (
                                tc["memory_kb"]
                                if max_mem is None
                                else max(max_mem, tc["memory_kb"])
                            )
                    return JudgeResult(
                        status=data.get("status", "RE"),
                        score=float(data.get("score", 0)),
                        detail=data.get("detail", ""),
                        raw_output=data.get("raw_log", "") + (proc.stderr or ""),
                        elapsed_sec=float(data.get("elapsed_sec", elapsed)),
                        time_used=max_time,
                        memory_used_kb=max_mem,
                        sandbox=str(data.get("sandbox") or ""),
                    )
                except _json.JSONDecodeError:
                    pass
            combined = (proc.stdout or "") + "\n----- stderr -----\n" + (proc.stderr or "")
        else:
            cmd = ["bash", run_sh, problem_dir, alice_src, bob_src]
            if test_index is not None:
                cmd.append(str(test_index))
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                check=False,
            )
            elapsed = time.monotonic() - t0
            combined = (proc.stdout or "") + "\n----- stderr -----\n" + (proc.stderr or "")
    except FileNotFoundError:
        return JudgeResult(
            status="ENV", score=0,
            detail="bash 或 run.sh 不存在。Windows 上请用 WSL2 运行。",
            raw_output="", elapsed_sec=time.monotonic() - t0,
        )
    except subprocess.TimeoutExpired as e:
        return JudgeResult(
            status="TLE", score=0,
            detail=f"run.sh wall-clock timeout (>{timeout_sec}s)",
            raw_output=(e.stdout or "") + (e.stderr or ""),
            elapsed_sec=time.monotonic() - t0,
        )

    status, score, detail = _parse_verdict(proc.stdout or "")
    max_time, max_mem = parse_resource_maxima(combined)
    return JudgeResult(
        status=status,
        score=score,
        detail=detail,
        raw_output=combined,
        elapsed_sec=elapsed,
        time_used=max_time,
        memory_used_kb=max_mem,
    )


# ---------- 提供命令行调用，方便单独 debug ----------
if __name__ == "__main__":
    import argparse, json, sys

    p = argparse.ArgumentParser()
    p.add_argument("--run-sh", required=True)
    p.add_argument("--problem", required=True)
    p.add_argument("--alice", required=True)
    p.add_argument("--bob", required=True)
    p.add_argument("--test-index", type=int, default=None)
    args = p.parse_args()

    r = judge(
        run_sh=args.run_sh,
        problem_dir=args.problem,
        alice_src=args.alice,
        bob_src=args.bob,
        test_index=args.test_index,
    )
    json.dump(r.to_dict(), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
