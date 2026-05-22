"""
通信题评测演示平台 - Flask 入口
================================

启动方式：
    cd communication-judge/web
    pip install -r requirements.txt
    python app.py
然后浏览器打开  http://127.0.0.1:5000/

目录约定：
    web/instance/judge.db        SQLite 数据库（自动创建）
    web/uploads/<submission_id>/ 每次提交保存选手代码的目录
    ../problems/<problem_id>/    题目目录（A 录入题目时自动建立）
"""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import os

from flask import Flask, render_template

from auth_util import is_admin
from markdown_util import render_markdown
from models import db_init
from oj_util import (
    format_file_size,
    format_memory_used,
    format_time,
    format_time_used,
    language_from_filename,
    public_result_message,
    status_badge_class,
    status_label,
)
from routes_home import bp_home
from routes_auth import bp_auth
from routes_problems import bp_problems
from routes_submissions import bp_submissions
from judge_queue import init_judge_workers
from routes_admin import bp_admin


# ---------- 路径常量（被多个模块复用）----------
WEB_ROOT      = Path(__file__).resolve().parent
PROJECT_ROOT  = WEB_ROOT.parent                       # communication-judge/
PROBLEMS_DIR  = PROJECT_ROOT / "problems"             # 题库
UPLOADS_DIR   = WEB_ROOT / "uploads"                  # 选手提交
INSTANCE_DIR  = WEB_ROOT / "instance"
DB_PATH       = INSTANCE_DIR / "judge.db"
RUN_SH        = PROJECT_ROOT / "scripts" / "run.sh"


def create_app() -> Flask:
    app = Flask(__name__, instance_path=str(INSTANCE_DIR))

    # 让所有模块都能通过 app.config 拿到这几个路径，避免硬编码
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "change-me-in-real-deploy"),
        ADMIN_USERNAME=os.environ.get("ADMIN_USERNAME", "admin"),
        ADMIN_PASSWORD=os.environ.get("ADMIN_PASSWORD", "admin"),
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
        PROJECT_ROOT=str(PROJECT_ROOT),
        PROBLEMS_DIR=str(PROBLEMS_DIR),
        UPLOADS_DIR=str(UPLOADS_DIR),
        DB_PATH=str(DB_PATH),
        RUN_SH=str(RUN_SH),
        MAX_CONTENT_LENGTH=200 * 1024 * 1024, # 允许导入较大的测试点压缩包
        JUDGE_WORKERS=int(os.environ.get("JUDGE_WORKERS", "1")),
    )

    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    PROBLEMS_DIR.mkdir(parents=True, exist_ok=True)

    db_init(app)
    init_judge_workers(app)

    app.jinja_env.filters["md"] = render_markdown
    app.jinja_env.filters["fmt_time"] = format_time
    app.jinja_env.filters["fmt_file_size"] = format_file_size
    app.jinja_env.filters["fmt_time_used"] = format_time_used
    app.jinja_env.filters["fmt_memory"] = format_memory_used
    app.jinja_env.filters["lang_from_file"] = language_from_filename
    app.jinja_env.filters["status_label"] = status_label
    app.jinja_env.filters["status_badge_class"] = status_badge_class
    app.jinja_env.filters["public_result_msg"] = public_result_message

    @app.template_global()
    def page_url(endpoint: str, page: int = 1, params: dict | None = None) -> str:
        """Jinja 中生成带查询参数的分页链接（模板不支持 **dict 展开）。"""
        from flask import url_for
        kw = dict(params or {})
        kw["page"] = page
        return url_for(endpoint, **kw)

    @app.context_processor
    def _inject_globals():
        from flask import request

        return {
            "is_admin": is_admin(),
            "current_user": None,
            "current_endpoint": request.endpoint or "",
        }

    app.register_blueprint(bp_home)
    app.register_blueprint(bp_auth)
    app.register_blueprint(bp_problems)
    app.register_blueprint(bp_submissions)
    app.register_blueprint(bp_admin)

    @app.errorhandler(404)
    def not_found(_e):
        return render_template("error.html", code=404, msg="页面不存在"), 404

    @app.errorhandler(500)
    def server_error(_e):
        return render_template("error.html", code=500, msg="服务器内部错误"), 500

    return app


if __name__ == "__main__":
    app = create_app()
    # debug=True 会自动重载，开发友好
    app.run(host="0.0.0.0", port=5000, debug=True)
