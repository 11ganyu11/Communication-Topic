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
import zipfile
from pathlib import Path

from flask import (
    Blueprint, current_app, flash, redirect, render_template, request,
    send_from_directory, url_for,
)
from werkzeug.utils import secure_filename
from auth_util import admin_required
from models import get_db


bp_problems = Blueprint("problems", __name__)

PER_PAGE_OPTIONS = (10, 20, 50)
DEFAULT_PER_PAGE = 20
SORT_ORDERS = ("asc", "desc")
SUBMISSION_MODELS = ("process_io", "cpp_functions")
HEADER_FILENAME_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(h|hpp)$")


def _parse_per_page() -> int:
    raw = request.args.get("per_page", DEFAULT_PER_PAGE, type=int)
    return raw if raw in PER_PAGE_OPTIONS else DEFAULT_PER_PAGE


def _parse_search_query() -> str:
    return (request.args.get("q") or "").strip()[:200]


def _parse_sort_order() -> str:
    raw = (request.args.get("sort") or "asc").lower()
    return raw if raw in SORT_ORDERS else "asc"


def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _search_sql(q: str) -> tuple[str, list]:
    """按空格分词，各关键词须在标题/题面/目录名中至少命中一处（AND）。"""
    keywords = [k for k in q.split() if k]
    if not keywords:
        return "", []
    parts = []
    params: list[str] = []
    for kw in keywords:
        pattern = f"%{_like_escape(kw)}%"
        parts.append(
            "(title LIKE ? ESCAPE '\\' OR statement LIKE ? ESCAPE '\\' "
            "OR problem_dir LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern, pattern, pattern])
    return " WHERE " + " AND ".join(parts), params


def _display_no_by_id(db) -> dict[int, int]:
    rows = db.execute("SELECT id FROM problems ORDER BY id ASC").fetchall()
    return {row["id"]: i + 1 for i, row in enumerate(rows)}


def _pagination_items(
    current: int, total: int, *, sibling_count: int = 2
) -> list[int | str]:
    """
    生成分页项：整数为可点击页码，'ellipsis' 表示省略号。
    始终包含第 1 页与最后一页，当前页两侧各 sibling_count 页。
    """
    if total <= 1:
        return []
    # 页数较少时直接列出全部，不出现省略号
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


def _problem_display_no(db, problem_id: int) -> int:
    """按当前题库顺序生成连续展示编号，不暴露数据库自增 id。"""
    row = db.execute(
        "SELECT COUNT(*) AS cnt FROM problems WHERE id <= ?", (problem_id,)
    ).fetchone()
    return int(row["cnt"]) if row else 0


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


def _testcase_items(testdata_dir: Path) -> list[dict]:
    items: list[dict] = []
    for idx, path in enumerate(_sorted_testdata_files(testdata_dir), start=1):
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
        })
    return items


def _write_testdata(testdata_dir: Path, blocks: list[str]) -> list[dict]:
    if testdata_dir.exists():
        for old in testdata_dir.glob("*.in"):
            old.unlink()
    else:
        testdata_dir.mkdir(parents=True, exist_ok=True)

    if not blocks:
        return []

    score_each = round(100.0 / len(blocks), 4)
    testcases: list[dict] = []
    for i, block in enumerate(blocks, start=1):
        rel = f"testdata/{i}.in"
        (testdata_dir / f"{i}.in").write_text(block + "\n", encoding="utf-8")
        testcases.append({"input": rel, "score": score_each})
    return testcases


