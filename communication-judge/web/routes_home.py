"""首页：通信题评测原型概览与最近提交。"""
from __future__ import annotations

from flask import Blueprint, render_template

from auth_util import is_admin
from models import get_db

bp_home = Blueprint("home", __name__)


@bp_home.route("/")
def index():
    db = get_db()
    admin_view = is_admin()
    public_problem_filter = "" if admin_view else "WHERE visibility = 'published'"
    public_submission_filter = (
        "" if admin_view else "WHERE p.visibility = 'published'"
    )
    public_submission_and = (
        "WHERE s.status IN ('PENDING', 'JUDGING')"
        if admin_view
        else "WHERE s.status IN ('PENDING', 'JUDGING') AND p.visibility = 'published'"
    )
    stats = {
        "problems": int(
            db.execute(
                f"SELECT COUNT(*) FROM problems {public_problem_filter}"
            ).fetchone()[0]
        ),
        "submissions": int(
            db.execute(
                "SELECT COUNT(*) FROM submissions s JOIN problems p ON p.id = s.problem_id "
                f"{public_submission_filter}"
            ).fetchone()[0]
        ),
        "participants": int(
            db.execute(
                "SELECT COUNT(DISTINCT s.nickname) FROM submissions s "
                "JOIN problems p ON p.id = s.problem_id "
                f"{public_submission_filter}"
            ).fetchone()[0]
        ),
        "ac_submissions": int(
            db.execute(
                "SELECT COUNT(*) FROM submissions s JOIN problems p ON p.id = s.problem_id "
                + (
                    "WHERE s.status = 'AC'"
                    if admin_view
                    else "WHERE s.status = 'AC' AND p.visibility = 'published'"
                )
            ).fetchone()[0]
        ),
        "pending": int(
            db.execute(
                "SELECT COUNT(*) FROM submissions s JOIN problems p ON p.id = s.problem_id "
                f"{public_submission_and}"
            ).fetchone()[0]
        ),
    }
    recent = db.execute(
        "SELECT s.id, s.nickname, s.status, s.score, s.created_at, "
        "       s.problem_id, p.title AS problem_title "
        "FROM submissions s JOIN problems p ON p.id = s.problem_id "
        f"{public_submission_filter} "
        "ORDER BY s.id DESC LIMIT 12"
    ).fetchall()
    return render_template(
        "home.html",
        stats=stats,
        recent=recent,
    )
