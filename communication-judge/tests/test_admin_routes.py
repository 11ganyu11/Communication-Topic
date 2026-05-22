#!/usr/bin/env python3
"""Smoke tests for public routes and the admin-only gate."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

WEB_ROOT = Path(__file__).resolve().parents[1] / "web"
sys.path.insert(0, str(WEB_ROOT))

import app as app_module  # noqa: E402
from models import db_init  # noqa: E402


def _make_app(tmp: Path):
    (tmp / "uploads").mkdir(parents=True, exist_ok=True)
    (tmp / "instance").mkdir(parents=True, exist_ok=True)

    orig_init = app_module.init_judge_workers
    app_module.init_judge_workers = lambda _app: None
    try:
        app = app_module.create_app()
    finally:
        app_module.init_judge_workers = orig_init

    app.config.update(
        TESTING=True,
        DB_PATH=str(tmp / "instance" / "test.db"),
        UPLOADS_DIR=str(tmp / "uploads"),
        ADMIN_USERNAME="root",
        ADMIN_PASSWORD="secret",
    )
    db_init(app)
    return app


def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        app = _make_app(Path(td))
        client = app.test_client()

        assert client.get("/").status_code == 200
        assert client.get("/problems").status_code == 200
        assert client.get("/submissions").status_code == 200

        for path in ("/admin/", "/admin/judge", "/problem/new"):
            r = client.get(path)
            assert r.status_code == 302, f"{path} should redirect, got {r.status_code}"
            assert "/admin/login" in r.headers["Location"]

        bad = client.post(
            "/admin/login",
            data={"username": "root", "password": "wrong"},
        )
        assert bad.status_code == 401

        ok = client.post(
            "/admin/login",
            data={"username": "root", "password": "secret", "next": "/problem/new"},
        )
        assert ok.status_code == 302
        assert ok.headers["Location"].endswith("/problem/new")

        for path in ("/admin/", "/admin/judge", "/problem/new"):
            r = client.get(path)
            assert r.status_code == 200, f"{path} -> {r.status_code}"

        out = client.post("/admin/logout")
        assert out.status_code == 302
        assert client.get("/admin/").status_code == 302

    print("all passed")


if __name__ == "__main__":
    main()
