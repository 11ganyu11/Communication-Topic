"""Permission helpers for the communication judge prototype.

The project intentionally has no ordinary user account system: submissions are
anonymous apart from the nickname entered on the submit page.  Administration is
still protected by a small session-based admin login so only maintainers can
create, edit, delete and operate problems.
"""
from __future__ import annotations

import hmac
from functools import wraps
from typing import Callable, TypeVar

from flask import (
    current_app,
    flash,
    has_request_context,
    redirect,
    request,
    session,
    url_for,
)

F = TypeVar("F", bound=Callable)


def current_user_id() -> int | None:
    return None


def current_user() -> dict | None:
    return None


def is_logged_in() -> bool:
    return False


def is_admin() -> bool:
    if not has_request_context():
        return False
    return bool(session.get("is_admin"))


def verify_admin(username: str, password: str) -> bool:
    cfg_username = str(current_app.config.get("ADMIN_USERNAME", "admin"))
    cfg_password = str(current_app.config.get("ADMIN_PASSWORD", "admin"))
    return hmac.compare_digest(username, cfg_username) and hmac.compare_digest(
        password, cfg_password
    )


def login_admin() -> None:
    session.clear()
    session.permanent = True
    session["is_admin"] = True


def logout_admin() -> None:
    session.clear()


def _next_url() -> str:
    if request.query_string:
        return request.full_path.rstrip("?")
    return request.path


def user_required(view: F) -> F:
    """Compatibility decorator.

    Ordinary user accounts do not exist in this prototype.  This decorator is
    kept for legacy imports and currently behaves like an admin gate.
    """

    @wraps(view)
    def wrapped(*args, **kwargs):
        if is_admin():
            return view(*args, **kwargs)
        flash("请先登录管理员账号。", "warning")
        return redirect(url_for("auth.admin_login", next=_next_url()))

    return wrapped  # type: ignore[return-value]


def admin_required(view: F) -> F:
    """Require the administrator session."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not is_admin():
            flash("该操作需要管理员登录。", "warning")
            return redirect(url_for("auth.admin_login", next=_next_url()))
        return view(*args, **kwargs)

    return wrapped  # type: ignore[return-value]
