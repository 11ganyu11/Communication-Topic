"""OJ 展示层工具：状态文案、评测输出解析等。"""
from __future__ import annotations

import json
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
_COMM_TRACE_PREFIX = "[cj-trace] "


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


def public_compile_excerpt(raw_output: str | None, *, max_lines: int = 18) -> str:
    """提取可给选手看的编译错误摘要，避免只显示笼统 CE。"""
    text = (raw_output or "").replace("\r\n", "\n").replace("\r", "\n")
    if not text:
        return ""

    marker = "----- stderr -----"
    if marker in text:
        text = text.split(marker, 1)[1]

    lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line:
            continue
        if line.startswith("[run.sh]") or line.startswith("[compile.sh] built:"):
            continue
        lines.append(line)

    if not lines:
        return ""
    if len(lines) > max_lines:
        shown = lines[:max_lines]
        shown.append(f"... 还有 {len(lines) - max_lines} 行已省略")
        lines = shown
    return "\n".join(lines)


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
            current["score_pct"] = pct
            current["score"] = current["full_score"] * pct / 100.0
            current["message"] = (vm.group(3) or "").strip()

    if current is not None:
        cases.append(current)
    return cases


def testcase_failure_summary(testcases: list[dict[str, Any]]) -> str:
    for tc in testcases:
        status = str(tc.get("status") or "")
        if status and status != "AC":
            msg = str(tc.get("message") or STATUS_HINTS.get(status, status)).strip()
            input_name = str(tc.get("input") or "")
            prefix = f"测试点 #{tc.get('index')}"
            if input_name:
                prefix += f"（{input_name}）"
            return f"{prefix}：{status} · {msg}"
    return ""


def _trace_endpoint_label(name: str) -> str:
    key = (name or "").strip().lower()
    if key == "manager":
        return "Manager"
    if key == "alice":
        return "Alice"
    if key == "bob":
        return "Bob"
    return name or "—"


def _trace_endpoint_class(name: str) -> str:
    key = (name or "").strip().lower()
    if key in {"manager", "alice", "bob"}:
        return key
    return "other"


def parse_communication_trace(
    raw_output: str | None,
    *,
    max_events: int = 300,
) -> dict[str, Any]:
    """解析 checkerlib/protocol.hpp 自动输出的通信轨迹。"""
    events: list[dict[str, Any]] = []
    total = 0
    current_test: int | None = None
    current_input = ""

    for raw_line in (raw_output or "").replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw_line.strip()
        hm = _TEST_HEADER_RE.match(line)
        if hm:
            current_test = int(hm.group(1))
            current_input = hm.group(2)
            continue

        if not line.startswith(_COMM_TRACE_PREFIX):
            continue
        total += 1
        if len(events) >= max_events:
            continue

        try:
            data = json.loads(line[len(_COMM_TRACE_PREFIX):])
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue

        direction = str(data.get("direction") or "")
        src = dst = ""
        if "->" in direction:
            src, dst = direction.split("->", 1)
        payload = str(data.get("payload") or "")
        truncated = bool(data.get("truncated"))
        if truncated:
            payload += "..."

        try:
            seq = int(data.get("seq") or total)
        except (TypeError, ValueError):
            seq = total
        try:
            byte_count = int(data.get("bytes") or 0)
        except (TypeError, ValueError):
            byte_count = 0
        try:
            payload_len = int(data.get("payload_len") or len(payload.encode("utf-8")))
        except (TypeError, ValueError):
            payload_len = 0

        events.append({
            "seq": seq,
            "test_index": current_test,
            "test_input": current_input,
            "layer": str(data.get("layer") or "api"),
            "peer": _trace_endpoint_label(str(data.get("peer") or "")),
            "from": _trace_endpoint_label(src),
            "to": _trace_endpoint_label(dst),
            "from_class": _trace_endpoint_class(src),
            "to_class": _trace_endpoint_class(dst),
            "direction": direction,
            "kind": str(data.get("kind") or "line"),
            "bytes": byte_count,
            "payload_len": payload_len,
            "payload": payload,
            "payload_hex": str(data.get("payload_hex") or ""),
            "truncated": truncated,
        })

    groups: list[dict[str, Any]] = []
    group_by_key: dict[int | str, dict[str, Any]] = {}
    for ev in events:
        test_index = ev.get("test_index")
        key: int | str = int(test_index) if test_index else "global"
        if key not in group_by_key:
            if test_index:
                test_input = str(ev.get("test_input") or "")
                label = f"测试点 #{test_index}"
                if test_input:
                    label += f"（{test_input}）"
            else:
                label = "未归属测试点"
            group = {
                "key": key,
                "test_index": test_index,
                "test_input": ev.get("test_input") or "",
                "label": label,
                "events": [],
            }
            group_by_key[key] = group
            groups.append(group)
        group_by_key[key]["events"].append(ev)

    return {
        "events": events,
        "groups": groups,
        "total": total,
        "omitted": max(0, total - len(events)),
        "limit": max_events,
    }


def public_judge_excerpt(raw_output: str | None, *, max_lines: int = 24) -> str:
    """给普通用户看的评测摘要，避免暴露路径、命令行和完整调试日志。"""
    if not raw_output:
        return ""
    lines: list[str] = []
    for raw_line in raw_output.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[Test "):
            lines.append(line)
        elif line.startswith("[metrics]"):
            lines.append(line)
        elif _VERDICT_RE.match(line):
            lines.append(line)
        if len(lines) >= max_lines:
            break
    if len(lines) >= max_lines:
        lines.append("... 其余日志已省略，管理员可查看完整日志")
    return "\n".join(lines)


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


def pagination_items(
    current: int, total: int, *, sibling_count: int = 2
) -> list[int | str]:
    """
    生成分页项：整数为可点击页码，'ellipsis' 表示省略号。
    始终包含第 1 页与最后一页，当前页两侧各 sibling_count 页。
    """
    if total <= 0:
        return []
    if total == 1:
        return [1]
    if total <= 1 + 2 * sibling_count + 2:
        return list(range(1, total + 1))

    pages: set[int] = {1, total}
    pages.update(
        range(
            max(1, current - sibling_count),
            min(total, current + sibling_count) + 1,
        )
    )

    items: list[int | str] = []
    prev = 0
    for p in sorted(pages):
        if prev and p - prev > 1:
            items.append("ellipsis")
        items.append(p)
        prev = p
    return items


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
