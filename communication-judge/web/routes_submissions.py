"""
routes_submissions.py - 角色 B 负责的路由
==========================================

【你的任务（B）】
- GET  /submit/<pid>      提交页（选择文件 + 填昵称）
- POST /submit/<pid>      接收并调评测
- GET  /submission/<id>   单次结果页
- POST /submission/<id>/rejudge  对已有提交重新评测
- GET  /submissions       提交历史列表

【接口契约（不要随便改）】
- 数据库表 submissions 由你维护
- uploads/<submission_id>/ 由你管理：存 alice/bob 源码
- 通过 judger.judge(...) 调评测，不直接 fork/exec
- 不要直接写 problems 表（那是 A 的）

【支持的语言扩展名】
    .cpp / .cc / .cxx / .c     -> C/C++
    .py                         -> Python
    .java                       -> Java
（取决于 compile.sh，新加语言时改那个文件）

【原型职责】
- 多语言源码接收、保存与异步入队
- 结果页展示源码、测试点详情与完整通信日志
"""
from __future__ import annotations

import os
import json
from datetime import datetime
from pathlib import Path

from flask import (
    Blueprint, current_app, flash, jsonify, make_response, redirect,
    render_template, request, url_for,
)
from werkzeug.utils import secure_filename

from auth_util import admin_required, current_user, is_admin
from models import get_db
from judge_queue import (
    enqueue_all_pending,
    enqueue_submission,
    judge_queue,
    recover_stale_submissions,
)
from oj_util import (
    format_file_size,
    format_memory_used,
    format_time_used,
    language_from_filename,
    normalize_status,
    pagination_items,
    parse_communication_trace,
    parse_resource_maxima,
    parse_testcase_results,
    public_judge_excerpt,
    public_compile_excerpt,
    public_result_message,
    testcase_failure_summary,
)


bp_submissions = Blueprint("submissions", __name__)

SUBS_PER_PAGE_OPTIONS = (10, 20, 30, 50)
DEFAULT_SUBS_PER_PAGE = 30


def _parse_subs_per_page() -> int:
    raw = request.args.get("per_page", DEFAULT_SUBS_PER_PAGE, type=int)
    return raw if raw in SUBS_PER_PAGE_OPTIONS else DEFAULT_SUBS_PER_PAGE
NICKNAME_COOKIE = "cj_nickname"
ALLOWED_EXTS = {"cpp", "cc", "cxx", "c", "py", "java"}
CPP_EXTS = {"cpp", "cc", "cxx"}


