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

【可以扩展的功能（标了 TODO 的地方）】
- 提交后异步评测 + 状态轮询（现在是同步，按一下要等几秒）
- 排行榜
- 代码高亮显示
"""
from __future__ import annotations

import os
import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from flask import (
    Blueprint, current_app, flash, make_response, redirect, render_template,
    request, url_for,
)
from werkzeug.utils import secure_filename

from auth_util import is_admin
from models import get_db
from judger import JudgeResult, judge
from oj_util import (
    format_file_size,
    format_memory_used,
    format_time_used,
    language_from_filename,
    normalize_status,
    parse_resource_maxima,
    parse_testcase_results,
    public_result_message,
)


bp_submissions = Blueprint("submissions", __name__)

SUBS_PER_PAGE = 30
NICKNAME_COOKIE = "cj_nickname"
ALLOWED_EXTS = {"cpp", "cc", "cxx", "c", "py", "java"}
CPP_EXTS = {"cpp", "cc", "cxx"}


def _ext_of(filename: str) -> str:
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _allowed(filename: str) -> bool:
    return _ext_of(filename) in ALLOWED_EXTS


def _submission_display(row) -> dict:
    """为列表展示补齐语言、文件大小、用时、内存等字段。"""
    d = dict(row)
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
    d["can_rejudge"] = bool(path) and Path(path).is_file()
    return d


_SUBMISSION_LIST_SQL = (
    "SELECT s.id, s.nickname, s.status, s.score, s.created_at, s.problem_id, "
    "       s.alice_filename, s.alice_path, s.language, s.file_size, "
    "       s.time_used, s.memory_used, s.raw_output, "
    "       p.title AS problem_title, p.memory_limit AS problem_memory_limit "
    "FROM submissions s JOIN problems p ON p.id = s.problem_id "
)


def _judge_metrics(result: JudgeResult) -> tuple[float | None, int | None]:
    """优先取各测试点 [metrics] 最大值，否则退回整次评测耗时。"""
    max_time, max_mem = parse_resource_maxima(result.raw_output)
    time_used = max_time if max_time is not None else result.time_used
    if time_used is None and result.elapsed_sec > 0:
        time_used = result.elapsed_sec
    memory_used = max_mem if max_mem is not None else result.memory_used_kb
    return time_used, memory_used


def _execute_judge(db, sub, problem) -> JudgeResult:
    """用已保存的源码对某次提交重新跑评测，并写回数据库。"""
    db.execute("UPDATE submissions SET status = 'JUDGING' WHERE id = ?", (sub["id"],))
    db.commit()

    problem_dir = Path(current_app.config["PROBLEMS_DIR"]) / problem["problem_dir"]
    result = judge(
        run_sh=current_app.config["RUN_SH"],
        problem_dir=str(problem_dir),
        alice_src=sub["alice_path"],
        bob_src=sub["bob_path"],
    )
    time_used, memory_used = _judge_metrics(result)
    status = normalize_status(result.status, result.score)
    db.execute(
        "UPDATE submissions SET status = ?, score = ?, detail = ?, "
        "raw_output = ?, judged_at = ?, time_used = ?, memory_used = ? WHERE id = ?",
        (
            status,
            result.score,
            result.detail,
            result.raw_output,
            datetime.utcnow(),
            time_used,
            memory_used,
            sub["id"],
        ),
    )
    db.commit()
    return result


def _run_judge_for_submission(app, sid: int) -> None:
    """后台评测入口：使用独立 SQLite 连接，避免跨线程复用请求连接。"""
    with app.app_context():
        db = sqlite3.connect(app.config["DB_PATH"], detect_types=sqlite3.PARSE_DECLTYPES)
        db.row_factory = sqlite3.Row
        try:
            sub = db.execute(
                "SELECT s.*, p.problem_dir AS problem_dir "
                "FROM submissions s JOIN problems p ON p.id = s.problem_id "
                "WHERE s.id = ?",
                (sid,),
            ).fetchone()
            if sub is None:
                return
            problem = db.execute(
                "SELECT * FROM problems WHERE id = ?", (sub["problem_id"],)
            ).fetchone()
            if problem is None:
                db.execute(
                    "UPDATE submissions SET status = 'ENV', score = 0, detail = ?, judged_at = ? "
                    "WHERE id = ?",
                    ("题目不存在，无法评测。", datetime.utcnow(), sid),
                )
                db.commit()
                return
            _execute_judge(db, sub, problem)
        except Exception as exc:
            db.execute(
                "UPDATE submissions SET status = 'ENV', score = 0, detail = ?, judged_at = ? "
                "WHERE id = ?",
                (f"后台评测异常：{exc}", datetime.utcnow(), sid),
            )
            db.commit()
        finally:
            db.close()


def _start_judge_async(sid: int) -> None:
    app = current_app._get_current_object()
    thread = threading.Thread(
        target=_run_judge_for_submission,
        args=(app, sid),
        daemon=True,
    )
    thread.start()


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

    model = _submission_model(problem)
    function_header = _function_header(problem)

    def render_submit_form(status_code: int = 200, **extra):
        saved_nick = (request.cookies.get(NICKNAME_COOKIE) or "").strip()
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
    nickname = (request.form.get("nickname") or "").strip()
    communication = request.files.get("communication")
    source_code = (request.form.get("source_code") or "").strip()
    source_ext = (request.form.get("source_ext") or "").lower().strip(".")

    if not nickname:
        flash("请填写昵称", "danger")
        return render_submit_form(400)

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
        "language = ?, file_size = ?, status = 'JUDGING' WHERE id = ?",
        (str(a_path), str(b_path), language, file_size, sub_id),
    )
    db.commit()

    _start_judge_async(sub_id)

    resp = make_response(
        redirect(url_for("submissions.submission_detail", sid=sub_id))
    )
    resp.set_cookie(NICKNAME_COOKIE, nickname, max_age=86400 * 365)
    return resp


# ---------------- 单次结果页 ----------------

@bp_submissions.route("/submission/<int:sid>")
def submission_detail(sid: int):
    db = get_db()
    sub = db.execute(
        "SELECT s.*, p.title AS problem_title, p.problem_dir AS problem_dir, "
        "       p.memory_limit AS problem_memory_limit "
        "FROM submissions s JOIN problems p ON p.id = s.problem_id "
        "WHERE s.id = ?",
        (sid,),
    ).fetchone()
    if sub is None:
        return render_template("error.html", code=404, msg=f"提交 #{sid} 不存在"), 404

    sub_disp = _submission_display(sub)

    # 读源码内容（截断防止超大）
    def _read_safe(path: str) -> str:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                data = f.read(64 * 1024)
            return data
        except OSError:
            return "(无法读取源码)"
    alice_code = _read_safe(sub["alice_path"])
    bob_code   = _read_safe(sub["bob_path"])

    problem_dir = Path(current_app.config["PROBLEMS_DIR"]) / sub["problem_dir"]
    can_rejudge = (
        Path(sub["alice_path"]).is_file()
        and Path(sub["bob_path"]).is_file()
        and problem_dir.is_dir()
    )
    testcases = parse_testcase_results(sub["raw_output"] or "")
    same_source = sub["alice_path"] == sub["bob_path"]
    show_raw_log = is_admin()

    return render_template(
        "submission.html",
        sub=sub_disp,
        sub_disp=sub_disp,
        alice_code=alice_code,
        bob_code=bob_code,
        can_rejudge=can_rejudge,
        testcases=testcases,
        same_source=same_source,
        show_raw_log=show_raw_log,
        result_message=public_result_message(sub["status"], sub["detail"]),
    )


# ---------------- 重测 ----------------

@bp_submissions.route("/submission/<int:sid>/rejudge", methods=["POST"])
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

    db.execute(
        "UPDATE submissions SET status = 'JUDGING', score = 0, detail = ?, raw_output = NULL, "
        "judged_at = NULL, time_used = NULL, memory_used = NULL WHERE id = ?",
        ("正在重新评测，请稍候刷新。", sid),
    )
    db.commit()
    _start_judge_async(sid)
    flash("已开始重新评测，请稍候。", "info")
    return redirect(url_for("submissions.submission_detail", sid=sid))


# ---------------- 历史列表 ----------------

@bp_submissions.route("/submissions")
def submission_list():
    db = get_db()
    pid = request.args.get("problem_id", type=int)
    problem_query = (request.args.get("problem") or "").strip()
    nick = (request.args.get("nickname") or "").strip()
    status = (request.args.get("status") or "").strip().upper()
    page = request.args.get("page", 1, type=int)
    if page < 1:
        page = 1

    valid_status = {
        "AC", "WA", "CE", "PE", "RE", "TLE", "MLE", "ENV", "PENDING", "JUDGING",
    }
    if status and status not in valid_status:
        status = ""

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
                "(SELECT COUNT(*) FROM problems p2 WHERE p2.id <= p.id) = ? OR "
                "p.title LIKE ? OR p.problem_dir LIKE ?)"
            )
            args.extend([n, n, like, like])
        else:
            cond.append("(p.title LIKE ? OR p.problem_dir LIKE ?)")
            args.extend([like, like])
    if nick:
        cond.append("s.nickname LIKE ?")
        args.append(f"%{nick}%")
    if status:
        cond.append("s.status = ?")
        args.append(status)
    where_sql = ("WHERE " + " AND ".join(cond)) if cond else ""

    total_count = int(
        db.execute(
            "SELECT COUNT(*) "
            "FROM submissions s JOIN problems p ON p.id = s.problem_id "
            f"{where_sql}",
            args,
        ).fetchone()[0]
    )
    total_pages = max(1, (total_count + SUBS_PER_PAGE - 1) // SUBS_PER_PAGE)
    if page > total_pages:
        page = total_pages
    offset = (page - 1) * SUBS_PER_PAGE

    rows = db.execute(
        _SUBMISSION_LIST_SQL + f"{where_sql} ORDER BY s.id DESC LIMIT ? OFFSET ?",
        [*args, SUBS_PER_PAGE, offset],
    ).fetchall()
    submissions = [_submission_display(r) for r in rows]

    list_query: dict = {}
    if pid:
        list_query["problem_id"] = pid
    elif problem_query:
        list_query["problem"] = problem_query
    if nick:
        list_query["nickname"] = nick
    if status:
        list_query["status"] = status

    return render_template(
        "submissions.html",
        submissions=submissions,
        filter_pid=pid,
        filter_problem=problem_query if problem_query else (str(pid) if pid else ""),
        filter_nick=nick,
        filter_status=status,
        page=page,
        total_pages=total_pages,
        total_count=total_count,
        list_query=list_query,
        status_options=sorted(valid_status),
    )


# ---------------- TODO（B 可选扩展）----------------
# @bp_submissions.route("/submission/<int:sid>/rejudge", methods=["POST"])
# def rejudge(sid: int):
#     ... 重新调 judge() 然后更新记录
#
# 异步队列：把第 3 步的 judge() 调用换成投递任务，
# 路由立刻返回 sub_id 让前端轮询 status
