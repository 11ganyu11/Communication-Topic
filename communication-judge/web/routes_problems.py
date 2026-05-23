"""
routes_problems.py - 角色 A 负责的路由
=====================================

【你的任务（A）】
- GET  /             首页（题目列表）
- GET  /problem/<id> 题目详情
- GET  /problem/new  录入新题（表单）
- POST /problem/new  录入新题（提交处理）
- POST /problem/<id>/delete  删除题目（需二次确认）
- GET/POST /problem/<id>/edit  编辑题目（管理员）

【接口契约（不要随便改）】
- 数据库表 problems 由你维护
- problems/<problem_dir>/ 目录由你管理：
    必须包含 checker.cpp、problem.json、testdata/*.in
- 可读 submissions 表统计通过/提交人数（展示用）

【可以扩展的功能（标了 TODO 的地方）】
- 题目分类、标签
- 题面用 Markdown 渲染（现在是纯文本）
- 出题人上传多个测试点
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import datetime, time
from pathlib import Path

from flask import (
    Blueprint, current_app, flash, jsonify, redirect, render_template, request,
    url_for,
)
from werkzeug.utils import secure_filename
from auth_util import admin_required, is_admin
from judger import judge
from markdown_util import render_markdown
from models import get_db
from oj_stats import (
    DIFFICULTY_OPTIONS,
    pass_rate,
)
from judge_queue import enqueue_submission
from oj_util import (
    normalize_status,
    pagination_items,
    parse_communication_trace,
    parse_testcase_results,
)


bp_problems = Blueprint("problems", __name__)

PER_PAGE_OPTIONS = (10, 20, 50)
DEFAULT_PER_PAGE = 20
SORT_ORDERS = ("asc", "desc")
SUBMISSION_MODELS = ("process_io", "cpp_functions")
HEADER_FILENAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(h|hpp)$")
TAG_SPLIT_RE = re.compile(r"[,，;；\s]+")
PROBLEM_STATUS_FILTERS = ("",)
PROBLEM_STATUS_LABELS = {
    "": "全部状态",
}
PROBLEM_VISIBILITY_OPTIONS = ("draft", "published", "hidden")
PROBLEM_VISIBILITY_LABELS = {
    "draft": "草稿",
    "published": "已发布",
    "hidden": "隐藏",
}
SELFTEST_ALLOWED_EXTS = {"cpp", "cc", "cxx", "c", "py", "java"}
SELFTEST_CPP_EXTS = {"cpp", "cc", "cxx"}
SELFTEST_MAX_PASTE_BYTES = 256 * 1024
DEFAULT_CHECKER_TEMPLATE = """#include "checkerlib.hpp"

