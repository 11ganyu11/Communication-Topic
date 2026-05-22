"""管理员登录 / 登出。"""
from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for

from auth_util import is_admin, login_admin, logout_admin, verify_admin

bp_auth = Blueprint("auth", __name__)


def _safe_next_url(target: str | None) -> str:
    if not target or not target.startswith("/") or target.startswith("//"):
        return url_for("problems.problem_list")
    return target


@bp_auth.route("/login", methods=["GET", "POST"])
def login():
    if is_admin():
        return redirect(_safe_next_url(request.args.get("next")))

    if request.method == "GET":
        return render_template("login.html", next_url=request.args.get("next", ""))

    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    next_url = _safe_next_url(request.form.get("next") or request.args.get("next"))

    if verify_admin(username, password):
        login_admin()
        flash("管理员登录成功。", "success")
        return redirect(next_url)

    flash("用户名或密码错误。", "danger")
    return render_template("login.html", next_url=next_url, username=username), 401


@bp_auth.route("/logout", methods=["POST"])
def logout():
    logout_admin()
    flash("已退出管理员登录。", "info")
    return redirect(url_for("problems.problem_list"))
