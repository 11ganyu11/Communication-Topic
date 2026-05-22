"""首页：平台概览、最近提交、通过榜。"""
from __future__ import annotations

from flask import Blueprint, render_template

from models import get_db

bp_home = Blueprint("home", __name__)


@bp_home.route("/")
def index():
    db = get_db()
    stats = {
        "problems": int(db.execute("SELECT COUNT(*) FROM problems").fetchone()[0]),
        "submissions": int(db.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]),
        "users": int(
            db.execute("SELECT COUNT(DISTINCT nickname) FROM submissions").fetchone()[0]
        ),
        "ac_submissions": int(
            db.execute(
                "SELECT COUNT(*) FROM submissions WHERE status = 'AC'"
            ).fetchone()[0]
        ),
    }
    recent = db.execute(
        "SELECT s.id, s.nickname, s.status, s.score, s.created_at, "
        "       s.problem_id, p.title AS problem_title "
        "FROM submissions s JOIN problems p ON p.id = s.problem_id "
        "ORDER BY s.id DESC LIMIT 12"
    ).fetchall()
    leaderboard = db.execute(
        "SELECT nickname, COUNT(*) AS ac_count "
        "FROM submissions WHERE status = 'AC' "
        "GROUP BY nickname ORDER BY ac_count DESC, nickname ASC LIMIT 10"
    ).fetchall()
    return render_template(
        "home.html",
        stats=stats,
        recent=recent,
        leaderboard=leaderboard,
    )