def _ext_of(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _allowed(filename: str) -> bool:
    return _ext_of(filename) in ALLOWED_EXTS


def _highlight_language(filename: str, language: str | None = None) -> str:
    ext = _ext_of(filename)
    by_ext = {
        "cpp": "cpp",
        "cc": "cpp",
        "cxx": "cpp",
        "c": "c",
        "py": "python",
        "java": "java",
    }
    if ext in by_ext:
        return by_ext[ext]
    by_lang = {
        "C++": "cpp",
        "C": "c",
        "Python": "python",
        "Java": "java",
    }
    return by_lang.get(language or "", "plaintext")


def _default_source_ext_for_user(db, user) -> str:
    return "cpp"


def _can_view_submission(row) -> bool:
    """Prototype mode exposes source and communication logs for verification."""
    return True


def _submission_display(row) -> dict:
    """为列表展示补齐语言、文件大小、用时、内存等字段。"""
    d = dict(row)
    can_view_source = _can_view_submission(d)
    path = d.get("alice_path") or ""
    fsize = d.get("file_size")
    if (not fsize) and path:
        try:
            fsize = Path(path).stat().st_size
        except OSError:
            fsize = None

    lang = d.get("language") or language_from_filename(d.get("alice_filename") or "")
    d["disp_language"] = lang
    d["disp_file_size"] = format_file_size(fsize)
    time_used = d.get("time_used")
    memory_used = d.get("memory_used")
    if (time_used is None or memory_used is None) and d.get("raw_output"):
        pt, pm = parse_resource_maxima(d["raw_output"])
        if time_used is None and pt is not None:
            time_used = pt
        if memory_used is None and pm is not None:
            memory_used = pm

    d["disp_time_used"] = format_time_used(time_used)
    d["disp_memory"] = format_memory_used(memory_used)
    d["status"] = normalize_status(d.get("status") or "", float(d.get("score") or 0))
    if d["status"] == "AC":
        d["display_score"] = 100.0
    elif d["status"] in ("PENDING", "JUDGING"):
        d["display_score"] = float(d.get("score") or 0)
    else:
        d["display_score"] = 0.0
    d["disp_score"] = (
        "—" if d["status"] in ("PENDING", "JUDGING") else f"{d['display_score']:.0f}"
    )
    d["can_view_source"] = can_view_source
    d["can_rejudge"] = (
        is_admin() and bool(path) and Path(path).is_file()
    )
    return d


_SUBMISSION_LIST_SQL = (
    "SELECT s.id, s.nickname, s.status, s.score, s.created_at, s.problem_id, "
    "       s.alice_filename, s.alice_path, s.language, s.file_size, "
    "       s.time_used, s.memory_used, s.raw_output, "
    "       p.title AS problem_title, p.memory_limit AS problem_memory_limit, "
    "       p.visibility AS problem_visibility "
    "FROM submissions s JOIN problems p ON p.id = s.problem_id "
)


def _queue_submission(db, sid: int, *, detail: str = "已加入评测队列，请稍候。") -> None:
    db.execute(
        "UPDATE submissions SET status = 'PENDING', score = 0, detail = ?, "
        "raw_output = NULL, judged_at = NULL, time_used = NULL, memory_used = NULL, "
        "judge_started_at = NULL, judge_error = NULL, judge_worker = NULL, "
        "judge_sandbox = NULL WHERE id = ?",
        (detail, sid),
    )
    db.commit()
    enqueue_submission(sid)


def _submission_model(problem) -> str:
    problem_dir = Path(current_app.config["PROBLEMS_DIR"]) / problem["problem_dir"]
    try:
        with open(problem_dir / "problem.json", "r", encoding="utf-8") as f:
            return json.load(f).get("submission_model", "process_io")
    except OSError:
        return "process_io"


def _function_header(problem) -> str:
    problem_dir = Path(current_app.config["PROBLEMS_DIR"]) / problem["problem_dir"]
    try:
        with open(problem_dir / "problem.json", "r", encoding="utf-8") as f:
            return json.load(f).get("function_header", {}).get("filename", "")
    except OSError:
        return ""


# ---------------- 提交页 ----------------

@bp_submissions.route("/submit/<int:pid>", methods=["GET", "POST"])
def submit(pid: int):
    db = get_db()
    problem = db.execute(
        "SELECT * FROM problems WHERE id = ?", (pid,)
    ).fetchone()
    if problem is None:
        return render_template("error.html", code=404, msg=f"题目 #{pid} 不存在"), 404
    if problem["visibility"] != "published" and not is_admin():
        return render_template("error.html", code=404, msg=f"题目 #{pid} 不存在"), 404

    model = _submission_model(problem)
    function_header = _function_header(problem)

    def render_submit_form(status_code: int = 200, **extra):
        user = current_user()
        saved_nick = (
            user["username"] if user else (request.cookies.get(NICKNAME_COOKIE) or "").strip()
        )
        recent_rows = db.execute(
            _SUBMISSION_LIST_SQL
            + "WHERE s.problem_id = ? ORDER BY s.id DESC LIMIT 15",
            (pid,),
        ).fetchall()
        recent_submissions = [_submission_display(r) for r in recent_rows]
        ctx = {
            "problem": problem,
            "submission_model": model,
            "function_header": function_header,
            "default_nickname": saved_nick,
            "default_source_ext": _default_source_ext_for_user(db, user),
            "recent_submissions": recent_submissions,
            "form": request.form,
        }
        ctx.update(extra)
        return render_template(
            "submit.html",
            **ctx,
        ), status_code

    if request.method == "GET":
        return render_submit_form()[0]

    # ---- POST ----
    user = current_user()
    nickname = user["username"] if user else (request.form.get("nickname") or "").strip()
    communication = request.files.get("communication")
    source_code = (request.form.get("source_code") or "").strip()
    source_ext = (request.form.get("source_ext") or "").lower().strip(".")

    if not nickname:
        flash("请填写昵称", "danger")
        return render_submit_form(400)

    if user and request.form.get("nickname") and request.form.get("nickname").strip() != user["username"]:
        nickname = user["username"]

    has_upload = communication is not None and bool(communication.filename)
    has_paste = bool(source_code)
    if not has_upload and not has_paste:
        flash("请上传源码文件，或粘贴一份同时实现 Alice 和 Bob 逻辑的源码", "danger")
        return render_submit_form(400)

    if has_upload:
        src_name = secure_filename(communication.filename) or "communication.cpp"
    else:
        if model == "cpp_functions":
            source_ext = source_ext if source_ext in CPP_EXTS else "cpp"
            src_name = f"communication.{source_ext}"
        else:
            source_ext = source_ext if source_ext in ALLOWED_EXTS else "cpp"
            src_name = "Communication.java" if source_ext == "java" else f"submission.{source_ext}"
    ext = _ext_of(src_name)
    if model == "cpp_functions":
        if ext not in CPP_EXTS:
            flash("本题只支持 C++ 源文件：.cpp / .cc / .cxx", "danger")
            return render_submit_form(400)
        a_name = f"communication.{ext}"
        b_name = a_name
    else:
        if ext not in ALLOWED_EXTS:
            flash(f"不支持的文件扩展名，仅支持：{', '.join(sorted(ALLOWED_EXTS))}", "danger")
            return render_submit_form(400)
        if ext == "java":
            # Java public class 必须与文件名一致，同一源码保留原文件名分别编译成 alice/bob。
            a_name = src_name
            b_name = src_name
        else:
            a_name = f"alice.{ext}"
            b_name = f"bob.{ext}"

    if not _allowed(a_name) or not _allowed(b_name):
        flash(f"不支持的文件扩展名，仅支持：{', '.join(sorted(ALLOWED_EXTS))}", "danger")
        return render_submit_form(400)

    # 1. 先建一条 PENDING 记录拿到 id
    cur = db.execute(
        "INSERT INTO submissions "
        "(problem_id, nickname, alice_filename, alice_path, bob_filename, bob_path) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (pid, nickname, a_name, "", b_name, ""),
    )
    db.commit()
    sub_id = cur.lastrowid

    # 2. 存文件
    up_dir = Path(current_app.config["UPLOADS_DIR"]) / str(sub_id)
    up_dir.mkdir(parents=True, exist_ok=True)
    a_path = up_dir / a_name
    b_path = up_dir / b_name
    if model == "cpp_functions" or ext == "java":
        if has_upload:
            communication.save(a_path)
        else:
            a_path.write_text(source_code + "\n", encoding="utf-8")
        b_path = a_path
    else:
        data = communication.read() if has_upload else (source_code + "\n").encode("utf-8")
        a_path.write_bytes(data)
        b_path.write_bytes(data)

    file_size = a_path.stat().st_size
    language = language_from_filename(a_name)
    db.execute(
        "UPDATE submissions SET alice_path = ?, bob_path = ?, "
        "language = ?, file_size = ?, status = 'PENDING', detail = ? WHERE id = ?",
        (str(a_path), str(b_path), language, file_size, "已加入评测队列，请稍候。", sub_id),
    )
    db.commit()

    enqueue_submission(sub_id)

    resp = make_response(
        redirect(url_for("submissions.submission_detail", sid=sub_id))
    )
    resp.set_cookie(NICKNAME_COOKIE, nickname, max_age=86400 * 365)
    return resp


# ---------------- 状态轮询 API ----------------

@bp_submissions.route("/submission/<int:sid>/status")
def submission_status(sid: int):
    db = get_db()
    sub = db.execute(
        "SELECT s.id, s.status, s.score, s.detail, s.judged_at, "
        "s.time_used, s.memory_used, s.judge_started_at, s.judge_worker, "
        "s.judge_sandbox, s.judge_error, "
        "p.visibility AS problem_visibility "
        "FROM submissions s JOIN problems p ON p.id = s.problem_id "
        "WHERE s.id = ?",
        (sid,),
    ).fetchone()
    if sub is None:
        return {"error": "not_found"}, 404
    if sub["problem_visibility"] != "published" and not is_admin():
        return {"error": "not_found"}, 404

    ahead = int(
        db.execute(
            "SELECT COUNT(*) "
            "FROM submissions s JOIN problems p ON p.id = s.problem_id "
            "WHERE s.status IN ('PENDING', 'JUDGING') AND s.id < ? "
            "AND p.visibility = 'published'",
            (sid,),
        ).fetchone()[0]
    )
    queue_ahead = ahead + judge_queue.pending_count()

    status = normalize_status(sub["status"], float(sub["score"] or 0))
    done = status not in ("PENDING", "JUDGING")
    return jsonify({
        "id": sub["id"],
        "status": status,
        "score": float(sub["score"] or 0),
        "display_score": 100.0 if status == "AC" else (float(sub["score"] or 0) if status in ("PENDING", "JUDGING") else 0.0),
        "detail": sub["detail"] or "",
        "judged_at": sub["judged_at"].isoformat() if sub["judged_at"] else None,
        "time_used": sub["time_used"],
        "memory_used": sub["memory_used"],
        "judge_started_at": sub["judge_started_at"].isoformat() if sub["judge_started_at"] else None,
        "judge_worker": sub["judge_worker"],
        "judge_sandbox": sub["judge_sandbox"],
        "judge_error": sub["judge_error"],
        "queue_ahead": queue_ahead,
        "done": done,
    })


# ---------------- 单次结果页 ----------------

@bp_submissions.route("/submission/<int:sid>")
def submission_detail(sid: int):
    db = get_db()
    sub = db.execute(
        "SELECT s.*, p.title AS problem_title, p.problem_dir AS problem_dir, "
        "       p.memory_limit AS problem_memory_limit, p.visibility AS problem_visibility "
        "FROM submissions s JOIN problems p ON p.id = s.problem_id "
        "WHERE s.id = ?",
        (sid,),
    ).fetchone()
    if sub is None:
        return render_template("error.html", code=404, msg=f"提交 #{sid} 不存在"), 404
    if sub["problem_visibility"] != "published" and not is_admin():
        return render_template("error.html", code=404, msg=f"提交 #{sid} 不存在"), 404

    can_view_source = _can_view_submission(sub)
    sub_disp = _submission_display(sub)

    def _read_safe(path: str) -> str:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                return f.read(64 * 1024)
        except OSError:
            return "(无法读取源码)"

    if can_view_source:
        alice_code = _read_safe(sub["alice_path"])
        bob_code = _read_safe(sub["bob_path"])
    else:
        alice_code = bob_code = ""

    problem_dir = Path(current_app.config["PROBLEMS_DIR"]) / sub["problem_dir"]
    can_rejudge = (
        is_admin()
        and Path(sub["alice_path"]).is_file()
        and Path(sub["bob_path"]).is_file()
        and problem_dir.is_dir()
    )
    testcases = parse_testcase_results(sub["raw_output"] or "")
    communication_trace = parse_communication_trace(sub["raw_output"])
    failure_summary = testcase_failure_summary(testcases)
    same_source = sub["alice_path"] == sub["bob_path"]
    show_raw_log = True
    judge_diag = {
        "worker": sub["judge_worker"],
        "sandbox": sub["judge_sandbox"],
        "started_at": sub["judge_started_at"],
        "error": sub["judge_error"],
    }

    return render_template(
        "submission.html",
        sub=sub_disp,
        sub_disp=sub_disp,
        alice_code=alice_code,
        bob_code=bob_code,
        can_rejudge=can_rejudge,
        testcases=testcases,
        communication_trace=communication_trace,
        same_source=same_source,
        show_raw_log=show_raw_log,
        safe_log_excerpt=public_judge_excerpt(sub["raw_output"]),
        failure_summary=failure_summary,
        judge_diag=judge_diag,
        can_view_source=can_view_source,
        source_language_class=_highlight_language(
            sub["alice_filename"], sub["language"]
        ),
        compile_excerpt=(
            public_compile_excerpt(sub["raw_output"])
            if can_view_source and sub_disp["status"] == "CE"
            else ""
        ),
        result_message=public_result_message(sub["status"], sub["detail"]),
    )


# ---------------- 重测 ----------------

@bp_submissions.route("/submission/<int:sid>/rejudge", methods=["POST"])
@admin_required
def rejudge(sid: int):
    db = get_db()
    sub = db.execute(
        "SELECT s.*, p.problem_dir AS problem_dir "
        "FROM submissions s JOIN problems p ON p.id = s.problem_id "
        "WHERE s.id = ?",
        (sid,),
    ).fetchone()
    if sub is None:
        return render_template("error.html", code=404, msg=f"提交 #{sid} 不存在"), 404

    if not Path(sub["alice_path"]).is_file() or not Path(sub["bob_path"]).is_file():
        flash("源码文件缺失，无法重测。", "danger")
        return redirect(url_for("submissions.submission_detail", sid=sid))

    problem = db.execute(
        "SELECT * FROM problems WHERE id = ?", (sub["problem_id"],)
    ).fetchone()
    if problem is None:
        flash("题目已删除，无法重测。", "danger")
        return redirect(url_for("submissions.submission_detail", sid=sid))

    problem_dir = Path(current_app.config["PROBLEMS_DIR"]) / problem["problem_dir"]
    if not problem_dir.is_dir():
        flash("题目数据目录不存在，无法重测。", "danger")
        return redirect(url_for("submissions.submission_detail", sid=sid))

    _queue_submission(db, sid, detail="正在重新评测，请稍候刷新。")
    flash("已加入评测队列，请稍候。", "info")
    return redirect(url_for("submissions.submission_detail", sid=sid))


# ---------------- 管理员：评测队列 ----------------

@bp_submissions.route("/admin/judge")
@admin_required
def admin_judge_queue():
    db = get_db()
    counts = {
        row["status"]: row["n"]
        for row in db.execute(
            "SELECT status, COUNT(*) AS n FROM submissions "
            "WHERE status IN ('PENDING', 'JUDGING', 'ENV') GROUP BY status"
        ).fetchall()
    }
    job_counts = {
        row["status"]: row["n"]
        for row in db.execute(
            "SELECT status, COUNT(*) AS n FROM judge_jobs GROUP BY status"
        ).fetchall()
    }
    rows = db.execute(
        "SELECT s.id, s.nickname, s.status, s.detail, s.created_at, s.judge_started_at, "
        "       s.judge_worker, s.judge_error, s.judge_sandbox, p.title AS problem_title "
        "FROM submissions s JOIN problems p ON p.id = s.problem_id "
        "WHERE s.status IN ('PENDING', 'JUDGING', 'ENV') "
        "ORDER BY s.id DESC LIMIT 80"
    ).fetchall()
    job_rows = db.execute(
        """
        SELECT j.id AS job_id, j.submission_id, j.status AS job_status,
               j.priority, j.attempts, j.max_attempts, j.run_after,
               j.locked_at, j.locked_by, j.last_error, j.updated_at,
               s.status AS submission_status, s.nickname, p.title AS problem_title
        FROM judge_jobs j
        JOIN submissions s ON s.id = j.submission_id
        JOIN problems p ON p.id = s.problem_id
        WHERE j.status IN ('queued', 'running', 'failed')
        ORDER BY
            CASE j.status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END,
            j.priority DESC, j.run_after ASC, j.id ASC
        LIMIT 80
        """
    ).fetchall()
    queue_backend = {
        "backend": "SQLite",
        "db_path": current_app.config["DB_PATH"],
        "workers": int(current_app.config.get("JUDGE_WORKERS", 1)),
        "retry": "最多 3 次，失败后按 15-300 秒退避重试",
        "scope": "单 Web 进程/单机原型；多机部署建议迁移 Redis/Celery/RQ",
    }
    return render_template(
        "admin_judge.html",
        counts=counts,
        job_counts=job_counts,
        rows=rows,
        job_rows=job_rows,
        queue_backend=queue_backend,
        queue_pending=judge_queue.pending_count(),
        workers=int(current_app.config.get("JUDGE_WORKERS", 1)),
    )


@bp_submissions.route("/admin/judge/recover", methods=["POST"])
@admin_required
def admin_judge_recover():
    stale = recover_stale_submissions(current_app)
    pending = enqueue_all_pending(current_app)
    flash(
        f"已恢复 {stale} 条卡住评测，并将 {pending} 条等待中提交重新入队。",
        "success",
    )
    return redirect(url_for("submissions.admin_judge_queue"))


@bp_submissions.route("/admin/judge/requeue/<int:sid>", methods=["POST"])
@admin_required
def admin_judge_requeue(sid: int):
    db = get_db()
    sub = db.execute("SELECT id FROM submissions WHERE id = ?", (sid,)).fetchone()
    if sub is None:
        flash(f"提交 #{sid} 不存在。", "danger")
        return redirect(url_for("submissions.admin_judge_queue"))
    _queue_submission(db, sid, detail="管理员手动重新入队。")
    flash(f"提交 #{sid} 已重新入队。", "info")
    return redirect(url_for("submissions.admin_judge_queue"))


# ---------------- 历史列表 ----------------

@bp_submissions.route("/submissions")
def submission_list():
    db = get_db()
    pid = request.args.get("problem_id", type=int)
    problem_query = (request.args.get("problem") or "").strip()
    nick = (request.args.get("nickname") or "").strip()
    status = (request.args.get("status") or "").strip().upper()
    language = (request.args.get("language") or "").strip()
    page = request.args.get("page", 1, type=int)
    per_page = _parse_subs_per_page()
    if page < 1:
        page = 1

    valid_status = {
        "AC", "WA", "CE", "PE", "RE", "TLE", "MLE", "ENV", "PENDING", "JUDGING",
    }
    if status and status not in valid_status:
        status = ""

    default_languages = ["C", "C++", "Python", "Java"]
    db_languages = [
        row["language"]
        for row in db.execute(
            "SELECT DISTINCT s.language "
            "FROM submissions s JOIN problems p ON p.id = s.problem_id "
            "WHERE COALESCE(s.language, '') != '' "
            + ("" if is_admin() else "AND p.visibility = 'published' ")
            + "ORDER BY s.language"
        ).fetchall()
    ]
    language_options = sorted(
        {lang for lang in [*default_languages, *db_languages] if lang}
    )
    if language and language not in language_options:
        language = ""

    scope = (request.args.get("scope") or "").strip().lower()
    user = current_user()
    if scope == "mine" and user:
        nick = user["username"]

    cond, args = [], []
    if pid:
        cond.append("s.problem_id = ?")
        args.append(pid)
    elif problem_query:
        like = f"%{problem_query}%"
        if problem_query.isdigit():
            n = int(problem_query)
            cond.append(
                "(p.id = ? OR "
                "(SELECT COUNT(*) FROM problems p2 "
                "WHERE p2.visibility = 'published' AND p2.id <= p.id) = ? OR "
                "p.title LIKE ? OR p.problem_dir LIKE ?)"
            )
            args.extend([n, n, like, like])
        else:
            cond.append("(p.title LIKE ? OR p.problem_dir LIKE ?)")
            args.extend([like, like])
    if nick:
        if scope == "mine" and user:
            cond.append("s.nickname = ?")
            args.append(nick)
        else:
            cond.append("s.nickname LIKE ?")
            args.append(f"%{nick}%")
    if status:
        cond.append("s.status = ?")
        args.append(status)
    if language:
        cond.append("s.language = ?")
        args.append(language)
    if not is_admin():
        cond.append("p.visibility = 'published'")
    where_sql = ("WHERE " + " AND ".join(cond)) if cond else ""

    total_count = int(
        db.execute(
            "SELECT COUNT(*) "
            "FROM submissions s JOIN problems p ON p.id = s.problem_id "
            f"{where_sql}",
            args,
        ).fetchone()[0]
    )
    total_pages = max(1, (total_count + per_page - 1) // per_page) if total_count else 1
    if page > total_pages:
        page = total_pages
    offset = (page - 1) * per_page

    rows = db.execute(
        _SUBMISSION_LIST_SQL + f"{where_sql} ORDER BY s.id DESC LIMIT ? OFFSET ?",
        [*args, per_page, offset],
    ).fetchall()
    submissions = [_submission_display(r) for r in rows]
    has_in_progress = any(
        s["status"] in ("PENDING", "JUDGING") for s in submissions
    )

    list_query: dict = {"per_page": per_page}
    if pid:
        list_query["problem_id"] = pid
    elif problem_query:
        list_query["problem"] = problem_query
    if nick:
        list_query["nickname"] = nick
    if status:
        list_query["status"] = status
    if language:
        list_query["language"] = language
    if scope == "mine":
        list_query["scope"] = "mine"

    return render_template(
        "submissions.html",
        submissions=submissions,
        filter_pid=pid,
        filter_problem=problem_query if problem_query else (str(pid) if pid else ""),
        filter_nick=nick if scope != "mine" else "",
        filter_status=status,
        filter_language=language,
        filter_scope=scope if scope == "mine" else "",
        page=page,
        total_pages=total_pages,
        total_count=total_count,
        per_page=per_page,
        per_page_options=SUBS_PER_PAGE_OPTIONS,
        pagination_items=pagination_items(page, total_pages),
        has_prev=page > 1,
        has_next=page < total_pages,
        list_query=list_query,
        status_options=sorted(valid_status),
        language_options=language_options,
        has_in_progress=has_in_progress,
    )
