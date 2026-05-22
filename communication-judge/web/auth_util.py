"""管理员会话与权限检查。"""
from __future__ import annotations

from functools import wraps
from typing import Callable, TypeVar

from flask import current_app, flash, redirect, request, session, url_for

F = TypeVar("F", bound=Callable)


def is_admin() -> bool:
    return bool(session.get("is_admin"))


def verify_admin(username: str, password: str) -> bool:
    return (
        username == current_app.config["ADMIN_USERNAME"]
        and password == current_app.config["ADMIN_PASSWORD"]
    )


def login_admin() -> None:
    session["is_admin"] = True
    session.permanent = True


def logout_admin() -> None:
    session.pop("is_admin", None)


def admin_required(view: F) -> F:
    """仅管理员可访问（录入 / 删除题目等）。"""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_admin():
            flash("请先登录管理员账号。", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped  # type: ignore[return-value]
