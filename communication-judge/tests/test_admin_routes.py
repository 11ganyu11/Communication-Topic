#!/usr/bin/env python3
"""Smoke tests for public routes and the admin-only gate."""
from __future__ import annotations

import sys
import tempfile
import json
from pathlib import Path

WEB_ROOT = Path(__file__).resolve().parents[1] / "web"
sys.path.insert(0, str(WEB_ROOT))

import app as app_module  # noqa: E402
from models import db_init, open_db  # noqa: E402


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
        PROBLEMS_DIR=str(tmp / "problems"),
        UPLOADS_DIR=str(tmp / "uploads"),
        ADMIN_USERNAME="root",
        ADMIN_PASSWORD="secret",
    )
    (tmp / "problems").mkdir(parents=True, exist_ok=True)
    db_init(app)
    return app


def _insert_problem(app, slug: str = "selftest-demo", visibility: str = "published") -> int:
    problem_root = Path(app.config["PROBLEMS_DIR"]) / slug
    (problem_root / "testdata").mkdir(parents=True, exist_ok=True)
    (problem_root / "samples").mkdir(parents=True, exist_ok=True)
    (problem_root / "checker.cpp").write_text(
        '#include "checkerlib.hpp"\nint main(int argc, char** argv) { cj::Checker ck(argc, argv); ck.ac("ok"); }\n',
        encoding="utf-8",
    )
    (problem_root / "testdata" / "1.in").write_text("1\n", encoding="utf-8")
    (problem_root / "samples" / "communication.cpp").write_text(
        "int main() { return 0; }\n",
        encoding="utf-8",
    )
    (problem_root / "problem.json").write_text(
        json.dumps({
            "name": slug,
            "title": "Selftest Demo",
            "type": "communication",
            "description": "A statement long enough for release validation.",
            "submission_model": "process_io",
            "protocol": {
                "mode": "line_text",
                "description": "demo protocol",
                "communication_format": "demo",
            },
            "limits": {
                "tl_alice_sec": 1.0,
                "tl_bob_sec": 1.0,
                "tl_manager_sec": 5.0,
                "ml_alice_mb": 256,
                "ml_bob_mb": 256,
                "ml_manager_mb": 256,
            },
            "visibility": visibility,
            "testcases": [{"input": "testdata/1.in", "score": 100}],
        }),
        encoding="utf-8",
    )
    with open_db(app.config["DB_PATH"]) as db:
        cur = db.execute(
            "INSERT INTO problems (title, statement, problem_dir, visibility) "
            "VALUES (?, ?, ?, ?)",
            (
                "Selftest Demo",
                "A statement long enough for release validation.",
                slug,
                visibility,
            ),
        )
        return int(cur.lastrowid)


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
        r = client.post("/admin/markdown-preview", data={"text": "## x"})
        assert r.status_code == 302
        assert "/admin/login" in r.headers["Location"]

        pid = _insert_problem(app)
        r = client.get(f"/problem/{pid}/checker-selftest")
        assert r.status_code == 302
        assert "/admin/login" in r.headers["Location"]
        r = client.get(f"/problem/{pid}/publish-check")
        assert r.status_code == 302
        assert "/admin/login" in r.headers["Location"]
        r = client.get(f"/problem/{pid}/testcases?validate=static")
        assert r.status_code == 302
        assert "/admin/login" in r.headers["Location"]
        r = client.post(f"/problem/{pid}/publish")
        assert r.status_code == 302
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

        r = client.post("/admin/markdown-preview", data={"text": "## 题面"})
        assert r.status_code == 200
        assert r.get_json()["html"] == "<h2>题面</h2>"

        r = client.get(f"/problem/{pid}/checker-selftest")
        assert r.status_code == 200
        assert "checker 在线自测".encode("utf-8") in r.data

        r = client.post(
            f"/problem/{pid}/checker-selftest",
            data={
                "source_mode": "sample",
                "alice_sample": "",
                "bob_sample": "",
                "test_mode": "official",
                "sandbox": "1",
            },
        )
        assert r.status_code == 400
        assert "请选择 samples/ 中的示例代码".encode("utf-8") in r.data

        r = client.get(f"/problem/{pid}/publish-check")
        assert r.status_code == 200
        assert "发布前校验".encode("utf-8") in r.data
        assert "可以发布".encode("utf-8") in r.data
        r = client.get(f"/problem/{pid}/testcases?validate=static")
        assert r.status_code == 200
        assert "测试点格式校验".encode("utf-8") in r.data
        assert "分值合计 100".encode("utf-8") in r.data

        draft_pid = _insert_problem(app, slug="draft-selftest-demo", visibility="draft")
        r = client.post(f"/problem/{draft_pid}/publish")
        assert r.status_code == 302
        with open_db(app.config["DB_PATH"]) as db:
            row = db.execute(
                "SELECT visibility FROM problems WHERE id = ?", (draft_pid,)
            ).fetchone()
            assert row["visibility"] == "published"

        out = client.post("/admin/logout")
        assert out.status_code == 302
        assert client.get("/admin/").status_code == 302

    print("all passed")


if __name__ == "__main__":
    main()
