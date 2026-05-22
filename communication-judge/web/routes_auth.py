"""Administrator login routes.

There is no ordinary user account system.  These routes only protect the
authoring and operations pages.
"""
from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, url_for

from auth_util import is_admin, login_admin, logout_admin, verify_admin

bp_auth = Blueprint("auth", __name__)


def _safe_next(next_url: str | None) -> str:
    if next_url and next_url.startswith("/") and not next_url.startswith("//"):
        return next_url
    return url_for("admin.dashboard")


@bp_auth.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    next_url = request.values.get("next") or ""
    if request.method == "GET":
        if is_admin():
            return redirect(_safe_next(next_url))
        return render_template("admin_login.html", next_url=next_url, username="")

    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    if verify_admin(username, password):
        login_admin()
        flash("管理员已登录。", "success")
        return redirect(_safe_next(next_url))

    flash("管理员账号或密码错误。", "danger")
    return (
        render_template(
            "admin_login.html",
            next_url=next_url,
            username=username,
        ),
        401,
    )


@bp_auth.route("/admin/logout", methods=["POST"])
def admin_logout():
    logout_admin()
    flash("管理员已退出。", "info")
    return redirect(url_for("home.index"))
