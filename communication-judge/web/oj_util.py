"""OJ 展示层工具：状态文案、评测输出解析等。"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

_VERDICT_RE = re.compile(r"^(AC|WA|CE|PE|TLE|MLE|RE|IE)\s+([\d.]+)?\s*(.*)$")

STATUS_LABELS: dict[str, str] = {
    "AC": "通过",
    "WA": "答案错误",
    "CE": "编译错误",
    "PE": "格式错误",
    "RE": "运行错误",
    "TLE": "超时",
    "MLE": "内存超限",
    "ENV": "环境错误",
    "PENDING": "等待中",
    "JUDGING": "评测中",
}

STATUS_HINTS: dict[str, str] = {
    "AC": "恭喜，已通过本题全部测试点。",
    "WA": "输出或交互结果不符合要求，请检查 Alice/Bob 的通信逻辑。",
    "CE": "源码未能成功编译，请检查语法与头文件。",
    "PE": "输出格式不符合题目约定。",
    "RE": "程序在运行过程中异常退出。",
    "TLE": "程序运行超出时间限制。",
    "MLE": "程序运行超出内存限制。",
    "ENV": "评测环境不可用，请确认在 WSL/Linux 下运行评测服务。",
    "PENDING": "提交已收到，等待评测。",
    "JUDGING": "正在评测，请稍候刷新页面。",
}

STATUS_BADGE_CLASS: dict[str, str] = {
    "AC": "success",
    "WA": "danger",
    "CE": "danger",
    "PE": "warning",
    "TLE": "warning",
    "MLE": "warning",
    "RE": "danger",
    "ENV": "secondary",
    "PENDING": "info",
    "JUDGING": "info",
}

# 模板中 verdict-{{ status|lower }} 用，与 QOJ 配色一致
STATUS_VERDICT_CLASS: dict[str, str] = {
    "AC": "ac",
    "WA": "wa",
    "CE": "ce",
    "PE": "pe",
    "TLE": "tle",
    "MLE": "mle",
    "RE": "re",
    "ENV": "env",
    "PENDING": "pending",
    "JUDGING": "judging",
}

_TEST_HEADER_RE = re.compile(
    r"^\[Test (\d+)\]\s+input=(\S+)\s+full_score=([\d.]+)\s*$"
)
_METRICS_RE = re.compile(
    r"\[metrics\]\s+time_sec=([\d.eE+-]+)\s+memory_kb=(\d+)",
    re.IGNORECASE,
)


def normalize_status(status: str, score: float = 0.0) -> str:
    """将历史/非标准状态映射为 OJ 标准状态。"""
    s = (status or "").strip().upper()
    if s == "IE":
        return "WA" if score > 0 else "RE"
    return status if s in STATUS_LABELS else "RE"


def parse_resource_maxima(raw_output: str) -> tuple[float | None, int | None]:
    """从评测日志中取各测试点 [metrics] 行的用时、内存最大值。"""
    max_time = 0.0
    max_mem = 0
    found = False
    for line in (raw_output or "").splitlines():
        m = _METRICS_RE.search(line.strip())
        if not m:
            continue
        try:
            t = float(m.group(1))
            mem = int(m.group(2))
        except ValueError:
            continue
        max_time = max(max_time, t)
        max_mem = max(max_mem, mem)
        found = True
    if not found:
        return None, None
    return max_time, max_mem


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


def status_badge_class(status: str) -> str:
    return STATUS_BADGE_CLASS.get(status, "secondary")


def public_result_message(status: str, detail: str | None) -> str:
    """面向选手的评测说明（不暴露过长编译日志）。"""
    detail = (detail or "").strip()
    if status in ("CE", "RE", "ENV"):
        if detail and len(detail) <= 200 and "\n" not in detail:
            return f"{STATUS_HINTS.get(status, detail)}（{detail}）"
        return STATUS_HINTS.get(status, detail or "评测未通过。")
    if status == "WA" and detail:
        return detail if len(detail) <= 300 else STATUS_HINTS["WA"]
    return STATUS_HINTS.get(status, detail or "")


def parse_testcase_results(raw_output: str) -> list[dict[str, Any]]:
    """从 run.sh / judge 的 stdout 解析各测试点结果。"""
    cases: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for line in (raw_output or "").splitlines():
        hm = _TEST_HEADER_RE.match(line.strip())
        if hm:
            if current is not None:
                cases.append(current)
            current = {
                "index": int(hm.group(1)),
                "input": hm.group(2),
                "full_score": float(hm.group(3)),
                "status": "",
                "score": 0.0,
                "message": "",
            }
            continue

        if current is None:
            continue

        mm = _METRICS_RE.search(line.strip())
        if mm and current is not None:
            current["time_sec"] = float(mm.group(1))
            current["memory_kb"] = int(mm.group(2))
            continue

        vm = _VERDICT_RE.match(line.strip())
        if vm:
            pct = float(vm.group(2) or 0)
            current["status"] = normalize_status(vm.group(1), pct)
            current["score"] = 100.0 if current["status"] == "AC" else -100.0
            current["message"] = (vm.group(3) or "").strip()

    if current is not None:
        cases.append(current)
    return cases


LANG_FROM_EXT: dict[str, str] = {
    "cpp": "C++",
    "cc": "C++",
    "cxx": "C++",
    "c": "C",
    "py": "Python",
    "java": "Java",
}


def language_from_filename(filename: str) -> str:
    if not filename or "." not in filename:
        return "—"
    ext = filename.rsplit(".", 1)[-1].lower()
    return LANG_FROM_EXT.get(ext, ext.upper())


def format_file_size(size: int | None) -> str:
    if size is None or size < 0:
        return "—"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 / 1024:.2f} MB"


def _trim_number(text: str) -> str:
    return text.rstrip("0").rstrip(".") if "." in text else text


def format_time_used(sec: float | None) -> str:
    if sec is None or sec < 0:
        return "—"
    if sec < 1:
        ms = sec * 1000
        if ms == 0:
            return "0 ms"
        if ms < 1:
            return "<1 ms"
        return f"{ms:.0f} ms"
    return f"{_trim_number(f'{sec:.2f}')} s"


def format_memory_used(kb: int | None, problem_limit_mb: int | None = None) -> str:
    del problem_limit_mb  # 仅展示实测峰值
    if kb is None or kb < 0:
        return "—"
    return f"{kb} KB"


def format_time(value: Any) -> str:
    """将 SQLite 时间格式化为更易读的本地时间字符串。"""
    if value is None:
        return "—"
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).replace("T", " ").split(".")[0]
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return str(value)
    return dt.strftime("%Y-%m-%d %H:%M:%S")
