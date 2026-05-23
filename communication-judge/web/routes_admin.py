"""Prototype operations routes: dashboard and submission maintenance."""
from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for

from auth_util import admin_required
from judge_queue import judge_queue
from models import get_db

bp_admin = Blueprint("admin", __name__, url_prefix="/admin")


def _count(db, sql: str, args: tuple = ()) -> int:
    return int(db.execute(sql, args).fetchone()[0])


def _admin_stats(db) -> dict:
    return {
        "problems": _count(db, "SELECT COUNT(*) FROM problems"),
        "draft_problems": _count(
            db, "SELECT COUNT(*) FROM problems WHERE visibility = 'draft'"
        ),
        "hidden_problems": _count(
            db, "SELECT COUNT(*) FROM problems WHERE visibility = 'hidden'"
        ),
        "submissions": _count(db, "SELECT COUNT(*) FROM submissions"),
        "participants": _count(db, "SELECT COUNT(DISTINCT nickname) FROM submissions"),
        "pending_judge": _count(
            db,
            "SELECT COUNT(*) FROM submissions WHERE status IN ('PENDING', 'JUDGING')",
        ),
        "env_fail": _count(db, "SELECT COUNT(*) FROM submissions WHERE status = 'ENV'"),
    }


def _judge_monitor(db) -> dict:
    job_counts = {
        row["status"]: int(row["n"] or 0)
        for row in db.execute(
            "SELECT status, COUNT(*) AS n FROM judge_jobs GROUP BY status"
        ).fetchall()
    }
    avg_time = db.execute(
        "SELECT AVG(time_used) FROM submissions WHERE time_used IS NOT NULL"
    ).fetchone()[0]
    disk = shutil.disk_usage(current_app.config["PROJECT_ROOT"])
    recent_errors = db.execute(
        """
        SELECT s.id, s.nickname, s.status, s.judge_error, s.detail, s.created_at,
               p.title AS problem_title
        FROM submissions s
        JOIN problems p ON p.id = s.problem_id
        WHERE s.status = 'ENV' OR COALESCE(s.judge_error, '') != ''
        ORDER BY s.id DESC
        LIMIT 8
        """
    ).fetchall()
    return {
        "job_counts": job_counts,
        "avg_time": float(avg_time) if avg_time is not None else None,
        "disk_total": disk.total,
        "disk_used": disk.used,
        "disk_free": disk.free,
        "recent_errors": recent_errors,
    }


def _isolate_cgroup_status() -> dict:
    isolate_bin = os.environ.get("CJ_ISOLATE_BIN", "isolate")
    isolate_path = shutil.which(isolate_bin)
    cg_file = Path("/run/isolate/cgroup")
    if not isolate_path:
        return {
            "available": False,
            "label": "不可用",
            "detail": f"找不到 {isolate_bin}",
        }
    if not cg_file.is_file():
        return {
            "available": False,
            "label": "rlimit-only",
            "detail": "未发现 /run/isolate/cgroup，当前会回退到 rlimit。",
        }
    try:
        root = cg_file.read_text(encoding="utf-8").strip()
    except OSError as exc:
        return {
            "available": False,
            "label": "rlimit-only",
            "detail": f"无法读取 cgroup 配置：{exc}",
        }
    root_path = Path(root)
    if not root or "init.scope" in root or not (root_path / "cpuset.cpus").is_file():
        return {
            "available": False,
            "label": "rlimit-only",
            "detail": "cgroup 不满足 isolate --cg 要求。",
        }
    return {
        "available": True,
        "label": "isolate/cgroup",
        "detail": root,
    }


def _sandbox_status() -> dict:
    sandbox_enabled = os.environ.get("CJ_SANDBOX", "1") != "0"
    isolate = _isolate_cgroup_status()
    seccomp = os.environ.get("CJ_SECCOMP", "auto")
    no_net = os.environ.get("CJ_NO_NET", "1")
    max_proc = os.environ.get("CJ_MAX_PROC", "256")
    fsize_kb = os.environ.get("CJ_FSIZE_KB", "65536")
    warnings: list[str] = []

    if not sandbox_enabled:
        mode = "none"
        warnings.append("CJ_SANDBOX=0，未启用 isolate，当前只依赖 judge 进程内限制。")
    elif isolate["available"]:
        mode = "isolate"
    else:
        mode = "rlimit-only"
        warnings.append(isolate["detail"])

    if platform.system() != "Linux":
        warnings.append("非 Linux 环境无法完整使用 fork/rlimit/seccomp。")
    if seccomp in {"0", "false", "FALSE", "off", "OFF"}:
        warnings.append("seccomp 已关闭。")
    else:
        warnings.append("Python/Java 包装脚本默认跳过 seccomp，只使用 isolate/rlimit/禁网约束。")
    if no_net not in {"1", "true", "TRUE", "on", "ON"}:
        warnings.append("CJ_NO_NET 未开启，选手进程可能保留网络命名空间。")

    return {
        "mode": mode,
        "sandbox_enabled": sandbox_enabled,
        "isolate": isolate,
        "seccomp": seccomp,
        "no_net": no_net,
        "max_proc": max_proc,
        "fsize_kb": fsize_kb,
        "warnings": warnings,
    }


@bp_admin.route("/")
@admin_required
def dashboard():
    db = get_db()
    recent_problems = db.execute(
        "SELECT id, title, problem_dir, visibility, created_at "
        "FROM problems ORDER BY id DESC LIMIT 6"
    ).fetchall()
    recent_fail = db.execute(
        "SELECT s.id, s.nickname, s.status, s.created_at, p.title AS problem_title "
        "FROM submissions s JOIN problems p ON p.id = s.problem_id "
        "WHERE s.status IN ('ENV', 'PENDING', 'JUDGING') "
        "ORDER BY s.id DESC LIMIT 8"
    ).fetchall()
    return render_template(
        "admin_dashboard.html",
        stats=_admin_stats(db),
        monitor=_judge_monitor(db),
        sandbox=_sandbox_status(),
        queue_pending=judge_queue.pending_count(),
        workers=int(current_app.config.get("JUDGE_WORKERS", 1)),
        recent_problems=recent_problems,
        recent_fail=recent_fail,
    )


@bp_admin.route("/submissions/<int:sid>/delete", methods=["POST"])
@admin_required
def submission_delete(sid: int):
    db = get_db()
    sub = db.execute("SELECT id FROM submissions WHERE id = ?", (sid,)).fetchone()
    if sub is None:
        flash(f"提交 #{sid} 不存在。", "danger")
        return redirect(url_for("submissions.submission_list"))

    db.execute("DELETE FROM submissions WHERE id = ?", (sid,))
    db.commit()

    up_dir = Path(current_app.config["UPLOADS_DIR"]) / str(sid)
    if up_dir.is_dir():
        shutil.rmtree(up_dir, ignore_errors=True)

    flash(f"已删除提交 #{sid}。", "success")
    referrer = request.referrer or ""
    if f"/submission/{sid}" in referrer:
        return redirect(url_for("submissions.submission_list"))
    return redirect(referrer or url_for("submissions.submission_list"))