int main(int argc, char** argv) {
    cj::Checker ck(argc, argv);

    auto [n, expected] = ck.input().read<int, long long>();
    ck.require_input(n > 0, "n must be positive");

    ck.max_messages((long long)n * 2 + 10).timeout_ms(1200);
    ck.alice().send(n);
    ck.bob().send(n);

    int bits = ck.relay_bits("alice", "bob", n);
    long long got = ck.bob().expect_int_after("ANSWER");
    ck.require_eq(got, expected, "wrong ANSWER");

ck.ac("bits=" + std::to_string(bits));
}
"""


def _parse_per_page() -> int:
    raw = request.args.get("per_page", DEFAULT_PER_PAGE, type=int)
    return raw if raw in PER_PAGE_OPTIONS else DEFAULT_PER_PAGE


def _parse_search_query() -> str:
    return (request.args.get("q") or "").strip()[:200]


def _parse_sort_order() -> str:
    raw = (request.args.get("sort") or "asc").lower()
    return raw if raw in SORT_ORDERS else "asc"


def _parse_difficulty_filter() -> str:
    raw = (request.args.get("difficulty") or "").strip()
    return raw if raw in DIFFICULTY_OPTIONS else ""


def _parse_status_filter() -> str:
    raw = (request.args.get("status") or "").strip().lower()
    return raw if raw in PROBLEM_STATUS_FILTERS else ""


def _parse_tag_filter() -> str:
    return (request.args.get("tag") or "").strip()[:60]


def _parse_visibility_filter() -> str:
    raw = (request.args.get("visibility") or "").strip().lower()
    return raw if raw in PROBLEM_VISIBILITY_OPTIONS else ""


def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _normalize_tags(text: str | list | tuple | None) -> list[str]:
    if text is None:
        raw_tags: list[str] = []
    elif isinstance(text, str):
        raw_tags = TAG_SPLIT_RE.split(text)
    else:
        raw_tags = []
        for x in text:
            raw_tags.extend(TAG_SPLIT_RE.split(str(x)))

    tags: list[str] = []
    seen: set[str] = set()
    for raw in raw_tags:
        tag = str(raw).strip()
        if not tag:
            continue
        tag = tag[:30]
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        tags.append(tag)
        if len(tags) >= 12:
            break
    return tags


def _tags_text(tags: list[str]) -> str:
    return ", ".join(tags)


def _tags_for_problem(problem: dict) -> list[str]:
    return _normalize_tags(problem.get("tags") or "")


def _available_tags(db, *, include_unpublished: bool = False) -> list[str]:
    visibility_sql = "" if include_unpublished else " AND visibility = 'published'"
    rows = db.execute(
        "SELECT tags FROM problems WHERE COALESCE(tags, '') != ''" + visibility_sql
    ).fetchall()
    seen: set[str] = set()
    tags: list[str] = []
    for row in rows:
        for tag in _normalize_tags(row["tags"]):
            key = tag.casefold()
            if key in seen:
                continue
            seen.add(key)
            tags.append(tag)
    return sorted(tags, key=lambda s: s.casefold())


def _search_sql(
    q: str,
    *,
    difficulty: str = "",
    tag: str = "",
    status: str = "",
    username: str | None = None,
    include_unpublished: bool = False,
    visibility: str = "",
) -> tuple[str, list]:
    """按关键词、难度、标签、个人状态生成题库筛选 SQL。"""
    keywords = [k for k in q.split() if k]
    where: list[str] = []
    params: list[str] = []
    if not keywords:
        pass
    else:
        for kw in keywords:
            pattern = f"%{_like_escape(kw)}%"
            where.append(
                "(title LIKE ? ESCAPE '\\' OR statement LIKE ? ESCAPE '\\' "
                "OR problem_dir LIKE ? ESCAPE '\\' OR tags LIKE ? ESCAPE '\\')"
            )
            params.extend([pattern, pattern, pattern, pattern])

    if difficulty:
        where.append("difficulty = ?")
        params.append(difficulty)

    if tag:
        where.append("tags LIKE ? ESCAPE '\\'")
        params.append(f"%{_like_escape(tag)}%")

    if username and status == "solved":
        where.append(
            "EXISTS (SELECT 1 FROM submissions sx "
            "WHERE sx.problem_id = problems.id AND sx.nickname = ? AND sx.status = 'AC')"
        )
        params.append(username)
    elif username and status == "attempted":
        where.append(
            "EXISTS (SELECT 1 FROM submissions sx "
            "WHERE sx.problem_id = problems.id AND sx.nickname = ?) "
            "AND NOT EXISTS (SELECT 1 FROM submissions sa "
            "WHERE sa.problem_id = problems.id AND sa.nickname = ? AND sa.status = 'AC')"
        )
        params.extend([username, username])
    elif username and status == "todo":
        where.append(
            "NOT EXISTS (SELECT 1 FROM submissions sx "
            "WHERE sx.problem_id = problems.id AND sx.nickname = ?)"
        )
        params.append(username)

    if include_unpublished:
        if visibility:
            where.append("visibility = ?")
            params.append(visibility)
    else:
        where.append("visibility = 'published'")

    if not where:
        return "", []
    return " WHERE " + " AND ".join(where), params


def _display_no_by_id(db, *, include_unpublished: bool = False) -> dict[int, int]:
    visibility_sql = "" if include_unpublished else " WHERE visibility = 'published'"
    rows = db.execute(f"SELECT id FROM problems{visibility_sql} ORDER BY id ASC").fetchall()
    return {row["id"]: i + 1 for i, row in enumerate(rows)}


# ---------------- 工具 ----------------

_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _slugify(s: str) -> str:
    """把任意标题转成只含字母/数字/-/_ 的目录名。"""
    s = _SLUG_RE.sub("-", s.strip().lower())
    s = s.strip("-")
    return s or "problem"


def _submission_stats_by_problem(db) -> dict[int, dict[str, int]]:
    """按题目统计：去重昵称的 AC 人数、提交人数。"""
    stats: dict[int, dict[str, int]] = {}
    rows = db.execute(
        "SELECT problem_id, "
        "COUNT(DISTINCT nickname) AS submit_users, "
        "COUNT(DISTINCT CASE WHEN status = 'AC' THEN nickname END) AS ac_users "
        "FROM submissions GROUP BY problem_id"
    ).fetchall()
    for row in rows:
        stats[int(row["problem_id"])] = {
            "ac_users": int(row["ac_users"] or 0),
            "submit_users": int(row["submit_users"] or 0),
        }
    return stats


def _problem_verdict_counts(db, problem_id: int) -> list[dict]:
    rows = db.execute(
        "SELECT status, score, COUNT(*) AS n FROM submissions "
        "WHERE problem_id = ? GROUP BY status, score",
        (problem_id,),
    ).fetchall()
    counts: dict[str, int] = {}
    for row in rows:
        st = normalize_status(row["status"], float(row["score"] or 0))
        counts[st] = counts.get(st, 0) + int(row["n"] or 0)
    order = ("AC", "WA", "CE", "PE", "RE", "TLE", "MLE", "ENV", "PENDING", "JUDGING")
    return [
        {"status": st, "count": counts[st]}
        for st in order
        if counts.get(st)
    ]


def _problem_fastest_acs(db, problem_id: int) -> list:
    return db.execute(
        "SELECT id, nickname, time_used, memory_used, language, created_at "
        "FROM submissions WHERE problem_id = ? AND status = 'AC' "
        "ORDER BY COALESCE(time_used, 999999999.0) ASC, "
        "COALESCE(memory_used, 999999999) ASC, id ASC LIMIT 8",
        (problem_id,),
    ).fetchall()


def _problem_rejudge_progress(db, problem_id: int) -> dict[str, int]:
    rows = db.execute(
        """
        SELECT j.status, COUNT(*) AS n
        FROM judge_jobs j
        JOIN submissions s ON s.id = j.submission_id
        WHERE s.problem_id = ? AND j.status IN ('queued', 'running', 'failed')
        GROUP BY j.status
        """,
        (problem_id,),
    ).fetchall()
    progress = {row["status"]: int(row["n"] or 0) for row in rows}
    progress["active"] = progress.get("queued", 0) + progress.get("running", 0)
    return progress


def _problem_display_no(
    db, problem_id: int, *, include_unpublished: bool = False
) -> int:
    """按当前题库顺序生成连续展示编号，不暴露数据库自增 id。"""
    if include_unpublished:
        row = db.execute(
            "SELECT COUNT(*) AS cnt FROM problems WHERE id <= ?", (problem_id,)
        ).fetchone()
    else:
        row = db.execute(
            "SELECT COUNT(*) AS cnt FROM problems "
            "WHERE visibility = 'published' AND id <= ?",
            (problem_id,),
        ).fetchone()
    return int(row["cnt"]) if row else 0


def _parse_rejudge_datetime(name: str, *, end_of_day: bool = False) -> tuple[str | None, str | None]:
    raw = (request.form.get(name) or "").strip()
    if not raw:
        return None, None
    try:
        if len(raw) == 10:
            day = datetime.strptime(raw, "%Y-%m-%d").date()
            dt = datetime.combine(day, time.max if end_of_day else time.min)
        else:
            dt = datetime.fromisoformat(raw.replace("T", " "))
    except ValueError:
        return None, "时间范围格式无效"
    return dt.strftime("%Y-%m-%d %H:%M:%S"), None


def _test_blocks_from_zip(upload) -> tuple[list[str], str | None]:
    """从 zip 中读取测试点文本文件，按文件名排序；返回 (blocks, error)。"""
    if upload is None or not upload.filename:
        return [], None
    if not upload.filename.lower().endswith(".zip"):
        return [], "测试点压缩包只支持 .zip 格式"

    try:
        with zipfile.ZipFile(upload.stream) as zf:
            infos = [
                info for info in zf.infolist()
                if not info.is_dir() and not Path(info.filename).name.startswith(".")
            ]
            infos.sort(key=lambda info: info.filename)

            blocks: list[str] = []
            for info in infos:
                # 避免把压缩包内路径解压到磁盘；这里只读取内容。
                raw = zf.read(info)
                if b"\x00" in raw:
                    return [], f"测试点文件 {info.filename} 看起来不是文本文件"
                text = raw.decode("utf-8-sig")
                if text.strip():
                    blocks.append(text.rstrip("\r\n"))
    except UnicodeDecodeError:
        return [], "测试点文件必须是 UTF-8 文本"
    except zipfile.BadZipFile:
        return [], "测试点压缩包无法读取，请确认是有效的 .zip 文件"
    except OSError as exc:
        return [], f"读取测试点压缩包失败：{exc}"

    if not blocks:
        return [], "测试点压缩包内没有可用的文本测试点"
    return blocks, None


def _problem_root(problem_dir: str) -> Path:
    return Path(current_app.config["PROBLEMS_DIR"]) / problem_dir


def _load_problem_json(problem_root: Path) -> dict:
    pjson = problem_root / "problem.json"
    if not pjson.is_file():
        return {}
    with open(pjson, "r", encoding="utf-8") as f:
        return json.load(f)


def _header_source(problem_root: Path, problem_json: dict) -> tuple[str, str]:
    filename = str(problem_json.get("function_header", {}).get("filename") or "")
    if not filename:
        return "", ""
    path = problem_root / filename
    if not path.is_file():
        return filename, ""
    return filename, path.read_text(encoding="utf-8")


def _protocol_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, indent=2)
    return str(value)


def _protocol_defaults(problem: dict | None = None, problem_json: dict | None = None) -> dict:
    problem = problem or {}
    protocol = (problem_json or {}).get("protocol") or {}
    if not isinstance(protocol, dict):
        protocol = {}
    return {
        "protocol_mode_default": _protocol_text(protocol.get("mode")),
        "protocol_doc_default": (
            problem.get("protocol_doc")
            or _protocol_text(protocol.get("description"))
            or ""
        ),
        "role_description_default": _protocol_text(
            protocol.get("roles") or protocol.get("role_description")
        ),
        "communication_format_default": _protocol_text(
            protocol.get("communication_format")
            or protocol.get("format")
            or protocol.get("alice_to_bob")
        ),
        "message_format_default": _protocol_text(
            protocol.get("message_format") or protocol.get("messages")
        ),
        "legacy_protocol": {
            k: v
            for k, v in protocol.items()
            if k
            not in {
                "mode",
                "description",
                "roles",
                "role_description",
                "communication_format",
                "format",
                "message_format",
                "messages",
            }
        },
    }


def _protocol_from_fields(fields: dict, prev_json: dict | None = None) -> dict:
    prev = (prev_json or {}).get("protocol") or {}
    protocol = dict(prev) if isinstance(prev, dict) else {}
    mappings = {
        "mode": fields.get("protocol_mode", ""),
        "description": fields.get("protocol_doc", ""),
        "roles": fields.get("role_description", ""),
        "communication_format": fields.get("communication_format", ""),
        "message_format": fields.get("message_format", ""),
    }
    for key, value in mappings.items():
        value = (value or "").strip()
        if value:
            protocol[key] = value
        else:
            protocol.pop(key, None)
    return protocol


def _normalize_samples(samples: list[dict]) -> list[dict]:
    normalized: list[dict] = []
    for sample in samples:
        sample_input = str(sample.get("input") or "").rstrip()
        sample_output = str(sample.get("output") or "").rstrip()
        if sample_input or sample_output:
            normalized.append({"input": sample_input, "output": sample_output})
    return normalized


def _samples_from_json(text: str | None, sample_input: str = "", sample_output: str = "") -> list[dict]:
    samples: list[dict] = []
    if text:
        try:
            raw = json.loads(text)
            if isinstance(raw, list):
                samples = [
                    {"input": item.get("input", ""), "output": item.get("output", "")}
                    for item in raw
                    if isinstance(item, dict)
                ]
        except json.JSONDecodeError:
            samples = []
    samples = _normalize_samples(samples)
    if not samples and (sample_input or sample_output):
        samples = _normalize_samples([{"input": sample_input, "output": sample_output}])
    return samples


def _samples_for_problem(problem: dict) -> list[dict]:
    return _samples_from_json(
        problem.get("samples_json"),
        problem.get("sample_input") or "",
        problem.get("sample_output") or "",
    )


def _parse_samples_form() -> list[dict]:
    inputs = request.form.getlist("sample_input[]")
    outputs = request.form.getlist("sample_output[]")
    count = max(len(inputs), len(outputs))
    samples: list[dict] = []
    for i in range(count):
        samples.append({
            "input": (inputs[i] if i < len(inputs) else "").rstrip(),
            "output": (outputs[i] if i < len(outputs) else "").rstrip(),
        })
    # 兼容旧表单字段
    if not samples:
        samples.append({
            "input": (request.form.get("sample_input") or "").rstrip(),
            "output": (request.form.get("sample_output") or "").rstrip(),
        })
    return _normalize_samples(samples)


def _first_sample(samples: list[dict]) -> tuple[str, str]:
    if not samples:
        return "", ""
    return samples[0].get("input", ""), samples[0].get("output", "")


def _read_testdata_blocks(testdata_dir: Path) -> list[str]:
    blocks: list[str] = []
    for path in _sorted_testdata_files(testdata_dir):
        text = path.read_text(encoding="utf-8")
        if text.strip():
            blocks.append(text.rstrip("\r\n"))
    return blocks


def _sorted_testdata_files(testdata_dir: Path) -> list[Path]:
    def key(path: Path):
        try:
            return (0, int(path.stem), path.name)
        except ValueError:
            return (1, path.name)

    return sorted(testdata_dir.glob("*.in"), key=key)


def _default_test_scores(count: int) -> list[float]:
    if count <= 0:
        return []
    each = round(100.0 / count, 4)
    scores = [each for _ in range(count)]
    # Keep the visible total exactly 100 when possible.
    scores[-1] = round(100.0 - sum(scores[:-1]), 4)
    return scores


def _testcase_scores(problem_json: dict, count: int) -> list[float]:
    scores: list[float] = []
    for item in problem_json.get("testcases") or []:
        try:
            scores.append(float(item.get("score", 0)))
        except (TypeError, ValueError, AttributeError):
            scores.append(0.0)
    if len(scores) != count:
        return _default_test_scores(count)
    return scores


def _testcase_items(testdata_dir: Path, problem_json: dict | None = None) -> list[dict]:
    problem_json = problem_json or _load_problem_json(testdata_dir.parent)
    paths = _sorted_testdata_files(testdata_dir)
    scores = _testcase_scores(problem_json, len(paths))
    items: list[dict] = []
    for idx, path in enumerate(paths, start=1):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            text = ""
        preview = text.strip().replace("\r\n", "\n").replace("\r", "\n")
        lines = preview.splitlines()
        if len(lines) > 3:
            preview = "\n".join(lines[:3]) + "\n..."
        elif not preview:
            preview = "（空测试点）"
        items.append({
            "index": idx,
            "filename": path.name,
            "size": path.stat().st_size if path.exists() else 0,
            "preview": preview,
            "score": scores[idx - 1] if idx - 1 < len(scores) else 0.0,
        })
    return items


def _source_ext(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _selftest_source_candidates(problem_root: Path) -> list[dict]:
    samples_dir = problem_root / "samples"
    if not samples_dir.is_dir():
        return []

    def sort_key(path: Path):
        name = path.name.casefold()
        stem = path.stem.casefold()
        priority = 30
        if stem == "communication":
            priority = 0
        elif stem == "alice":
            priority = 1
        elif stem == "bob":
            priority = 2
        elif name.startswith("good") or name.startswith("ok"):
            priority = 3
        elif name.startswith("bad") or name.startswith("wrong"):
            priority = 20
        return (priority, str(path.relative_to(samples_dir)).casefold())

    candidates: list[dict] = []
    for path in sorted(samples_dir.rglob("*"), key=sort_key):
        if not path.is_file():
            continue
        ext = _source_ext(path.name)
        if ext not in SELFTEST_ALLOWED_EXTS:
            continue
        rel = path.relative_to(problem_root).as_posix()
        candidates.append({
            "rel": rel,
            "name": path.name,
            "path": path,
            "ext": ext,
            "language": {
                "cpp": "C++",
                "cc": "C++",
                "cxx": "C++",
                "c": "C",
                "py": "Python",
                "java": "Java",
            }.get(ext, ext.upper()),
        })
    return candidates


def _pick_selftest_candidate(
    candidates: list[dict],
    *,
    stems: tuple[str, ...],
    cpp_only: bool = False,
) -> str:
    usable = [
        c for c in candidates
        if (not cpp_only or c["ext"] in SELFTEST_CPP_EXTS)
    ]
    if not usable:
        return ""
    for stem in stems:
        for c in usable:
            if Path(c["name"]).stem.casefold() == stem:
                return c["rel"]
    return usable[0]["rel"]


def _default_selftest_form(candidates: list[dict], problem_json: dict) -> dict:
    model = problem_json.get("submission_model", "process_io")
    if model == "cpp_functions":
        alice_sample = _pick_selftest_candidate(
            candidates, stems=("communication", "solution", "alice"), cpp_only=True
        )
        bob_sample = alice_sample
    else:
        alice_sample = _pick_selftest_candidate(
            candidates, stems=("communication", "alice", "solution")
        )
        bob_sample = _pick_selftest_candidate(
            candidates, stems=("communication", "bob", "solution")
        ) or alice_sample

    return {
        "source_mode": "sample" if alice_sample else "paste",
        "alice_sample": alice_sample,
        "bob_sample": bob_sample,
        "alice_filename": "communication.cpp",
        "bob_filename": "communication.cpp",
        "alice_code": "",
        "bob_code": "",
        "test_mode": "official",
        "test_index": "",
        "custom_test_input": "",
        "sandbox": "1",
    }


def _selftest_form_from_request(defaults: dict) -> dict:
    form = dict(defaults)
    for key in (
        "source_mode", "alice_sample", "bob_sample",
        "alice_filename", "bob_filename", "alice_code", "bob_code",
        "test_mode", "test_index", "custom_test_input",
    ):
        form[key] = request.form.get(key, form.get(key, ""))
    form["sandbox"] = "1" if request.form.get("sandbox") == "1" else ""
    return form


def _safe_selftest_filename(raw: str, default: str) -> tuple[str, str | None]:
    name = (raw or "").replace("\\", "/").split("/")[-1].strip()
    name = secure_filename(name) or default
    if "." not in name:
        return name, "源码文件名必须包含扩展名。"
    ext = _source_ext(name)
    if ext not in SELFTEST_ALLOWED_EXTS:
        allowed = ", ".join(sorted(SELFTEST_ALLOWED_EXTS))
        return name, f"不支持的源码扩展名，仅支持：{allowed}"
    return name, None


def _write_selftest_source(
    tmp_root: Path,
    role: str,
    filename: str,
    code: str,
) -> Path:
    role_dir = tmp_root / role
    role_dir.mkdir(parents=True, exist_ok=True)
    path = role_dir / filename
    path.write_text(code.rstrip() + "\n", encoding="utf-8")
    return path


def _prepare_selftest_sources(
    form: dict,
    problem_json: dict,
    candidates: list[dict],
    tmp_root: Path,
) -> tuple[Path | None, Path | None, dict, str | None]:
    model = problem_json.get("submission_model", "process_io")
    source_info = {
        "mode": form.get("source_mode") or "sample",
        "alice": "",
        "bob": "",
        "same_source": False,
    }

    if source_info["mode"] == "sample":
        by_rel = {c["rel"]: c for c in candidates}
        alice_rel = form.get("alice_sample") or ""
        bob_rel = form.get("bob_sample") or alice_rel
        if not alice_rel:
            return None, None, source_info, "请选择 samples/ 中的示例代码，或切换为在线粘贴源码。"
        if alice_rel not in by_rel:
            return None, None, source_info, "Alice 示例代码不存在。"
        if bob_rel not in by_rel:
            return None, None, source_info, "Bob 示例代码不存在。"
        if model == "cpp_functions":
            if by_rel[alice_rel]["ext"] not in SELFTEST_CPP_EXTS:
                return None, None, source_info, "函数式提交只支持 C++ 示例代码。"
            if by_rel[bob_rel]["ext"] not in SELFTEST_CPP_EXTS:
                return None, None, source_info, "函数式提交只支持 C++ 示例代码。"
        source_info["alice"] = alice_rel
        source_info["bob"] = bob_rel
        source_info["same_source"] = alice_rel == bob_rel
        return by_rel[alice_rel]["path"], by_rel[bob_rel]["path"], source_info, None

    if source_info["mode"] != "paste":
        return None, None, source_info, "源码来源无效。"

    alice_code = (form.get("alice_code") or "").rstrip()
    bob_code = (form.get("bob_code") or "").rstrip()
    if not alice_code:
        return None, None, source_info, "请粘贴 Alice 源码；Bob 留空时会复用 Alice 源码。"
    if len(alice_code.encode("utf-8")) > SELFTEST_MAX_PASTE_BYTES:
        return None, None, source_info, "Alice 源码超过 256KB，自测页面只适合短示例。"
    if len(bob_code.encode("utf-8")) > SELFTEST_MAX_PASTE_BYTES:
        return None, None, source_info, "Bob 源码超过 256KB，自测页面只适合短示例。"

    alice_name, err = _safe_selftest_filename(
        form.get("alice_filename") or "", "communication.cpp"
    )
    if err:
        return None, None, source_info, err
    bob_name, err = _safe_selftest_filename(
        form.get("bob_filename") or "", alice_name
    )
    if err:
        return None, None, source_info, err

    if model == "cpp_functions":
        if _source_ext(alice_name) not in SELFTEST_CPP_EXTS:
            return None, None, source_info, "函数式提交只支持 C++ 源码。"
        if bob_code and _source_ext(bob_name) not in SELFTEST_CPP_EXTS:
            return None, None, source_info, "函数式提交只支持 C++ 源码。"

    alice_path = _write_selftest_source(tmp_root, "alice", alice_name, alice_code)
    if bob_code:
        bob_path = _write_selftest_source(tmp_root, "bob", bob_name, bob_code)
        same_source = False
    else:
        bob_path = alice_path
        bob_name = alice_name
        same_source = True

    source_info["alice"] = alice_name
    source_info["bob"] = bob_name
    source_info["same_source"] = same_source
    return alice_path, bob_path, source_info, None


def _selftest_problem_copy(
    problem_root: Path,
    problem_json: dict,
    tmp_root: Path,
    test_input: str,
) -> Path:
    tmp_problem = tmp_root / "problem"
    tmp_problem.mkdir(parents=True, exist_ok=True)

    for path in problem_root.iterdir():
        if path.is_file():
            shutil.copy2(path, tmp_problem / path.name)
    include_dir = problem_root / "include"
    if include_dir.is_dir():
        shutil.copytree(include_dir, tmp_problem / "include")

    testdata_dir = tmp_problem / "testdata"
    testdata_dir.mkdir(parents=True, exist_ok=True)
    (testdata_dir / "selftest.in").write_text(
        test_input.rstrip("\r\n") + "\n", encoding="utf-8"
    )
    copied_json = dict(problem_json)
    copied_json["testcases"] = [{"input": "testdata/selftest.in", "score": 100.0}]
    (tmp_problem / "problem.json").write_text(
        json.dumps(copied_json, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return tmp_problem


def _prepare_selftest_target(
    form: dict,
    problem_root: Path,
    problem_json: dict,
    tmp_root: Path,
) -> tuple[Path | None, int | None, dict, str | None]:
    test_info = {
        "mode": form.get("test_mode") or "official",
        "label": "全部正式测试点",
    }
    testcases = problem_json.get("testcases") or []

    if test_info["mode"] == "custom":
        custom_input = (form.get("custom_test_input") or "").rstrip("\r\n")
        if not custom_input.strip():
            return None, None, test_info, "临时测试点内容不能为空。"
        test_info["label"] = "临时测试点"
        return (
            _selftest_problem_copy(problem_root, problem_json, tmp_root, custom_input),
            None,
            test_info,
            None,
        )

    if test_info["mode"] != "official":
        return None, None, test_info, "测试点来源无效。"
    if not testcases:
        return None, None, test_info, "当前题目还没有测试点，无法运行自测。"

    raw_index = (form.get("test_index") or "").strip()
    if not raw_index:
        return problem_root, None, test_info, None
    try:
        idx = int(raw_index)
    except ValueError:
        return None, None, test_info, "测试点编号必须是整数。"
    if idx < 1 or idx > len(testcases):
        return None, None, test_info, "测试点编号超出范围。"
    tc = testcases[idx - 1]
    test_info["label"] = f"测试点 #{idx}（{tc.get('input', 'unknown')}）"
    return problem_root, idx, test_info, None


def _selftest_result_payload(result, source_info: dict, test_info: dict) -> dict:
    raw_output = result.raw_output or ""
    return {
        "status": normalize_status(result.status, float(result.score or 0)),
        "score": float(result.score or 0),
        "detail": result.detail or "",
        "elapsed_sec": result.elapsed_sec,
        "time_used": result.time_used,
        "memory_used_kb": result.memory_used_kb,
        "sandbox": result.sandbox or "",
        "raw_output": raw_output,
        "testcases": parse_testcase_results(raw_output),
        "communication_trace": parse_communication_trace(raw_output),
        "source": source_info,
        "target": test_info,
    }


def _validation_check(
    status: str,
    title: str,
    detail: str = "",
    *,
    action: str = "",
) -> dict:
    return {
        "status": status,
        "title": title,
        "detail": detail,
        "action": action,
    }


def _validation_summary(checks: list[dict]) -> dict:
    counts = {"pass": 0, "warn": 0, "fail": 0}
    for item in checks:
        status = item.get("status")
        if status in counts:
            counts[status] += 1
    counts["can_publish"] = counts["fail"] == 0
    counts["total"] = len(checks)
    return counts


def _set_problem_json_visibility(problem_root: Path, visibility: str) -> None:
    problem_json = _load_problem_json(problem_root)
    problem_json["visibility"] = visibility
    (problem_root / "problem.json").write_text(
        json.dumps(problem_json, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _compile_checker_for_publish(problem_root: Path) -> tuple[bool, str]:
    checker_path = problem_root / "checker.cpp"
    root = Path(current_app.config["PROJECT_ROOT"])
    with tempfile.TemporaryDirectory(prefix="cj-checker-compile-") as td:
        out = Path(td) / "checker"
        try:
            proc = subprocess.run(
                [
                    "g++", "-O2", "-std=c++17", "-Wall",
                    f"-I{root / 'manager'}",
                    "-o", str(out),
                    str(checker_path),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except FileNotFoundError:
            return False, "找不到 g++，请确认评测环境已安装 C++ 编译器。"
        except subprocess.TimeoutExpired:
            return False, "checker.cpp 编译超过 30 秒。"
    if proc.returncode != 0:
        output = (proc.stderr or proc.stdout or "编译失败").strip()
        lines = output.splitlines()
        if len(lines) > 12:
            output = "\n".join(lines[:12]) + f"\n... 还有 {len(lines) - 12} 行"
        return False, output
    return True, ""


def _publish_validation_problem(fields: dict, base: dict | None = None) -> dict:
    problem = dict(base or {})
    problem.update({
        "title": fields.get("title", ""),
        "statement": fields.get("statement", ""),
        "protocol_doc": fields.get("protocol_doc", ""),
        "time_limit": fields.get("time_limit", 0),
        "memory_limit": fields.get("memory_limit", 0),
        "visibility": fields.get("visibility", "draft"),
    })
    return problem


def _publish_protocol_present(problem: dict, problem_json: dict) -> bool:
    protocol = problem_json.get("protocol") or {}
    if not isinstance(protocol, dict):
        return False
    fields = [
        problem.get("protocol_doc"),
        protocol.get("mode"),
        protocol.get("description"),
        protocol.get("roles"),
        protocol.get("role_description"),
        protocol.get("communication_format"),
        protocol.get("format"),
        protocol.get("message_format"),
        protocol.get("messages"),
        protocol.get("alice_to_bob"),
        protocol.get("alice_input"),
        protocol.get("bob_input"),
        protocol.get("alice_output"),
        protocol.get("bob_output"),
        protocol.get("submission"),
    ]
    return any(str(value or "").strip() for value in fields)


def _validate_problem_json_completeness(problem: dict, problem_json: dict) -> dict:
    if not isinstance(problem_json, dict):
        return _validation_check("fail", "problem.json 完整性", "problem.json 顶层必须是对象。")

    errors: list[str] = []
    warnings: list[str] = []

    title = str(problem_json.get("title") or problem.get("title") or "").strip()
    description = str(
        problem_json.get("description") or problem.get("statement") or ""
    ).strip()
    if not str(problem_json.get("name") or "").strip():
        errors.append("缺少 name")
    if not title:
        errors.append("缺少 title")
    if problem_json.get("type") != "communication":
        errors.append("type 必须为 communication")
    if not description:
        errors.append("缺少 description")

    model = problem_json.get("submission_model", "process_io")
    if model not in SUBMISSION_MODELS:
        errors.append(f"submission_model 无效：{model}")
    elif "submission_model" not in problem_json:
        errors.append("缺少 submission_model")

    protocol = problem_json.get("protocol")
    if not isinstance(protocol, dict) or not _publish_protocol_present(problem, problem_json):
        errors.append("protocol 缺少协议/通信格式说明")

    limits = problem_json.get("limits")
    required_limits = (
        "tl_alice_sec",
        "tl_bob_sec",
        "tl_manager_sec",
        "ml_alice_mb",
        "ml_bob_mb",
        "ml_manager_mb",
    )
    if not isinstance(limits, dict):
        errors.append("缺少 limits")
    else:
        for key in required_limits:
            if key not in limits:
                errors.append(f"limits 缺少 {key}")
                continue
            try:
                value = float(limits[key])
            except (TypeError, ValueError):
                errors.append(f"limits.{key} 不是数字")
                continue
            if value <= 0:
                errors.append(f"limits.{key} 必须为正数")

    testcases = problem_json.get("testcases")
    if not isinstance(testcases, list) or not testcases:
        errors.append("testcases 不能为空")

    if errors:
        detail = "；".join(errors[:10])
        if len(errors) > 10:
            detail += f"；还有 {len(errors) - 10} 项"
        return _validation_check("fail", "problem.json 完整性", detail)
    if warnings:
        return _validation_check(
            "warn", "problem.json 完整性", "；".join(warnings)
        )
    return _validation_check("pass", "problem.json 完整性", "关键字段完整。")


def _run_publish_validation(
    problem: dict,
    problem_root: Path,
    *,
    run_sample: bool = True,
) -> dict:
    checks: list[dict] = []
    problem_json: dict = {}
    can_run_sample = True

    if problem_root.is_dir():
        checks.append(_validation_check("pass", "题目目录", str(problem_root)))
    else:
        checks.append(_validation_check("fail", "题目目录", "题目目录不存在。"))
        can_run_sample = False

    pjson_path = problem_root / "problem.json"
    if pjson_path.is_file():
        try:
            problem_json = _load_problem_json(problem_root)
            checks.append(_validation_check("pass", "problem.json", "JSON 可以正常解析。"))
            checks.append(_validate_problem_json_completeness(problem, problem_json))
        except json.JSONDecodeError as exc:
            checks.append(_validation_check("fail", "problem.json", f"JSON 解析失败：{exc}"))
            can_run_sample = False
            problem_json = {}
    else:
        checks.append(_validation_check("fail", "problem.json", "缺少 problem.json。"))
        can_run_sample = False

    if str(problem.get("title") or "").strip():
        checks.append(_validation_check("pass", "题目标题", "已填写。"))
    else:
        checks.append(_validation_check("fail", "题目标题", "标题不能为空。"))

    statement = str(problem.get("statement") or problem_json.get("description") or "")
    if len(statement.strip()) >= 20:
        checks.append(_validation_check("pass", "题面内容", "已填写。"))
    else:
        checks.append(_validation_check("fail", "题面内容", "题面过短或为空。"))

    if _publish_protocol_present(problem, problem_json):
        checks.append(_validation_check("pass", "交互协议与通信格式", "已填写协议说明。"))
    else:
        checks.append(_validation_check(
            "fail",
            "交互协议与通信格式",
            "发布前必须填写协议、角色模型或通信格式说明。",
        ))

    checker_path = problem_root / "checker.cpp"
    if checker_path.is_file() and checker_path.read_text(
        encoding="utf-8", errors="replace"
    ).strip():
        ok, detail = _compile_checker_for_publish(problem_root)
        if ok:
            checks.append(_validation_check("pass", "checker.cpp 编译", "编译通过。"))
        else:
            checks.append(_validation_check("fail", "checker.cpp 编译", detail))
            can_run_sample = False
    else:
        checks.append(_validation_check("fail", "checker.cpp", "缺少 checker.cpp 或内容为空。"))
        can_run_sample = False

    try:
        time_limit = float(problem.get("time_limit") or 0)
    except (TypeError, ValueError):
        time_limit = 0.0
    try:
        memory_limit = int(problem.get("memory_limit") or 0)
    except (TypeError, ValueError):
        memory_limit = 0
    if time_limit > 0 and memory_limit >= 32:
        checks.append(_validation_check(
            "pass", "资源限制", f"时限 {time_limit:g}s，内存 {memory_limit}MB。"
        ))
    else:
        checks.append(_validation_check("fail", "资源限制", "时限必须为正数，内存至少 32MB。"))

    model = problem_json.get("submission_model", "process_io")
    if model not in SUBMISSION_MODELS:
        checks.append(_validation_check("fail", "提交模式", f"未知提交模式：{model}。"))
        can_run_sample = False
    elif model == "cpp_functions":
        header = str(problem_json.get("function_header", {}).get("filename") or "")
        if header and (problem_root / header).is_file():
            checks.append(_validation_check("pass", "函数式头文件", header))
        else:
            checks.append(_validation_check(
                "fail", "函数式头文件", "函数式提交必须提供 function_header.filename 对应的头文件。"
            ))
            can_run_sample = False
    else:
        checks.append(_validation_check("pass", "提交模式", "传统进程通信。"))

    testcases = problem_json.get("testcases") or []
    testcase_errors: list[str] = []
    score_total = 0.0
    if not isinstance(testcases, list) or not testcases:
        checks.append(_validation_check("fail", "测试点", "至少需要 1 个正式测试点。"))
        can_run_sample = False
    else:
        for idx, tc in enumerate(testcases, start=1):
            if not isinstance(tc, dict):
                testcase_errors.append(f"#{idx} 不是对象")
                continue
            rel = str(tc.get("input") or "")
            try:
                score = float(tc.get("score", 0))
            except (TypeError, ValueError):
                score = -1.0
            if score < 0:
                testcase_errors.append(f"#{idx} 分值无效")
            else:
                score_total += score
            path = problem_root / rel
            try:
                resolved = path.resolve()
                root_resolved = problem_root.resolve()
            except OSError:
                resolved = path
                root_resolved = problem_root
            if not rel:
                testcase_errors.append(f"#{idx} 缺少 input")
            elif root_resolved not in (resolved, *resolved.parents):
                testcase_errors.append(f"#{idx} 路径越界")
            elif not path.is_file():
                testcase_errors.append(f"#{idx} 文件不存在：{rel}")
            elif path.stat().st_size == 0:
                testcase_errors.append(f"#{idx} 文件为空：{rel}")
        if testcase_errors:
            checks.append(_validation_check("fail", "测试点文件", "；".join(testcase_errors[:8])))
            can_run_sample = False
        else:
            checks.append(_validation_check(
                "pass", "测试点文件", f"{len(testcases)} 个测试点可读取。"
            ))
        if score_total <= 0:
            checks.append(_validation_check("fail", "测试点分值", "分值合计必须大于 0。"))
        elif abs(score_total - 100.0) > 1e-6:
            checks.append(_validation_check(
                "fail", "测试点分值", f"当前分值合计 {score_total:g}，必须调整为 100。"
            ))
        else:
            checks.append(_validation_check("pass", "测试点分值", "分值合计 100。"))

    candidates = _selftest_source_candidates(problem_root)
    if not candidates:
        checks.append(_validation_check(
            "fail",
            "示例源码",
            "发布前必须在 samples/ 中提供至少一份能 AC 的示例提交。",
        ))
    elif run_sample and can_run_sample:
        defaults = _default_selftest_form(candidates, problem_json)
        with tempfile.TemporaryDirectory(prefix="cj-publish-check-") as td:
            tmp_root = Path(td)
            alice_src, bob_src, source_info, err = _prepare_selftest_sources(
                defaults, problem_json, candidates, tmp_root
            )
            target_root = None
            test_index = None
            test_info = {"label": "全部正式测试点"}
            if not err:
                target_root, test_index, test_info, err = _prepare_selftest_target(
                    defaults, problem_root, problem_json, tmp_root
                )
            if err or not (alice_src and bob_src and target_root):
                checks.append(_validation_check("fail", "示例源码自测", err or "无法准备示例源码。"))
            else:
                result = judge(
                    run_sh=current_app.config["RUN_SH"],
                    problem_dir=str(target_root),
                    alice_src=str(alice_src),
                    bob_src=str(bob_src),
                    test_index=test_index,
                    timeout_sec=180.0,
                    sandbox=True,
                )
                status = normalize_status(result.status, float(result.score or 0))
                detail = (
                    f"{source_info['alice']}"
                    + ("" if source_info["same_source"] else f" / {source_info['bob']}")
                    + f" · {test_info['label']} · {status} {result.score:.0f} · {result.detail}"
                )
                if status == "AC":
                    checks.append(_validation_check("pass", "示例源码自测", detail))
                else:
                    checks.append(_validation_check("fail", "示例源码自测", detail))
    elif candidates:
        checks.append(_validation_check("warn", "示例源码自测", "前置校验失败，已跳过运行。"))

    return {
        "checks": checks,
        "summary": _validation_summary(checks),
        "problem_json": problem_json,
    }


def _flash_publish_validation(validation: dict, *, saved_as_draft: bool = False) -> None:
    failures = [c for c in validation["checks"] if c["status"] == "fail"]
    if not failures:
        flash("发布前校验通过。", "success")
        return
    if saved_as_draft:
        flash("发布前校验未通过，题目已保存为草稿。", "danger")
    else:
        flash("发布前校验未通过，题目未发布。", "danger")
    for item in failures[:5]:
        detail = item["detail"]
        if len(detail) > 180:
            detail = detail[:180] + "..."
        flash(f"{item['title']}：{detail}", "danger")
    if len(failures) > 5:
        flash(f"还有 {len(failures) - 5} 项失败，请打开发布前校验页查看。", "warning")


@bp_problems.route("/admin/markdown-preview", methods=["POST"])
@admin_required
def admin_markdown_preview():
    """后台题面编辑器使用，与正式题面展示共用同一套 Markdown 渲染。"""
    text = (request.form.get("text") or "")[:200_000]
    return jsonify({"html": str(render_markdown(text))})


def _validation_level_from_messages(messages: list[dict]) -> str:
    if any(m.get("status") == "fail" for m in messages):
        return "fail"
    if any(m.get("status") == "warn" for m in messages):
        return "warn"
    return "pass"


def _testcase_validation_result(
    problem: dict,
    problem_root: Path,
    problem_json: dict,
    *,
    run_sample: bool = False,
) -> dict:
    checks: list[dict] = []
    items: list[dict] = []
    testcases = problem_json.get("testcases") or []
    static_ok = True

    if not problem_root.is_dir():
        return {
            "checks": [_validation_check("fail", "题目目录", "题目目录不存在。")],
            "summary": {"pass": 0, "warn": 0, "fail": 1, "total": 1, "can_publish": False},
            "items": [],
            "run_sample": run_sample,
        }

    if not isinstance(testcases, list) or not testcases:
        return {
            "checks": [_validation_check("fail", "测试点", "problem.json 中 testcases 为空。")],
            "summary": {"pass": 0, "warn": 0, "fail": 1, "total": 1, "can_publish": False},
            "items": [],
            "run_sample": run_sample,
        }

    testdata_dir = problem_root / "testdata"
    known_files = {
        path.relative_to(problem_root).as_posix()
        for path in _sorted_testdata_files(testdata_dir)
    } if testdata_dir.is_dir() else set()
    referenced: set[str] = set()
    score_total = 0.0
    duplicate_inputs: set[str] = set()
    seen_inputs: set[str] = set()

    try:
        root_resolved = problem_root.resolve()
    except OSError:
        root_resolved = problem_root

    for idx, tc in enumerate(testcases, start=1):
        messages: list[dict] = []
        rel = ""
        score = 0.0
        preview = ""
        size = 0

        if not isinstance(tc, dict):
            messages.append({"status": "fail", "text": "testcases 项必须是对象。"})
            items.append({
                "index": idx,
                "input": "",
                "score": 0.0,
                "size": 0,
                "preview": "",
                "level": "fail",
                "messages": messages,
            })
            static_ok = False
            continue

        rel = str(tc.get("input") or "").strip()
        if rel in seen_inputs:
            duplicate_inputs.add(rel)
        if rel:
            seen_inputs.add(rel)

        try:
            score = float(tc.get("score", 0))
        except (TypeError, ValueError):
            score = -1.0
        if score < 0:
            messages.append({"status": "fail", "text": "分值不是非负数字。"})
        else:
            score_total += score

        if not rel:
            messages.append({"status": "fail", "text": "缺少 input 路径。"})
        else:
            path = problem_root / rel
            try:
                resolved = path.resolve()
            except OSError:
                resolved = path
            if root_resolved not in (resolved, *resolved.parents):
                messages.append({"status": "fail", "text": "input 路径越界。"})
            elif not path.is_file():
                messages.append({"status": "fail", "text": f"文件不存在：{rel}"})
            else:
                referenced.add(rel)
                size = path.stat().st_size
                if size <= 0:
                    messages.append({"status": "fail", "text": "测试点文件为空。"})
                elif size > 2 * 1024 * 1024:
                    messages.append({"status": "warn", "text": "单个测试点超过 2MB，请确认 checker 读取逻辑和时限。"})
                try:
                    with open(path, "rb") as f:
                        raw = f.read(8192)
                except OSError as exc:
                    messages.append({"status": "fail", "text": f"读取失败：{exc}"})
                    raw = b""
                if b"\x00" in raw:
                    messages.append({"status": "fail", "text": "当前系统测试点应为 UTF-8 文本，文件中包含 NUL 字节。"})
                try:
                    text = raw.decode("utf-8-sig")
                    preview_lines = text.strip().replace("\r\n", "\n").replace("\r", "\n").splitlines()
                    preview = "\n".join(preview_lines[:3])
                    if len(preview_lines) > 3:
                        preview += "\n..."
                    if any(len(line) > 16384 for line in text.splitlines()):
                        messages.append({"status": "warn", "text": "存在超过 16KB 的超长单行，请确认 checker 能正确读取。"})
                except UnicodeDecodeError:
                    messages.append({"status": "fail", "text": "测试点文件不是合法 UTF-8 文本。"})

        if not messages:
            messages.append({"status": "pass", "text": "路径、编码、大小和分值格式正常。"})
        level = _validation_level_from_messages(messages)
        if level == "fail":
            static_ok = False
        items.append({
            "index": idx,
            "input": rel,
            "score": score,
            "size": size,
            "preview": preview or "（无预览）",
            "level": level,
            "messages": messages,
            "run_status": "",
            "run_score": None,
            "run_detail": "",
        })

    if duplicate_inputs:
        checks.append(_validation_check("warn", "测试点引用", f"存在重复 input：{', '.join(sorted(duplicate_inputs)[:5])}"))
    extra_files = sorted(known_files - referenced)
    if extra_files:
        checks.append(_validation_check("warn", "未引用文件", f"testdata 中有 {len(extra_files)} 个 .in 文件未写入 problem.json。"))

    if static_ok:
        checks.append(_validation_check("pass", "测试点文件", f"{len(items)} 个测试点均可读取。"))
    else:
        checks.append(_validation_check("fail", "测试点文件", "存在路径、编码或空文件问题，请查看下方逐点结果。"))
    if score_total <= 0:
        checks.append(_validation_check("fail", "测试点分值", "分值合计必须大于 0。"))
        static_ok = False
    elif abs(score_total - 100.0) > 1e-6:
        checks.append(_validation_check("fail", "测试点分值", f"当前分值合计 {score_total:g}，发布要求为 100。"))
        static_ok = False
    else:
        checks.append(_validation_check("pass", "测试点分值", "分值合计 100。"))

    if run_sample:
        candidates = _selftest_source_candidates(problem_root)
        if not candidates:
            checks.append(_validation_check("fail", "示例源码逐点运行", "samples/ 中没有可用示例源码。"))
        elif not static_ok:
            checks.append(_validation_check("warn", "示例源码逐点运行", "静态校验未通过，已跳过运行。"))
        else:
            defaults = _default_selftest_form(candidates, problem_json)
            sample_failures = 0
            sample_runs = 0
            with tempfile.TemporaryDirectory(prefix="cj-testcase-check-") as td:
                tmp_root = Path(td)
                alice_src, bob_src, source_info, err = _prepare_selftest_sources(
                    defaults, problem_json, candidates, tmp_root
                )
                if err or not (alice_src and bob_src):
                    checks.append(_validation_check("fail", "示例源码逐点运行", err or "无法准备示例源码。"))
                else:
                    for item in items:
                        form = dict(defaults)
                        form["test_index"] = str(item["index"])
                        target_root, test_index, _test_info, err = _prepare_selftest_target(
                            form, problem_root, problem_json, tmp_root
                        )
                        if err or not target_root:
                            item["level"] = "fail"
                            item["messages"].append({"status": "fail", "text": err or "无法准备测试点。"})
                            sample_failures += 1
                            continue
                        result = judge(
                            run_sh=current_app.config["RUN_SH"],
                            problem_dir=str(target_root),
                            alice_src=str(alice_src),
                            bob_src=str(bob_src),
                            test_index=test_index,
                            timeout_sec=180.0,
                            sandbox=True,
                        )
                        status = normalize_status(result.status, float(result.score or 0))
                        sample_runs += 1
                        item["run_status"] = status
                        item["run_score"] = float(result.score or 0)
                        item["run_detail"] = result.detail or ""
                        if status == "AC":
                            item["messages"].append({
                                "status": "pass",
                                "text": f"示例源码 {source_info['alice']} 在该点 AC。",
                            })
                        else:
                            item["level"] = "fail"
                            item["messages"].append({
                                "status": "fail",
                                "text": f"示例源码在该点为 {status}：{result.detail}",
                            })
                            sample_failures += 1
                    if sample_runs and sample_failures == 0:
                        checks.append(_validation_check("pass", "示例源码逐点运行", f"{sample_runs} 个测试点均 AC。"))
                    elif sample_runs:
                        checks.append(_validation_check("fail", "示例源码逐点运行", f"{sample_failures} / {sample_runs} 个测试点未 AC。"))

    return {
        "checks": checks,
        "summary": _validation_summary(checks),
        "items": items,
        "run_sample": run_sample,
    }


def _write_testdata(
    testdata_dir: Path,
    blocks: list[str],
    scores: list[float] | None = None,
) -> list[dict]:
    if testdata_dir.exists():
        for old in testdata_dir.glob("*.in"):
            old.unlink()
    else:
        testdata_dir.mkdir(parents=True, exist_ok=True)

    if not blocks:
        return []

    if scores is None or len(scores) != len(blocks):
        scores = _default_test_scores(len(blocks))
    testcases: list[dict] = []
    for i, block in enumerate(blocks, start=1):
        rel = f"testdata/{i}.in"
        (testdata_dir / f"{i}.in").write_text(block + "\n", encoding="utf-8")
        testcases.append({"input": rel, "score": float(scores[i - 1])})
    return testcases


def _rewrite_problem_testcases(
    problem_root: Path,
    blocks: list[str],
    scores: list[float] | None = None,
) -> None:
    """仅重写 testdata/*.in 与 problem.json 中的 testcases。"""
    problem_root.mkdir(parents=True, exist_ok=True)
    problem_json = _load_problem_json(problem_root)
    problem_json["testcases"] = _write_testdata(
        problem_root / "testdata", blocks, scores
    )
    (problem_root / "problem.json").write_text(
        json.dumps(problem_json, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _write_problem_files(
    *,
    problem_root: Path,
    slug: str,
    title: str,
    statement: str,
    samples: list[dict],
    tags: list[str],
    visibility: str,
    time_limit: float,
    mem_limit: int,
    protocol: dict,
    submission_model: str,
    header_filename: str,
    header_src: str,
    checker_src: str,
    blocks: list[str],
    test_scores: list[float] | None = None,
    prev_json: dict | None = None,
) -> int:
    """写入 checker、测试点、problem.json，返回测试点数量。"""
    problem_root.mkdir(parents=True, exist_ok=True)
    (problem_root / "checker.cpp").write_text(checker_src, encoding="utf-8")
    testcases = _write_testdata(problem_root / "testdata", blocks, test_scores)

    prev = prev_json or {}
    problem_json = {
        "name": slug,
        "title": title,
        "type": prev.get("type", "communication"),
        "description": statement,
        "limits": {
            "tl_alice_sec":   time_limit,
            "tl_bob_sec":     time_limit,
            "tl_manager_sec": max(5.0, time_limit * 3),
            "ml_alice_mb":    mem_limit,
            "ml_bob_mb":      mem_limit,
            "ml_manager_mb":  max(256, mem_limit),
        },
        "protocol": protocol,
        "submission_model": submission_model,
        "testcases": testcases,
    }
    if tags:
        problem_json["tags"] = tags
    problem_json["visibility"] = visibility
    if submission_model == "cpp_functions" and header_filename and header_src:
        (problem_root / header_filename).write_text(header_src, encoding="utf-8")
        problem_json["function_header"] = {"filename": header_filename}
    else:
        old_header = prev.get("function_header", {}).get("filename")
        if old_header:
            old_path = problem_root / old_header
            if old_path.is_file():
                old_path.unlink()
    problem_json["samples"] = samples

    (problem_root / "problem.json").write_text(
        json.dumps(problem_json, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return len(blocks)


def _render_problem_form(**ctx):
    ctx.setdefault("difficulty_options", DIFFICULTY_OPTIONS)
    ctx.setdefault("visibility_options", PROBLEM_VISIBILITY_OPTIONS)
    ctx.setdefault("visibility_labels", PROBLEM_VISIBILITY_LABELS)
    ctx["standard_tags"] = []
    ctx["selected_standard_tags"] = []
    return render_template("problem_form.html", **ctx)


def _problem_form_defaults(fields: dict) -> dict:
    return {
        "submission_model_default": fields.get("submission_model", "process_io"),
        "visibility_default": fields.get("visibility", "draft"),
        "header_filename_default": fields.get("header_filename", ""),
        "header_src_default": fields.get("header_src", ""),
        "checker_src_default": fields.get("checker_src", ""),
        "protocol_mode_default": fields.get("protocol_mode", ""),
        "protocol_doc_default": fields.get("protocol_doc", ""),
        "role_description_default": fields.get("role_description", ""),
        "communication_format_default": fields.get("communication_format", ""),
        "message_format_default": fields.get("message_format", ""),
    }


def _parse_float_field(name: str, default: float, label: str) -> tuple[float, str | None]:
    raw = (request.form.get(name) or "").strip()
    if not raw:
        return default, None
    try:
        value = float(raw)
    except ValueError:
        return default, f"{label} 必须是数字"
    return value, None


def _parse_int_field(name: str, default: int, label: str) -> tuple[int, str | None]:
    raw = (request.form.get(name) or "").strip()
    if not raw:
        return default, None
    try:
        value = int(raw)
    except ValueError:
        return default, f"{label} 必须是整数"
    return value, None


def _parse_problem_form() -> tuple[dict, list[str], str | None]:
    """解析录入/编辑表单，返回 (fields, test_blocks, error)。"""
    fields = {
        "title": (request.form.get("title") or "").strip(),
        "statement": (request.form.get("statement") or "").strip(),
        "protocol_mode": (request.form.get("protocol_mode") or "").strip(),
        "protocol_doc": (request.form.get("protocol_doc") or "").strip(),
        "role_description": (request.form.get("role_description") or "").strip(),
        "communication_format": (request.form.get("communication_format") or "").strip(),
        "message_format": (request.form.get("message_format") or "").strip(),
        "samples": _parse_samples_form(),
        "time_limit": 1.0,
        "memory_limit": 256,
        "submission_model": (request.form.get("submission_model") or "process_io").strip(),
        "header_filename": (request.form.get("header_filename") or "").strip(),
        "header_src": (request.form.get("header_src") or "").strip(),
        "checker_src": (request.form.get("checker_src") or "").strip(),
        "difficulty": (request.form.get("difficulty") or "").strip(),
        "tags": _normalize_tags(request.form.get("tags") or ""),
        "visibility": (request.form.get("visibility") or "draft").strip().lower(),
    }
    if fields["difficulty"] not in DIFFICULTY_OPTIONS:
        fields["difficulty"] = ""
    if fields["visibility"] not in PROBLEM_VISIBILITY_OPTIONS:
        fields["visibility"] = "draft"
    if fields["submission_model"] not in SUBMISSION_MODELS:
        return fields, [], "提交模式无效"
    if fields["submission_model"] != "cpp_functions":
        fields["header_filename"] = ""
        fields["header_src"] = ""
    elif fields["header_filename"] or fields["header_src"]:
        if not fields["header_filename"]:
            return fields, [], "填写头文件内容时必须填写头文件名"
        if not HEADER_FILENAME_RE.match(fields["header_filename"]):
            return fields, [], "头文件名只能使用字母、数字、点、下划线、连字符，并以 .h 或 .hpp 结尾"
        if not fields["header_src"]:
            return fields, [], "填写头文件名时必须填写头文件内容"
    time_limit, time_error = _parse_float_field("time_limit", 1.0, "时限")
    if time_error:
        return fields, [], time_error
    memory_limit, memory_error = _parse_int_field("memory_limit", 256, "内存")
    if memory_error:
        return fields, [], memory_error
    if time_limit < 0.1 or time_limit > 10:
        return fields, [], "时限必须在 0.1 到 10 秒之间"
    if memory_limit < 32 or memory_limit > 1024:
        return fields, [], "内存必须在 32 到 1024 MB 之间"

    fields["time_limit"] = time_limit
    fields["memory_limit"] = memory_limit
    zip_blocks, zip_error = _test_blocks_from_zip(request.files.get("testdata_zip"))
    if zip_error:
        return fields, [], zip_error
    return fields, zip_blocks, None


def _delete_problem_files(problem_row, sub_ids: list[int]) -> None:
    """删除题目目录与本题各提交的上传目录（须在删库记录前收集 sub_ids）。"""
    problem_root = Path(current_app.config["PROBLEMS_DIR"]) / problem_row["problem_dir"]
    if problem_root.exists():
        shutil.rmtree(problem_root)

    uploads_dir = Path(current_app.config["UPLOADS_DIR"])
    for sid in sub_ids:
        up_dir = uploads_dir / str(sid)
        if up_dir.exists():
            shutil.rmtree(up_dir)


# ---------------- 列表页 ----------------

@bp_problems.route("/problems")
def problem_list():
    db = get_db()
    per_page = _parse_per_page()
    search_q = _parse_search_query()
    sort_order = _parse_sort_order()
    difficulty_filter = _parse_difficulty_filter()
    status_filter = _parse_status_filter()
    tag_filter = _parse_tag_filter()
    visibility_filter = _parse_visibility_filter()
    admin_view = is_admin()
    if not admin_view:
        visibility_filter = ""
    status_filter = ""
    page = request.args.get("page", 1, type=int)
    if page < 1:
        page = 1

    where_sql, where_params = _search_sql(
        search_q,
        difficulty=difficulty_filter,
        tag=tag_filter,
        status=status_filter,
        username=None,
        include_unpublished=admin_view,
        visibility=visibility_filter,
    )
    order_dir = "ASC" if sort_order == "asc" else "DESC"
    list_query: dict = {"per_page": per_page, "sort": sort_order}
    if search_q:
        list_query["q"] = search_q
    if difficulty_filter:
        list_query["difficulty"] = difficulty_filter
    if status_filter:
        list_query["status"] = status_filter
    if tag_filter:
        list_query["tag"] = tag_filter
    if visibility_filter:
        list_query["visibility"] = visibility_filter
    list_query_asc = {**list_query, "sort": "asc"}
    list_query_desc = {**list_query, "sort": "desc"}

    total_in_db = int(
        db.execute("SELECT COUNT(*) AS cnt FROM problems").fetchone()["cnt"]
    )
    total_count = int(
        db.execute(
            f"SELECT COUNT(*) AS cnt FROM problems{where_sql}",
            where_params,
        ).fetchone()["cnt"]
    )
    list_ctx = {
        "page": 1,
        "total_pages": 1,
        "total_count": total_count,
        "total_in_db": total_in_db,
        "pagination_items": [],
        "has_prev": False,
        "has_next": False,
        "per_page": per_page,
        "per_page_options": PER_PAGE_OPTIONS,
        "search_q": search_q,
        "sort_order": sort_order,
        "difficulty_filter": difficulty_filter,
        "difficulty_options": DIFFICULTY_OPTIONS,
        "status_filter": status_filter,
        "status_filter_labels": PROBLEM_STATUS_LABELS,
        "tag_filter": tag_filter,
        "available_tags": _available_tags(db, include_unpublished=admin_view),
        "visibility_filter": visibility_filter,
        "visibility_options": PROBLEM_VISIBILITY_OPTIONS,
        "visibility_labels": PROBLEM_VISIBILITY_LABELS,
        "show_visibility_filter": admin_view,
        "list_query": list_query,
        "list_query_asc": list_query_asc,
        "list_query_desc": list_query_desc,
        "show_user_status": False,
    }
    if total_count == 0:
        return render_template("problem_list.html", problems=[], **list_ctx)

    total_pages = (total_count + per_page - 1) // per_page
    if page > total_pages:
        page = total_pages

    offset = (page - 1) * per_page
    rows = db.execute(
        "SELECT id, title, time_limit, memory_limit, difficulty, tags, visibility "
        f"FROM problems{where_sql} ORDER BY id {order_dir} LIMIT ? OFFSET ?",
        [*where_params, per_page, offset],
    ).fetchall()
    stats = _submission_stats_by_problem(db)
    display_map = _display_no_by_id(db, include_unpublished=admin_view)
    problems = []
    for row in rows:
        problem = dict(row)
        problem["display_no"] = display_map.get(problem["id"], problem["id"])
        problem["tags"] = _tags_for_problem(problem)
        st = stats.get(problem["id"], {"ac_users": 0, "submit_users": 0})
        problem["ac_users"] = st["ac_users"]
        problem["submit_users"] = st["submit_users"]
        problem["pass_rate"] = pass_rate(st["ac_users"], st["submit_users"])
        problem["user_status"] = None
        problems.append(problem)

    list_ctx.update(
        page=page,
        total_pages=total_pages,
        pagination_items=pagination_items(page, total_pages),
        has_prev=page > 1,
        has_next=page < total_pages,
        show_user_status=False,
    )
    return render_template("problem_list.html", problems=problems, **list_ctx)


# ---------------- 详情页 ----------------

@bp_problems.route("/problem/<int:pid>")
def problem_detail(pid: int):
    db = get_db()
    row = db.execute(
        "SELECT * FROM problems WHERE id = ?", (pid,)
    ).fetchone()
    if row is None:
        return render_template("error.html", code=404, msg=f"题目 #{pid} 不存在"), 404

    problem = dict(row)
    if problem.get("visibility") != "published" and not is_admin():
        return render_template("error.html", code=404, msg=f"题目 #{pid} 不存在"), 404
    problem["samples"] = _samples_for_problem(problem)
    problem["tags"] = _tags_for_problem(problem)
    problem_root = _problem_root(problem["problem_dir"])
    problem_json = _load_problem_json(problem_root) if problem_root.is_dir() else {}
    protocol_defaults = _protocol_defaults(problem, problem_json)
    problem["protocol_mode"] = protocol_defaults["protocol_mode_default"]
    problem["protocol_doc"] = protocol_defaults["protocol_doc_default"]
    problem["role_description"] = protocol_defaults["role_description_default"]
    problem["communication_format"] = protocol_defaults["communication_format_default"]
    problem["message_format"] = protocol_defaults["message_format_default"]
    problem["legacy_protocol"] = protocol_defaults["legacy_protocol"]
    problem["display_no"] = _problem_display_no(
        db, pid, include_unpublished=is_admin()
    )
    st = _submission_stats_by_problem(db).get(pid, {"ac_users": 0, "submit_users": 0})
    problem["ac_users"] = st["ac_users"]
    problem["submit_users"] = st["submit_users"]
    problem["pass_rate"] = pass_rate(st["ac_users"], st["submit_users"])

    from routes_submissions import _SUBMISSION_LIST_SQL, _submission_display

    recent_rows = db.execute(
        _SUBMISSION_LIST_SQL + "WHERE s.problem_id = ? ORDER BY s.id DESC LIMIT 8",
        (pid,),
    ).fetchall()
    recent_submissions = [_submission_display(r) for r in recent_rows]
    rejudge_languages = []
    rejudge_progress = {}
    if is_admin():
        rejudge_languages = [
            row["language"]
            for row in db.execute(
                "SELECT DISTINCT language FROM submissions "
                "WHERE problem_id = ? AND COALESCE(language, '') != '' "
                "ORDER BY language",
                (pid,),
            ).fetchall()
        ]
        rejudge_progress = _problem_rejudge_progress(db, pid)

    return render_template(
        "problem_detail.html",
        problem=problem,
        recent_submissions=recent_submissions,
        my_status=None,
        my_best=None,
        verdict_counts=_problem_verdict_counts(db, pid),
        fastest_acs=[],
        rejudge_languages=rejudge_languages,
        rejudge_progress=rejudge_progress,
        attachments=[],
        visibility_labels=PROBLEM_VISIBILITY_LABELS,
    )


@bp_problems.route("/problem/<int:pid>/checker-selftest", methods=["GET", "POST"])
@admin_required
def problem_checker_selftest(pid: int):
    db = get_db()
    row = db.execute("SELECT * FROM problems WHERE id = ?", (pid,)).fetchone()
    if row is None:
        return render_template("error.html", code=404, msg=f"题目 #{pid} 不存在"), 404

    problem = dict(row)
    problem["display_no"] = _problem_display_no(
        db, pid, include_unpublished=True
    )
    problem_root = _problem_root(problem["problem_dir"])
    if not problem_root.is_dir():
        return render_template("error.html", code=404, msg="题目目录不存在"), 404

    try:
        problem_json = _load_problem_json(problem_root)
    except json.JSONDecodeError as exc:
        return render_template(
            "error.html",
            code=500,
            msg=f"problem.json 解析失败：{exc}",
        ), 500

    candidates = _selftest_source_candidates(problem_root)
    testcase_items = _testcase_items(problem_root / "testdata", problem_json)
    defaults = _default_selftest_form(candidates, problem_json)
    form = defaults
    result = None
    error = ""

    if request.method == "POST":
        form = _selftest_form_from_request(defaults)
        if not (problem_root / "checker.cpp").is_file():
            error = "checker.cpp 不存在，无法运行自测。"
        elif not (problem_root / "problem.json").is_file():
            error = "problem.json 不存在，无法运行自测。"
        else:
            with tempfile.TemporaryDirectory(prefix="cj-selftest-") as td:
                tmp_root = Path(td)
                alice_src, bob_src, source_info, error = _prepare_selftest_sources(
                    form, problem_json, candidates, tmp_root
                )
                target_root = None
                test_index = None
                test_info = {"mode": form.get("test_mode") or "official"}
                if not error:
                    target_root, test_index, test_info, error = _prepare_selftest_target(
                        form, problem_root, problem_json, tmp_root
                    )
                if not error and alice_src and bob_src and target_root:
                    judge_result = judge(
                        run_sh=current_app.config["RUN_SH"],
                        problem_dir=str(target_root),
                        alice_src=str(alice_src),
                        bob_src=str(bob_src),
                        test_index=test_index,
                        timeout_sec=180.0,
                        sandbox=form.get("sandbox") == "1",
                    )
                    result = _selftest_result_payload(
                        judge_result, source_info, test_info
                    )
                    flash("checker 自测已完成。", "success")

        if error:
            flash(error, "danger")

    return render_template(
        "checker_selftest.html",
        problem=problem,
        problem_json=problem_json,
        form=form,
        source_candidates=candidates,
        testcase_items=testcase_items,
        result=result,
        error=error,
    ), (400 if error else 200)


@bp_problems.route("/problem/<int:pid>/publish-check", methods=["GET"])
@admin_required
def problem_publish_check(pid: int):
    db = get_db()
    row = db.execute("SELECT * FROM problems WHERE id = ?", (pid,)).fetchone()
    if row is None:
        return render_template("error.html", code=404, msg=f"题目 #{pid} 不存在"), 404

    problem = dict(row)
    problem["display_no"] = _problem_display_no(
        db, pid, include_unpublished=True
    )
    problem_root = _problem_root(problem["problem_dir"])
    validation = _run_publish_validation(problem, problem_root, run_sample=True)
    return render_template(
        "publish_check.html",
        problem=problem,
        validation=validation,
        visibility_labels=PROBLEM_VISIBILITY_LABELS,
    )


@bp_problems.route("/problem/<int:pid>/publish", methods=["POST"])
@admin_required
def problem_publish(pid: int):
    db = get_db()
    row = db.execute("SELECT * FROM problems WHERE id = ?", (pid,)).fetchone()
    if row is None:
        return render_template("error.html", code=404, msg=f"题目 #{pid} 不存在"), 404

    problem = dict(row)
    problem_root = _problem_root(problem["problem_dir"])
    validation = _run_publish_validation(problem, problem_root, run_sample=True)
    if not validation["summary"]["can_publish"]:
        _flash_publish_validation(validation)
        return redirect(url_for("problems.problem_publish_check", pid=pid))

    db.execute("UPDATE problems SET visibility = 'published' WHERE id = ?", (pid,))
    db.commit()
    try:
        _set_problem_json_visibility(problem_root, "published")
    except (OSError, json.JSONDecodeError) as exc:
        flash(f"题目已发布，但 problem.json 状态写入失败：{exc}", "warning")
        return redirect(url_for("problems.problem_detail", pid=pid))

    flash("发布前校验通过，题目已发布。", "success")
    return redirect(url_for("problems.problem_detail", pid=pid))


@bp_problems.route("/problem/<int:pid>/rejudge", methods=["POST"])
@admin_required
def problem_rejudge(pid: int):
    db = get_db()
    problem = db.execute(
        "SELECT id, title FROM problems WHERE id = ?", (pid,)
    ).fetchone()
    if problem is None:
        return render_template("error.html", code=404, msg=f"题目 #{pid} 不存在"), 404

    scope = (request.form.get("scope") or "all").strip()
    language = (request.form.get("language") or "").strip()
    created_from, from_error = _parse_rejudge_datetime("created_from")
    created_to, to_error = _parse_rejudge_datetime("created_to", end_of_day=True)
    if from_error or to_error:
        flash(from_error or to_error, "danger")
        return redirect(url_for("problems.problem_detail", pid=pid))
    if created_from and created_to and created_from > created_to:
        flash("开始时间不能晚于结束时间。", "danger")
        return redirect(url_for("problems.problem_detail", pid=pid))

    cond = ["problem_id = ?"]
    args: list = [pid]
    filter_desc = []
    if scope == "non_ac":
        cond.append("status != 'AC'")
        filter_desc.append("非 AC")
    elif scope != "all":
        flash("重测范围无效。", "danger")
        return redirect(url_for("problems.problem_detail", pid=pid))
    if language:
        cond.append("language = ?")
        args.append(language)
        filter_desc.append(language)
    if created_from:
        cond.append("created_at >= ?")
        args.append(created_from)
        filter_desc.append(f"{created_from} 后")
    if created_to:
        cond.append("created_at <= ?")
        args.append(created_to)
        filter_desc.append(f"{created_to} 前")

    rows = db.execute(
        "SELECT id, alice_path, bob_path FROM submissions "
        f"WHERE {' AND '.join(cond)} ORDER BY id ASC",
        args,
    ).fetchall()
    queued = 0
    missing = 0
    for row in rows:
        if not Path(row["alice_path"]).is_file() or not Path(row["bob_path"]).is_file():
            missing += 1
            continue
        db.execute(
            "UPDATE submissions SET status = 'PENDING', score = 0, "
            "detail = ?, raw_output = NULL, judged_at = NULL, time_used = NULL, "
            "memory_used = NULL, judge_started_at = NULL, judge_error = NULL, "
            "judge_worker = NULL, judge_sandbox = NULL WHERE id = ?",
            ("管理员按题批量重测，已重新排队。", row["id"]),
        )
        queued += 1
    db.commit()
    for row in rows:
        if Path(row["alice_path"]).is_file() and Path(row["bob_path"]).is_file():
            enqueue_submission(int(row["id"]))

    desc = "、".join(filter_desc) if filter_desc else "全部提交"
    msg = f"已将「{problem['title']}」中符合“{desc}”的 {queued} 条提交加入重测队列。"
    if missing:
        msg += f" {missing} 条因源码文件缺失被跳过。"
    flash(msg, "success" if queued else "warning")
    return redirect(url_for("problems.problem_detail", pid=pid))


@bp_problems.route("/problem/<int:pid>/testcases", methods=["GET", "POST"])
@admin_required
def problem_testcases(pid: int):
    db = get_db()
    problem = db.execute("SELECT * FROM problems WHERE id = ?", (pid,)).fetchone()
    if problem is None:
        return render_template("error.html", code=404, msg=f"题目 #{pid} 不存在"), 404

    problem = dict(problem)
    problem_root = _problem_root(problem["problem_dir"])
    testdata_dir = problem_root / "testdata"
    if not problem_root.is_dir():
        return render_template("error.html", code=404, msg="题目目录不存在"), 404

    if request.method == "POST":
        action = request.form.get("action") or ""
        blocks = _read_testdata_blocks(testdata_dir)
        problem_json = _load_problem_json(problem_root)
        scores = _testcase_scores(problem_json, len(blocks))

        if action == "append":
            zip_blocks, zip_error = _test_blocks_from_zip(request.files.get("testdata_zip"))
            if zip_error:
                flash(zip_error, "danger")
            elif not zip_blocks:
                flash("请选择要追加的测试点压缩包。", "warning")
            else:
                remaining = max(0.0, 100.0 - sum(scores))
                new_score = round(remaining / len(zip_blocks), 4) if remaining else 0.0
                blocks.extend(zip_blocks)
                scores.extend([new_score for _ in zip_blocks])
                _rewrite_problem_testcases(problem_root, blocks, scores)
                flash(f"已追加 {len(zip_blocks)} 个测试点。", "success")

        elif action == "replace":
            zip_blocks, zip_error = _test_blocks_from_zip(request.files.get("testdata_zip"))
            if zip_error:
                flash(zip_error, "danger")
            elif not zip_blocks:
                flash("请选择要替换导入的测试点压缩包。", "warning")
            else:
                _rewrite_problem_testcases(
                    problem_root, zip_blocks, _default_test_scores(len(zip_blocks))
                )
                flash(f"已替换为 {len(zip_blocks)} 个测试点。", "success")

        elif action == "add_text":
            text = (request.form.get("testcase_text") or "").rstrip("\r\n")
            score_raw = (request.form.get("testcase_score") or "").strip()
            if not text.strip():
                flash("新增测试点内容不能为空。", "warning")
            else:
                try:
                    score = float(score_raw) if score_raw else 0.0
                except ValueError:
                    flash("测试点分值必须是数字。", "danger")
                    return redirect(url_for("problems.problem_testcases", pid=pid))
                if score < 0:
                    flash("测试点分值不能为负数。", "danger")
                    return redirect(url_for("problems.problem_testcases", pid=pid))
                blocks.append(text)
                scores.append(score)
                _rewrite_problem_testcases(problem_root, blocks, scores)
                flash("已新增 1 个测试点。", "success")

        elif action == "save_scores":
            new_scores: list[float] = []
            for idx in range(1, len(blocks) + 1):
                raw = (request.form.get(f"score_{idx}") or "").strip()
                try:
                    value = float(raw)
                except ValueError:
                    flash(f"测试点 #{idx} 的分值不是数字。", "danger")
                    return redirect(url_for("problems.problem_testcases", pid=pid))
                if value < 0:
                    flash(f"测试点 #{idx} 的分值不能为负数。", "danger")
                    return redirect(url_for("problems.problem_testcases", pid=pid))
                new_scores.append(round(value, 4))
            if not new_scores:
                flash("当前没有测试点可配置。", "warning")
            else:
                _rewrite_problem_testcases(problem_root, blocks, new_scores)
                total = sum(new_scores)
                if abs(total - 100.0) > 1e-6:
                    flash(f"分值已保存，当前合计 {total:g} 分。", "warning")
                else:
                    flash("测试点分值已保存。", "success")

        elif action == "delete_selected":
            delete_indices = {
                int(v) for v in request.form.getlist("delete_testcases")
                if (v or "").isdigit()
            }
            if not delete_indices:
                flash("请先勾选要删除的测试点。", "warning")
            else:
                pairs = [
                    (block, scores[idx - 1] if idx - 1 < len(scores) else 0.0)
                    for idx, block in enumerate(blocks, start=1)
                    if idx not in delete_indices
                ]
                kept = [p[0] for p in pairs]
                kept_scores = [p[1] for p in pairs]
                _rewrite_problem_testcases(problem_root, kept, kept_scores)
                flash(f"已删除 {len(blocks) - len(kept)} 个测试点。", "success")

        elif action == "delete_one":
            idx_text = request.form.get("index") or ""
            if not idx_text.isdigit():
                flash("测试点编号无效。", "danger")
            else:
                delete_idx = int(idx_text)
                pairs = [
                    (block, scores[idx - 1] if idx - 1 < len(scores) else 0.0)
                    for idx, block in enumerate(blocks, start=1)
                    if idx != delete_idx
                ]
                kept = [p[0] for p in pairs]
                kept_scores = [p[1] for p in pairs]
                if len(kept) == len(blocks):
                    flash(f"测试点 #{delete_idx} 不存在。", "warning")
                else:
                    _rewrite_problem_testcases(problem_root, kept, kept_scores)
                    flash(f"已删除测试点 #{delete_idx}。", "success")

        elif action == "delete_all":
            _rewrite_problem_testcases(problem_root, [], [])
            flash(f"已清空 {len(blocks)} 个测试点。", "warning")

        else:
            flash("未知的测试点操作。", "danger")

        return redirect(url_for("problems.problem_testcases", pid=pid))

    testcase_validation = None
    validate_mode = (request.args.get("validate") or "").strip().lower()
    try:
        problem_json = _load_problem_json(problem_root)
    except json.JSONDecodeError as exc:
        problem_json = {}
        if validate_mode:
            testcase_validation = {
                "checks": [_validation_check("fail", "problem.json", f"JSON 解析失败：{exc}")],
                "summary": {
                    "pass": 0,
                    "warn": 0,
                    "fail": 1,
                    "total": 1,
                    "can_publish": False,
                },
                "items": [],
                "run_sample": validate_mode == "sample",
            }
    testcase_items = _testcase_items(testdata_dir, problem_json)
    if testcase_validation is None and validate_mode in {"static", "sample"}:
        testcase_validation = _testcase_validation_result(
            problem,
            problem_root,
            problem_json,
            run_sample=validate_mode == "sample",
        )
    return render_template(
        "problem_testcases.html",
        problem=problem,
        testcase_items=testcase_items,
        testcase_count=len(testcase_items),
        score_total=sum(float(item["score"]) for item in testcase_items),
        testcase_validation=testcase_validation,
    )


# ---------------- 录入新题 ----------------

@bp_problems.route("/problem/new", methods=["GET", "POST"])
@admin_required
def problem_new():
    if request.method == "GET":
        return _render_problem_form(
            is_edit=False,
            form_action=url_for("problems.problem_new"),
            testcase_count=0,
            testcase_items=[],
            form_samples=[{"input": "", "output": ""}],
            submission_model_default="process_io",
            visibility_default="draft",
            header_filename_default="",
            header_src_default="",
            checker_src_default=DEFAULT_CHECKER_TEMPLATE,
            **_protocol_defaults(),
        )

    fields, zip_blocks, zip_error = _parse_problem_form()
    if zip_error:
        flash(zip_error, "danger")
        return _render_problem_form(
            is_edit=False, form=request.form,
            form_action=url_for("problems.problem_new"),
            testcase_count=0, testcase_items=[],
            form_samples=fields["samples"] or [{"input": "", "output": ""}],
            **_problem_form_defaults(fields),
        ), 400

    if not (fields["title"] and fields["statement"] and fields["checker_src"]):
        flash("缺少必填字段：标题 / 题面 / checker.cpp", "danger")
        return _render_problem_form(
            is_edit=False, form=request.form,
            form_action=url_for("problems.problem_new"),
            testcase_count=0, testcase_items=[],
            form_samples=fields["samples"] or [{"input": "", "output": ""}],
            **_problem_form_defaults(fields),
        ), 400

    slug = _slugify(fields["title"])
    problem_root = _problem_root(slug)
    base_slug = slug
    n = 2
    while problem_root.exists():
        slug = f"{base_slug}-{n}"
        problem_root = _problem_root(slug)
        n += 1

    requested_publish = fields["visibility"] == "published"
    _write_problem_files(
        problem_root=problem_root,
        slug=slug,
        title=fields["title"],
        statement=fields["statement"],
        samples=fields["samples"],
        tags=fields["tags"],
        visibility=fields["visibility"],
        time_limit=fields["time_limit"],
        mem_limit=fields["memory_limit"],
        protocol=_protocol_from_fields(fields),
        submission_model=fields["submission_model"],
        header_filename=fields["header_filename"],
        header_src=fields["header_src"],
        checker_src=fields["checker_src"],
        blocks=zip_blocks,
        prev_json=None,
    )
    if requested_publish:
        validation_problem = _publish_validation_problem(fields)
        validation = _run_publish_validation(
            validation_problem, problem_root, run_sample=True
        )
        if validation["summary"]["can_publish"]:
            flash("发布前校验通过。", "success")
        else:
            fields["visibility"] = "draft"
            _set_problem_json_visibility(problem_root, "draft")
            _flash_publish_validation(validation, saved_as_draft=True)

    db = get_db()
    sample_input, sample_output = _first_sample(fields["samples"])
    samples_json = json.dumps(fields["samples"], ensure_ascii=False)
    tags_text = _tags_text(fields["tags"])
    cur = db.execute(
        "INSERT INTO problems (title, statement, sample_input, sample_output, "
        "samples_json, protocol_doc, tags, visibility, problem_dir, time_limit, memory_limit, difficulty) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            fields["title"], fields["statement"],
            sample_input, sample_output, samples_json,
            fields["protocol_doc"], tags_text, fields["visibility"], slug,
            fields["time_limit"], fields["memory_limit"],
            fields["difficulty"],
        ),
    )
    db.commit()
    new_id = cur.lastrowid
    display_no = _problem_display_no(db, new_id, include_unpublished=True)

    flash(f"题目「{fields['title']}」录入成功（编号 #{display_no}）", "success")
    return redirect(url_for("problems.problem_detail", pid=new_id))


# ---------------- 编辑题目 ----------------

@bp_problems.route("/problem/<int:pid>/edit", methods=["GET", "POST"])
@admin_required
def problem_edit(pid: int):
    db = get_db()
    row = db.execute("SELECT * FROM problems WHERE id = ?", (pid,)).fetchone()
    if row is None:
        return render_template("error.html", code=404, msg=f"题目 #{pid} 不存在"), 404

    problem = dict(row)
    problem["samples"] = _samples_for_problem(problem)
    problem_root = _problem_root(problem["problem_dir"])
    prev_json = _load_problem_json(problem_root) if problem_root.is_dir() else {}
    testdata_dir = problem_root / "testdata"
    testcase_count = len(_testcase_items(testdata_dir)) if problem_root.is_dir() else 0

    if request.method == "GET":
        checker_src = ""
        if (problem_root / "checker.cpp").is_file():
            checker_src = (problem_root / "checker.cpp").read_text(encoding="utf-8")
        header_filename, header_src = _header_source(problem_root, prev_json)
        return _render_problem_form(
            is_edit=True,
            problem=problem,
            form_action=url_for("problems.problem_edit", pid=pid),
            testcase_count=testcase_count,
            form_samples=problem["samples"] or [{"input": "", "output": ""}],
            submission_model_default=prev_json.get("submission_model", "process_io"),
            visibility_default=problem.get("visibility", "published"),
            header_filename_default=header_filename,
            header_src_default=header_src,
            checker_src_default=checker_src,
            **_protocol_defaults(problem, prev_json),
        )

    fields, zip_blocks, zip_error = _parse_problem_form()
    if zip_error:
        flash(zip_error, "danger")
        return _render_problem_form(
            is_edit=True, problem=problem, form=request.form,
            form_action=url_for("problems.problem_edit", pid=pid),
            testcase_count=testcase_count,
            form_samples=fields["samples"] or [{"input": "", "output": ""}],
            **_problem_form_defaults(fields),
        ), 400

    blocks = _read_testdata_blocks(testdata_dir)

    if not (fields["title"] and fields["statement"] and fields["checker_src"]):
        flash("缺少必填字段：标题 / 题面 / checker.cpp", "danger")
        return _render_problem_form(
            is_edit=True, problem=problem, form=request.form,
            form_action=url_for("problems.problem_edit", pid=pid),
            testcase_count=testcase_count,
            form_samples=fields["samples"] or [{"input": "", "output": ""}],
            **_problem_form_defaults(fields),
        ), 400

    if not problem_root.is_dir():
        flash("题目目录不存在，无法保存。", "danger")
        return redirect(url_for("problems.problem_detail", pid=pid))

    requested_publish = fields["visibility"] == "published"
    _write_problem_files(
        problem_root=problem_root,
        slug=problem["problem_dir"],
        title=fields["title"],
        statement=fields["statement"],
        samples=fields["samples"],
        tags=fields["tags"],
        visibility=fields["visibility"],
        time_limit=fields["time_limit"],
        mem_limit=fields["memory_limit"],
        protocol=_protocol_from_fields(fields, prev_json),
        submission_model=fields["submission_model"],
        header_filename=fields["header_filename"],
        header_src=fields["header_src"],
        checker_src=fields["checker_src"],
        blocks=blocks,
        test_scores=_testcase_scores(prev_json, len(blocks)),
        prev_json=prev_json,
    )
    if requested_publish:
        validation_problem = _publish_validation_problem(fields, problem)
        validation = _run_publish_validation(
            validation_problem, problem_root, run_sample=True
        )
        if validation["summary"]["can_publish"]:
            flash("发布前校验通过。", "success")
        else:
            fields["visibility"] = "draft"
            _set_problem_json_visibility(problem_root, "draft")
            _flash_publish_validation(validation, saved_as_draft=True)

    sample_input, sample_output = _first_sample(fields["samples"])
    samples_json = json.dumps(fields["samples"], ensure_ascii=False)
    tags_text = _tags_text(fields["tags"])
    db.execute(
        "UPDATE problems SET title = ?, statement = ?, sample_input = ?, "
        "sample_output = ?, samples_json = ?, time_limit = ?, memory_limit = ?, "
        "difficulty = ?, tags = ?, visibility = ?, protocol_doc = ? WHERE id = ?",
        (
            fields["title"], fields["statement"],
            sample_input, sample_output, samples_json,
            fields["time_limit"], fields["memory_limit"],
            fields["difficulty"], tags_text, fields["visibility"],
            fields["protocol_doc"], pid,
        ),
    )
    db.commit()

    flash(f"题目「{fields['title']}」已更新。", "success")
    return redirect(url_for("problems.problem_detail", pid=pid))


# ---------------- 删除题目 ----------------

@bp_problems.route("/problem/<int:pid>/delete", methods=["POST"])
@admin_required
def problem_delete(pid: int):
    if request.form.get("confirm") != "yes":
        flash("删除已取消：请勾选确认项后再提交。", "warning")
        return redirect(url_for("problems.problem_detail", pid=pid))

    db = get_db()
    row = db.execute("SELECT * FROM problems WHERE id = ?", (pid,)).fetchone()
    if row is None:
        flash("题目不存在，可能已被删除。", "warning")
        return redirect(url_for("problems.problem_list"))

    title = row["title"]
    sub_ids = [
        int(r["id"])
        for r in db.execute(
            "SELECT id FROM submissions WHERE problem_id = ?", (pid,)
        ).fetchall()
    ]
    sub_count = len(sub_ids)

    db.execute("DELETE FROM problems WHERE id = ?", (pid,))
    db.commit()

    try:
        _delete_problem_files(row, sub_ids)
    except OSError as exc:
        flash(
            f"题目「{title}」已从题库移除，但部分文件清理失败：{exc}",
            "warning",
        )
        return redirect(url_for("problems.problem_list"))

    flash(
        f"题目「{title}」已删除（含 {sub_count} 条提交记录）。",
        "success",
    )
    return redirect(url_for("problems.problem_list"))