def _rewrite_problem_testcases(problem_root: Path, blocks: list[str]) -> None:
    """仅重写 testdata/*.in 与 problem.json 中的 testcases。"""
    problem_root.mkdir(parents=True, exist_ok=True)
    problem_json = _load_problem_json(problem_root)
    problem_json["testcases"] = _write_testdata(problem_root / "testdata", blocks)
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
    time_limit: float,
    mem_limit: int,
    submission_model: str,
    header_filename: str,
    header_src: str,
    checker_src: str,
    blocks: list[str],
    prev_json: dict | None = None,
) -> int:
    """写入 checker、测试点、problem.json，返回测试点数量。"""
    problem_root.mkdir(parents=True, exist_ok=True)
    (problem_root / "checker.cpp").write_text(checker_src, encoding="utf-8")
    testcases = _write_testdata(problem_root / "testdata", blocks)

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
        "protocol": prev.get("protocol", {}),
        "testcases": testcases,
    }
    if submission_model != "process_io":
        problem_json["submission_model"] = submission_model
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
    return render_template("problem_form.html", **ctx)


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
        "samples": _parse_samples_form(),
        "time_limit": 1.0,
        "memory_limit": 256,
        "submission_model": (request.form.get("submission_model") or "process_io").strip(),
        "header_filename": (request.form.get("header_filename") or "").strip(),
        "header_src": (request.form.get("header_src") or "").strip(),
        "checker_src": (request.form.get("checker_src") or "").strip(),
    }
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
    page = request.args.get("page", 1, type=int)
    if page < 1:
        page = 1

    where_sql, where_params = _search_sql(search_q)
    order_dir = "ASC" if sort_order == "asc" else "DESC"
    list_query: dict = {"per_page": per_page, "sort": sort_order}
    if search_q:
        list_query["q"] = search_q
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
        "list_query": list_query,
        "list_query_asc": list_query_asc,
        "list_query_desc": list_query_desc,
    }
    if total_count == 0:
        return render_template("problem_list.html", problems=[], **list_ctx)

    total_pages = (total_count + per_page - 1) // per_page
    if page > total_pages:
        page = total_pages

    offset = (page - 1) * per_page
    rows = db.execute(
        "SELECT id, title, time_limit, memory_limit "
        f"FROM problems{where_sql} ORDER BY id {order_dir} LIMIT ? OFFSET ?",
        [*where_params, per_page, offset],
    ).fetchall()
    stats = _submission_stats_by_problem(db)
    display_map = _display_no_by_id(db)
    problems = []
    for row in rows:
        problem = dict(row)
        problem["display_no"] = display_map.get(problem["id"], problem["id"])
        st = stats.get(problem["id"], {"ac_users": 0, "submit_users": 0})
        problem["ac_users"] = st["ac_users"]
        problem["submit_users"] = st["submit_users"]
        problems.append(problem)

    list_ctx.update(
        page=page,
        total_pages=total_pages,
        pagination_items=_pagination_items(page, total_pages),
        has_prev=page > 1,
        has_next=page < total_pages,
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
    problem["samples"] = _samples_for_problem(problem)
    problem["display_no"] = _problem_display_no(db, pid)
    st = _submission_stats_by_problem(db).get(pid, {"ac_users": 0, "submit_users": 0})
    problem["ac_users"] = st["ac_users"]
    problem["submit_users"] = st["submit_users"]

    from routes_submissions import _SUBMISSION_LIST_SQL, _submission_display

    recent_rows = db.execute(
        _SUBMISSION_LIST_SQL + "WHERE s.problem_id = ? ORDER BY s.id DESC LIMIT 8",
        (pid,),
    ).fetchall()
    recent_submissions = [_submission_display(r) for r in recent_rows]

    return render_template(
        "problem_detail.html",
        problem=problem,
        recent_submissions=recent_submissions,
    )


@bp_problems.route("/problem/<int:pid>/sample/<path:filename>")
@admin_required
def problem_sample(pid: int, filename: str):
    db = get_db()
    row = db.execute(
        "SELECT problem_dir FROM problems WHERE id = ?", (pid,)
    ).fetchone()
    if row is None:
        return render_template("error.html", code=404, msg="题目不存在"), 404

    safe_name = secure_filename(filename)
    if safe_name != filename or ".." in filename:
        return render_template("error.html", code=400, msg="非法文件名"), 400

    samples_dir = Path(current_app.config["PROBLEMS_DIR"]) / row["problem_dir"] / "samples"
    target = samples_dir / safe_name
    if not target.is_file():
        return render_template("error.html", code=404, msg="样例文件不存在"), 404

    return send_from_directory(samples_dir, safe_name, as_attachment=True)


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

        if action == "append":
            zip_blocks, zip_error = _test_blocks_from_zip(request.files.get("testdata_zip"))
            if zip_error:
                flash(zip_error, "danger")
            elif not zip_blocks:
                flash("请选择要追加的测试点压缩包。", "warning")
            else:
                blocks.extend(zip_blocks)
                _rewrite_problem_testcases(problem_root, blocks)
                flash(f"已追加 {len(zip_blocks)} 个测试点。", "success")

        elif action == "delete_selected":
            delete_indices = {
                int(v) for v in request.form.getlist("delete_testcases")
                if (v or "").isdigit()
            }
            if not delete_indices:
                flash("请先勾选要删除的测试点。", "warning")
            else:
                kept = [
                    block for idx, block in enumerate(blocks, start=1)
                    if idx not in delete_indices
                ]
                _rewrite_problem_testcases(problem_root, kept)
                flash(f"已删除 {len(blocks) - len(kept)} 个测试点。", "success")

        elif action == "delete_one":
            idx_text = request.form.get("index") or ""
            if not idx_text.isdigit():
                flash("测试点编号无效。", "danger")
            else:
                delete_idx = int(idx_text)
                kept = [
                    block for idx, block in enumerate(blocks, start=1)
                    if idx != delete_idx
                ]
                if len(kept) == len(blocks):
                    flash(f"测试点 #{delete_idx} 不存在。", "warning")
                else:
                    _rewrite_problem_testcases(problem_root, kept)
                    flash(f"已删除测试点 #{delete_idx}。", "success")

        elif action == "delete_all":
            _rewrite_problem_testcases(problem_root, [])
            flash(f"已清空 {len(blocks)} 个测试点。", "warning")

        else:
            flash("未知的测试点操作。", "danger")

        return redirect(url_for("problems.problem_testcases", pid=pid))

    testcase_items = _testcase_items(testdata_dir)
    return render_template(
        "problem_testcases.html",
        problem=problem,
        testcase_items=testcase_items,
        testcase_count=len(testcase_items),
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
            header_filename_default="",
            header_src_default="",
            checker_src_default="",
        )

    fields, zip_blocks, zip_error = _parse_problem_form()
    if zip_error:
        flash(zip_error, "danger")
        return _render_problem_form(
            is_edit=False, form=request.form,
            form_action=url_for("problems.problem_new"),
            testcase_count=0, testcase_items=[],
            form_samples=fields["samples"] or [{"input": "", "output": ""}],
            checker_src_default=fields["checker_src"],
        ), 400

    if not (fields["title"] and fields["statement"] and fields["checker_src"] and zip_blocks):
        flash("缺少必填字段：标题 / 题面 / checker.cpp / 测试点压缩包", "danger")
        return _render_problem_form(
            is_edit=False, form=request.form,
            form_action=url_for("problems.problem_new"),
            testcase_count=0, testcase_items=[],
            form_samples=fields["samples"] or [{"input": "", "output": ""}],
            checker_src_default=fields["checker_src"],
        ), 400

    slug = _slugify(fields["title"])
    problem_root = _problem_root(slug)
    base_slug = slug
    n = 2
    while problem_root.exists():
        slug = f"{base_slug}-{n}"
        problem_root = _problem_root(slug)
        n += 1

    _write_problem_files(
        problem_root=problem_root,
        slug=slug,
        title=fields["title"],
        statement=fields["statement"],
        samples=fields["samples"],
        time_limit=fields["time_limit"],
        mem_limit=fields["memory_limit"],
        submission_model=fields["submission_model"],
        header_filename=fields["header_filename"],
        header_src=fields["header_src"],
        checker_src=fields["checker_src"],
        blocks=zip_blocks,
        prev_json=None,
    )

    db = get_db()
    sample_input, sample_output = _first_sample(fields["samples"])
    samples_json = json.dumps(fields["samples"], ensure_ascii=False)
    cur = db.execute(
        "INSERT INTO problems (title, statement, sample_input, sample_output, "
        "samples_json, protocol_doc, problem_dir, time_limit, memory_limit) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            fields["title"], fields["statement"],
            sample_input, sample_output, samples_json,
            "", slug, fields["time_limit"], fields["memory_limit"],
        ),
    )
    db.commit()
    new_id = cur.lastrowid
    display_no = _problem_display_no(db, new_id)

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
            header_filename_default=header_filename,
            header_src_default=header_src,
            checker_src_default=checker_src,
        )

    fields, zip_blocks, zip_error = _parse_problem_form()
    if zip_error:
        flash(zip_error, "danger")
        return _render_problem_form(
            is_edit=True, problem=problem, form=request.form,
            form_action=url_for("problems.problem_edit", pid=pid),
            testcase_count=testcase_count,
            form_samples=fields["samples"] or [{"input": "", "output": ""}],
            checker_src_default=fields["checker_src"],
        ), 400

    blocks = _read_testdata_blocks(testdata_dir)

    if not (fields["title"] and fields["statement"] and fields["checker_src"]):
        flash("缺少必填字段：标题 / 题面 / checker.cpp", "danger")
        return _render_problem_form(
            is_edit=True, problem=problem, form=request.form,
            form_action=url_for("problems.problem_edit", pid=pid),
            testcase_count=testcase_count,
            form_samples=fields["samples"] or [{"input": "", "output": ""}],
            checker_src_default=fields["checker_src"],
        ), 400

    if not problem_root.is_dir():
        flash("题目目录不存在，无法保存。", "danger")
        return redirect(url_for("problems.problem_detail", pid=pid))

    _write_problem_files(
        problem_root=problem_root,
        slug=problem["problem_dir"],
        title=fields["title"],
        statement=fields["statement"],
        samples=fields["samples"],
        time_limit=fields["time_limit"],
        mem_limit=fields["memory_limit"],
        submission_model=fields["submission_model"],
        header_filename=fields["header_filename"],
        header_src=fields["header_src"],
        checker_src=fields["checker_src"],
        blocks=blocks,
        prev_json=prev_json,
    )

    sample_input, sample_output = _first_sample(fields["samples"])
    samples_json = json.dumps(fields["samples"], ensure_ascii=False)
    db.execute(
        "UPDATE problems SET title = ?, statement = ?, sample_input = ?, "
        "sample_output = ?, samples_json = ?, time_limit = ?, memory_limit = ? WHERE id = ?",
        (
            fields["title"], fields["statement"],
            sample_input, sample_output, samples_json,
            fields["time_limit"], fields["memory_limit"], pid,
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
